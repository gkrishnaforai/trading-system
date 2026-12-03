import Link from 'next/link'
import { BASE } from '@/lib/api'
import { LogoMark } from '@/components/logo'

type Featured = {
  symbol: string
  name: string | null
  sector: string | null
  score: number | null
  verdict: string | null
  trend: string | null
  score_delta: number | null
  period_end: string | null
}

async function featuredCompanies(): Promise<Featured[]> {
  try {
    const res = await fetch(`${BASE}/api/v1/board/public/featured-health`,
      { next: { revalidate: 300 }, signal: AbortSignal.timeout(8_000) })
    if (!res.ok) return []
    return (await res.json()).featured ?? []
  } catch {
    return []
  }
}

const TONE = (score: number | null) =>
  score == null ? 'text-neutral'
    : score >= 70 ? 'text-aggressive'
      : score >= 45 ? 'text-caution'
        : 'text-defensive'

const BAND = (score: number | null) =>
  score == null ? 'Awaiting data'
    : score >= 80 ? 'Strong'
      : score >= 70 ? 'Healthy'
        : score >= 45 ? 'Watch'
          : 'Fragile'

function ScoreRing({ score, size = 46 }:
    { score: number | null; size?: number }) {
  const r = (size - 9) / 2
  const c = 2 * Math.PI * r
  const frac = Math.max(0, Math.min(1, (score ?? 0) / 100))
  const stroke = score == null ? '#E6E3DC'
    : score >= 70 ? '#15803D' : score >= 45 ? '#A16207' : '#B91C1C'
  return (
    <span className="relative inline-flex items-center justify-center"
      style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r}
          stroke="#E6E3DC" strokeWidth="4" fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r}
          stroke={stroke} strokeWidth="4" fill="none"
          strokeLinecap="round"
          strokeDasharray={`${frac * c} ${c}`} />
      </svg>
      <span className={`absolute font-mono text-[13px] font-semibold ${TONE(score)}`}>
        {score ?? '—'}
      </span>
    </span>
  )
}

function Delta({ v }: { v: number | null }) {
  if (v == null) return <span className="font-mono text-[11px] text-faint">·</span>
  const up = v > 0
  return (
    <span className={`font-mono text-[11px] ${up ? 'text-aggressive' : v < 0 ? 'text-defensive' : 'text-neutral'}`}>
      {up ? '▲' : v < 0 ? '▼' : '—'} {up ? '+' : ''}{v}
    </span>
  )
}

const CHIPS = [
  'Find the next generation of AI infrastructure leaders…',
  'Watch my portfolio for deteriorating fundamentals…',
  'Alert me when quality names hit attractive valuations…',
]

const TEMPLATES = [
  {
    id: 'future-leaders',
    n: 'I',
    t: 'Future Leaders',
    d: 'Identify emerging companies and accelerating industries — before the consensus narrative catches up.',
    cta: 'Find the next leaders →',
  },
  {
    id: 'portfolio-guardian',
    n: 'II',
    t: 'Portfolio Guardian',
    d: 'Monitor your holdings for fundamental deterioration, valuation risk and changing market conditions.',
    cta: 'Guard my book →',
  },
  {
    id: 'opportunity-radar',
    n: 'III',
    t: 'Opportunity Radar',
    d: 'Find attractive entry points using business quality, valuation and technical confirmation.',
    cta: 'Scan for entries →',
  },
]

const STEPS = [
  {
    n: '01', t: 'Define',
    d: 'Describe what you want to understand — companies, themes, signals, a whole book. In your words, not our dropdowns.',
  },
  {
    n: '02', t: 'Customize',
    d: 'Your rules become the desk\'s standing orders — which legs matter, what counts as a change, what reaches you.',
  },
  {
    n: '03', t: 'Monitor',
    d: 'The desk watches continuously — filings, fundamentals, tape — and surfaces only what your rules say matters.',
  },
]

const INFRA = [
  {
    n: '01',
    t: 'Filed data, not scraped opinions',
    d: 'Every number traces to a canonical SEC statement — income, balance, cash flow — resolved straight from EDGAR. Auditable to the filing.',
  },
  {
    n: '02',
    t: 'Signals that journal themselves',
    d: 'Scores, gaps and session drift land in a ledger before they\'re read — so what the desk believed, and when, is always checkable.',
  },
  {
    n: '03',
    t: 'Your rules, evaluated nightly',
    d: 'Health legs, obligations, gap behavior and drift get scored on a schedule — the infrastructure runs whether you\'re watching or not.',
  },
  {
    n: '04',
    t: 'Proof, not promises',
    d: 'The featured board below runs on the same engine that would power your custom build — real filings, real scores, right now.',
  },
]

export async function Landing() {
  const featured = await featuredCompanies()
  const scored = featured.filter((f) => f.score != null)
  const live = scored.length
  const avg = live
    ? Math.round(scored.reduce((a, f) => a + (f.score ?? 0), 0) / live)
    : null

  return (
    <main className="bg-canvas">
      {/* ── hero ─────────────────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 pt-16 pb-14 sm:pt-24">
        <div className="grid gap-10 lg:grid-cols-[1.15fr_0.85fr] lg:items-center">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-hairline bg-elevated px-3 py-1">
              <span className="h-1.5 w-1.5 rounded-full bg-aggressive" />
              <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                Intelligence, built around you
              </span>
            </div>
            <h1 className="pt-5 font-semibold text-ink"
              style={{ fontSize: 'clamp(2.1rem,5vw,3.4rem)', lineHeight: 1.04, letterSpacing: '-0.03em' }}>
              Your strategy is unique.<br />
              <span className="text-accent">Your intelligence should be too.</span>
            </h1>
            <p className="max-w-md pt-5 text-[15px] leading-relaxed text-muted">
              Build personalized investment intelligence. Define what
              matters, track what changes, and get insights designed
              around your decisions — not someone else's screener.
            </p>

            {/* the ask — plain GET form, no JS needed */}
            <form action="/customize" method="get" className="pt-7">
              <div className="flex items-center gap-2 rounded-xl border border-hairline bg-card px-4 py-3 transition-colors focus-within:border-accent/50">
                <input name="prompt" type="text"
                  placeholder="What do you want to understand?"
                  className="w-full bg-transparent text-[13.5px] text-ink placeholder:text-faint focus:outline-none" />
                <button type="submit"
                  className="shrink-0 rounded-lg bg-accent px-3.5 py-2 text-[12.5px] font-semibold text-white transition-colors hover:bg-accent/90">
                  Build it →
                </button>
              </div>
              <div className="flex flex-wrap gap-2 pt-3">
                {CHIPS.map((c) => (
                  <button key={c} type="submit" name="prompt" value={c}
                    className="rounded-full border border-hairline bg-elevated px-3 py-1.5 text-[11.5px] text-muted transition-colors hover:border-accent/50 hover:text-ink">
                    {c}
                  </button>
                ))}
              </div>
            </form>

            <p className="pt-5 text-[12px] text-faint">
              Your investment intelligence.{' '}
              <span className="text-ink">Your rules.</span> ·{' '}
              <Link href="/signup" className="text-accent hover:underline underline-offset-2">
                create a free account
              </Link>{' '}
              or{' '}
              <Link href="/login" className="hover:text-ink underline underline-offset-2">
                sign in
              </Link>
            </p>
          </div>

          {/* live desk card — the engine, running now, not an illustration */}
          <div className="rounded-2xl border border-hairline bg-elevated p-5">
            <div className="flex items-center justify-between">
              <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                The engine, live — latest filed quarter
              </div>
              <LogoMark size={16} className="text-ink" />
            </div>
            <div className="mt-4 space-y-2.5">
              {featured.slice(0, 4).map((f) => (
                <div key={f.symbol}
                  className="flex items-center justify-between rounded-lg border border-hairline bg-card px-3.5 py-2.5">
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-[13px] font-semibold text-ink">{f.symbol}</span>
                    <span className="hidden text-[12px] text-faint sm:inline">{f.name ?? ''}</span>
                  </div>
                  <div className="flex items-center gap-2.5">
                    <Delta v={f.score_delta} />
                    <span className={`font-mono text-[14px] font-semibold ${TONE(f.score)}`}>
                      {f.score ?? '—'}
                    </span>
                  </div>
                </div>
              ))}
            </div>
            <div className="mt-4 flex items-center justify-between border-t border-hairline pt-3">
              <span className="text-[11.5px] text-faint">
                {live ? `${live} of ${featured.length} scored` : 'waiting on data'}
                {avg != null && <> · avg <span className="font-mono text-ink">{avg}</span></>}
              </span>
              <span className="font-mono text-[10.5px] uppercase tracking-wider text-faint">
                SEC filings → scores
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* ── build your own intelligence ──────────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto max-w-5xl px-5 py-14">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Build your own intelligence
          </div>
          <h2 className="pt-3 text-xl font-semibold tracking-tight text-ink sm:text-2xl">
            Not another stock screener.
            <span className="text-accent"> A research system built around your rules.</span>
          </h2>
          <div className="grid gap-8 pt-10 sm:grid-cols-3">
            {STEPS.map((s) => (
              <div key={s.n} className="border-t border-hairline pt-5">
                <div className="font-mono text-[12px] text-accent">{s.n}</div>
                <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">{s.t}</div>
                <p className="pt-1.5 text-[13px] leading-relaxed text-muted">{s.d}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── showcase templates ───────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="flex items-end justify-between pb-8">
          <div>
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              Start from a proven shape
            </div>
            <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
              Three systems. Then make it yours.
            </h2>
          </div>
          <div className="hidden text-[12px] text-faint sm:block">
            Every template customizes end to end
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          {TEMPLATES.map((t) => (
            <div key={t.id}
              className="flex flex-col rounded-xl border border-hairline bg-card p-5 transition-colors hover:border-accent/40">
              <div className="font-mono text-[11px] text-accent">{t.n}</div>
              <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">{t.t}</div>
              <p className="grow pt-2 text-[13px] leading-relaxed text-muted">{t.d}</p>
              <Link href={`/customize?template=${t.id}`}
                className="pt-4 text-[12.5px] font-semibold text-accent hover:underline underline-offset-2">
                {t.cta}
              </Link>
            </div>
          ))}
        </div>
        <div className="pt-4 text-center">
          <Link href="/customize?template=custom"
            className="text-[12.5px] text-muted underline underline-offset-2 hover:text-ink">
            or describe something entirely your own →
          </Link>
        </div>
      </section>

      {/* ── proof — the engine already runs ──────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto max-w-5xl px-5 py-12">
          <div className="flex items-end justify-between pb-6">
            <div>
              <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                Proof, not promises
              </div>
              <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
                The intelligence engine is already running
              </h2>
            </div>
            <div className="hidden text-[12px] text-faint sm:block">
              SEC EDGAR → canonical statements → scored legs
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {featured.map((f) => (
              <Link key={f.symbol} href={`/equity?sym=${f.symbol}`}
                className="group rounded-xl border border-hairline bg-card p-4 transition-colors hover:border-accent/50">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="font-mono text-[14px] font-semibold text-ink">{f.symbol}</div>
                    <div className="pt-0.5 text-[11.5px] text-faint">{f.name ?? ''}</div>
                  </div>
                  <ScoreRing score={f.score} />
                </div>
                <div className="flex items-center justify-between pt-3">
                  <span className={`text-[11.5px] font-medium ${TONE(f.score)}`}>
                    {BAND(f.score)}
                  </span>
                  <Delta v={f.score_delta} />
                </div>
                <div className="flex items-center justify-between pt-2 text-[11px] text-faint">
                  <span>{f.sector ?? ''}</span>
                  <span className="text-accent opacity-0 transition-opacity group-hover:opacity-100">
                    Open research →
                  </span>
                </div>
              </Link>
            ))}
            <Link href="/signup"
              className="flex flex-col items-center justify-center rounded-xl border border-dashed border-hairline bg-elevated/60 p-4 text-center transition-colors hover:border-accent/50">
              <span className="font-mono text-[22px] text-faint">+</span>
              <span className="pt-1 text-[12px] font-medium text-muted">Your names here</span>
              <span className="pt-0.5 text-[11px] text-faint">free account</span>
            </Link>
          </div>
        </div>
      </section>

      {/* ── the infrastructure ───────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          The infrastructure behind your rules
        </div>
        <div className="grid gap-x-8 gap-y-8 pt-6 sm:grid-cols-2">
          {INFRA.map((c) => (
            <div key={c.n} className="border-t border-hairline pt-4">
              <div className="font-mono text-[11px] text-accent">{c.n}</div>
              <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">{c.t}</div>
              <p className="pt-1.5 text-[13px] leading-relaxed text-muted">{c.d}</p>
            </div>
          ))}
        </div>
        <p className="pt-10 text-center text-[13px] italic text-muted">
          "You own your investment rules.{' '}
          <span className="text-ink not-italic font-medium">
            EquityZoom owns the intelligence infrastructure that makes them work.
          </span>"
        </p>
      </section>

      {/* ── CTA ──────────────────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 pb-16">
        <div className="rounded-2xl border border-hairline bg-card px-6 py-10 text-center sm:px-12">
          <h2 className="font-semibold tracking-tight text-ink"
            style={{ fontSize: 'clamp(1.5rem,3vw,2rem)', lineHeight: 1.1 }}>
            Stop adapting to your tools.
            <span className="text-accent"> Make your tools adapt to you.</span>
          </h2>
          <p className="mx-auto max-w-md pt-3 text-[13.5px] leading-relaxed text-muted">
            Describe the intelligence you need — a simple alert, an
            industry research engine, or a full portfolio monitor.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-6">
            <Link href="/customize"
              className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
              Request your intelligence →
            </Link>
            <Link href="/signup"
              className="rounded-xl border border-hairline bg-card px-6 py-3 text-[13.5px] font-semibold text-ink transition-colors hover:border-ink/30">
              Create free account
            </Link>
          </div>
          <p className="pt-5 text-[11px] text-faint">
            Research tooling, not investment advice. ·{' '}
            <Link href="/terms" className="underline underline-offset-2 hover:text-ink">Terms</Link>
          </p>
        </div>
      </section>

      {/* ── footer ───────────────────────────────────────────── */}
      <footer className="border-t border-hairline">
        <div className="mx-auto flex max-w-5xl flex-col items-start justify-between gap-3 px-5 py-6 sm:flex-row sm:items-center">
          <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-faint">
            EquityZoom — your investment intelligence. Your rules.
          </span>
          <div className="flex items-center gap-5 text-[11.5px] text-faint">
            <Link href="/customize" className="hover:text-ink">Customize</Link>
            <Link href="/terms" className="hover:text-ink">Terms</Link>
            <Link href="/login" className="hover:text-ink">Sign in</Link>
            <Link href="/signup" className="hover:text-ink">Get started</Link>
          </div>
        </div>
      </footer>
    </main>
  )
}
