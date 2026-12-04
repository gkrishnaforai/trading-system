"""The agent engine — one brain for all agentic work.

Mental model (three nouns, deliberately no more):

  agent  — a DB row: name + role/goal/backstory/system_prompt +
           model + tool list. Creating or changing one is a row
           edit, never code.
  crew   — a DB row: ordered steps [{agent, task}] + artifact type.
           The engine compiles each crew into a LangGraph
           StateGraph: START -> step1 -> ... -> stepN -> END.
           Orchestration between steps is the fixed pipeline
           (auditable, cheap); choreography lives INSIDE a step,
           where the agent chooses its own tool calls.
  run    — one graph invoke, journaled to agent_runs +
           agent_run_steps (input, tool calls, output, model,
           tokens per step — that table IS the trace timeline;
           Langfuse mirrors it via app.agents.trace when enabled).

Task templates render {inputs.<key>} (run-time params), {prev}
(prior step's output) and {outputs.<agent_name>} (any earlier
step). Literal braces (e.g. JSON shape examples in prompts) pass
through untouched — only those three token forms are substituted.

Crews are jobs: each enabled crew registers JOBS['crew-<id>'], so
scheduling, queue-watch, kick dedupe and the run ledger ride the
existing seam. BYOK flows via user_id -> llm_completion.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from operator import add
from typing import Annotated, Any, Callable, Optional, TypedDict

logger = logging.getLogger(__name__)

_TOKEN = re.compile(
    r"\{inputs\.(\w+)\}|\{prev\}|\{outputs\.([\w\-]+)\}")

_ARTIFACT_JSON_TYPES = {"blog_post", "video_script"}

# crews outrun the 10m generic job timeout — a 4-step crew looping
# tool calls at 120s/call needs real headroom (env-tunable)
AGENT_RUN_TIMEOUT_S = int(os.getenv("AGENT_RUN_TIMEOUT_S", "2700"))

# Non-negotiable preamble prepended to EVERY agent's system prompt —
# admins tune persona/tasks on top, but the domain guardrails can't
# be edited away through the UI.
_CONSTITUTION = (
    "DOMAIN RULES (non-negotiable): You work exclusively on "
    "publicly-traded stocks, sectors, ETFs and the macro/market "
    "context around them. Anything outside that domain — politics, "
    "general knowledge, personal questions, coding help — gets a "
    "one-line refusal and a steer back to the financial task. "
    "Never invent figures: every number must come from a tool "
    "result or the provided context. Output is research and "
    "analysis for an investor audience — not personalized "
    "investment advice and never a buy/sell instruction. Stay "
    "strictly in the requested output format. "
    "EVIDENCE RULES (non-negotiable): Numbers arrive with display "
    "strings — quote them verbatim; NEVER recompute, normalize or "
    "convert a raw value (a stored 1.147 already means +114.7%). "
    "Every negative claim needs evidence a tool produced — an "
    "earnings_quality driver/red_flag, a filing, a classified insider "
    "transaction. If the tools show none, the claim does not exist in "
    "your output. Insider claims come only from insider_activity and "
    "carry its transaction classification — never say 'insider "
    "trading'. Distinguish GAAP vs non-GAAP whenever profitability or "
    "margins are stated. Always name the reporting period for any "
    "financial figure. "
    "REASONING RULES (non-negotiable): Forecasts, guidance and "
    "analyst estimates are expectations — never present them as "
    "reported results. A product demo or announcement is not "
    "commercial deployment. Correlation is not causation — write "
    "'associated with', never 'caused', without causal evidence. A "
    "company press release proves what management said, not that it "
    "is true. No investment conclusion may rest on a single metric. "
    "Label interpretations as interpretations, not facts.")

# {inputs.<key>} -> form field type. Anything else renders as text.
_INPUT_TYPES = {
    "symbols": {"type": "symbols", "label": "Stock symbols"},
    "symbol":  {"type": "symbols", "label": "Stock symbol"},
    "focus":   {"type": "select", "label": "Focus",
                "options": ["latest earnings", "fundamentals",
                            "valuation", "risk factors",
                            "technical / momentum",
                            "custom — see guidance"]},
    "topic":   {"type": "text", "label": "Topic / question"},
}

_INPUT_KEY = re.compile(r"\{inputs\.(\w+)\}")
_SYM_OK = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def input_fields(crew: dict) -> list[dict]:
    """Derive the structured run form from the crew's task templates:
    every distinct {inputs.<key>} becomes a field, typed by name
    (symbols -> ticker chips, focus -> select, else text). A free
    'guidance' field always rides — the engine appends it to each
    step, no template token needed."""
    seen: list[str] = []
    for st in crew.get("steps") or []:
        for k in _INPUT_KEY.findall(st.get("task") or ""):
            if k not in seen:
                seen.append(k)
    fields = []
    for k in seen:
        spec = dict(_INPUT_TYPES.get(k)
                    or {"type": "text",
                        "label": k.replace("_", " ").title()})
        spec["key"] = k
        spec["required"] = spec["type"] == "symbols"
        fields.append(spec)
    fields.append({"key": "guidance", "type": "text",
                   "label": "Guidance (optional)",
                   "required": False})
    return fields


def clean_inputs(inputs: dict) -> tuple[dict, Optional[str]]:
    """Normalize + validate run inputs — symbols uppercased and
    pattern-checked, text capped. Returns (cleaned, error|None)."""
    out: dict[str, Any] = {}
    for k, v in (inputs or {}).items():
        if not re.fullmatch(r"[A-Za-z_]\w{0,29}", str(k)):
            continue
        if k in ("symbols", "symbol") or k.endswith("_symbols"):
            if isinstance(v, str):
                v = [s.strip() for s in v.split(",") if s.strip()]
            syms = [str(s).upper() for s in (v or [])][:10]
            bad = [s for s in syms if not _SYM_OK.match(s)]
            if bad:
                return {}, f"invalid symbols: {bad}"
            out[k] = syms if k != "symbol" else (syms[0]
                                                 if syms else "")
        elif isinstance(v, (dict, list)):
            out[k] = v
        else:
            out[k] = str(v)[:500]
    return out, None


# ------------------------------------------------------------------ state

class CrewState(TypedDict, total=False):
    inputs: dict
    outputs: dict[str, str]
    prev: str
    steps: Annotated[list[dict], add]   # journal records accumulate
                                        # across nodes (db write at run end)
    artifact: dict
    error: str


def _journal_step(run_id: Optional[str], rec: dict, phase: str) -> None:
    """Live-write the step row so the run-detail trace shows progress
    mid-run (running -> done/error) instead of staying empty until the
    whole graph returns. Journaling must never kill a run."""
    if not run_id:
        return
    from app.database import db
    try:
        if phase == "start":
            row = db.execute_query(
                "INSERT INTO agent_run_steps"
                " (run_id, step_index, agent_name, status, input_text,"
                "  model)"
                " VALUES (:r,:i,:a,'running',:inp,:m) RETURNING id",
                {"r": run_id, "i": rec.get("step_index"),
                 "a": rec.get("agent_name"),
                 "inp": (rec.get("input_text") or "")[:20000],
                 "m": rec.get("model")})
            if row:
                rec["step_row_id"] = row[0]["id"]
        elif rec.get("step_row_id"):
            db.execute_update(
                "UPDATE agent_run_steps SET status=:st,"
                " output_text=:out, model=:m, tool_calls=:tc,"
                " tokens_prompt=:p, tokens_completion=:c,"
                " duration_s=:d, error=:e WHERE id=:i",
                {"st": rec.get("status"),
                 "out": (rec.get("output_text") or "")[:20000],
                 "m": rec.get("model"),
                 "tc": json.dumps(rec.get("tool_calls") or [],
                                  default=str),
                 "p": rec.get("tokens_prompt") or 0,
                 "c": rec.get("tokens_completion") or 0,
                 "d": rec.get("duration_s"), "e": rec.get("error"),
                 "i": rec["step_row_id"]})
    except Exception as exc:
        logger.warning("step journal %s failed: %s", phase, exc)


def _render(template: str, state: CrewState) -> str:
    def sub(m: re.Match) -> str:
        if m.group(1) is not None:
            return str(state.get("inputs", {}).get(m.group(1), ""))
        if m.group(2) is not None:
            return state.get("outputs", {}).get(m.group(2), "")
        return state.get("prev", "")
    return _TOKEN.sub(sub, template or "")


def _system_for(agent: dict) -> str:
    parts = [_CONSTITUTION]
    if agent.get("system_prompt"):
        parts.append(agent["system_prompt"])
    else:
        if agent.get("role"):
            parts.append(f"You are a {agent['role']}.")
        if agent.get("goal"):
            parts.append(f"Goal: {agent['goal']}")
        if agent.get("backstory"):
            parts.append(f"Background: {agent['backstory']}")
    from app.agents import tools as t
    block = t.describe(agent.get("tools") or [])
    if block:
        parts.append(block)
    parts.append(
        "RULES: cite real numbers from tool results and prior steps "
        "only — never invent figures. Keep output tight.")
    return "\n\n".join(parts)


# ------------------------------------------------------------------ nodes

_TOOL_LINE = re.compile(r"^\s*TOOL:\s*([\w\-]+)\s*(\{.*)?\s*$",
                        re.MULTILINE)


def _usage(r: Any) -> tuple[int, int]:
    u = getattr(r, "usage", None) or {}
    if isinstance(u, dict):
        return int(u.get("prompt_tokens") or 0), \
            int(u.get("completion_tokens") or 0)
    return (int(getattr(u, "prompt_tokens", 0) or 0),
            int(getattr(u, "completion_tokens", 0) or 0))


def _make_node(idx: int, agent: dict, task: str, ctx: dict
               ) -> Callable[[CrewState], dict]:
    """One crew step as a LangGraph node: render task -> tool loop
    (ReAct-lite, capped) -> llm_completion -> journal record."""
    name = agent["name"]

    def _node(state: CrewState) -> dict:
        from app.agents import trace, tools
        from app.llm.client import llm_completion
        t0 = time.time()
        rec: dict[str, Any] = {"step_index": idx, "agent_name": name,
                               "status": "running", "tool_calls": []}
        try:
            user_text = _render(task, state)
            guidance = (state.get("inputs") or {}).get("guidance")
            if guidance:
                user_text += f"\n\nUser guidance: {guidance}"
            rec["input_text"] = user_text
            _journal_step(ctx.get("run_id"), rec, "start")
            msgs = [{"role": "system",
                     "content": _system_for(agent)},
                    {"role": "user", "content": user_text}]
            out = ""
            ptok = ctok = 0
            model_used = agent.get("model")
            for _ in range(max(int(agent.get("max_tool_calls") or 0), 0) + 1):
                kw: dict[str, Any] = {
                    "messages": msgs,
                    "temperature": float(agent.get("temperature")
                                         if agent.get("temperature")
                                         is not None else 0.3),
                    "timeout": 120,
                    "user_id": ctx.get("user_id"),
                    "byok_only": True}
                if model_used:
                    kw["model"] = model_used
                mt = agent.get("max_tokens")
                kw["max_tokens"] = int(mt) if mt else 2000
                r = llm_completion(**kw)
                p, c = _usage(r)
                ptok += p
                ctok += c
                out = (r.choices[0].message.content or "").strip()
                m = _TOOL_LINE.search(out)
                if not m:
                    break
                tname, targs_raw = m.group(1), m.group(2)
                try:
                    targs = json.loads(targs_raw) if targs_raw else {}
                except json.JSONDecodeError:
                    targs = {}
                tc0 = time.time()
                ok, result = tools.execute(tname, targs)
                rec["tool_calls"].append(
                    {"tool": tname, "args": targs, "ok": ok,
                     "ms": int((time.time() - tc0) * 1000)})
                trace.span(ctx["trace"], f"tool:{tname}",
                           agent=name, ok=ok,
                           args=json.dumps(targs)[:500])
                msgs.append({"role": "assistant", "content": out})
                msgs.append(
                    {"role": "user",
                     "content": f"TOOL_RESULT ({tname}): {result}"})
            rec.update(status="done", output_text=out,
                       model=model_used, tokens_prompt=ptok,
                       tokens_completion=ctok,
                       duration_s=round(time.time() - t0, 2))
            trace.generation(ctx["trace"], f"step:{name}",
                             model_used or "default", user_text, out,
                             {"prompt_tokens": ptok,
                              "completion_tokens": ctok})
            outputs = dict(state.get("outputs") or {})
            outputs[name] = out
            _journal_step(ctx.get("run_id"), rec, "end")
            return {"prev": out, "outputs": outputs,
                    "steps": [rec]}
        except Exception as exc:
            rec.update(status="error", error=str(exc)[:500],
                       duration_s=round(time.time() - t0, 2))
            _journal_step(ctx.get("run_id"), rec, "end")
            return {"error": f"{name}: {str(exc)[:300]}",
                    "steps": [rec]}
    return _node


def _compile(steps: list[dict], agents: dict[str, dict],
             ctx: dict):
    """Crew -> LangGraph StateGraph (linear: START->s1->...->END)."""
    from langgraph.graph import END, START, StateGraph
    g = StateGraph(CrewState)
    prev_node = START
    for i, st in enumerate(steps):
        node_id = f"step_{i}"
        g.add_node(node_id, _make_node(i, agents[st["agent"]],
                                       st.get("task") or "", ctx))
        g.add_edge(prev_node, node_id)
        prev_node = node_id
    g.add_edge(prev_node, END)
    return g.compile()


# ------------------------------------------------------------------ artifacts

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _artifact(kind: str, final_text: str) -> dict:
    """Shape the last step's output into the run artifact.
    JSON types try strict-parse first; anything else wraps raw."""
    txt = _FENCE.sub("", (final_text or "").strip())
    if kind in _ARTIFACT_JSON_TYPES:
        try:
            j = json.loads(txt)
            if isinstance(j, dict):
                j["kind"] = kind
                return j
        except json.JSONDecodeError:
            # tolerate a trailing CHECKS/notes tail after the JSON
            m = re.search(r"\{.*\}", txt, re.DOTALL)
            if m:
                try:
                    j = json.loads(m.group(0))
                    if isinstance(j, dict):
                        j["kind"] = kind
                        return j
                except json.JSONDecodeError:
                    pass
    return {"kind": kind, "body_md": txt}


_VERDICT = re.compile(
    r"(?:VERDICT|DECISION):\s*"
    r"(publish|block|approved|approved_with_caveats|"
    r"requires_revision|rejected)", re.IGNORECASE)
_PUBLISH_OK = {"publish", "approved", "approved_with_caveats"}


def _gate_verdict(step_rows: list[dict]) -> Optional[str]:
    """The publish gate — the LAST 'VERDICT|DECISION: <state>' line
    across step outputs wins. Accepts the simple publish|block
    contract and the 4-state publication decision (APPROVED /
    APPROVED_WITH_CAVEATS / REQUIRES_REVISION / REJECTED). A crew
    that emits none cannot publish (safe default)."""
    verdict = None
    for s in step_rows or []:
        for line in (s.get("output_text") or "").splitlines():
            m = _VERDICT.search(line)
            if m:
                verdict = m.group(1).lower()
    return verdict


def _publish_draft(run_id: str, crew_name: str, artifact: dict
                   ) -> Optional[str]:
    """blog_post artifacts with crew.publish land in blog_posts as
    tier='draft' — invisible on /insights until an admin flips it."""
    if artifact.get("kind") != "blog_post":
        return None
    title = artifact.get("title")
    body = artifact.get("body_md")
    if not title or not body:
        return None
    from datetime import date
    from app.database import db
    slug = f"crew-{re.sub(r'[^a-z0-9]+', '-', crew_name.lower())}" \
           f"-{date.today().isoformat()}"
    symbols = artifact.get("symbols") or []
    if isinstance(symbols, str):
        symbols = [s.strip().upper() for s in symbols.split(",")
                   if s.strip()]
    db.execute_update(
        "INSERT INTO blog_posts"
        " (slug, kind, title, dek, body_md, symbols, tier, payload)"
        " VALUES (:s,'crew_blog',:t,:d,:b,:sy,'draft',:p)"
        " ON CONFLICT (slug) DO UPDATE SET title=:t, dek=:d,"
        " body_md=:b, symbols=:sy, published_at=now()",
        {"s": slug, "t": title, "d": artifact.get("dek"),
         "b": body, "sy": symbols,
         "p": json.dumps({"crew": crew_name, "run_id": run_id},
                         default=str)})
    return slug


# ------------------------------------------------------------------ db

def load_crew(crew_id: str) -> Optional[dict]:
    from app.database import db
    try:
        rows = db.execute_query(
            "SELECT id, name, description, artifact_type, steps,"
            " publish, schedule_cron, enabled, created_by,"
            " visibility, visible_user_ids"
            " FROM agent_crews WHERE id=:i", {"i": crew_id})
    except Exception:
        rows = db.execute_query(
            "SELECT id, name, description, artifact_type, steps,"
            " publish, schedule_cron, enabled, created_by"
            " FROM agent_crews WHERE id=:i", {"i": crew_id})
    if not rows:
        return None
    r = dict(rows[0])
    r["id"] = str(r["id"])
    if isinstance(r.get("steps"), str):
        r["steps"] = json.loads(r["steps"])
    return r


def visible_to(crew: dict, user_id: str, role: str) -> bool:
    """Can this signed-in user see/run this crew on /agents?
    Admin sees everything; 'all' opens it to signed-in users;
    'users' checks the id list. Missing visibility cols (pre-279)
    degrade to admin-only — never wider."""
    if role == "admin":
        return True
    vis = crew.get("visibility") or "admin"
    if vis == "all":
        return True
    if vis == "users":
        ids = crew.get("visible_user_ids") or []
        return user_id in [str(i) for i in ids]
    return False


def load_agents(names: list[str]) -> dict[str, dict]:
    from app.database import db
    if not names:
        return {}
    try:
        rows = db.execute_query(
            "SELECT id, name, role, goal, backstory, system_prompt,"
            " model, tools, max_tool_calls, max_tokens, temperature,"
            " enabled FROM agents WHERE name = ANY(:n)",
            {"n": names})
    except Exception:
        rows = db.execute_query(
            "SELECT id, name, role, goal, backstory, system_prompt,"
            " model, tools, max_tool_calls, temperature, enabled"
            " FROM agents WHERE name = ANY(:n)", {"n": names})
    out = {}
    for r in rows:
        d = dict(r)
        if isinstance(d.get("tools"), str):
            d["tools"] = json.loads(d["tools"])
        out[d["name"]] = d
    return out


# ------------------------------------------------------------------ run

def run_crew(crew_id: str, inputs: Optional[dict] = None,
             run_id: Optional[str] = None,
             trigger: str = "manual",
             user_id: Optional[str] = None,
             eval_id: Optional[str] = None) -> dict:
    """One full crew execution — invoked by the crew-<id> job (manual
    kick or scheduled fire). Returns {ok, run_id, error?}."""
    from app.agents import trace
    from app.database import db
    crew = load_crew(crew_id)
    if not crew:
        return {"ok": False, "error": f"crew {crew_id} not found"}
    if not crew.get("enabled"):
        return {"ok": False, "error": "crew disabled"}
    steps = crew.get("steps") or []
    names = [s.get("agent") for s in steps]
    agents = load_agents(names)
    missing = [n for n in names if n not in agents
               or not agents[n].get("enabled")]
    if missing:
        return {"ok": False,
                "error": f"missing/disabled agents: {missing}"}
    if not steps:
        return {"ok": False, "error": "crew has no steps"}

    inputs = inputs or {}
    user_id = user_id or (str(crew["created_by"])
                          if crew.get("created_by") else None)
    tr = trace.start_trace(f"crew:{crew['name']}",
                           {"crew_id": crew_id, "trigger": trigger})
    # adopt the pre-created row (manual kicks insert 'queued' first so
    # the UI sees it immediately) or make our own (scheduled fires)
    if run_id:
        db.execute_update(
            "UPDATE agent_runs SET status='running',"
            " started_at=now(), trace_id=:t WHERE id=:i",
            {"t": tr["id"], "i": run_id})
    else:
        run_id = str(uuid.uuid4())
        db.execute_update(
            "INSERT INTO agent_runs"
            " (id, crew_id, crew_name, status, trigger, user_id,"
            "  inputs, trace_id, started_at)"
            " VALUES (:i,:c,:n,'running',:tr,:u,:inp,:t,now())",
            {"i": run_id, "c": crew_id, "n": crew["name"],
             "tr": trigger, "u": user_id, "t": tr["id"],
             "inp": json.dumps(inputs, default=str)})

    ctx = {"trace": tr, "user_id": user_id, "run_id": run_id}
    try:
        state = _compile(steps, agents, ctx).invoke(
            {"inputs": inputs, "outputs": {}, "prev": "",
             "steps": []})
        err = state.get("error")
        artifact = None if err else _artifact(
            crew["artifact_type"], state.get("prev") or "")
        step_rows = state.get("steps") or []
        verdict = _gate_verdict(step_rows)
        if artifact:
            artifact["gate_verdict"] = verdict or "none"
        slug = None
        if artifact and crew.get("publish"):
            if verdict not in _PUBLISH_OK:
                artifact["publish_blocked"] = (
                    "no publishable verdict from the validation step"
                    if not verdict else
                    f"validation returned {verdict}")
            else:
                try:
                    slug = _publish_draft(run_id, crew["name"],
                                          artifact)
                    if slug:
                        artifact["draft_slug"] = slug
                except Exception as exc:
                    logger.warning("draft publish failed: %s", exc)
        ptok = sum(s.get("tokens_prompt") or 0 for s in step_rows)
        ctok = sum(s.get("tokens_completion") or 0
                   for s in step_rows)
        status = "error" if err else "done"
        db.execute_update(
            "UPDATE agent_runs SET status=:st, artifact=:a,"
            " artifact_kind=:k, tokens_prompt=:p,"
            " tokens_completion=:c, error=:e, finished_at=now()"
            " WHERE id=:i",
            {"st": status,
             "a": json.dumps(artifact, default=str)
             if artifact else None,
             "k": crew["artifact_type"] if artifact else None,
             "p": ptok, "c": ctok, "e": err, "i": run_id})
        trace.end_trace(tr, status,
                        {"tokens": ptok + ctok, "error": err})
        if eval_id and not err:
            try:
                from app.agents import evals
                evals.score(eval_id, run_id)
            except Exception as exc:
                logger.warning("eval scoring failed: %s", exc)
        return {"ok": not err, "run_id": run_id, "error": err,
                "slug": slug}
    except Exception as exc:
        logger.exception("crew run %s crashed", run_id)
        db.execute_update(
            "UPDATE agent_runs SET status='error', error=:e,"
            " finished_at=now() WHERE id=:i",
            {"e": str(exc)[:500], "i": run_id})
        trace.end_trace(tr, "error", {"error": str(exc)[:300]})
        return {"ok": False, "run_id": run_id,
                "error": str(exc)[:300]}


# ------------------------------------------------------------------ job seam

def _mk_crew_job(crew_id: str) -> Callable:
    async def _go(params: Optional[dict] = None):
        p = params or {}
        import asyncio
        return await asyncio.to_thread(
            run_crew, crew_id, p.get("inputs") or {},
            p.get("run_id"), p.get("_triggered_by") or "scheduled",
            p.get("_user_id"), p.get("_eval_id"))
    return _go


def groom_stale_runs() -> int:
    """Runs that can never finish — queued but never claimed (executor
    missed the entry), or running past the job timeout (worker restart
    / watchdog) — get marked error instead of sitting green forever."""
    from app.database import db
    try:
        return db.execute_update(
            "UPDATE agent_runs SET status='error', finished_at=now(),"
            " error=CASE WHEN status='queued'"
            "  THEN 'orphaned: never claimed by an executor'"
            "  ELSE 'lost: worker restarted or timed out mid-run' END"
            " WHERE (status='queued' AND created_at < now()"
            "        - interval '30 minutes')"
            " OR (status='running' AND started_at < now()"
            "     - (:t || ' seconds')::interval)",
            {"t": AGENT_RUN_TIMEOUT_S})
    except Exception as exc:
        logger.warning("stale agent-run groom failed: %s", exc)
        return 0


def sync_crew_jobs() -> int:
    """Every enabled crew gets JOBS['crew-<id>'] + a job_definitions
    row; schedule_cron mirrors through set_schedule; removed/disabled
    crews get their job row switched off. Called from
    scheduler.sync_registry (startup) and on every crew write."""
    from app.api.board_api import JOBS, _JOB_TIMEOUT
    from app.database import db
    from app.support import scheduler
    groom_stale_runs()
    rows = db.execute_query(
        "SELECT id, name, schedule_cron, enabled FROM agent_crews", {})
    live: dict[str, dict] = {}
    for r in rows:
        cid = str(r["id"])
        if r["enabled"]:
            live[f"crew-{cid}"] = dict(r)
            JOBS[f"crew-{cid}"] = (
                f"Crew — {r['name']}", _mk_crew_job(cid))
            _JOB_TIMEOUT[f"crew-{cid}"] = AGENT_RUN_TIMEOUT_S
    # retire stale crew jobs (deleted or disabled crews)
    stale = [n for n in list(JOBS) if n.startswith("crew-")
             and n not in live]
    for n in stale:
        JOBS.pop(n, None)
        _JOB_TIMEOUT.pop(n, None)
    synced = 0
    for jname, r in live.items():
        db.execute_update(
            "INSERT INTO job_definitions (name, label, kind)"
            " VALUES (:n,:l,'job')"
            " ON CONFLICT (name) DO UPDATE SET label=:l",
            {"n": jname, "l": f"Crew — {r['name']}"})
        scheduler.set_schedule(jname, r.get("schedule_cron"),
                               True)
        synced += 1
    for n in stale:
        db.execute_update(
            "UPDATE job_definitions SET enabled=false, cron=null"
            " WHERE name=:n", {"n": n})
    return synced
