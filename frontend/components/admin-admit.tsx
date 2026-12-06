'use client'

import { useState } from 'react'
import { pickError } from '@/lib/errors'

/** Admit a symbol into the universe — POSTs the enriched path
    (worker pulls company info from Yahoo). Once admitted, the
    symbol joins coverage: EDGAR facts, pipeline jobs, scores, and
    every user's symbol search. Users can't add positions against a
    ticker until it's admitted here (or vivified via an admin's own
    book add). */
export function AdminAdmit() {
  const [sym, setSym] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [ok, setOk] = useState<string | null>(null)

  async function admit() {
    const s = sym.trim().toUpperCase()
    if (!s || busy) return
    setBusy(true); setErr(null); setOk(null)
    try {
      const r = await fetch('/api/admin-stocks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ symbol: s }),
      })
      const j = await r.json().catch(() => ({}))
      if (r.ok && j?.success) {
        const d = j.data ?? {}
        setOk(`${d.symbol ?? s} admitted` +
              (d.company_name ? ` — ${d.company_name}` : ''))
        setSym('')
      } else {
        setErr(j?.error ?? pickError(j, r.status))
      }
    } catch {
      setErr('Network problem — try again in a moment.')
    }
    setBusy(false)
  }

  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => { e.preventDefault(); admit() }}
    >
      <input
        value={sym}
        onChange={(e) => setSym(e.target.value.toUpperCase())}
        placeholder="ANT"
        className="w-28 rounded-lg border border-hairline bg-canvas px-3 py-1.5 font-mono text-sm uppercase text-ink placeholder-faint focus:border-accent focus:outline-none"
      />
      <button
        className="rounded-full bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas transition-colors hover:bg-accent disabled:opacity-40"
        disabled={busy || !sym.trim()}
      >
        {busy ? '…' : 'admit symbol'}
      </button>
      {ok && <span className="text-xs text-aggressive">{ok}</span>}
      {err && <span className="text-xs text-defensive">{err}</span>}
    </form>
  )
}
