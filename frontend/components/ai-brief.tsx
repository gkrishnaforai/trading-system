'use client'
import { useState } from 'react'
import { useRouter } from 'next/navigation'
import type { QuarterBrief } from '@/lib/admin'
import { resError } from '@/lib/admin'

/** AI quarterly brief — kick the grounded-summary job for one or
    more symbols, and the versioned result ledger. The kick is
    async (stream-dispatched like validate-*); the job is flag-gated
    (AI_QUARTER_BRIEF) and flag_off/no_dossier outcomes land in the
    job run log — the ledger below only shows real briefs. */
export function AiBrief({ briefs }: { briefs: QuarterBrief[] }) {
  const router = useRouter()
  const [symbols, setSymbols] = useState('')
  const [period, setPeriod] = useState('')
  const [force, setForce] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [open, setOpen] = useState<number | null>(null)

  async function kick() {
    setBusy(true)
    setMsg(null)
    const params: Record<string, unknown> = {}
    if (symbols.trim()) params.symbols = symbols.trim()
    if (period.trim()) params.period_end = period.trim()
    if (force) params.force = true
    if (!Object.keys(params).length)
      params.symbols = ''         // honest empty — job reports it
    const qs = `?params=${encodeURIComponent(JSON.stringify(params))}`
    try {
      const res = await fetch(
        `/api/admin/refresh/ai-quarter-brief${qs}`,
        { method: 'POST' })
      const j = res.ok ? await res.json().catch(() => ({})) : {}
      if (!res.ok) {
        setMsg(await resError(res))
      } else {
        // kick is async — the worker journals the result; briefs
        // land in the ledger below. flag_off/no_dossier outcomes
        // surface in the job run log, never as a fake success.
        setMsg(`${j?.status ?? 'sent'} — briefs land below when the `
               + 'worker finishes; refresh to see them')
      }
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pt-3 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input
          value={symbols}
          onChange={(e) => setSymbols(e.target.value)}
          placeholder="symbols: NVDA,COHR"
          className="w-44 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-xs uppercase outline-none focus:border-accent/50"
        />
        <input
          value={period}
          onChange={(e) => setPeriod(e.target.value)}
          placeholder="period 2025-09-30 (blank = latest)"
          className="w-56 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-xs outline-none focus:border-accent/50"
        />
        <label className="flex items-center gap-1.5 text-[11px] text-muted">
          <input type="checkbox" checked={force}
            onChange={(e) => setForce(e.target.checked)} />
          force (regenerate even if packet unchanged)
        </label>
        <button
          onClick={kick}
          disabled={busy}
          className="rounded-lg border border-accent/40 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/10 disabled:opacity-50">
          {busy ? 'running…' : 'Run AI brief'}
        </button>
        {msg && <span className="font-mono text-[11px] text-faint">{msg}</span>}
      </div>

      <div className="space-y-1.5">
        {briefs.map((b, i) => (
          <div key={i}
            className="rounded-lg border border-hairline px-3 py-2">
            <button onClick={() => setOpen(open === i ? null : i)}
              className="flex w-full flex-wrap items-baseline gap-x-2.5 text-left">
              <span className="font-mono text-xs font-semibold text-ink">
                {b.symbol}
              </span>
              <span className="font-mono text-[10px] text-faint">
                {b.period_end} · v{b.version}
              </span>
              <span className={`rounded-full border px-1.5 py-0.5 text-[10px] ${
                b.status === 'ok'
                  ? 'border-aggressive/30 text-aggressive'
                  : 'border-caution/30 text-caution'}`}>
                {b.status}
              </span>
              <span className="font-mono text-[10px] text-faint">
                {b.model} · {String(b.created_at ?? '').slice(0, 16)}
              </span>
              <span className="text-[11px] text-muted flex-1 truncate">
                {b.brief?.headline}
              </span>
            </button>
            {open === i && (
              <div className="mt-2 space-y-2 border-t border-hairline pt-2">
                {b.brief?.summary && (
                  <p className="text-[12px] leading-relaxed text-muted">
                    {b.brief.summary}
                  </p>
                )}
                {(b.brief?.reported ?? []).length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {(b.brief?.reported ?? []).map((r, j) => (
                      <span key={j} title={r.evidence ?? ''}
                        className="rounded border border-hairline px-1.5 py-0.5 font-mono text-[10px] text-muted">
                        {r.metric}: {String(r.value)}
                      </span>
                    ))}
                  </div>
                )}
                {(b.brief?.guidance ?? []).length > 0 && (
                  <div className="space-y-0.5">
                    {(b.brief?.guidance ?? []).map((gd, j) => (
                      <div key={j} className="text-[11px] text-muted">
                        <span className={`font-mono text-[10px] ${
                          gd.direction === 'raised' ? 'text-aggressive'
                          : gd.direction === 'cut' ? 'text-defensive'
                          : 'text-muted'}`}>
                          [{gd.direction}]
                        </span>{' '}{gd.claim}
                      </div>
                    ))}
                  </div>
                )}
                {b.brief?.sentiment?.label && (
                  <div className="text-[11px] text-muted">
                    sentiment: <span className="font-mono">{b.brief.sentiment.label}</span>
                    {(b.brief.sentiment.signals ?? []).map((sg, j) => (
                      <div key={j} className="pl-3 text-faint">· {sg}</div>
                    ))}
                  </div>
                )}
                {(b.dropped_claims?.length ?? 0) > 0 && (
                  <div className="text-[10px] text-caution">
                    postcheck dropped {b.dropped_claims!.length} claim(s)
                    — numbers not in the packet
                  </div>
                )}
                {(b.brief?.gaps ?? []).length > 0 && (
                  <div className="text-[10px] text-faint">
                    gaps: {(b.brief?.gaps ?? []).join(' · ')}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        {!briefs.length && (
          <p className="text-[12px] text-muted">
            No briefs yet — run the job on a symbol with resolved
            EDGAR coverage.
          </p>
        )}
      </div>
    </div>
  )
}
