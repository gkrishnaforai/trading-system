'use client'

import { useCallback, useEffect, useState } from 'react'
import { InputField, RunInputs } from '@/components/run-inputs'

interface Crew {
  id: string
  name: string
  description: string
  artifact_type: string
  steps: { agent: string }[]
  input_fields: InputField[]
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
  created_at: string
  started_at: string | null
  finished_at: string | null
}

interface RunStep {
  step_index: number
  agent_name: string
  status: string
  output_text: string | null
  model: string | null
  tool_calls: { tool: string; ok: boolean; ms: number }[]
  tokens_prompt: number
  tokens_completion: number
  duration_s: number | null
  error: string | null
}

const inp =
  'w-full rounded-md border border-edge bg-surface px-3 py-2 ' +
  'text-[12.5px] text-ink outline-none placeholder:text-faint ' +
  'focus:border-accent'

const btn =
  'rounded-md border border-edge px-3 py-1.5 text-[12px] ' +
  'text-muted transition-colors hover:border-faint hover:text-ink ' +
  'disabled:opacity-40'

const DOT: Record<string, string> = {
  queued: 'bg-amber-400', running: 'bg-accent animate-pulse',
  done: 'bg-green-500', error: 'bg-red-500',
}

async function call(path: string, method = 'GET', body?: unknown) {
  const r = await fetch(`/api/agents/${path}`, {
    method,
    headers: body !== undefined
      ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(j.error ?? j.detail ?? `${r.status}`)
  return j
}

function ago(iso: string | null): string {
  if (!iso) return '—'
  const s = (Date.now() - new Date(iso).getTime()) / 1000
  if (s < 60) return `${Math.max(1, Math.round(s))}s`
  if (s < 3600) return `${Math.round(s / 60)}m`
  return `${(s / 3600).toFixed(1)}h`
}

/* one run's step trace + artifact — the "how it did the work" view */
function RunTrace({ id }: { id: string }) {
  const [d, setD] = useState<{
    artifact?: Record<string, unknown> | null
    steps?: RunStep[]
  } | null>(null)
  const [open, setOpen] = useState<number | null>(null)

  useEffect(() => {
    let live = true
    const load = () =>
      call(`my/runs/${id}`).then((j) => { if (live) setD(j) })
        .catch(() => {})
    load()
    const t = setInterval(load, 4000)
    return () => { live = false; clearInterval(t) }
  }, [id])

  if (!d) return <div className="px-4 py-2 text-[12px] text-faint">loading…</div>
  const art = d.artifact
  return (
    <div className="border-t border-edge/60 px-4 py-3">
      <div className="space-y-1.5">
        {(d.steps ?? []).map((s) => (
          <div key={s.step_index}
            className="rounded-md border border-edge/70">
            <button className="flex w-full items-center gap-2.5 px-3 py-2 text-left"
              onClick={() =>
                setOpen(open === s.step_index ? null : s.step_index)}>
              <span className={`h-1.5 w-1.5 rounded-full ${DOT[s.status] ?? 'bg-faint'}`} />
              <span className="font-mono text-[11px] text-ink">
                {s.step_index + 1}. {s.agent_name}</span>
              <span className="ml-auto font-mono text-[10px] text-faint">
                {(s.tool_calls ?? []).length > 0 &&
                  `${s.tool_calls.length} tools · `}
                {s.duration_s != null && `${s.duration_s}s`}
              </span>
            </button>
            {open === s.step_index && s.output_text && (
              <pre className="max-h-44 overflow-auto whitespace-pre-wrap border-t border-edge/60 bg-canvas p-2.5 font-mono text-[10.5px] text-muted">
                {s.output_text}
              </pre>
            )}
          </div>
        ))}
      </div>
      {art && (
        <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-canvas p-3 font-mono text-[11px] text-ink">
          {typeof art.title === 'string'
            ? `${art.title}\n${typeof art.dek === 'string' ? art.dek + '\n' : ''}\n` : ''}
          {String(art.body_md ?? art.script_md ??
                  JSON.stringify(art, null, 2))}
        </pre>
      )}
    </div>
  )
}

export function UserAgents({ isAdmin }: { isAdmin: boolean }) {
  const [data, setData] = useState<{
    crews: Crew[]; runs: Run[]; can_run: boolean
  } | null>(null)
  const [err, setErr] = useState('')
  const [inputs, setInputs] = useState<
    Record<string, Record<string, unknown>>>({})
  const [msg, setMsg] = useState<Record<string, string>>({})
  const [openRun, setOpenRun] = useState<string | null>(null)

  const load = useCallback(() =>
    call('my').then(setData).catch((e) => setErr(String(e))), [])

  useEffect(() => {
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [load])

  async function kick(crew: Crew) {
    const vals = inputs[crew.id] ?? {}
    const missing = (crew.input_fields ?? [])
      .filter((f) => f.required)
      .filter((f) => {
        const v = vals[f.key]
        return !v || (Array.isArray(v) && v.length === 0)
      })
    if (missing.length) {
      setMsg((m) => ({ ...m, [crew.id]:
        `${missing[0].label.toLowerCase()} required` }))
      return
    }
    try {
      const j = await call(`my/crews/${crew.id}/run`, 'POST',
        { inputs: vals })
      setMsg((m) => ({ ...m, [crew.id]: `${j.status} ✓` }))
      load()
    } catch (e) {
      setMsg((m) => ({ ...m, [crew.id]: String(e) }))
    }
  }

  if (err) return <p className="text-[13px] text-red">{err}</p>
  if (!data) return <p className="text-[13px] text-faint">loading…</p>

  return (
    <div className="space-y-8">
      {!data.can_run && (
        <div className="rounded-lg border border-amber-400/40 bg-amber-400/5 px-4 py-3 text-[13px] text-muted">
          Runs bill to your own provider key —{' '}
          <a href="/settings"
            className="text-accent underline underline-offset-2">
            add your key in Settings</a>{' '}
          to start a crew.
        </div>
      )}

      {/* crews */}
      <section className="space-y-3">
        {data.crews.map((c) => (
          <div key={c.id}
            className="rounded-lg border border-edge bg-surface px-4 py-3.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="text-[13.5px] font-medium text-ink">{c.name}</span>
              <span className="rounded-full border border-edge px-2 py-0.5 font-mono text-[10px] text-muted">
                {c.artifact_type}</span>
              <span className="ml-auto font-mono text-[10px] text-faint">
                {c.steps.map((s) => s.agent).join(' → ')}
              </span>
            </div>
            {c.description &&
              <p className="pt-1.5 text-[12.5px] text-muted">{c.description}</p>}
            <div className="pt-3">
              <RunInputs fields={c.input_fields ?? []}
                value={inputs[c.id] ?? {}}
                onChange={(v) => setInputs((m) =>
                  ({ ...m, [c.id]: v }))} />
            </div>
            <div className="flex items-center gap-2 pt-3">
              <button className={btn} disabled={!data.can_run}
                onClick={() => kick(c)}>
                ▶ run
              </button>
              {msg[c.id] &&
                <span className={`text-[11.5px] ${
                  msg[c.id].endsWith('✓') ? 'text-green' : 'text-red'}`}>
                  {msg[c.id]}</span>}
            </div>
          </div>
        ))}
        {data.crews.length === 0 && (
          <p className="text-[13px] text-faint">
            no crews shared with you yet — when the desk publishes one
            it shows up here.
          </p>)}
      </section>

      {/* runs */}
      <section>
        <h2 className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-faint">
          Your runs
        </h2>
        <div className="space-y-1.5 pt-3">
          {data.runs.map((r) => (
            <div key={r.id}
              className="rounded-lg border border-edge bg-surface">
              <button
                className="flex w-full flex-wrap items-center gap-3 px-4 py-2.5 text-left"
                onClick={() =>
                  setOpenRun(openRun === r.id ? null : r.id)}>
                <span className={`h-2 w-2 rounded-full ${DOT[r.status] ?? 'bg-faint'}`} />
                <span className="text-[12.5px] font-medium text-ink">{r.crew_name}</span>
                <span className="font-mono text-[10px] text-faint">
                  {Object.keys(r.inputs ?? {}).length > 0 &&
                    JSON.stringify(r.inputs).slice(0, 50)}
                </span>
                <span className="ml-auto font-mono text-[10.5px] text-faint">
                  {r.tokens > 0 && `${r.tokens} tok · `}
                  {ago(r.created_at)} ago
                </span>
                {r.error &&
                  <span className="w-full text-[11px] text-red">{r.error}</span>}
              </button>
              {openRun === r.id && <RunTrace id={r.id} />}
            </div>
          ))}
          {data.runs.length === 0 && (
            <p className="text-[12.5px] text-faint">
              your runs show up here — every step traced.</p>)}
        </div>
      </section>
    </div>
  )
}
