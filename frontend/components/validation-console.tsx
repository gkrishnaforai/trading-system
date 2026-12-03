'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import type { ValidationFinding } from '@/lib/admin'
import { resError } from '@/lib/admin'
const SEV_TONE: Record<string, string> = {
  fail: 'bg-defensive',
  error: 'bg-defensive',
  warn: 'bg-caution',
}

/** Run controls — kicks ride the role-gated /api/admin refresh
    proxy; jobs accept an optional JSON `params` scope
    ({scope:{symbols:"AAPL,MSFT"}, repair:true}). The validate row
    audits; the load row ingests — sec-incremental runs the full
    EDGAR chain (scan → facts → resolve → health → narrative → diff)
    on the scoped names, edgar-resolve/company-health re-run single
    stages. repair stays opt-in: a console kick never silently
    mutates. */
export function ValidationRuns({ validators }: { validators: string[] }) {
  const router = useRouter()
  const [symbols, setSymbols] = useState('')
  const [repair, setRepair] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [ok, setOk] = useState(false)

  async function kick(job: string) {
    setBusy(job)
    setMsg(null)
    setOk(false)
    const params: Record<string, unknown> = {}
    if (symbols.trim())
      params.scope = { symbols: symbols.trim() }
    if (repair) params.repair = true
    const qs = Object.keys(params).length
      ? `?params=${encodeURIComponent(JSON.stringify(params))}` : ''
    try {
      const res = await fetch(
        `/api/admin/refresh/${encodeURIComponent(job)}${qs}`,
        { method: 'POST' })
      if (!res.ok) {
        setMsg(await resError(res))
      } else {
        const j = await res.json().catch(() => ({}))
        setOk(true)
        setMsg(j?.status === 'queued'
          ? `${job} queued ✓`
          : j?.status === 'started_local'
            ? `${job} running in-process ✓`
            : j?.status === 'already_running'
              ? `${job} already running — kick deduped`
              : `${job}: ${j?.status ?? 'accepted'}`)
      }
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="pt-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <input
          value={symbols}
          onChange={(e) => setSymbols(e.target.value)}
          placeholder="scope: COHR,MDB (blank = all)"
          className="w-56 rounded-md border border-hairline bg-transparent px-2 py-1 font-mono text-[11px] text-ink placeholder:text-faint focus:border-accent focus:outline-none"
        />
        <label className="flex items-center gap-1.5 text-[11px] text-muted">
          <input
            type="checkbox"
            checked={repair}
            onChange={(e) => setRepair(e.target.checked)}
            className="accent-current"
          />
          repair (re-score violations once)
        </label>
        <button
          onClick={() => kick('validate-all')}
          disabled={busy !== null}
          className="rounded-md border border-accent px-2.5 py-1 text-[11px] font-semibold text-accent hover:bg-accent/10 disabled:opacity-40 transition-colors"
        >
          {busy === 'validate-all' ? 'kicked…' : '▶ run all'}
        </button>
        {msg && (
          <span className={`text-[10px] ${ok ? 'text-aggressive' : 'text-defensive'}`}>
            {msg}
          </span>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {validators.map((v) => (
          <button
            key={v}
            onClick={() => kick(`validate-${v}`)}
            disabled={busy !== null}
            className="rounded-md border border-hairline px-2 py-0.5 font-mono text-[10px] text-muted hover:border-accent hover:text-accent disabled:opacity-40 transition-colors"
          >
            {busy === `validate-${v}` ? 'kicked…' : `▶ ${v}`}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-mono text-[10px] uppercase tracking-[0.15em] text-faint">
          load
        </span>
        {[
          ['sec-incremental', '▶ filings → health (chain)'],
          ['edgar-resolve', '▶ edgar-resolve'],
          ['company-health', '▶ company-health'],
        ].map(([job, label]) => (
          <button
            key={job}
            onClick={() => kick(job)}
            disabled={busy !== null}
            title={symbols.trim()
              ? `${job} on ${symbols.trim()} — scoped`
              : `${job} on the full tracked universe`}
            className="rounded-md border border-hairline px-2 py-0.5 font-mono text-[10px] text-muted hover:border-accent hover:text-accent disabled:opacity-40 transition-colors"
          >
            {busy === job ? 'kicked…' : label}
          </button>
        ))}
      </div>
    </div>
  )
}

/** One finding — severity chip + rule + entity, expands to the
    expected-vs-actual evidence and the lifecycle actions: 'resolve'
    (fixed — re-opens if a later run re-reports it) vs 'suppress'
    (won't-fix — stays hidden until reopened). Both write to the
    finding_resolutions ledger via the admin-gated proxy. */
export function FindingRow({ f }: { f: ValidationFinding }) {
  const router = useRouter()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  async function resolve(mode: 'resolved' | 'suppressed') {
    if (!f.fingerprint) return
    setBusy(mode)
    setMsg(null)
    try {
      const res = await fetch(
        '/api/admin/validation/findings/resolve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            fingerprints: [f.fingerprint], mode,
          }),
        })
      if (!res.ok)
        setMsg(await resError(res))
      else router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="py-1.5">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-baseline justify-between gap-4 text-left text-xs"
      >
        <span className="flex min-w-0 items-center gap-2">
          <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${SEV_TONE[f.severity ?? ''] ?? 'bg-faint'}`} />
          <span className="shrink-0 font-mono text-faint">{f.validator}</span>
          <span className="shrink-0 font-medium text-ink">{f.rule}</span>
          <span className="truncate font-mono text-muted">
            {f.entity_type}:{f.entity_id}
          </span>
        </span>
        <span className="shrink-0 font-mono text-faint">
          {open ? '▾' : '▸'}
        </span>
      </button>
      {open && (
        <div className="mt-1.5 space-y-1 pl-4 font-mono text-[10px] leading-relaxed text-muted">
          {(f.expected !== undefined || f.actual !== undefined) && (
            <div>
              <span className="text-faint">expected </span>
              {JSON.stringify(f.expected)}
              <span className="text-faint"> · actual </span>
              <span className="text-defensive">{JSON.stringify(f.actual)}</span>
            </div>
          )}
          {f.suggested_action && (
            <div>
              <span className="text-faint">fix </span>
              {f.suggested_action}
            </div>
          )}
          {f.detail && (
            <pre className="overflow-x-auto text-faint">
              {JSON.stringify(f.detail, null, 1).slice(0, 1200)}
            </pre>
          )}
          {f.fingerprint && (
            <div className="flex items-center gap-2 pt-1">
              <button
                onClick={() => resolve('resolved')}
                disabled={busy !== null}
                className="rounded border border-aggressive/50 px-2 py-0.5 text-[10px] font-semibold text-aggressive hover:bg-aggressive/10 disabled:opacity-40 transition-colors"
              >
                {busy === 'resolved' ? '…' : '✓ resolve'}
              </button>
              <button
                onClick={() => resolve('suppressed')}
                disabled={busy !== null}
                className="rounded border border-hairline px-2 py-0.5 text-[10px] font-semibold text-muted hover:border-caution hover:text-caution disabled:opacity-40 transition-colors"
              >
                {busy === 'suppressed' ? '…' : 'suppress (won\u2019t fix)'}
              </button>
              {msg && <span className="text-defensive">{msg}</span>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
