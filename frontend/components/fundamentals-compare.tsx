'use client'
import { useRouter } from 'next/navigation'
import { useState } from 'react'

/** /admin/fundamentals — SEC-resolved vs FMP side-by-side, the
    cutover-testing surface. Data arrives server-rendered from
    /admin/validation/sec-fmp-compare; this component only handles
    symbol navigation + cell rendering. Every cell's status came
    from the same compare_period the nightly gate runs. */

type Cell = {
  status: 'match' | 'divergent' | 'sec_missing' | 'fmp_missing'
          | 'both_missing'
  sec?: number | null
  fmp?: number | null
  diff_pct?: number | null
}

export type ComparePayload = {
  symbol: string
  symbols: string[]
  statements: { table: string; fields: string[] }[]
  periods?: string[]
  cells?: Record<string, Record<string, Cell>>
  summary?: Record<string, number>
}

const FIELD_LABELS: Record<string, string> = {
  total_revenue: 'Revenue',
  gross_profit: 'Gross profit',
  operating_income: 'Operating income',
  net_income: 'Net income',
  eps_diluted: 'EPS (diluted)',
  diluted_shares: 'Diluted shares',
  total_assets: 'Total assets',
  total_liabilities: 'Total liabilities',
  total_shareholder_equity: 'Equity',
  cash_and_cash_equivalents: 'Cash & equiv',
  total_debt: 'Total debt',
  operating_cash_flow: 'Operating CF',
  capital_expenditures: 'Capex',
  free_cash_flow: 'Free cash flow',
}

const TABLE_LABELS: Record<string, string> = {
  income: 'Income statement',
  balance: 'Balance sheet',
  cashflow: 'Cash flow',
}

function fmt(field: string, v?: number | null): string {
  if (v == null) return '—'
  const n = Number(v)
  if (field.startsWith('eps') || field === 'dividends_per_share')
    return `$${n.toFixed(2)}`
  if (field.endsWith('_shares'))
    return `${(n / 1e9).toFixed(2)}B sh`
  const abs = Math.abs(n)
  if (abs >= 1e9) return `$${(n / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `$${(n / 1e6).toFixed(1)}M`
  return `$${n.toLocaleString()}`
}

function CellView({ field, cell }: { field: string; cell?: Cell }) {
  if (!cell || cell.status === 'both_missing')
    return <td className="px-2 py-1.5 text-center text-faint">·</td>
  const tone =
    cell.status === 'divergent' ? 'bg-defensive/10 text-defensive' :
    cell.status === 'match' ? 'text-ink' : 'text-faint italic'
  return (
    <td className={`px-2 py-1.5 text-center ${tone}`}>
      <div className="font-mono text-[11px] leading-tight">
        {fmt(field, cell.sec)}
      </div>
      <div className="font-mono text-[10px] leading-tight text-muted">
        {fmt(field, cell.fmp)}
      </div>
      {cell.status === 'divergent' && cell.diff_pct != null && (
        <div className="font-mono text-[9px] leading-tight">
          {cell.diff_pct > 0 ? '+' : ''}
          {(cell.diff_pct * 100).toFixed(1)}%
        </div>
      )}
      {cell.status === 'sec_missing' && (
        <div className="font-mono text-[9px]">sec ∅</div>
      )}
      {cell.status === 'fmp_missing' && (
        <div className="font-mono text-[9px]">fmp ∅</div>
      )}
    </td>
  )
}

export function FundamentalsCompare({
  data, sym,
}: { data: ComparePayload | null; sym: string }) {
  const router = useRouter()
  const [input, setInput] = useState('')
  const go = (s: string) => {
    const v = s.trim().toUpperCase()
    if (v) router.push(`/admin/fundamentals?sym=${encodeURIComponent(v)}`)
  }
  const summary = data?.summary ?? {}
  const checked = (summary.match ?? 0) + (summary.divergent ?? 0)
    + (summary.sec_missing ?? 0) + (summary.fmp_missing ?? 0)
  const pct = checked
    ? Math.round(((summary.match ?? 0) / checked) * 100) : 0

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 pb-5">
        <input
          list="sec-syms"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && go(input)}
          placeholder={sym || 'symbol…'}
          className="w-32 rounded border border-hairline bg-transparent
                     px-3 py-1.5 font-mono text-sm text-ink
                     placeholder:text-faint"
        />
        <datalist id="sec-syms">
          {(data?.symbols ?? []).map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
        <button
          onClick={() => go(input)}
          className="rounded border border-hairline px-3 py-1.5 text-xs
                     text-muted hover:text-ink"
        >
          compare
        </button>
        {sym && (
          <div className="font-mono text-xs text-faint">
            {pct}% match · {(summary.divergent ?? 0)} divergent ·{' '}
            {(summary.sec_missing ?? 0)} sec-missing ·{' '}
            {(summary.fmp_missing ?? 0)} fmp-missing ·{' '}
            {checked} checks
          </div>
        )}
      </div>
      {!sym && (
        <p className="text-sm text-muted">
          Pick a resolved symbol — {data?.symbols?.length ?? 0} have SEC
          canonical statements.
        </p>
      )}
      {sym && !data?.periods?.length && (
        <p className="text-sm text-muted">
          No shared SEC/FMP periods for {sym} — resolve it first
          (edgar backfill + fundamental journal).
        </p>
      )}
      {data?.periods?.map && data.statements.map((st) => (
        <section key={st.table} className="pb-8">
          <h2 className="pb-2 text-[11px] uppercase tracking-[0.2em]
                         text-faint">
            {TABLE_LABELS[st.table] ?? st.table}
          </h2>
          <div className="overflow-x-auto rounded border border-hairline">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-hairline text-left
                               text-[10px] uppercase tracking-wider
                               text-faint">
                  <th className="px-3 py-2 font-medium">field</th>
                  {data.periods!.map((pe) => (
                    <th key={pe} className="px-2 py-2 text-center
                                           font-medium">
                      {pe}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {st.fields.map((f) => (
                  <tr key={f}
                      className="border-b border-hairline/50
                                 last:border-0">
                    <td className="px-3 py-1.5 text-muted">
                      {FIELD_LABELS[f] ?? f}
                    </td>
                    {data.periods!.map((pe) => (
                      <CellView key={pe} field={f}
                                cell={data.cells?.[f]?.[pe]} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="pt-1.5 font-mono text-[10px] text-faint">
            SEC on top · FMP below · tinted = divergent
          </p>
        </section>
      ))}
    </div>
  )
}
