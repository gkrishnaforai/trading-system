'use client'

import { useEffect, useState } from 'react'

type QItem = {
  name: string
  state: 'queued' | 'running' | 'done'
  started_at?: string | null
  firstSeen: number
  doneAt?: number
  error?: string | null
}

type RunRow = {
  name: string
  ran_at?: string
  duration_s?: number | null
  error?: string | null
}

type JobCat = { name: string; running?: boolean;
                started_at?: string | null; status?: string | null;
                last_run?: string | null; last_error?: string | null }

/** /admin/queue — live flight board + recent-run ledger. Polls the
    job catalog + run ledger every 4s while the tab is visible;
    navigation away unmounts the poller. A job's lifecycle: ◌ queued
    → ● running → ✓ done (held ~10s so the finish is seen, or ✗ with
    the error) → dropped from the board; the durable ledger tail
    below keeps the permanent record. */
export function QueueWatch() {
  const [items, setItems] = useState<Record<string, QItem>>({})
  const [runs, setRuns] = useState<RunRow[]>([])
  const [, setNow] = useState(0)   // re-render for elapsed ticks

  useEffect(() => {
    let t: ReturnType<typeof setTimeout>
    let alive = true
    async function tick() {
      if (!document.hidden) {
        try {
          const [cat, recent] = await Promise.all([
            fetch('/api/admin/jobs/catalog', { cache: 'no-store' }),
            fetch('/api/admin/jobs/runs?limit=12', { cache: 'no-store' }),
          ])
          if (cat.ok) {
            const j = await cat.json()
            setItems((prev) => nextItems(prev, j?.jobs ?? []))
          }
          if (recent.ok) {
            const j = await recent.json()
            setRuns(j?.runs ?? [])
          }
        } catch { /* keep polling — a dead proxy isn't fatal */ }
      }
      if (alive) t = setTimeout(tick, 4000)
    }
    tick()
    const clock = setInterval(() => setNow((n) => n + 1), 1000)
    return () => { alive = false; clearTimeout(t); clearInterval(clock) }
  }, [])

  const list = Object.values(items)
    .sort((a, b) => a.firstSeen - b.firstSeen)

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            In-flight
          </span>
          <span className="font-mono text-[11px] text-faint">
            {list.length > 0 ? `${list.length} tracked` : 'queue idle'}
          </span>
        </div>
        {list.length === 0 ? (
          <p className="pt-3 text-[13px] text-muted">
            Nothing queued or running — kicks from the catalog or
            validation card land here the moment they dispatch.
          </p>
        ) : (
          <div className="pt-3 divide-y divide-hairline/60">
            {list.map((it) => (
              <div key={it.name}
                className="flex items-baseline justify-between gap-4 py-1.5 font-mono text-[12px]">
                <span className="text-ink">{it.name}</span>
                <span className={
                  it.state === 'done'
                    ? it.error ? 'text-defensive' : 'text-aggressive'
                    : it.state === 'running' ? 'text-accent'
                    : 'text-caution'}>
                  {it.state === 'done'
                    ? it.error ? `✗ ${short(it.error)}` : '✓ done'
                    : it.state === 'running'
                      ? `● running ${elapsed(it.started_at)}`
                      : '◌ queued'}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-hairline bg-card px-5 py-4">
        <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Recent runs
        </span>
        {runs.length === 0 ? (
          <p className="pt-3 text-[13px] text-muted">No runs journaled yet.</p>
        ) : (
          <div className="pt-3 divide-y divide-hairline/60">
            {runs.map((r, i) => (
              <div key={`${r.name}-${r.ran_at ?? i}`}
                className="flex items-baseline justify-between gap-4 py-1.5 font-mono text-[12px]">
                <span className="min-w-0">
                  <span className={r.error ? 'text-defensive' : 'text-aggressive'}>
                    {r.error ? '✗' : '✓'}
                  </span>{' '}
                  <span className="text-ink">{r.name}</span>
                  {r.error && (
                    <span className="block truncate text-[10px] text-defensive">
                      {short(r.error)}
                    </span>
                  )}
                </span>
                <span className="shrink-0 text-faint">
                  {ago(r.ran_at)}{r.duration_s != null &&
                    ` · ${r.duration_s}s`}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

function nextItems(prev: Record<string, QItem>, jobs: JobCat[]) {
  const now = Date.now()
  const next = { ...prev }
  const live = new Set<string>()
  for (const j of jobs) {
    const state = j.running ? 'running'
      : j.status === 'queued' ? 'queued' : null
    if (!state) continue
    live.add(j.name)
    const p = next[j.name]
    next[j.name] = { name: j.name, state,
      started_at: j.started_at ?? p?.started_at,
      firstSeen: p?.firstSeen ?? now }
  }
  for (const [name, p] of Object.entries(next)) {
    if (!live.has(name) && p.state !== 'done') {
      // blame last_error only if the last run just completed — the
      // catalog row's error may be days stale
      const rec = jobs.find((x) => x.name === name)
      const err = rec?.last_error && rec.last_run &&
        now - new Date(rec.last_run).getTime() < 60_000
        ? rec.last_error : null
      next[name] = { ...p, state: 'done', doneAt: now, error: err }
    } else if (p.state === 'done' && now - (p.doneAt ?? 0) > 10_000) {
      delete next[name]
    }
  }
  return next
}

function elapsed(started_at?: string | null): string {
  if (!started_at) return ''
  const s = Math.max(0, Math.round(
    (Date.now() - new Date(started_at).getTime()) / 1000))
  return s >= 60 ? `${Math.floor(s / 60)}m${s % 60}s` : `${s}s`
}

function ago(iso?: string): string {
  if (!iso) return ''
  const s = Math.max(0, Math.round(
    (Date.now() - new Date(iso).getTime()) / 1000))
  if (s < 60) return `${s}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  return `${Math.floor(s / 3600)}h ago`
}

function short(e?: string | null): string {
  return (e ?? '').slice(0, 80)
}
