"""Agent evals — did the crew produce what we asked?

An eval = fixture inputs + a list of checks run against a real crew
run's artifact. Deterministic checks are cheap and honest; the
`llm_judge` check is the seam for subjective rubrics (it is just
another llm_completion call — works today, no extra framework).

Check shapes (a check is one dict in agent_evals.checks):
  {"type":"contains",    "value":"<substring in artifact text>"}
  {"type":"not_contains","value":"..."}
  {"type":"min_len",     "value":<int>}     # artifact body length
  {"type":"regex",       "pattern":"..."}
  {"type":"json_field",  "path":"title"}    # non-empty artifact field
  {"type":"mentions",    "values":["AAPL"]} # every value appears
  {"type":"llm_judge",   "rubric":"..."}    # 0/1 via judge model

score() is invoked by the engine at the end of an eval-triggered
run; it writes an agent_eval_runs row.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _artifact_text(artifact: dict) -> str:
    return json.dumps(artifact or {}, default=str)


def _field(artifact: dict, path: str) -> Any:
    cur: Any = artifact
    for p in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def _judge(rubric: str, artifact: dict, user_id: Optional[str]
           ) -> tuple[bool, str]:
    from app.llm.client import llm_completion
    try:
        r = llm_completion(
            messages=[
                {"role": "system",
                 "content": "You are a strict evaluator. Reply with "
                 "JSON only: {\"pass\":true|false,\"note\":\"<one "
                 "line>\"}."},
                {"role": "user",
                 "content": f"RUBRIC:\n{rubric}\n\nARTIFACT:\n"
                            f"{_artifact_text(artifact)[:12000]}"}],
            timeout=60, user_id=user_id, byok_only=True)
        txt = (r.choices[0].message.content or "").strip()
        m = re.search(r"\{.*\}", txt, re.DOTALL)
        j = json.loads(m.group(0) if m else txt)
        return bool(j.get("pass")), str(j.get("note") or "")[:300]
    except Exception as exc:
        return False, f"judge failed: {str(exc)[:200]}"


def _check(chk: dict, artifact: dict, user_id: Optional[str]
           ) -> dict:
    t = chk.get("type")
    text = _artifact_text(artifact)
    ok, detail = False, ""
    if t == "contains":
        ok = str(chk.get("value", "")) in text
        detail = f"{'found' if ok else 'missing'}: {chk.get('value')}"
    elif t == "not_contains":
        ok = str(chk.get("value", "")) not in text
        detail = f"{'absent' if ok else 'present'}: {chk.get('value')}"
    elif t == "min_len":
        body = artifact.get("body_md") or artifact.get("script_md") \
            or text
        ok = len(body) >= int(chk.get("value") or 0)
        detail = f"len {len(body)} >= {chk.get('value')}"
    elif t == "regex":
        ok = bool(re.search(chk.get("pattern") or "a^", text))
        detail = f"{'matched' if ok else 'no match'}: {chk.get('pattern')}"
    elif t == "json_field":
        v = _field(artifact, chk.get("path") or "")
        ok = v not in (None, "", [], {})
        detail = f"{chk.get('path')} = {str(v)[:80]!r}"
    elif t == "mentions":
        vals = chk.get("values") or []
        missing = [v for v in vals if str(v) not in text]
        ok = not missing
        detail = "all present" if ok else f"missing {missing}"
    elif t == "llm_judge":
        ok, detail = _judge(chk.get("rubric") or "", artifact,
                            user_id)
    else:
        detail = f"unknown check type {t!r}"
    return {"type": t, "pass": ok, "detail": detail,
            **({"value": chk.get("value")} if chk.get("value")
               is not None else {}),
            **({"path": chk.get("path")} if chk.get("path") else {})}


def score(eval_id: str, run_id: str,
          user_id: Optional[str] = None) -> dict:
    """Score a finished run's artifact against the eval's checks."""
    from app.database import db
    ev = db.execute_query(
        "SELECT id, name, checks FROM agent_evals WHERE id=:i",
        {"i": eval_id})
    if not ev:
        return {"ok": False, "error": "eval not found"}
    checks = ev[0]["checks"]
    if isinstance(checks, str):
        checks = json.loads(checks)
    art = db.execute_query(
        "SELECT artifact, user_id FROM agent_runs WHERE id=:i",
        {"i": run_id})
    artifact = None
    if art:
        a = art[0]["artifact"]
        artifact = json.loads(a) if isinstance(a, str) else a
        user_id = user_id or (str(art[0]["user_id"])
                              if art[0].get("user_id") else None)
    scores = [_check(c, artifact or {}, user_id) for c in checks]
    passed = sum(1 for s in scores if s["pass"])
    total = len(scores) or 1
    db.execute_update(
        "INSERT INTO agent_eval_runs (eval_id, run_id, scores, score)"
        " VALUES (:e,:r,:s,:sc)",
        {"e": eval_id, "r": run_id,
         "s": json.dumps(scores, default=str),
         "sc": round(passed / total, 3)})
    return {"ok": True, "score": round(passed / total, 3),
            "scores": scores}


def load(eval_id: str) -> Optional[dict]:
    from app.database import db
    rows = db.execute_query(
        "SELECT id, crew_id, name, inputs, checks, enabled"
        " FROM agent_evals WHERE id=:i", {"i": eval_id})
    if not rows:
        return None
    r = dict(rows[0])
    for k in ("inputs", "checks"):
        if isinstance(r.get(k), str):
            r[k] = json.loads(r[k])
    r["id"] = str(r["id"])
    r["crew_id"] = str(r["crew_id"])
    return r
