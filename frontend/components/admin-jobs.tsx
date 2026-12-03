'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { resError } from '@/lib/admin'

/** Row actions for the ops catalog — run-now, enable toggle, inline
    cron edit. All mutations go through the role-gated /api/admin
    proxy; the dispatcher only honors set_schedule writes. */
export function JobActions({
  name, enabled, cron,
}: { name: string; enabled: boolean; cron: string | null }) {
  const router = useRouter()
  const [busy, setBusy] = useState<string | null>(null)
  const [editCron, setEditCron] = useState<string | null>(null)
  const [draft, setDraft] = useState(cron ?? '')
  const [msg, setMsg] = useState<string | null>(null)
  const [ok, setOk] = useState(false)

  async function act(key: string, fn: () => Promise<Response>) {
    setBusy(key)
    setMsg(null)
    setOk(false)
    try {
      const res = await fn()
      const j = res.ok ? await res.json().catch(() => ({})) : {}
      if (!res.ok || j?.ok === false) {
        setMsg(res.ok ? (j?.error ?? j?.detail ?? 'request failed')
                      : await resError(res))
      } else if (key === 'run' && j?.status) {
        // the dispatch seam returns the honest outcome — surface it:
        // 'queued' = accepted onto ts:jobs, 'already_running' =
        // deduped (a repeat click is harmless, not a second run)
        setOk(true)
        setMsg(j.status === 'queued'
          ? 'queued ✓ — waiting for a worker'
          : j.status === 'started_local'
            ? 'running in-process ✓ — no workers attached'
            : j.status === 'already_running'
              ? 'already running — kick deduped'
              : String(j.status))
      }
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(null)
    }
  }

  const run = () => act('run', () =>
    fetch(`/api/admin/refresh/${encodeURIComponent(name)}`, { method: 'POST' }))
  const toggle = () => act('toggle', () =>
    fetch(`/api/admin/jobs/${encodeURIComponent(name)}/schedule`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cron, enabled: !enabled }),
    }))
  const saveCron = () => act('cron', async () => {
    const res = await fetch(`/api/admin/jobs/${encodeURIComponent(name)}/schedule`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cron: draft || null, enabled }),
    })
    if (res.ok) setEditCron(null)
    return res
  })

  return (
    <span className="flex flex-wrap items-center justify-end gap-1.5">
      {editCron == null ? (
        <button
          onClick={() => { setEditCron(name); setDraft(cron ?? '') }}
          className="rounded-md border border-hairline px-2 py-1 text-[11px] text-muted hover:text-ink hover:border-faint transition-colors"
        >
          {cron ? 'edit cron' : 'set cron'}
        </button>
      ) : (
        <span className="flex items-center gap-1">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="m h dom mon dow"
            className="w-32 rounded-md border border-hairline bg-canvas px-2 py-1 font-mono text-[11px] text-ink outline-none focus:border-accent"
          />
          <button
            onClick={saveCron}
            disabled={busy === 'cron'}
            className="rounded-md border border-accent px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent/10 disabled:opacity-40"
          >
            save
          </button>
          <button
            onClick={() => setEditCron(null)}
            className="px-1.5 py-1 text-[11px] text-faint hover:text-ink"
          >
            ✕
          </button>
        </span>
      )}
      <button
        onClick={toggle}
        disabled={busy === 'toggle'}
        className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors disabled:opacity-40 ${enabled
            ? 'border-hairline text-muted hover:border-caution hover:text-caution'
            : 'border-hairline text-muted hover:border-aggressive hover:text-aggressive'
          }`}
      >
        {enabled ? 'pause' : 'enable'}
      </button>
      <button
        onClick={run}
        disabled={busy === 'run'}
        className="rounded-md border border-accent px-2.5 py-1 text-[11px] font-semibold text-accent hover:bg-accent/10 disabled:opacity-40 transition-colors"
      >
        {busy === 'run' ? 'kicked…' : '▶ run'}
      </button>
      {msg && (
        <span className={`w-full text-right text-[10px] ${
          ok ? 'text-aggressive' : 'text-defensive'}`}>
          {msg}
        </span>
      )}
    </span>
  )
}

/** The box job — refresh everything in dependency order. */
export function RunAll() {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [ok, setOk] = useState(false)
  return (
    <span className="flex items-center gap-2">
      <button
        onClick={async () => {
          setBusy(true)
          setMsg(null)
          setOk(false)
          try {
            const res = await fetch('/api/admin/refresh/all',
              { method: 'POST' })
            if (res.ok) {
              const j = await res.json().catch(() => ({}))
              setOk(true)
              setMsg(j?.status === 'already_running'
                ? 'already running — kick deduped'
                : 'started ✓ — running the dependency chain')
            } else {
              setMsg(await resError(res))
            }
            router.refresh()
          } catch {
            setMsg('worker unreachable')
          } finally {
            setBusy(false)
          }
        }}
        disabled={busy}
        className="rounded-lg border border-accent bg-accent/5 px-4 py-2 text-xs font-semibold text-accent hover:bg-accent/10 disabled:opacity-40 transition-colors"
      >
        {busy ? 'kicked…' : '▶ run everything'}
      </button>
      {msg && (
        <span className={`text-[10px] ${ok ? 'text-aggressive' : 'text-defensive'}`}>
          {msg}
        </span>
      )}
    </span>
  )
}

/** Recovery levers for the System strip — what to reach for when the
    site comes back from an outage and the surface is drowning:
    clear the event queue (marks pending 'cancelled' — never
    'completed', the ledger stays honest) and warm the lazy surfaces
    so the next page load isn't a cold eval. */
export function RecoveryActions({ pending }: { pending: number }) {
  const router = useRouter()
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  async function act(key: string, path: string, body?: object) {
    setBusy(key)
    setMsg(null)
    try {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body ?? {}),
      })
      const j = res.ok ? await res.json().catch(() => ({})) : {}
      setMsg(!res.ok
        ? await resError(res)
        : j?.cancelled != null
          ? `cancelled ${j.cancelled.toLocaleString()} events`
          : j?.status ?? 'done')
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(null)
    }
  }

  const btn = 'rounded-md border px-2.5 py-1 text-[11px] font-medium ' +
    'transition-colors disabled:opacity-40'

  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <button
        onClick={() => {
          if (pending > 0 && !window.confirm(
            `Cancel ${pending.toLocaleString()} pending events? ` +
            'They are marked cancelled — never processed, never deleted.')) return
          act('queue', '/api/admin/system/expire-queue',
            { older_than_hours: 6 })
        }}
        disabled={busy === 'queue' || pending === 0}
        className={`${btn} ${pending > 500_000
          ? 'border-defensive text-defensive hover:bg-defensive/10'
          : 'border-hairline text-muted hover:text-ink hover:border-faint'}`}
      >
        {busy === 'queue' ? 'clearing…' : 'clear queue'}
      </button>
      <button
        onClick={() => act('warm', '/api/admin/system/warm')}
        disabled={busy === 'warm'}
        className={`${btn} border-hairline text-muted hover:text-ink hover:border-faint`}
      >
        {busy === 'warm' ? 'warming…' : 'warm surfaces'}
      </button>
      <button
        onClick={async () => {
          setBusy('heal')
          setMsg(null)
          try {
            const res = await fetch('/api/admin/system/heal-jobs',
              { method: 'POST' })
            const j = res.ok ? await res.json().catch(() => ({})) : {}
            setMsg(!res.ok
              ? await resError(res)
              : j?.healed?.length
                ? `healed: ${j.healed.join(', ')}`
                : `nothing wedged · ${j?.stream_pending ?? 0} pending`)
            router.refresh()
          } catch {
            setMsg('worker unreachable')
          } finally {
            setBusy(null)
          }
        }}
        disabled={busy === 'heal'}
        className={`${btn} border-hairline text-muted hover:text-ink hover:border-faint`}
      >
        {busy === 'heal' ? 'healing…' : 'heal jobs'}
      </button>
      {msg && <span className="text-[10px] text-faint">{msg}</span>}
    </span>
  )
}
