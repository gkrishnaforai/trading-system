'use client'
import { useMemo, useState } from 'react'
import { callScore, type CallInputs } from './thecall'

// the call, list-wide — the same scored tape read the stock page shows
// ('upside favored — structure and momentum agree'), computed here from
// the flat per-symbol inputs the readiness eval ships. One scoring
// implementation, two surfaces.
type Row = {
  symbol: string
  name: string | null
  lean: 'up' | 'down' | 'mixed'
  score: number
  line: string
  parts: { txt: string; tone: 'up' | 'dn' | 'mid' }[]
  floor: { lo: number | null; hi: number | null }
  reclaim: number | null
  confirm: number | null
}

const LEANS = [
  { k: 'up', label: '▲ upside', cls: 'text-aggressive' },
  { k: 'mixed', label: '◆ mixed', cls: 'text-caution' },
  { k: 'down', label: '▼ downside', cls: 'text-defensive' },
] as const
type LeanK = (typeof LEANS)[number]['k']

const money = (v: number | null) =>
  v == null ? '—' : `$${v.toLocaleString('en-US', { maximumFractionDigits: 2 })}`

export function CallTable({ calls }: { calls: Record<string, Record<string, unknown>> }) {
  const [leanOn, setLeanOn] = useState<Set<LeanK>>(new Set(['up']))
  const [asc, setAsc] = useState(false)
  const [q, setQ] = useState('')

  const rows = useMemo<Row[]>(() => {
    const out: Row[] = []
    for (const [symbol, raw] of Object.entries(calls)) {
      const s = callScore(raw as CallInputs)
      if (!s) continue
      out.push({
        symbol, name: (raw.name as string | null) ?? null,
        lean: s.lean, score: s.score, line: s.line, parts: s.parts,
        floor: s.floor, reclaim: s.reclaim, confirm: s.confirm,
      })
    }
    return out
  }, [calls])

  const counts = useMemo(() => {
    const m: Record<LeanK, number> = { up: 0, mixed: 0, down: 0 }
    for (const r of rows) m[r.lean]++
    return m
  }, [rows])

  const shown = useMemo(() => {
    const f = rows.filter(r =>
      leanOn.has(r.lean) &&
      (!q || r.symbol.toLowerCase().includes(q.toLowerCase()) ||
        (r.name ?? '').toLowerCase().includes(q.toLowerCase())))
    return [...f].sort((a, b) =>
      asc ? a.score - b.score || a.symbol.localeCompare(b.symbol)
          : b.score - a.score || a.symbol.localeCompare(b.symbol))
  }, [rows, leanOn, asc, q])

  if (!rows.length) return null
  const toggle = (k: LeanK) =>
    setLeanOn(prev => {
      const n = new Set(prev)
      if (n.has(k)) n.delete(k); else n.add(k)
      return n
    })

  return (
    <section className="mt-4 rounded-lg border border-line/40 px-3 py-2.5">
      <div className="flex items-center justify-between">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">
          the call
          <span className="ml-2 font-mono text-[10px] font-normal normal-case tracking-normal text-faint">
            tape lean across the book — same score as the stock page
          </span>
        </div>
        <input
          value={q}
          onChange={e => setQ(e.target.value)}
          placeholder="search"
          className="rounded border border-line/60 bg-transparent px-2 py-0.5 text-[11px] text-ink placeholder:text-faint focus:outline-none"
        />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {LEANS.map(l => {
          const on = leanOn.has(l.k)
          return (
            <button
              key={l.k}
              onClick={() => toggle(l.k)}
              className={`rounded border px-1.5 py-px font-mono text-[10px] transition-colors ${
                on
                  ? 'border-accent/60 bg-accent/10 text-accent'
                  : 'border-line/60 text-muted hover:text-ink'
              }`}
            >
              {l.label} {counts[l.k]}
            </button>
          )
        })}
      </div>
      <div className="mt-1.5 overflow-x-auto">
        <table className="w-full text-[11px]">
          <thead>
            <tr className="text-left text-[10px] uppercase tracking-wider text-faint">
              <th className="py-1 pr-3 font-normal">symbol</th>
              <th className="py-1 pr-3 font-normal">lean</th>
              <th className="py-1 pr-3 font-normal">
                <button onClick={() => setAsc(a => !a)}
                  title="sort by score">
                  score {asc ? '↑' : '↓'}
                </button>
              </th>
              <th className="py-1 pr-3 font-normal">tape read</th>
              <th className="py-1 font-normal">levels</th>
            </tr>
          </thead>
          <tbody>
            {shown.map(r => {
              const leanCls =
                r.lean === 'up' ? 'text-aggressive'
                : r.lean === 'down' ? 'text-defensive' : 'text-caution'
              const arrow = r.lean === 'up' ? '▲' : r.lean === 'down' ? '▼' : '◆'
              const levels = [
                r.floor.lo != null && `floor ${money(r.floor.lo)}${r.floor.hi != null && r.floor.hi !== r.floor.lo ? `–${money(r.floor.hi)}` : ''}`,
                r.reclaim != null && `reclaim ${money(r.reclaim)}`,
                r.confirm != null && `confirm ${money(r.confirm)}`,
              ].filter(Boolean).join(' · ')
              return (
                <tr key={r.symbol} className="border-t border-line/30">
                  <td className="py-1 pr-3 font-medium whitespace-nowrap">
                    <a href={`/stock?sym=${r.symbol}`} title={r.name ?? ''}>
                      {r.symbol}
                    </a>
                  </td>
                  <td className={`py-1 pr-3 font-mono whitespace-nowrap ${leanCls}`}
                    title={r.line}>
                    {arrow} {r.lean === 'up' ? 'upside' : r.lean === 'down' ? 'downside' : 'mixed'}
                  </td>
                  <td className={`py-1 pr-3 font-mono ${leanCls}`}>
                    {r.score > 0 ? `+${r.score}` : r.score}
                  </td>
                  <td className="py-1 pr-3">
                    <span className="flex flex-wrap gap-x-1.5">
                      {r.parts.filter(p => p.tone !== 'mid').slice(0, 5).map((p, i) => (
                        <span key={i}
                          className={p.tone === 'up' ? 'text-aggressive' : 'text-defensive'}>
                          {p.txt}
                        </span>
                      ))}
                    </span>
                  </td>
                  <td className="py-1 font-mono text-muted whitespace-nowrap">
                    {levels}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {!shown.length && (
          <div className="py-2 text-[11px] text-faint">
            no names in the selected leans.
          </div>
        )}
      </div>
    </section>
  )
}
