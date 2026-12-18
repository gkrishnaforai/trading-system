import Link from 'next/link'
import {
  api, type HealthRow, type StatementRow, type FilingRow,
  type CompanyHealthDetail, type ObligationRow, type PipelineRow,
} from '@/lib/api'
import { Deck, DeckSection, DeckStat, scoreHealthTone } from '@/components/deck'
import { getUser, getToken } from '@/lib/auth'
import { listPortfoliosRes, listHoldingsRes } from '@/lib/portfolio'
import { EquityQuickAdd } from '@/components/equity-quickadd'
import { ActivityPing } from '@/components/activity-ping'

/** Equity — the per-symbol fundamentals page. Company health from
    SEC EDGAR quarterly/annual filings only: coverage-gated scores,
    category legs, drivers, red flags and the resolved statements.
    No price data, no licensed providers. */

function num(v?: number | string | null, dec = 0) {
  const n = Number(v)
  if (v === null || v === undefined || !Number.isFinite(n)) return '—'
  return n.toLocaleString('en-US',
    { maximumFractionDigits: dec, minimumFractionDigits: dec })
}

/** big statement figures read better in millions */
function mm(v?: number | string | null) {
  const n = Number(v)
  if (v === null || v === undefined || !Number.isFinite(n)) return '—'
  const m = n / 1e6
  const dec = Math.abs(m) >= 1000 ? 0 : 1
  return `$${m.toLocaleString('en-US',
    { maximumFractionDigits: dec, minimumFractionDigits: dec })}M`
}

const TREND_TONE: Record<string, string> = {
  improving: 'text-aggressive border-aggressive/30 bg-aggressive/10',
  stable: 'text-constructive border-constructive/30 bg-constructive/10',
  deteriorating:
    'text-defensive border-defensive/30 bg-defensive/10',
  new: 'text-muted border-hairline bg-elevated/60',
}

/** quarterly score spine — newest left, read as a strip not a chart */
function ScoreStrip({ rows }: { rows: HealthRow[] }) {
  const scored = rows.filter((r) => r.score != null)
  if (!scored.length) return null
  return (
    <div className="flex items-end gap-1.5 overflow-x-auto pb-1">
      {[...scored].reverse().map((r) => {
        const h = Math.max(6, Math.round((Number(r.score) / 100) * 44))
        return (
          <Link
            key={r.period_end}
            href={`#q-${r.period_end}`}
            title={`${r.period_end} · ${r.score} · ${r.trend ?? ''}`}
            className="group flex flex-col items-center gap-1"
          >
            <span className={`font-mono text-[9px] ${scoreHealthTone(r.score)}`}>
              {r.score}
            </span>
            <span
              className={`w-6 rounded-sm transition-colors ${
                Number(r.score) >= 65 ? 'bg-aggressive/60'
                : Number(r.score) >= 40 ? 'bg-caution/60'
                : 'bg-defensive/60'} group-hover:bg-accent`}
              style={{ height: h }}
            />
            <span className="font-mono text-[9px] text-faint">
              {String(r.period_end).slice(2, 7)}
            </span>
          </Link>
        )
      })}
    </div>
  )
}

function Categories({ row }: { row: HealthRow }) {
  const cs = row.category_scores
  if (!cs) return <p className="text-sm text-muted">No category detail.</p>
  return (
    <div className="space-y-3">
      {Object.entries(cs).map(([name, cat]) => (
        <div key={name}>
          <div className="flex items-baseline justify-between">
            <span className="text-xs font-medium text-ink capitalize">
              {name.replace(/_/g, ' ')}
            </span>
            <span className={`font-mono text-xs ${scoreHealthTone(cat.score)}`}>
              {cat.score != null ? cat.score : '—'}
              <span className="text-faint"> · w{num(cat.weight, 2)}</span>
            </span>
          </div>
          <div className="mt-1 h-1 overflow-hidden rounded-full bg-elevated">
            <div
              className={`h-full ${
                Number(cat.score) >= 65 ? 'bg-aggressive/70'
                : Number(cat.score) >= 40 ? 'bg-caution/70'
                : cat.score != null ? 'bg-defensive/70' : 'bg-hairline'}`}
              style={{
                width: `${Math.min(100, Math.max(0, Number(cat.score) || 0))}%`,
              }}
            />
          </div>
          {(cat.legs ?? []).length > 0 && (
            <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
              {(cat.legs ?? []).map((l, i) => (
                <span key={i} className="font-mono text-[10px] text-faint">
                  {l.name}:{' '}
                  <span className={scoreHealthTone(l.score)}>
                    {l.score ?? '—'}
                  </span>
                  {l.value != null && (
                    <span className="text-faint">
                      {' '}({num(l.value, 2)})
                    </span>
                  )}
                </span>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

/** YoY "beat last year" streaks — strict SEC: each quarter vs its
    same quarter last fiscal year. No estimates, no licensed data. */
function GrowthStreaks({ growth }: {
  growth?: CompanyHealthDetail['growth']
}) {
  const rows = [
    { label: 'Revenue', s: growth?.revenue, fmt: mm },
    { label: 'EPS', s: growth?.eps, fmt: (v?: number | string | null) => num(v, 2) },
  ].filter((r) => (r.s?.total ?? 0) > 0)
  if (!rows.length) return null
  return (
    <div className="rounded-xl border border-hairline bg-card px-5 py-4">
      <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
        Beat last year — same quarter, prior fiscal year
      </div>
      <div className="mt-3 space-y-2.5">
        {rows.map(({ label, s, fmt }) => {
          const streak = s!
          const tone = (streak.beats ?? 0) >= (streak.total ?? 1) * 0.6
            ? 'text-aggressive'
            : (streak.beats ?? 0) > 0 ? 'text-caution' : 'text-defensive'
          return (
            <div key={label}
              className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="w-16 text-xs font-medium text-ink">
                {label}
              </span>
              <span className={`font-mono text-sm font-semibold ${tone}`}>
                beat {streak.beats} of {streak.total} quarters
              </span>
              <div className="flex gap-1">
                {(streak.quarters ?? []).map((q) => (
                  <span key={q.period}
                    title={`${q.period}: ${fmt(q.value)} vs ${fmt(q.prior_year_value)} last year`}
                    className={`rounded px-1.5 py-0.5 font-mono text-[10px] ${
                      q.beat
                        ? 'bg-aggressive/10 text-aggressive'
                        : 'bg-defensive/10 text-defensive'}`}>
                    {q.beat ? '▲' : '▼'}{String(q.period).slice(2, 7)}
                  </span>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

const DELTA_TONE: Record<string, string> = {
  raised: 'text-aggressive border-aggressive/30 bg-aggressive/10',
  cut: 'text-defensive border-defensive/30 bg-defensive/10',
  reaffirmed:
    'text-constructive border-constructive/30 bg-constructive/10',
  new: 'text-muted border-hairline bg-elevated/60',
}

/** Guidance — verbatim commitments from filed docs + whether
    management delivered. The accumulate/trim read. */
function Guidance({ g }: { g?: CompanyHealthDetail['guidance'] }) {
  const open = g?.open ?? []
  const sc = g?.scorecard
  if (!open.length && !(sc?.scored)) {
    return (
      <p className="text-sm text-muted">
        No filed guidance captured yet — commitments are extracted
        verbatim when 8-K/10-Q docs mention forward targets.
      </p>
    )
  }
  const asOf = open
    .map(c => c.created_at)
    .filter((x): x is string => !!x)
    .sort()
    .at(-1)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {g?.latest_direction && (
          <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${DELTA_TONE[g.latest_direction] ?? 'text-muted border-hairline'}`}>
            latest guide {g.latest_direction}
          </span>
        )}
        {sc?.scored ? (
          <span className="font-mono text-xs text-muted">
            delivered {sc.confirmed} of {sc.scored} scored guides
            {sc.credibility_pct != null && ` · ${sc.credibility_pct}%`}
          </span>
        ) : null}
        {(asOf || open.length > 0) && (
          <span className="ml-auto font-mono text-[10px] text-faint">
            {open.length} open
            {asOf && ` · captured ${asOf.slice(0, 10)}`}
          </span>
        )}
      </div>
      <div className="space-y-1.5">
        {open.map((c, i) => (
          <div key={i}
            className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[11px]">
            <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${DELTA_TONE[c.delta_dir ?? 'new'] ?? 'text-muted border-hairline'}`}>
              {c.delta_dir ?? 'new'}
            </span>
            <span className="font-medium text-ink">
              {c.metric?.replace(/_/g, ' ')}
            </span>
            <span className="rounded bg-elevated/70 px-1.5 py-0.5 font-mono text-[10px] text-muted"
              title="the quarter/period this guide is for">
              {c.period ?? '?'}
            </span>
            {c.value_text && (
              <span className="font-mono text-muted">{c.value_text}</span>
            )}
            {c.consensus_pct != null && (
              <span className={`font-mono text-[10px] ${
                c.consensus_pct >= 0 ? 'text-aggressive' : 'text-defensive'}`}>
                {c.consensus_pct >= 0 ? '+' : ''}
                {(c.consensus_pct * 100).toFixed(0)}% vs street
              </span>
            )}
            {(c.created_at || c.source) && (
              <span className="font-mono text-[10px] text-faint">
                {c.created_at && `guided ${c.created_at.slice(0, 10)}`}
                {c.source && ` · ${c.source}`}
              </span>
            )}
            {c.quote && (
              <span className="basis-full pl-0.5 text-faint italic"
                title={c.source ? `filed: ${c.source}` : undefined}>
                “{c.quote.slice(0, 140)}
                {(c.quote.length > 140) ? '…' : ''}”
              </span>
            )}
          </div>
        ))}
      </div>
      {(g?.resolved ?? []).length > 0 && (
        <div className="flex flex-wrap gap-1.5 border-t border-hairline pt-2.5">
          {(g?.resolved ?? []).map((r, i) => (
            <span key={i}
              title={r.check_note ?? r.threshold ?? ''}
              className={`rounded-full border px-2 py-0.5 text-[10px] ${
                r.status === 'confirmed'
                  ? 'border-aggressive/30 bg-aggressive/10 text-aggressive'
                  : 'border-defensive/30 bg-defensive/10 text-defensive'}`}>
              {r.status === 'confirmed' ? '✓' : '✗'} {r.metric}
              {r.period ? ` · ${r.period}` : ''}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/** Filing brief — the deterministic 2-minute read. Headline +
    advisor sections (print / quality flags / textual tells with
    verbatim filing clips / items decoded / watch lines). No LLM —
    every line is filed data or a verbatim quote. */
function FilingBrief({ b }: { b: NonNullable<
    import('@/lib/api').FilingBrief['brief']> }) {
  return (
    <div className="space-y-3">
      {b.headline && (
        <div className="text-sm font-medium text-ink">{b.headline}</div>
      )}
      {(b.sections ?? []).map((s) => (
        <div key={s.title}>
          <div className="text-[10px] uppercase tracking-wider text-faint">
            {s.title}
          </div>
          <ul className="pt-1 space-y-0.5">
            {(s.lines ?? []).map((l, i) => (
              <li key={i} className="text-[13px] text-ink">· {l}</li>
            ))}
          </ul>
          {!!s.quotes?.length && (
            <ul className="pt-1 space-y-1">
              {s.quotes.map((qt, i) => (
                <li key={i}
                  className="border-l-2 border-hairline pl-3 text-[11px] italic text-muted">
                  “{qt}”
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  )
}

/** Dividends — declared $/share per quarter, verbatim XBRL. */
function Dividends({ d }: { d?: CompanyHealthDetail['dividends'] }) {
  const qs = d?.quarters ?? []
  const pr = d?.payout_ratio
  const [raised, flat, cut] = [d?.raised, d?.flat, d?.cut]
  if (!qs.length) {
    return (
      <p className="text-sm text-muted">
        No quarterly declared dividend tagged — either a non-payer
        or the issuer only tags annual totals.
      </p>
    )
  }
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <span className="font-mono text-sm font-semibold text-ink">
          ${qs[0].per_share.toFixed(3)}/sh
        </span>
        {(raised ?? 0) > 0 && (
          <span className="text-aggressive">▲ {raised} raised</span>)}
        {(flat ?? 0) > 0 && (
          <span className="text-muted">= {flat} flat</span>)}
        {(cut ?? 0) > 0 && (
          <span className="text-defensive">▼ {cut} cut</span>)}
        {pr != null && (
          <span className={`font-mono ${
            pr > 1 ? 'text-defensive'
            : pr > 0.75 ? 'text-caution' : 'text-muted'}`}>
            payout {(pr * 100).toFixed(0)}% of EPS
          </span>
        )}
      </div>
      <div className="flex flex-wrap gap-1">
        {qs.map((q) => (
          <span key={q.period}
            title={`${q.period}: $${q.per_share.toFixed(3)}/sh declared`}
            className="rounded bg-elevated/70 px-1.5 py-0.5 font-mono text-[10px] text-muted">
            {String(q.period).slice(2, 7)}&nbsp;{q.per_share.toFixed(2)}
          </span>
        ))}
      </div>
    </div>
  )
}

function QuarterJournal({ rows }: { rows: HealthRow[] }) {
  return (
    <div className="space-y-4">
      {rows.map((r) => (
        <div key={r.period_end} id={`q-${r.period_end}`}
          className="rounded-lg border border-hairline px-4 py-3">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-mono text-xs font-semibold text-ink">
              {r.filed ? String(r.filed).slice(0, 10) : r.period_end}
            </span>
            {r.filed && (
              <span className="font-mono text-[10px] text-faint">
                quarter ended {String(r.period_end).slice(0, 10)}
              </span>
            )}
            {r.verdict === 'insufficient_data' ? (
              <span className="rounded-full border border-hairline bg-elevated/60 px-2 py-0.5 text-[10px] text-faint">
                insufficient data
              </span>
            ) : (
              <span className={`font-mono text-sm font-semibold ${scoreHealthTone(r.score)}`}>
                {r.score}
              </span>
            )}
            {r.score_delta != null && (
              <span className={`font-mono text-xs ${
                r.score_delta > 0 ? 'text-aggressive'
                : r.score_delta < 0 ? 'text-defensive' : 'text-muted'}`}>
                {r.score_delta > 0 ? '+' : ''}{r.score_delta} vs prior
              </span>
            )}
            {r.trend && (
              <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${TREND_TONE[r.trend] ?? 'text-muted border-hairline'}`}>
                {r.trend}
              </span>
            )}
            <span className="font-mono text-[10px] text-faint">
              coverage {num(r.coverage_pct)}% · {r.confidence ?? '—'} confidence
              {r.ewf_state ? ` · EWF ${r.ewf_state}` : ''}
              {r.quality_score != null ? ` · eq ${r.quality_score}` : ''}
            </span>
          </div>
          {(r.drivers ?? []).length > 0 && (
            <div className="mt-2 space-y-0.5">
              {(r.drivers ?? []).slice(0, 6).map((d, i) => (
                <div key={i} className="flex items-baseline gap-2 text-[11px]">
                  <span className={
                    d.direction === 'up' ? 'text-aggressive'
                    : d.direction === 'down' ? 'text-defensive'
                    : 'text-muted'}>
                    {d.direction === 'up' ? '▲'
                      : d.direction === 'down' ? '▼' : '◆'}
                  </span>
                  <span className="text-muted">{d.metric}</span>
                  <span className="font-mono text-faint">
                    {d.contribution != null
                      ? `${Number(d.contribution) > 0 ? '+' : ''}${num(d.contribution, 1)}`
                      : ''}
                  </span>
                  {d.evidence_accn && (
                    <span className="font-mono text-[9px] text-faint"
                      title={`evidence: ${d.evidence_accn}`}>
                      §{String(d.evidence_accn).slice(0, 18)}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
          {(r.red_flags ?? []).length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {(r.red_flags ?? []).map((f, i) => (
                <span key={i}
                  title={f.evidence_accn ? `filing ${f.evidence_accn}` : ''}
                  className="rounded-full border border-defensive/30 bg-defensive/10 px-2 py-0.5 text-[10px] text-defensive">
                  ⚑ {f.class ?? 'flag'}: {f.pattern ?? ''}
                </span>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function StatementTable({ rows, cols }: {
  rows: StatementRow[]
  cols: { key: string; label: string; money?: boolean }[]
}) {
  if (!rows.length)
    return <p className="text-sm text-muted">No resolved rows yet.</p>
  const headCls =
    'px-2 py-1.5 text-right font-sans text-[10px] font-medium ' +
    'uppercase tracking-wider text-faint whitespace-nowrap'
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-hairline">
            <th className={`${headCls} text-left`}>Period</th>
            {cols.map((c) => (
              <th key={c.key} className={headCls}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.period}
              className="border-b border-hairline/50">
              <td className="px-2 py-1.5 font-mono text-xs text-ink">
                {r.period}
              </td>
              {cols.map((c) => (
                <td key={c.key}
                  className="px-2 py-1.5 text-right font-mono text-xs text-muted">
                  {c.money ? mm(r[c.key]) : num(r[c.key], 2)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const _OBL_TONE: Record<string, string> = {
  expected: 'border-hairline text-faint',
  filed: 'border-constructive/40 text-constructive',
  overdue: 'border-caution/50 text-caution',
  exempt: 'border-hairline text-faint',
}

function Obligations({ rows }: { rows: ObligationRow[] }) {
  // expected-vs-loaded ledger — predicted filing obligations from
  // fiscal-period math + filer deadlines, not earnings dates
  if (!rows.length) return null
  const open = rows.filter((r) => r.status !== 'filed')
  const filed = rows.filter((r) => r.status === 'filed')
  return (
    <div className="mb-3 space-y-1.5">
      {(open.length ? open : filed.slice(0, 2)).map((o) => (
        <div key={`${o.form_type}-${o.period_end}`}
          className="flex items-center justify-between gap-2">
          <span className="font-mono text-[11px]">
            <span className="text-ink">{o.form_type}</span>
            <span className="ml-1.5 text-faint">Q end {o.period_end}</span>
          </span>
          <span className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${_OBL_TONE[o.status] ?? _OBL_TONE.expected}`}>
            {o.status === 'filed' ? 'filed'
              : o.status === 'overdue' ? `overdue · was due ${o.expected_due_date}`
              : o.status === 'expected' ? `due ${o.expected_due_date}`
              : o.status}
          </span>
        </div>
      ))}
    </div>
  )
}

const _PIPE_LABEL: Record<string, string> = {
  print: 'actuals', verdict: 'verdict', release8k: '8-K release',
  filing: '10-Q/K', xbrl: 'XBRL facts', quarterly: 'quarterly row',
  report: 'earnings report', drivers: 'driver notes',
}

function PendingPipeline({ row }: { row?: PipelineRow | null }) {
  // the per-print checklist — obligations cover the legal deadline;
  // this shows what's still owed while the pipeline fills it (the
  // 8-K release, XBRL facts, the report) — 45d reconcile window
  if (!row || row.status === 'complete') return null
  const missing = row.missing ?? []
  if (!missing.length || row.status === 'expired') return null
  return (
    <div className="mb-3 flex items-center justify-between gap-2 rounded-lg border border-caution/30 bg-caution/5 px-3 py-2">
      <span className="font-mono text-[11px] text-muted">
        {row.earnings_date} print
      </span>
      <span className="font-mono text-[10px] text-caution">
        waiting: {missing.map((k) => _PIPE_LABEL[k] ?? k).join(' · ')}
      </span>
    </div>
  )
}

function Filings({ rows }: { rows: FilingRow[] }) {
  if (!rows.length)
    return <p className="text-sm text-muted">No filings journaled.</p>
  return (
    <div className="divide-y divide-hairline/60">
      {rows.map((f) => (
        <div key={f.accession_number}
          className="flex items-baseline justify-between gap-3 py-1.5">
          <span className="font-mono text-xs">
            <span className="font-semibold text-ink">{f.form}</span>
            {f.is_amendment && (
              <span className="ml-1.5 text-[10px] text-caution">
                amendment
              </span>
            )}
          </span>
          <span className="font-mono text-[10px] text-faint">
            filed {f.filing_date}
            {f.report_period ? ` · period ${f.report_period}` : ''}
          </span>
          {f.document_url ? (
            <a href={f.document_url} target="_blank" rel="noreferrer"
              className="font-mono text-[10px] text-accent hover:underline">
              filing ↗
            </a>
          ) : (
            <span className="font-mono text-[10px] text-faint">
              {f.accession_number}
            </span>
          )}
        </div>
      ))}
    </div>
  )
}

function Hero({ d }: { d: CompanyHealthDetail }) {
  const latest = d.health?.[0]
  const ent = d.entity
  return (
    <Deck
      kicker="Equity · SEC filings"
      right={latest?.computed_at
        ? `scored ${String(latest.computed_at).slice(0, 10)}` : ''}
    >
      <div className="pt-4 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="font-semibold text-[clamp(1.3rem,2.8vw,1.8rem)] tracking-tight text-ink">
          {d.symbol}
        </h1>
        <span className="font-mono text-xs text-muted">
          {ent?.entity_name ?? ''}
          {ent?.sic_description ? ` · ${ent.sic_description}` : ''}
          {ent?.fy_end ? ` · FY ends ${ent.fy_end}` : ''}
        </span>
      </div>
      <div className="pt-2 flex flex-wrap items-baseline gap-x-5 gap-y-2">
        {latest?.verdict === 'insufficient_data' ? (
          <span className="rounded-full border border-hairline bg-elevated/60 px-3 py-1 font-mono text-sm text-faint">
            insufficient data — category scores only
          </span>
        ) : (
          <span
            className={`font-mono text-[clamp(1.7rem,4vw,2.6rem)] font-semibold tracking-tight ${scoreHealthTone(latest?.score)}`}
          >
            {latest?.score ?? '—'}
          </span>
        )}
        {latest?.score_delta != null && (
          <span className={`font-mono text-xl ${
            latest.score_delta > 0 ? 'text-aggressive'
            : latest.score_delta < 0 ? 'text-defensive' : 'text-muted'}`}>
            {latest.score_delta > 0 ? '+' : ''}{latest.score_delta}
            <span className="text-sm"> vs prior qtr</span>
          </span>
        )}
        {latest?.trend && (
          <span className={`rounded-full border px-2.5 py-1 text-xs font-medium ${TREND_TONE[latest.trend] ?? 'text-muted border-hairline'}`}>
            {latest.trend}
          </span>
        )}
        {latest?.ewf_state && (
          <span className={`rounded-full border px-2.5 py-1 text-xs font-medium ${
            latest.ewf_state === 'GREEN'
              ? 'border-aggressive/30 bg-aggressive/10 text-aggressive'
              : latest.ewf_state === 'YELLOW'
              ? 'border-caution/30 bg-caution/10 text-caution'
              : 'border-defensive/30 bg-defensive/10 text-defensive'}`}>
            EWF {latest.ewf_state}
          </span>
        )}
      </div>
      <div className="pt-4 grid grid-cols-2 sm:grid-cols-5 gap-2">
        <DeckStat label="Coverage"
          value={latest?.coverage_pct != null
            ? `${num(latest.coverage_pct)}%` : '—'} />
        <DeckStat label="Confidence"
          value={latest?.confidence ?? '—'} />
        <DeckStat label="Earnings quality"
          value={latest?.quality_score != null
            ? String(latest.quality_score) : '—'}
          toneCls={scoreHealthTone(latest?.quality_score)} />
        <DeckStat label="Quarters scored"
          value={String(d.health?.length ?? 0)} />
        <DeckStat label="Filings tracked"
          value={String(d.filings?.length ?? 0)} />
      </div>
      {latest && <div className="pt-5"><ScoreStrip rows={d.health ?? []} /></div>}
    </Deck>
  )
}

export default async function EquityPage({
  searchParams,
}: {
  searchParams: { sym?: string }
}) {
  const sym = (searchParams.sym ?? '').toUpperCase().trim()
  const [user, token] = await Promise.all([getUser(), getToken()])
  const openRole = user.role === 'admin'

  // scope check — non-admin can only read health for names in their
  // own book; the worker enforces the same gate, this pre-check just
  // renders the locked state instead of a bare "no data".
  let inBook = true
  let scopeError: string | null = null
  let defaultBook: { id: string; name: string } | null = null
  if (!openRole && sym) {
    const booksRes = await listPortfoliosRes()
    const holdsRes = await Promise.all(
      booksRes.items.map((b) => listHoldingsRes(b.id)))
    defaultBook = booksRes.items.find((b) => b.is_default)
      ?? booksRes.items[0] ?? null
    scopeError = booksRes.error
      ?? holdsRes.find((r) => r.error)?.error ?? null
    // a failed read must not masquerade as 'not in your book' —
    // that silently locks a legitimate holder out. Fail open here:
    // the worker still enforces the real gate server-side, so this
    // pre-check degrading to 'try the fetch' leaks nothing.
    inBook = scopeError
      ? true
      : holdsRes.flatMap((r) => r.items).some(
          (h) => (h.symbol ?? '').toUpperCase() === sym)
  }

  const [detail, board, status] = await Promise.all([
    sym && inBook
      ? api.companyHealthSymbol(sym, 12, token).catch(() => null)
      : null,
    api.companyHealth(undefined, token).catch(() => null),
    sym && inBook
      ? api.edgarStatus([sym], token).catch(() => null)
      : null,
  ])

  const quick = (board?.items ?? [])
    .filter((r) => r.verdict === 'scored')
    .sort((a, b) => Number(b.score) - Number(a.score))

  return (
    <main className="mx-auto max-w-5xl px-5 pb-20">
      <ActivityPing path="/equity" sym={sym || undefined} />
      <div className="pt-6">
        <form method="GET" className="flex items-center gap-2">
          <input
            name="sym" defaultValue={sym}
            placeholder="Ticker — NVDA"
            className="w-44 rounded-lg border border-hairline bg-card px-3 py-2 font-mono text-sm uppercase outline-none focus:border-accent/50"
          />
          <button className="rounded-lg border border-hairline px-3 py-2 text-xs font-medium text-muted hover:border-ink/20">
            Load
          </button>
          <div className="ml-2 flex flex-wrap gap-1.5">
            {quick.slice(0, 8).map((r) => (
              <Link key={r.symbol}
                href={`/equity?sym=${r.symbol}`}
                className={`rounded-full border px-2.5 py-1 text-[11px] font-mono transition-colors ${
                  sym === r.symbol
                    ? 'border-ink/30 bg-ink text-canvas'
                    : 'border-hairline text-muted hover:border-ink/20'}`}>
                {r.symbol} <span className={scoreHealthTone(r.score)}>
                  {r.score}
                </span>
              </Link>
            ))}
          </div>
        </form>
      </div>

      {!sym && (
        <div className="pt-10 text-center text-sm text-muted">
          Pick a ticker — the fundamentals dossier is built only from
          SEC EDGAR filings (10-Q / 10-K / amendments).
        </div>
      )}

      {scopeError && (
        <div className="mt-4 rounded-xl border border-accent/30 bg-accent/5 px-5 py-3">
          <p className="text-sm text-ink">
            Book membership couldn't be verified right now — showing
            the server-side check's answer instead of a guessed
            lock.
          </p>
          <p className="pt-1 font-mono text-[11px] text-faint">
            {scopeError}
          </p>
        </div>
      )}

      {sym && !inBook && (
        <EquityQuickAdd sym={sym} book={defaultBook} />
      )}

      {sym && inBook && !detail?.health?.length && (
        <div className="pt-10 text-center text-sm text-muted">
          No resolved SEC data for <span className="font-mono">{sym}</span>
          {' '}yet — the EDGAR jobs score a symbol after its filings are
          scanned and facts resolved.
        </div>
      )}

      {detail?.health?.length ? (
        <>
          <div className="pt-6"><Hero d={detail} /></div>

          <div className="pt-5"><GrowthStreaks growth={detail.growth} /></div>

          <div className="mt-5 grid gap-5 lg:grid-cols-3">
            <div className="lg:col-span-2 space-y-4">
              {detail.filing_brief?.brief && (
                <DeckSection title="Filing brief — 2-minute read"
                  right={detail.filing_brief.brief.url
                    ? <a href={detail.filing_brief.brief.url}
                        target="_blank" rel="noreferrer"
                        className="hover:text-accent">
                        {detail.filing_brief.form} ↗</a>
                    : detail.filing_brief.form}>
                  <FilingBrief b={detail.filing_brief.brief} />
                </DeckSection>
              )}
              <DeckSection title="Guidance"
                right="management commitments · verbatim">
                <Guidance g={detail.guidance} />
              </DeckSection>
              <DeckSection title="Quarterly journal"
                right="versioned — amendments rescore, never overwrite">
                <QuarterJournal rows={detail.health ?? []} />
              </DeckSection>
              <DeckSection title="Income statement"
                right={`quarterly · sec_edgar${
                  detail.statements?.income?.[0]?.currency
                  && detail.statements.income[0].currency !== 'USD'
                    ? ` · ${detail.statements.income[0].currency}` : ''}`}>
                <StatementTable
                  rows={detail.statements?.income ?? []}
                  cols={[
                    { key: 'total_revenue', label: 'Rev', money: true },
                    { key: 'gross_profit', label: 'GP', money: true },
                    { key: 'operating_income', label: 'Op inc', money: true },
                    { key: 'net_income', label: 'Net', money: true },
                    { key: 'research_and_development', label: 'R&D', money: true },
                  ]} />
              </DeckSection>
              <DeckSection title="Balance sheet"
                right="quarterly · sec_edgar">
                <StatementTable
                  rows={detail.statements?.balance ?? []}
                  cols={[
                    { key: 'total_assets', label: 'Assets', money: true },
                    { key: 'cash_and_cash_equivalents', label: 'Cash', money: true },
                    { key: 'total_liabilities', label: 'Liab', money: true },
                    { key: 'long_term_debt', label: 'LT debt', money: true },
                    { key: 'total_shareholder_equity', label: 'Equity', money: true },
                  ]} />
              </DeckSection>
              <DeckSection title="Cash flow"
                right="quarterly · sec_edgar">
                <StatementTable
                  rows={detail.statements?.cash_flow ?? []}
                  cols={[
                    { key: 'operating_cash_flow', label: 'OCF', money: true },
                    { key: 'investing_cash_flow', label: 'ICF', money: true },
                    { key: 'financing_cash_flow', label: 'FCF fin', money: true },
                    { key: 'capital_expenditures', label: 'CapEx', money: true },
                    { key: 'free_cash_flow', label: 'FCF', money: true },
                  ]} />
              </DeckSection>
            </div>
            <div className="space-y-4">
              <DeckSection title="Categories"
                right={detail.health?.[0]?.period_end ?? ''}>
                <Categories row={detail.health?.[0] ?? {}} />
              </DeckSection>
              <DeckSection title="Dividends" right="XBRL declared/sh">
                <Dividends d={detail.dividends} />
              </DeckSection>
              <DeckSection title="Ratios" right="sec_edgar">
                <StatementTable
                  rows={detail.statements?.ratios ?? []}
                  cols={[
                    { key: 'roe', label: 'ROE' },
                    { key: 'roic', label: 'ROIC' },
                    { key: 'gross_profit_margin', label: 'GP mgn' },
                    { key: 'net_profit_margin', label: 'Net mgn' },
                    { key: 'debt_to_equity', label: 'D/E' },
                  ]} />
              </DeckSection>
              <DeckSection title="Filings" right="EDGAR">
                <Obligations
                  rows={status?.items?.[sym] ?? []} />
                <PendingPipeline
                  row={status?.pipeline?.[sym]} />
                <Filings rows={detail.filings ?? []} />
              </DeckSection>
              <div className="rounded-xl border border-hairline bg-elevated/50 px-5 py-4 text-[11px] leading-relaxed text-faint">
                {detail.source ?? 'SEC EDGAR'} — consolidated facts as
                filed, amendments supersede by versioned journal. Scores
                are coverage-gated research signals, not investment
                recommendations.
              </div>
            </div>
          </div>
        </>
      ) : null}
    </main>
  )
}
