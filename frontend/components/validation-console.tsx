'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import type { ValidationFinding } from '@/lib/admin'

const OUTCOME_TONE: Record<string, string> = {
  pass: 'text-aggressive',
  pass_with_warnings: 'text-caution',
  fail: 'text-defensive',
  insufficient_data: 'text-faint',
}
const SEV_TONE: Record<string, string> = {
  fail: 'bg-defensive',
  error: 'bg-defensive',
  warn: 'bg-caution',
}

/** Run controls — kicks ride the role-gated /api/admin refresh
    proxy; validate-* jobs accept an optional JSON `params` scope
    ({scope:{symbols:"AAPL,MSFT"}, repair:true}). repair stays opt-in:
    a console kick never silently mutates. */
export function ValidationRuns({ validators }: { validators: string[] }) {
  const router = useRouter()
  const [symbols, setSymbols] = useState('')
  const [repair, setRepair] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)

  async function kick(job: string) {
    setBusy(job)
    setMsg(null)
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
      const j = await res.json().catch(() => ({}))
      if (!res.ok)
        setMsg(j?.error ?? j?.detail ?? `error ${res.status}`)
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
        {msg && <span className="text-[10px] text-defensive">{msg}</span>}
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
    </div>
  )
}

export function outcomeTone(outcome?: string | null) {
  return OUTCOME_TONE[outcome ?? ''] ?? 'text-muted'
}

/** One finding — severity chip + rule + entity, expands to the
    expected-vs-actual evidence. */
export function FindingRow({ f }: { f: ValidationFinding }) {
  const [open, setOpen] = useState(false)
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
        </div>
      )}
    </div>
  )
}
