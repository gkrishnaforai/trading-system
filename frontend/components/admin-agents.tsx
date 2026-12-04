'use client'

import { useCallback, useEffect, useState } from 'react'
import { InputField, RunInputs } from '@/components/run-inputs'

/* ── types ─────────────────────────────────────────────────────── */

interface Agent {
  id: string
  name: string
  role: string
  goal: string
  backstory: string
  system_prompt: string
  model: string | null
  tools: string[]
  max_tool_calls: number
  max_tokens: number | null
  temperature: number
  enabled: boolean
}

interface CrewStep { agent: string; task: string }

interface Crew {
  id: string
  name: string
  description: string
  artifact_type: string
  steps: CrewStep[]
  publish: boolean
  schedule_cron: string | null
  enabled: boolean
  visibility: string
  visible_user_ids: string[]
  input_fields: InputField[]
}

interface Eval {
  id: string
  crew_id: string
  name: string
  inputs: Record<string, unknown>
  checks: Record<string, unknown>[]
  enabled: boolean
  latest_score: number | null
  latest_at: string | null
}

interface Run {
  id: string
  crew_id: string | null
  crew_name: string
  status: string
  trigger: string
  inputs: Record<string, unknown>
  artifact_kind: string | null
  tokens: number
  error: string | null
  trace_id: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

interface RunStep {
  step_index: number
  agent_name: string
  status: string
  input_text: string | null
  output_text: string | null
  model: string | null
  tool_calls: { tool: string; ok: boolean; ms: number }[]
  tokens_prompt: number
  tokens_completion: number
  duration_s: number | null
  error: string | null
}

interface Catalog {
  agents: Agent[]
  crews: Crew[]
  evals: Eval[]
  users: { id: string; username: string; email: string; role: string }[]
  tools: { name: string; desc: string }[]
  artifact_types: string[]
  visibilities: string[]
}

/* ── helpers ───────────────────────────────────────────────────── */

const inp =
  'w-full rounded-md border border-edge bg-surface px-2.5 py-1.5 ' +
  'text-[12.5px] text-ink outline-none placeholder:text-faint ' +
  'focus:border-accent'

const btn =
  'rounded-md border border-edge px-2.5 py-1 text-[11.5px] ' +
  'text-muted transition-colors hover:border-faint hover:text-ink ' +
  'disabled:opacity-40'

const btnAccent =
  'rounded-md bg-accent px-3 py-1.5 text-[12px] font-medium ' +
  'text-white transition-opacity disabled:opacity-40'

async function call(path: string, method = 'GET', body?: unknown) {
  const r = await fetch(`/api/admin/${path}`, {
    method,
    headers: body !== undefined
      ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error ?? `${r.status}`)
  return j
}

const STATUS_DOT: Record<string, string> = {
  queued: 'bg-amber-400', running: 'bg-accent animate-pulse',
  done: 'bg-green-500', error: 'bg-red-500',
  cancelled: 'bg-faint', skipped: 'bg-faint',
}

function ago(iso: string | null): string {
  if (!iso) return '—'
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 60) return `${Math.max(1, Math.round(s))}s`
  if (s < 3600) return `${Math.round(s / 60)}m`
  return `${(s / 3600).toFixed(1)}h`
}

function dur(a: string | null, b: string | null): string {
  if (!a) return ''
  const s = ((b ? new Date(b).getTime() : Date.now())
             - new Date(a).getTime()) / 1000
  return s < 60 ? `${s.toFixed(0)}s` : `${(s / 60).toFixed(1)}m`
}

/* ── agent editor ──────────────────────────────────────────────── */

function AgentEditor({ agent, tools, onSaved, onCancel }: {
  agent: Agent | null
  tools: { name: string; desc: string }[]
  onSaved: () => void
  onCancel: () => void
}) {
  const [f, setF] = useState<Agent>(agent ?? {
    id: '', name: '', role: '', goal: '', backstory: '',
    system_prompt: '', model: null, tools: [],
    max_tool_calls: 6, max_tokens: null,
    temperature: 0.3, enabled: true,
  })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [cat, setCat] = useState<{
    id: string; label: string; provider: string; vision?: boolean
  }[]>([])
  const [platformProvs, setPlatformProvs] = useState<string[]>([])

  useEffect(() => {
    fetch('/api/llm-prefs')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d) return
        setCat(d.catalog || [])
        setPlatformProvs(d.platform_providers || [])
      })
      .catch(() => {})
  }, [])
  const custom = f.model && !cat.some((m) => m.id === f.model)

  async function save() {
    setBusy(true); setErr('')
    try {
      await call('agents/agent', 'PUT', { ...f, id: f.id || undefined })
      onSaved()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  const set = (k: keyof Agent, v: unknown) =>
    setF((p) => ({ ...p, [k]: v }))

  return (
    <div className="space-y-3 rounded-lg border border-accent/40 bg-accent/[0.03] p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">name</span>
          <input className={`mt-1 ${inp}`} value={f.name}
            onChange={(e) => set('name', e.target.value)}
            placeholder="researcher" />
        </label>
        <label className="block sm:col-span-2">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">role</span>
          <input className={`mt-1 ${inp}`} value={f.role}
            onChange={(e) => set('role', e.target.value)}
            placeholder="Equity researcher" />
        </label>
      </div>
      <label className="block">
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">goal</span>
        <input className={`mt-1 ${inp}`} value={f.goal}
          onChange={(e) => set('goal', e.target.value)}
          placeholder="what a good output looks like" />
      </label>
      <label className="block">
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">backstory</span>
        <input className={`mt-1 ${inp}`} value={f.backstory}
          onChange={(e) => set('backstory', e.target.value)}
          placeholder="persona grounding — shapes tone + judgment" />
      </label>
      <label className="block">
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
          system prompt <span className="normal-case">(overrides role/goal/backstory)</span>
        </span>
        <textarea className={`mt-1 ${inp} min-h-20 font-mono text-[11.5px]`}
          value={f.system_prompt}
          onChange={(e) => set('system_prompt', e.target.value)}
          placeholder="leave blank to compose from role/goal/backstory" />
      </label>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">model</span>
          <select className={`mt-1 ${inp}`} value={f.model ?? ''}
            onChange={(e) => set('model', e.target.value || null)}>
            <option value="">default (platform)</option>
            {cat.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label} · {m.provider}
                {platformProvs.includes(m.provider)
                  ? '' : ' — no platform key'}
              </option>
            ))}
            {custom && f.model &&
              <option value={f.model}>custom: {f.model}</option>}
          </select>
          {f.model && (
            <span className="font-mono text-[9px] text-faint">
              {custom
                ? 'custom model string — verify it exists on the provider'
                : `needs ${cat.find((m) => m.id === f.model)?.provider} key — platform or the runner's BYOK`}
            </span>
          )}
        </label>
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">temperature</span>
          <input type="number" step="0.1" min="0" max="2"
            className={`mt-1 ${inp}`} value={f.temperature}
            onChange={(e) => set('temperature', Number(e.target.value))} />
        </label>
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">max tool calls</span>
          <input type="number" min="0" max="15"
            className={`mt-1 ${inp}`} value={f.max_tool_calls}
            onChange={(e) => set('max_tool_calls', Number(e.target.value))} />
        </label>
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
            max tokens <span className="normal-case">(blank = 2000)</span>
          </span>
          <input type="number" min="256" max="16000"
            className={`mt-1 ${inp}`} value={f.max_tokens ?? ''}
            onChange={(e) => set('max_tokens',
              e.target.value ? Number(e.target.value) : null)} />
        </label>
      </div>
      <div>
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">tools</span>
        <div className="flex flex-wrap gap-1.5 pt-1.5">
          {tools.map((t) => {
            const on = f.tools.includes(t.name)
            return (
              <button key={t.name} type="button" title={t.desc}
                onClick={() => set('tools',
                  on ? f.tools.filter((x) => x !== t.name)
                     : [...f.tools, t.name])}
                className={`rounded-full border px-2.5 py-1 text-[11px] transition-colors ${
                  on ? 'border-accent bg-accent/10 text-ink'
                     : 'border-edge text-muted hover:border-faint'}`}>
                {t.name}
              </button>
            )
          })}
        </div>
      </div>
      <label className="flex items-center gap-2 text-[12px] text-muted">
        <input type="checkbox" checked={f.enabled}
          onChange={(e) => set('enabled', e.target.checked)} />
        enabled
      </label>
      <div className="flex items-center gap-3">
        <button className={btnAccent} onClick={save}
          disabled={busy || !f.name.trim()}>
          {busy ? 'saving…' : f.id ? 'save agent' : 'create agent'}
        </button>
        <button className={btn} onClick={onCancel}>cancel</button>
        {err && <span className="text-[12px] text-red">{err}</span>}
      </div>
    </div>
  )
}

/* ── crew editor ───────────────────────────────────────────────── */

function CrewEditor({ crew, agents, types, users, onSaved,
                     onCancel }: {
  crew: Crew | null
  agents: Agent[]
  types: string[]
  users: Catalog['users']
  onSaved: () => void
  onCancel: () => void
}) {
  const [f, setF] = useState<Crew>(crew ?? {
    id: '', name: '', description: '', artifact_type: 'analysis',
    steps: [{ agent: agents[0]?.name ?? '', task: '' }],
    publish: false, schedule_cron: null, enabled: true,
    visibility: 'admin', visible_user_ids: [], input_fields: [],
  })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const set = (k: keyof Crew, v: unknown) =>
    setF((p) => ({ ...p, [k]: v }))
  const setStep = (i: number, k: keyof CrewStep, v: string) =>
    set('steps', f.steps.map((s, j) =>
      j === i ? { ...s, [k]: v } : s))

  async function save() {
    setBusy(true); setErr('')
    try {
      await call('agents/crew', 'PUT',
        { ...f, id: f.id || undefined })
      onSaved()
    } catch (e) { setErr(String(e)) } finally { setBusy(false) }
  }

  return (
    <div className="space-y-3 rounded-lg border border-accent/40 bg-accent/[0.03] p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">name</span>
          <input className={`mt-1 ${inp}`} value={f.name}
            onChange={(e) => set('name', e.target.value)}
            placeholder="morning-brief" />
        </label>
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">artifact</span>
          <select className={`mt-1 ${inp}`} value={f.artifact_type}
            onChange={(e) => set('artifact_type', e.target.value)}>
            {types.map((t) => <option key={t}>{t}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
            cron <span className="normal-case">(blank = manual)</span>
          </span>
          <input className={`mt-1 ${inp}`} value={f.schedule_cron ?? ''}
            onChange={(e) =>
              set('schedule_cron', e.target.value || null)}
            placeholder="30 13 * * 1-5" />
        </label>
      </div>
      <label className="block">
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">description</span>
        <input className={`mt-1 ${inp}`} value={f.description}
          onChange={(e) => set('description', e.target.value)} />
      </label>

      <div>
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
          steps — run top to bottom; {'{inputs.x}'}/{'{prev}'}/{'{outputs.<agent>}'} render at run time
        </span>
        <div className="space-y-2 pt-1.5">
          {f.steps.map((s, i) => (
            <div key={i}
              className="flex items-start gap-2 rounded-md border border-edge p-2">
              <span className="pt-1.5 font-mono text-[10px] text-faint">{i + 1}</span>
              <select className={`${inp} w-36 shrink-0`}
                value={s.agent}
                onChange={(e) => setStep(i, 'agent', e.target.value)}>
                {agents.map((a) =>
                  <option key={a.name}>{a.name}</option>)}
              </select>
              <textarea className={`${inp} min-h-12 flex-1 font-mono text-[11.5px]`}
                value={s.task}
                onChange={(e) => setStep(i, 'task', e.target.value)}
                placeholder="what this step must produce" />
              <button className={`${btn} shrink-0`}
                onClick={() => set('steps',
                  f.steps.filter((_, j) => j !== i))}>
                ✕
              </button>
            </div>
          ))}
          <button className={btn} type="button"
            onClick={() => set('steps',
              [...f.steps,
               { agent: agents[0]?.name ?? '', task: '' }])}>
            + step
          </button>
        </div>
      </div>

      {/* visibility — who can see + run this crew on /agents */}
      <div>
        <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
          visible to
        </span>
        <div className="flex flex-wrap gap-1.5 pt-1.5">
          {(['admin', 'all', 'users'] as const).map((v) => (
            <button key={v} type="button"
              onClick={() => set('visibility', v)}
              className={`rounded-full border px-3 py-1 text-[11px] transition-colors ${
                f.visibility === v
                  ? 'border-accent bg-accent/10 text-ink'
                  : 'border-edge text-muted hover:border-faint'}`}>
              {v === 'admin' ? 'admin only'
               : v === 'all' ? 'all signed-in users'
               : 'selected users'}
            </button>
          ))}
        </div>
        {f.visibility === 'users' && (
          <div className="flex flex-wrap gap-1.5 pt-2">
            {users.filter((u) => u.role !== 'admin').map((u) => {
              const on = (f.visible_user_ids ?? []).includes(u.id)
              return (
                <button key={u.id} type="button"
                  onClick={() => set('visible_user_ids',
                    on ? f.visible_user_ids.filter((x) => x !== u.id)
                       : [...(f.visible_user_ids ?? []), u.id])}
                  className={`rounded-full border px-2.5 py-1 text-[11px] transition-colors ${
                    on ? 'border-accent bg-accent/10 text-ink'
                       : 'border-edge text-muted hover:border-faint'}`}>
                  {u.username || u.email}
                </button>
              )
            })}
            {users.filter((u) => u.role !== 'admin').length === 0 &&
              <span className="text-[11.5px] text-faint">no non-admin users yet</span>}
          </div>
        )}
      </div>

      <div className="flex items-center gap-5 text-[12px] text-muted">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={f.enabled}
            onChange={(e) => set('enabled', e.target.checked)} />
          enabled
        </label>
        {f.artifact_type === 'blog_post' && (
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={f.publish}
              onChange={(e) => set('publish', e.target.checked)} />
            save as draft post (review → publish)
          </label>
        )}
      </div>
      <div className="flex items-center gap-3">
        <button className={btnAccent} onClick={save}
          disabled={busy || !f.name.trim() || f.steps.length === 0}>
          {busy ? 'saving…' : f.id ? 'save crew' : 'create crew'}
        </button>
        <button className={btn} onClick={onCancel}>cancel</button>
        {err && <span className="text-[12px] text-red">{err}</span>}
      </div>
    </div>
  )
}

/* ── run detail (trace view) ───────────────────────────────────── */

function RunDetail({ id }: { id: string }) {
  const [d, setD] = useState<(Run & {
    artifact?: Record<string, unknown> | null
    steps?: RunStep[]
    draft_tier?: string | null
  }) | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [msg, setMsg] = useState('')

  useEffect(() => {
    let live = true
    const load = () =>
      call(`agents/runs/${id}`)
        .then((j) => { if (live) setD(j) }).catch(() => {})
    load()
    const t = setInterval(load, 4000)
    return () => { live = false; clearInterval(t) }
  }, [id])

  if (!d) return <div className="px-4 py-3 text-[12px] text-faint">loading trace…</div>
  const art = d.artifact

  return (
    <div className="border-t border-edge/60 px-4 py-3">
      <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
        trace — {(d.steps ?? []).length} steps
        {d.trace_id && <span className="pl-3 normal-case">trace {d.trace_id.slice(0, 8)}</span>}
      </div>
      <div className="space-y-1.5 pt-2">
        {(d.steps ?? []).map((s) => (
          <div key={s.step_index}
            className="rounded-md border border-edge/70">
            <button className="flex w-full items-center gap-3 px-3 py-2 text-left"
              onClick={() =>
                setOpen(open === s.step_index ? null : s.step_index)}>
              <span className={`h-2 w-2 rounded-full ${STATUS_DOT[s.status] ?? 'bg-faint'}`} />
              <span className="font-mono text-[11px] text-ink">
                {s.step_index + 1}. {s.agent_name}
              </span>
              {s.model &&
                <span className="font-mono text-[10px] text-faint">{s.model}</span>}
              <span className="ml-auto font-mono text-[10px] text-faint">
                {(s.tool_calls ?? []).length > 0 &&
                  `${s.tool_calls.length} tools · `}
                {(s.tokens_prompt + s.tokens_completion) > 0 &&
                  `${s.tokens_prompt + s.tokens_completion} tok · `}
                {s.duration_s != null && `${s.duration_s}s`}
              </span>
            </button>
            {open === s.step_index && (
              <div className="space-y-2 border-t border-edge/60 px-3 py-2">
                {(s.tool_calls ?? []).length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {s.tool_calls.map((tc, j) => (
                      <span key={j}
                        className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                          tc.ok ? 'border-edge text-muted'
                                : 'border-red/40 text-red'}`}>
                        {tc.tool} · {tc.ms}ms{!tc.ok && ' ✗'}
                      </span>
                    ))}
                  </div>
                )}
                {s.input_text && (
                  <pre className="max-h-32 overflow-auto whitespace-pre-wrap rounded bg-surface p-2 font-mono text-[10.5px] text-muted">
                    {s.input_text}
                  </pre>
                )}
                {s.output_text && (
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-canvas p-2 font-mono text-[10.5px] text-ink">
                    {s.output_text}
                  </pre>
                )}
                {s.error &&
                  <p className="text-[11px] text-red">{s.error}</p>}
              </div>
            )}
          </div>
        ))}
      </div>
      {art && (
        <div className="pt-3">
          <div className="flex items-center gap-3 font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
            artifact — {d.artifact_kind}
            {d.draft_tier === 'draft' && (
              <button className={btn}
                onClick={() =>
                  call(`agents/runs/${id}/publish`, 'POST')
                    .then(() => setMsg('published ✓ — live on /insights'))
                    .catch((e) => setMsg(String(e)))}>
                publish draft →
              </button>
            )}
            {d.draft_tier === 'public' &&
              <span className="text-green">published · /insights</span>}
            {msg && <span className="text-green normal-case">{msg}</span>}
          </div>
          {typeof art.title === 'string' && (
            <p className="pt-1.5 text-[13px] font-medium text-ink">
              {art.title}
              {typeof art.dek === 'string' && art.dek &&
                <span className="block pt-0.5 text-[11.5px] font-normal text-muted">{art.dek}</span>}
            </p>
          )}
          <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-md bg-canvas p-3 font-mono text-[11px] text-ink">
            {String(art.body_md ?? art.script_md ??
                    JSON.stringify(art, null, 2))}
          </pre>
        </div>
      )}
    </div>
  )
}

/* ── main ──────────────────────────────────────────────────────── */

export function AgentBuilder() {
  const [cat, setCat] = useState<Catalog | null>(null)
  const [runs, setRuns] = useState<Run[]>([])
  const [loadErr, setLoadErr] = useState('')
  const [editingAgent, setEditingAgent] =
    useState<Agent | null | 'new'>(null)
  const [editingCrew, setEditingCrew] =
    useState<Crew | null | 'new'>(null)
  const [runInputs, setRunInputs] = useState<
    Record<string, Record<string, unknown>>>({})
  const [kickMsg, setKickMsg] =
    useState<Record<string, string>>({})
  const [openRun, setOpenRun] = useState<string | null>(null)
  const [evalCrew, setEvalCrew] = useState<string | null>(null)
  const [evalForm, setEvalForm] =
    useState<Record<string, { name: string; inputs: string;
                              checks: string }>>({})

  const loadCatalog = useCallback(() =>
    call('agents/catalog').then(setCat)
      .catch((e) => setLoadErr(String(e))), [])

  const loadRuns = useCallback(() =>
    call('agents/runs?limit=15')
      .then((j) => setRuns(j.runs ?? [])).catch(() => {}), [])

  useEffect(() => {
    loadCatalog()
    loadRuns()
    const t = setInterval(loadRuns, 4000)
    return () => clearInterval(t)
  }, [loadCatalog, loadRuns])

  async function kick(crewId: string) {
    try {
      const j = await call(`agents/crews/${crewId}/run`, 'POST',
        { inputs: runInputs[crewId] ?? {} })
      setKickMsg((m) => ({
        ...m, [crewId]:
          j.status === 'started_local'
            ? `running in-process ✓`
            : `${j.status} ✓` }))
      loadRuns()
    } catch (e) {
      setKickMsg((m) => ({ ...m, [crewId]: String(e) }))
    }
  }

  if (loadErr)
    return <p className="text-[13px] text-red">{loadErr}</p>
  if (!cat)
    return <p className="text-[13px] text-faint">loading…</p>

  const agentNames = new Set(cat.agents.map((a) => a.name))

  return (
    <div className="space-y-10">
      {/* ── crews ────────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between">
          <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-faint">
            Crews — ordered pipelines
          </h2>
          <button className={btn}
            onClick={() => setEditingCrew('new')}>+ new crew</button>
        </div>
        <div className="space-y-3 pt-3">
          {editingCrew === 'new' && (
            <CrewEditor crew={null} agents={cat.agents}
              types={cat.artifact_types} users={cat.users}
              onSaved={() => { setEditingCrew(null); loadCatalog() }}
              onCancel={() => setEditingCrew(null)} />)}
          {cat.crews.map((c) => (
            <div key={c.id}
              className={`rounded-lg border bg-surface ${
                c.enabled ? 'border-edge' : 'border-edge/50 opacity-60'}`}>
              {editingCrew === c ? (
                <div className="p-1">
                  <CrewEditor crew={c} agents={cat.agents}
                    types={cat.artifact_types} users={cat.users}
                    onSaved={() => { setEditingCrew(null); loadCatalog() }}
                    onCancel={() => setEditingCrew(null)} />
                </div>
              ) : (
                <div className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="text-[13.5px] font-medium text-ink">{c.name}</span>
                    <span className="rounded-full border border-edge px-2 py-0.5 font-mono text-[10px] text-muted">
                      {c.artifact_type}</span>
                    {!c.enabled &&
                      <span className="font-mono text-[10px] text-faint">disabled</span>}
                    {c.visibility && c.visibility !== 'admin' && (
                      <span className="rounded-full bg-accent/10 px-2 py-0.5 font-mono text-[10px] text-accent">
                        {c.visibility === 'all'
                          ? 'all users'
                          : `${(c.visible_user_ids ?? []).length} users`}
                      </span>)}
                    {c.publish &&
                      <span className="font-mono text-[10px] text-accent">→ drafts</span>}
                    <span className="ml-auto font-mono text-[10.5px] text-faint">
                      {c.schedule_cron
                        ? `cron ${c.schedule_cron}` : 'manual'}
                    </span>
                  </div>
                  {c.description &&
                    <p className="pt-1 text-[12px] text-muted">{c.description}</p>}
                  <div className="flex flex-wrap items-center gap-1.5 pt-2">
                    {c.steps.map((s, i) => (
                      <span key={i}
                        className="inline-flex items-center gap-1.5 rounded-full border border-edge px-2.5 py-1 font-mono text-[10.5px] text-muted"
                        title={s.task}>
                        <span className="text-faint">{i + 1}</span>
                        {s.agent}
                        {!agentNames.has(s.agent) &&
                          <span className="text-red"> ✗</span>}
                      </span>
                    ))}
                  </div>
                  <div className="pt-3">
                    <RunInputs fields={c.input_fields ?? []}
                      value={runInputs[c.id] ?? {}}
                      onChange={(v) => setRunInputs((m) =>
                        ({ ...m, [c.id]: v }))} />
                  </div>
                  <div className="flex flex-wrap items-center gap-2 pt-3">
                    <button className={btn} onClick={() => kick(c.id)}>
                      ▶ run
                    </button>
                    <button className={btn}
                      onClick={() => setEditingCrew(c)}>edit</button>
                    <button className={btn}
                      onClick={() =>
                        setEvalCrew(evalCrew === c.id ? null : c.id)}>
                      evals
                    </button>
                    <button className={`${btn} hover:text-red`}
                      onClick={() => {
                        if (confirm(`delete crew ${c.name}?`))
                          call(`agents/crew/${c.id}`, 'DELETE')
                            .then(loadCatalog)
                      }}>del</button>
                    {kickMsg[c.id] &&
                      <span className="text-[11.5px] text-green">{kickMsg[c.id]}</span>}
                  </div>

                  {/* evals panel */}
                  {evalCrew === c.id && (
                    <div className="mt-3 space-y-2 border-t border-edge/60 pt-3">
                      {cat.evals.filter((e) => e.crew_id === c.id)
                        .map((e) => (
                          <div key={e.id}
                            className="flex items-center gap-3 text-[12px]">
                            <span className="text-ink">{e.name}</span>
                            {e.latest_score != null && (
                              <span className={`rounded-full px-2 py-0.5 font-mono text-[10px] ${
                                e.latest_score >= 0.8
                                  ? 'bg-green-500/15 text-green'
                                  : e.latest_score >= 0.5
                                    ? 'bg-amber-400/15 text-amber-600'
                                    : 'bg-red-500/15 text-red'}`}>
                                {(e.latest_score * 100).toFixed(0)}%
                              </span>)}
                            <button className={btn}
                              onClick={() =>
                                call(`agents/evals/${e.id}/run`, 'POST')
                                  .then(() => { setKickMsg((m) =>
                                    ({ ...m, [c.id]: 'eval queued ✓' }))
                                    loadRuns() })
                                  .catch((x) => setKickMsg((m) =>
                                    ({ ...m, [c.id]: String(x) })))}>
                              ▶ eval</button>
                            <button className={`${btn} hover:text-red`}
                              onClick={() =>
                                call(`agents/eval/${e.id}`, 'DELETE')
                                  .then(loadCatalog)}>del</button>
                          </div>))}
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <input className={`${inp} h-7 w-40`}
                          placeholder="eval name"
                          value={evalForm[c.id]?.name ?? ''}
                          onChange={(e) => setEvalForm((m) => ({
                            ...m, [c.id]:
                              { ...(m[c.id] ?? { inputs: '', checks: '' }),
                                name: e.target.value } }))} />
                        <input className={`${inp} h-7 w-56 font-mono text-[11px]`}
                          placeholder='inputs {"symbols":"AAPL"}'
                          value={evalForm[c.id]?.inputs ?? ''}
                          onChange={(e) => setEvalForm((m) => ({
                            ...m, [c.id]:
                              { ...(m[c.id] ?? { name: '', checks: '' }),
                                inputs: e.target.value } }))} />
                        <input className={`${inp} h-7 flex-1 font-mono text-[11px]`}
                          placeholder='checks [{"type":"json_field","path":"title"},{"type":"min_len","value":400}]'
                          value={evalForm[c.id]?.checks ?? ''}
                          onChange={(e) => setEvalForm((m) => ({
                            ...m, [c.id]:
                              { ...(m[c.id] ?? { name: '', inputs: '' }),
                                checks: e.target.value } }))} />
                        <button className={btn}
                          onClick={() => {
                            const f = evalForm[c.id]
                            if (!f?.name) return
                            try {
                              call('agents/eval', 'PUT', {
                                crew_id: c.id, name: f.name,
                                inputs: JSON.parse(f.inputs || '{}'),
                                checks: JSON.parse(f.checks || '[]'),
                              }).then(loadCatalog)
                            } catch { setKickMsg((m) => ({
                              ...m, [c.id]: 'eval JSON invalid' })) }
                          }}>+ eval</button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
          {cat.crews.length === 0 && editingCrew !== 'new' && (
            <p className="text-[12.5px] text-faint">
              no crews yet — build one from the agents below.
            </p>)}
        </div>
      </section>

      {/* ── agents ───────────────────────────────────────────── */}
      <section>
        <div className="flex items-center justify-between">
          <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-faint">
            Agents — personas + tools
          </h2>
          <button className={btn}
            onClick={() => setEditingAgent('new')}>+ new agent</button>
        </div>
        <div className="space-y-3 pt-3">
          {editingAgent === 'new' && (
            <AgentEditor agent={null} tools={cat.tools}
              onSaved={() => { setEditingAgent(null); loadCatalog() }}
              onCancel={() => setEditingAgent(null)} />)}
          {cat.agents.map((a) => (
            <div key={a.id}
              className={`rounded-lg border bg-surface px-4 py-3 ${
                a.enabled ? 'border-edge' : 'border-edge/50 opacity-60'}`}>
              {editingAgent === a ? (
                <AgentEditor agent={a} tools={cat.tools}
                  onSaved={() => { setEditingAgent(null); loadCatalog() }}
                  onCancel={() => setEditingAgent(null)} />
              ) : (
                <div className="flex flex-wrap items-center gap-3">
                  <div>
                    <span className="text-[13px] font-medium text-ink">{a.name}</span>
                    {a.role &&
                      <span className="pl-2 text-[12px] text-muted">{a.role}</span>}
                  </div>
                  <span className="font-mono text-[10.5px] text-faint">
                    {a.model ?? 'default model'}
                    {a.temperature !== 0.3 && ` · t${a.temperature}`}
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {a.tools.map((t) => (
                      <span key={t}
                        className="rounded-full border border-edge px-2 py-0.5 font-mono text-[9.5px] text-muted">
                        {t}</span>))}
                  </div>
                  <span className="ml-auto flex gap-2">
                    <button className={btn}
                      onClick={() => setEditingAgent(a)}>edit</button>
                    <button className={`${btn} hover:text-red`}
                      onClick={() => {
                        if (confirm(`delete agent ${a.name}? crews referencing it will fail`))
                          call(`agents/agent/${a.id}`, 'DELETE')
                            .then(loadCatalog)
                      }}>del</button>
                  </span>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* ── runs ─────────────────────────────────────────────── */}
      <section>
        <h2 className="font-mono text-[11px] uppercase tracking-[0.16em] text-faint">
          Runs — live (polls while this page is open)
        </h2>
        <div className="space-y-1.5 pt-3">
          {runs.map((r) => (
            <div key={r.id}
              className="rounded-lg border border-edge bg-surface">
              <button
                className="flex w-full flex-wrap items-center gap-3 px-4 py-2.5 text-left"
                onClick={() =>
                  setOpenRun(openRun === r.id ? null : r.id)}>
                <span className={`h-2 w-2 rounded-full ${STATUS_DOT[r.status] ?? 'bg-faint'}`} />
                <span className="text-[12.5px] font-medium text-ink">{r.crew_name}</span>
                <span className="font-mono text-[10px] text-faint">
                  {r.trigger}
                  {Object.keys(r.inputs ?? {}).length > 0 &&
                    ` · ${JSON.stringify(r.inputs).slice(0, 60)}`}
                </span>
                <span className="ml-auto font-mono text-[10.5px] text-faint">
                  {r.tokens > 0 && `${r.tokens} tok · `}
                  {r.status === 'running' || r.status === 'done'
                    ? dur(r.started_at, r.finished_at) + ' · ' : ''}
                  {ago(r.created_at)} ago
                </span>
                {r.error &&
                  <span className="w-full pt-0.5 text-[11px] text-red">{r.error}</span>}
              </button>
              {openRun === r.id && <RunDetail id={r.id} />}
            </div>
          ))}
          {runs.length === 0 && (
            <p className="text-[12.5px] text-faint">
              no runs yet — ▶ a crew above.</p>)}
        </div>
      </section>
    </div>
  )
}
