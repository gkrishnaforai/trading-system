import type { IntradayTape } from '@/lib/api'
import { TAPE_LABEL, TAPE_TONE } from '@/components/tape-chips'
import { RefreshButton } from '@/components/refresh-button'

type Tl = NonNullable<IntradayTape['timeline']>[number]

const ET = 'America/New_York'

function hhmm(ts: string) {
  // journaled ts is already ET-annotated (…-04:00); fall back to a
  // plain slice when it isn't ISO
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ts.slice(11, 16) || ts
  return d.toLocaleTimeString('en-US', {
    timeZone: ET, hour: '2-digit', minute: '2-digit', hour12: false,
  })
}

type Slot = NonNullable<
  NonNullable<IntradayTape['premarket']>['slots']>[number]

const SESSION_LABEL: Record<string, string> = {
  premarket: 'pre-market',
  regular: 'regular hours',
  afterhours: 'after hours',
  closed: 'closed',
}

function legsLine(s: Slot) {
  return [
    s.qqq_gap != null &&
      `QQQ ${s.qqq_gap >= 0 ? '+' : ''}${(s.qqq_gap * 100).toFixed(1)}%`,
    s.smh_gap != null &&
      `SMH ${s.smh_gap >= 0 ? '+' : ''}${(s.smh_gap * 100).toFixed(1)}%`,
    s.spy_gap != null &&
      `SPY ${s.spy_gap >= 0 ? '+' : ''}${(s.spy_gap * 100).toFixed(1)}%`,
    s.btc_chg != null &&
      `BTC ${s.btc_chg >= 0 ? '+' : ''}${(s.btc_chg * 100).toFixed(1)}%/24h`,
    s.eth_chg != null &&
      `ETH ${s.eth_chg >= 0 ? '+' : ''}${(s.eth_chg * 100).toFixed(1)}%/24h`,
  ].filter(Boolean).join(' · ')
}

/** One extended session's journaled slots — a mini tape of its own:
    each row is an hourly mark's legs vs the reference close, and the
    header line carries the first→last drift verdict. */
function SessionSlotRows({ label, slots, verb }: {
  label: string
  slots: Slot[] | undefined
  verb: string          // 'into open' | 'through evening'
}) {
  // 'final' must sort after every hourly slot — 'f' < 'h' breaks
  // plain string ordering, so translate it to a sentinel first
  const key = (s: Slot) =>
    s.slot === 'final' ? 'z99' : (s.slot ?? '')
  const sorted = [...(slots ?? [])].sort((a, b) =>
    key(a).localeCompare(key(b)))
  if (!sorted.length) return null
  const first = sorted[0]
  const last = sorted[sorted.length - 1]
  const drift =
    first.qqq_gap != null && last.qqq_gap != null &&
    sorted.length > 1
      ? last.qqq_gap - first.qqq_gap
      : null
  return (
    <div className="pt-1.5 space-y-0.5 font-mono text-[11px]">
      <div className="text-faint">
        {label}
        {drift != null && Math.abs(drift) > 0.0005 &&
          ` — move ${drift > 0 ? 'firmed' : 'faded'} ${drift >= 0 ? '+' : ''}${(drift * 100).toFixed(1)}pp ${verb}`}
      </div>
      {sorted.map((s) => (
        <div key={s.slot ?? s.ts} className="flex gap-2 items-baseline">
          <span className="w-11 shrink-0 text-faint">
            {s.ts ? hhmm(s.ts) : (s.slot ?? '')}
          </span>
          <span className="text-muted">{legsLine(s) || 'no legs read'}</span>
        </div>
      ))}
    </div>
  )
}

function readingsLine(t: Tl) {
  const bits: string[] = []
  if (t.qqq_chg_open != null)
    bits.push(`QQQ ${t.qqq_chg_open >= 0 ? '+' : ''}${(t.qqq_chg_open * 100).toFixed(1)}% vs open`)
  if (t.above_vwap != null)
    bits.push(t.above_vwap ? (t.vwap_held ? 'above+held VWAP' : 'above VWAP') : 'below VWAP')
  if (t.vix != null)
    bits.push(`VIX ${t.vix}${t.vix_rising ? '↑' : t.vix_falling ? '↓' : ''}`)
  if (t.breadth_adv_pct != null)
    bits.push(`${t.breadth_adv_pct}% green vs open`)
  if (t.leadership && t.leadership !== 'broad')
    bits.push(t.leadership === 'ai_led' ? 'AI-led' : 'defensive-led')
  if (t.smh_above_vwap != null)
    bits.push(
      t.smh_above_vwap
        ? `SMH ${t.smh_vwap_held ? 'above+held' : 'above'} VWAP`
        : 'SMH below VWAP',
    )
  if (t.macro_pressure)
    bits.push('rates+oil pressing')
  return bits.join(' · ')
}

/** Session tape — the day as a sequence of journaled tape states with
    the readings that produced each transition: the "it gapped, rallied,
    faded — why" answer, refreshed every eval (15 min during RTH). */
export function SessionTape({ tape }: { tape: IntradayTape | null }) {
  // dedupe repeated timestamps — the job and the lazy-eval can both
  // write the same eval when they overlap
  const tl = (tape?.timeline ?? []).filter(
    (t, i, a) => i === 0 || t.ts !== a[i - 1].ts,
  )
  const hasSlots =
    (tape?.premarket?.slots?.length ?? 0) +
    (tape?.afterhours?.slots?.length ?? 0) > 0
  // extended-hours tapes render even before the first RTH eval —
  // outside 9:30–16:00 they're the only tape there is
  if (tl.length < 2 && !hasSlots) return null

  // collapse consecutive same-state evals into segments — each row is
  // a transition, carrying the evidence at the moment the tape flipped
  const segments: { start: Tl; rows: Tl[] }[] = []
  for (const t of tl) {
    const last = segments[segments.length - 1]
    if (last && last.start.state === t.state) last.rows.push(t)
    else segments.push({ start: t, rows: [t] })
  }
  const lastT = tl.at(-1)
  const br = tape?.base_rate
  const obr = tape?.open_base_rate
  const ms = tape?.market_session
  const sessionLabel =
    ms?.session ? SESSION_LABEL[ms.session] ?? ms.session : null

  return (
    <section className="rounded-xl border border-hairline bg-card px-5 py-4 mb-2">
      <div className="flex items-baseline justify-between">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Session tape
          {sessionLabel && (
            <span className="ml-2 normal-case tracking-normal text-muted">
              · {sessionLabel}
              {ms?.market_time && ` ${hhmm(ms.market_time)} ET`}
            </span>
          )}
        </div>
        <span className="flex items-baseline gap-2">
          <span className="font-mono text-[11px] text-faint">
            {tl.length > 0
              ? `${tl.length} evals · last ${hhmm(lastT!.ts)} ET`
              : 'no evals yet'}
          </span>
          <RefreshButton />
        </span>
      </div>

      <SessionSlotRows
        label="premarket · gap vs prior close"
        slots={tape?.premarket?.slots}
        verb="into open"
      />
      <SessionSlotRows
        label="after hours · move vs close"
        slots={tape?.afterhours?.slots}
        verb="through evening"
      />

      {tape?.eval?.levels && Object.keys(tape.eval.levels).length > 0 && (
        <div className="pt-1.5 space-y-0.5 font-mono text-[11px]">
          <div className="text-faint"
            title="session VWAP scoreboard + tomorrow's checklist — reclaim = vwap to retake, confirm = opening-range high, support = last-hour low, warning = session low. A checklist, not a signal.">
            levels
          </div>
          {(['SMH', 'QQQ', 'SPY', 'IWM'] as const).map((sym) => {
            const lv = tape.eval!.levels![sym]
            if (!lv?.vwap) return null
            return (
              <div key={sym} className="text-faint">
                <span className={lv.above ? 'text-aggressive' : 'text-defensive'}>
                  {sym} {lv.dist_pct != null && `${lv.dist_pct >= 0 ? '+' : ''}${lv.dist_pct.toFixed(1)}%`} vs vwap
                </span>
                {' · reclaim '}{lv.reclaim}
                {' · confirm '}{lv.confirm}
                {' · support '}{lv.support}
                {' · break <'}{lv.warning}
              </div>
            )
          })}
        </div>
      )}

      {lastT && lastT.smh_above_vwap != null && (
        <div className="pt-1.5 font-mono text-[11px] text-faint">
          sector:{' '}
          {lastT.smh_above_vwap
            ? lastT.smh_vwap_held
              ? 'SMH reclaiming VWAP — rebound attempt'
              : 'SMH above VWAP, unconfirmed'
            : 'SMH below VWAP — sector still pressured'}
        </div>
      )}

      {br && br.n != null && (
        <div className="pt-1 font-mono text-[11px] text-faint"
          title="base rates from journaled sessions — context, not a forecast">
          history: {br.n} sessions ending{' '}
          {(br.state ?? '').replace(/_/g, ' ')} →{' '}
          {br.day_median != null &&
            `close med ${br.day_median >= 0 ? '+' : ''}${(br.day_median * 100).toFixed(1)}%`}
          {br.day_red_pct != null &&
            `, ${Math.round(br.day_red_pct * 100)}% red`}
          {br.next_median != null &&
            ` · next day med ${br.next_median >= 0 ? '+' : ''}${(br.next_median * 100).toFixed(1)}%`}
        </div>
      )}

      {obr && obr.n != null && (
        <div className="pt-1 font-mono text-[11px] text-faint"
          title="sessions that opened with this tape signature (first-3-evals mode) → same-day close — the journal's own measure of how early the tape becomes informative">
          opened like this: {obr.n} sessions starting{' '}
          {(obr.state ?? '').replace(/_/g, ' ')} →{' '}
          {obr.day_median != null &&
            `close med ${obr.day_median >= 0 ? '+' : ''}${(obr.day_median * 100).toFixed(1)}%`}
          {obr.day_red_pct != null &&
            `, ${Math.round(obr.day_red_pct * 100)}% red`}
        </div>
      )}

      <div className="pt-4 space-y-2.5">
        {segments.map((seg, i) => {
          const t = seg.start
          const live = i === segments.length - 1
          const lastRow = seg.rows[seg.rows.length - 1]
          // coverage is legible: a segment isn't one record — it's N
          // evals that held the same state, and the span proves it
          const span = seg.rows.length > 1
            ? live
              ? `running since ${hhmm(t.ts)} · ${seg.rows.length} evals ▾`
              : `ran ${hhmm(t.ts)}–${hhmm(lastRow.ts)} · ${seg.rows.length} evals ▾`
            : null
          const head = (
            <>
              <span
                className={`text-[13px] font-medium ${TAPE_TONE[t.state] ?? 'text-muted'}`}
              >
                {TAPE_LABEL[t.state] ?? t.state.replace(/_/g, ' ')}
              </span>
              {live && (
                <span className="ml-2 text-[10px] uppercase tracking-wider text-faint">
                  now
                </span>
              )}
              {span && (
                <span className="ml-2 text-[11px] text-faint">{span}</span>
              )}
              <div className="mt-0.5 font-mono text-[11px] leading-relaxed text-muted">
                {readingsLine(t)}
              </div>
            </>
          )
          return (
            <div key={`${t.ts}-${i}`} className="flex gap-3 items-baseline">
              <span className="w-11 shrink-0 font-mono text-[11px] text-faint">
                {hhmm(t.ts)}
              </span>
              {seg.rows.length > 1 ? (
                <details className="min-w-0 group">
                  <summary className="cursor-pointer list-none [&::-webkit-details-marker]:hidden">
                    {head}
                  </summary>
                  <div className="mt-1.5 space-y-1 border-l border-hairline pl-3">
                    {seg.rows.map((r) => (
                      <div
                        key={r.ts}
                        className="flex gap-2 items-baseline font-mono text-[11px]"
                      >
                        <span className="w-11 shrink-0 text-faint">
                          {hhmm(r.ts)}
                        </span>
                        <span className="text-muted">
                          {readingsLine(r) || r.state.replace(/_/g, ' ')}
                        </span>
                      </div>
                    ))}
                  </div>
                </details>
              ) : (
                <div className="min-w-0">{head}</div>
              )}
            </div>
          )
        })}
      </div>

      {tape?.eval?.evidence && tape.eval.evidence.length > 0 && (
        <div className="pt-3 mt-3 border-t border-hairline/60 space-y-0.5">
          {tape.eval.evidence.slice(0, 6).map((e, i) => (
            <p key={i} className="text-[11px] leading-relaxed text-muted">
              · {e}
            </p>
          ))}
        </div>
      )}
    </section>
  )
}
