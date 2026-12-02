'use client'
import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { resError } from '@/lib/admin'

/** Filed-guidance backfill — kicks sec-filings with params instead
    of its cron defaults: walk each symbol's 8-K item 2.02 releases
    back `days` days, up to `max_filings` per symbol, through
    doc_extract → driver_commitments + thesis_watches. Deduped on
    accession (sec_filings_processed) — safe to re-run; only NEW
    releases cost an LLM call. The Guidance card on /equity is what
    this populates. */
export function GuidanceBackfill() {
  const router = useRouter()
  const [symbols, setSymbols] = useState('')
  const [days, setDays] = useState('1500')
  const [maxFilings, setMaxFilings] = useState('8')
  const [busy, setBusy] = useState(false)
  const [reprocess, setReprocess] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)

  async function kick() {
    setBusy(true)
    setMsg(null)
    const params: Record<string, unknown> = {}
    if (symbols.trim()) params.symbols = symbols.trim()
    if (days.trim()) params.days = parseInt(days.trim(), 10) || 120
    if (maxFilings.trim())
      params.max_filings = parseInt(maxFilings.trim(), 10) || 3
    if (reprocess) params.reprocess_zero_claims = true
    const qs = `?params=${encodeURIComponent(JSON.stringify(params))}`
    try {
      const res = await fetch(
        `/api/admin/refresh/sec-filings${qs}`, { method: 'POST' })
      const j = res.ok ? await res.json().catch(() => ({})) : {}
      if (!res.ok) {
        setMsg(await resError(res))
      } else {
        setMsg(`${j?.status ?? 'sent'} — commitments land on /equity `
               + 'as extraction finishes; blank symbols = tracked '
               + 'universe')
      }
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pt-3 flex flex-wrap items-center gap-2">
      <input
        value={symbols}
        onChange={(e) => setSymbols(e.target.value)}
        placeholder="symbols: NVDA,COHR (blank = tracked)"
        className="w-56 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-xs uppercase outline-none focus:border-accent/50"
      />
      <input
        value={days}
        onChange={(e) => setDays(e.target.value)}
        placeholder="days lookback (1500 ≈ 4y)"
        className="w-48 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-xs outline-none focus:border-accent/50"
      />
      <input
        value={maxFilings}
        onChange={(e) => setMaxFilings(e.target.value)}
        placeholder="max filings/symbol (8)"
        className="w-48 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-xs outline-none focus:border-accent/50"
      />
      <label
        className="flex cursor-help items-center gap-1.5 text-[11px] text-muted"
        title="retry releases that produced zero claims — releases analyzed while the LLM was down are deduped forever without this. One LLM call per retried filing.">
        <input type="checkbox" checked={reprocess}
          onChange={(e) => setReprocess(e.target.checked)}
          className="accent-accent" />
        retry zero-claim
      </label>
      <button
        onClick={kick}
        disabled={busy}
        className="rounded-lg border border-accent/40 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/10 disabled:opacity-50">
        {busy ? 'running…' : 'Backfill guidance'}
      </button>
      {msg && <span className="font-mono text-[11px] text-faint">{msg}</span>}
    </div>
  )
}
