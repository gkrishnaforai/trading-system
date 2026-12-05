'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { pickError } from '@/lib/errors'

/** Zero-friction add — picked a ticker that isn't in any book, offer
    a one-tap add to the default book with no shares/cost (tracking
    position). No books at all → one tap creates 'My book' (which
    becomes the default by lifecycle) and adds the holding. */
export function EquityQuickAdd({ sym, book }: {
  sym: string
  book: { id: string; name: string } | null
}) {
  const [state, setState] =
    useState<'idle' | 'busy' | 'err'>('idle')
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()

  async function add() {
    setState('busy'); setErr(null)
    try {
      let bookId = book?.id
      if (!bookId) {
        const r = await fetch('/api/portfolio/portfolios', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: 'My book', portfolio_type: 'custom',
            initial_capital: 0, currency: 'USD',
          }),
        })
        const j = await r.json().catch(() => ({}))
        if (!r.ok) { setErr(pickError(j, r.status)); setState('err'); return }
        bookId = j?.id
      }
      const res = await fetch(
        `/api/portfolio/portfolios/${bookId}/holdings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: sym, asset_type: 'stock',
          shares_held: 0, average_cost: 0,
        }),
      })
      const j = await res.json().catch(() => ({}))
      if (!res.ok) {
        const d = j?.detail
        setErr((typeof d === 'object' && d?.message) ||
               pickError(j, res.status))
        setState('err')
        return
      }
      router.refresh()
    } catch {
      setErr('Network problem — try again in a moment.')
      setState('err')
    }
  }

  return (
    <div className="mx-auto mt-10 max-w-md rounded-xl border border-hairline bg-card px-6 py-6 text-center">
      <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
        not in your book
      </div>
      <div className="pt-2 text-sm text-muted">
        <span className="font-mono text-ink">{sym}</span> isn't tracked
        yet — health readouts only cover names in your book.
      </div>
      <button
        onClick={add}
        disabled={state === 'busy'}
        className="mt-4 rounded-lg border border-accent/40 px-4 py-2 text-xs font-medium text-accent transition-colors hover:bg-accent/10 disabled:opacity-50"
      >
        {state === 'busy'
          ? 'Adding…'
          : book
            ? `Add ${sym} to ${book.name}`
            : `Create a book with ${sym}`}
      </button>
      <p className="pt-2 text-[11px] text-faint">
        no shares or cost needed — you can add position details later
      </p>
      {err && (
        <p className="pt-2 text-[11px] text-defensive">{err}</p>
      )}
    </div>
  )
}
