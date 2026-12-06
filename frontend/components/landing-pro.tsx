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

const SEGMENTS = [
  {
    who: 'Fund managers & portfolio managers',
    need: 'Differentiated research, company monitoring, sector intelligence and portfolio risk signals.',
    gets: 'A custom research engine built around your investment philosophy, your book and your sector exposures.',
  },
  {
    who: 'RIAs & wealth advisors',
    need: 'Consistent, explainable research and monitoring across many client portfolios.',
    gets: 'Portfolio monitoring, company-health alerts, investment research and client-ready reports — same standard, every account.',
  },
  {
    who: 'Independent analysts & sophisticated investors',
    need: 'Research models, signals and data combinations existing platforms don\'t offer.',
    gets: 'Personalized screening, industry intelligence, custom scoring and automated research workflows.',
  },
]

const BUILDS = [
  {
    k: 'CUSTOM RESEARCH ENGINE',
    t: 'Build your own investment research model',
    q: '"I want to identify companies with accelerating earnings, improving cash flow, increasing market share and attractive 2028 valuations."',
    a: 'A configurable research workflow with transparent criteria, scoring and evidence — your model, operating continuously.',
  },
  {
    k: 'PORTFOLIO INTELLIGENCE',
    t: 'Monitor what matters across your portfolios',
    q: '"Alert me when the fundamentals of a portfolio company deteriorate, when valuation becomes excessive or when a thesis changes."',
    a: 'Continuous company monitoring that delivers evidence-backed alerts — not price noise.',
  },
  {
    k: 'INDUSTRY INTELLIGENCE',
    t: 'See where capital and demand are moving',
    q: '"Track AI inference, semiconductors, power infrastructure and robotics. Identify companies gaining or losing competitive advantage."',
    a: 'Industry developments connected to individual company economics — theme to ticker, with the filings attached.',
  },
  {
    k: 'CUSTOM REPORTING',
    t: 'Research delivered in your preferred format',
    q: '"Generate a weekly portfolio risk report and a monthly industry outlook using my own investment criteria."',
    a: 'Consistent recurring reports with traceable sources and assumptions — client-ready when you need them to be.',
  },
  {
    k: 'AGENTIC RESEARCH CREWS',
    t: 'A research desk that runs itself — and shows its work',
    q: '"Every week, deep-dive the names where my thesis is at risk — filings, insider activity, earnings quality — and flag what changed."',
    a: 'Multi-agent crews that research, verify and draft on your cadence — every claim re-checked against source data before anything reaches you.',
  },
]

const WORKSPACE = [
  ['My Investment Models', 'custom screening and scoring'],
  ['Portfolio Intelligence', 'holdings and exposure monitoring'],
  ['Company Research', 'financial health, filings and forecasts'],
  ['Industry Intelligence', 'themes, competitors and demand'],
  ['Alerts & Events', 'thesis changes and material developments'],
  ['Research Reports', 'recurring and custom reports'],
  ['Agent Crews', 'research pipelines that verify before they publish'],
  ['Your Models, Your Keys', 'BYOK — your provider account, your spend'],
  ['Team Workspace', 'shared research and permissions'],
]

const AGENT_DESK = [
  {
    n: '01', role: 'Researcher',
    d: 'Pulls SEC filings, canonical metrics and insider activity into an evidence packet. No narrative yet — just sourced numbers.',
  },
  {
    n: '02', role: 'Analyst',
    d: 'Builds the bull and bear case from the packet — claims tagged to the metric and period they came from.',
  },
  {
    n: '03', role: 'Validator',
    d: 'Independently re-pulls every number the draft claims. Each claim gets a verdict: VERIFIED, CONTRADICTED or UNVERIFIABLE.',
  },
  {
    n: '04', role: 'Writer',
    d: 'Drafts only what the gate lets through. REJECTED means no post exists — that rule lives in the engine, not in a prompt.',
  },
]

const PROPOSAL_STEPS = [
  { n: '01', t: 'Describe the requirement', d: 'A custom small-cap growth engine. An earnings-deterioration monitor. An AI-infrastructure competitive map. In your words.' },
  { n: '02', t: 'We propose the build', d: 'Deliverables, coverage, cadence and a recurring price — a concrete scope, not a sales call.' },
  { n: '03', t: 'You approve the scope', d: 'Nothing gets built until you sign off on what it watches, what it computes and what it costs.' },
]

export async function LandingPro() {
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
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-2 rounded-full border border-hairline bg-elevated px-3 py-1">
                <span className="h-1.5 w-1.5 rounded-full bg-aggressive" />
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                  Built for investment professionals
                </span>
              </div>
              <div className="inline-flex items-center gap-2 rounded-full border border-hairline bg-elevated px-3 py-1">
                <span className="h-1.5 w-1.5 rounded-full bg-accent" />
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                  Now with agentic research crews
                </span>
              </div>
              <div className="inline-flex items-center gap-2 rounded-full border border-accent/40 bg-elevated px-3 py-1">
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-accent">
                  Private beta
                </span>
              </div>
            </div>
            <h1 className="pt-5 font-semibold text-ink"
              style={{ fontSize: 'clamp(2rem,4.6vw,3.1rem)', lineHeight: 1.05, letterSpacing: '-0.03em' }}>
              Your investment process.<br />
              Your intelligence.<br />
              <span className="text-accent">Your edge.</span>
            </h1>
            <p className="max-w-md pt-5 text-[15px] leading-relaxed text-muted">
              Customized investment research, portfolio intelligence and
              industry monitoring — built around the way professionals
              invest. Customized research infrastructure, not another
              stock screener.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-7">
              <Link href="/pro"
                className="rounded-xl bg-accent px-5 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
                Explore Professional Solutions →
              </Link>
              <Link href="/customize"
                className="rounded-xl border border-hairline bg-card px-5 py-3 text-[13.5px] font-semibold text-ink transition-colors hover:border-ink/30">
                Build Your Own Intelligence →
              </Link>
            </div>
            <p className="pt-4 text-[12px] text-faint">
              Research infrastructure, not investment advice.{' '}
              <Link href="/login" className="hover:text-ink underline underline-offset-2">
                Sign in
              </Link>
            </p>
          </div>

          {/* live engine card — running now, not an illustration */}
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

          {/* TODO(agent-promo): swap this static ledger for a real
              prod crew run once a good thesis run exists — pull via a
              public run-trace endpoint rather than staging text. */}
          <div className="mt-3 rounded-2xl border border-hairline bg-card p-5">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              Crew validator — real output
            </div>
            <div className="mt-3 space-y-1.5 font-mono text-[11.5px]">
              <div className="flex items-baseline justify-between gap-3">
                <span className="truncate text-muted">CLAIM revenue +114.7% YoY</span>
                <span className="text-aggressive">VERIFIED</span>
              </div>
              <div className="flex items-baseline justify-between gap-3">
                <span className="truncate text-muted">CLAIM GAAP margin 26.7%</span>
                <span className="text-defensive">CONTRADICTED</span>
              </div>
              <div className="flex items-baseline justify-between gap-3">
                <span className="truncate text-muted">CLAIM Form 144 = insider sale</span>
                <span className="text-defensive">CONTRADICTED</span>
              </div>
              <div className="mt-1.5 flex items-baseline justify-between gap-3 border-t border-hairline pt-1.5">
                <span className="text-faint">DECISION</span>
                <span className="font-semibold text-defensive">REJECTED — publish blocked</span>
              </div>
            </div>
            <p className="mt-2.5 text-[10.5px] leading-relaxed text-faint">
              A deliberately corrupted draft, fed to our own benchmark —
              the validator re-pulled the numbers, caught the
              contradictions and blocked publication. The gate is code,
              not a suggestion.
            </p>
          </div>
        </div>
      </section>

      {/* ── two entry points ─────────────────────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto grid max-w-5xl gap-4 px-5 py-10 sm:grid-cols-2">
          <Link href="/pro"
            className="group rounded-2xl border border-hairline bg-card p-6 transition-colors hover:border-accent/50">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              For investment professionals
            </div>
            <div className="pt-3 text-[16px] font-semibold tracking-tight text-ink">
              Fund managers, RIAs, portfolio managers and research teams.
            </div>
            <p className="pt-2 text-[13px] leading-relaxed text-muted">
              Research engines, portfolio monitoring and industry
              intelligence scoped to your process — proposal-based,
              built to your spec.
            </p>
            <span className="mt-4 inline-block text-[13px] font-semibold text-accent">
              Explore Professional Solutions →
            </span>
          </Link>
          <Link href="/customize"
            className="group rounded-2xl border border-hairline bg-card p-6 transition-colors hover:border-accent/50">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              For individual investors
            </div>
            <div className="pt-3 text-[16px] font-semibold tracking-tight text-ink">
              Build your own investment research and monitoring tools.
            </div>
            <p className="pt-2 text-[13px] leading-relaxed text-muted">
              Start from a proven template — or describe exactly what
              you want the desk to watch for you.
            </p>
            <span className="mt-4 inline-block text-[13px] font-semibold text-accent">
              Build Your Investment Intelligence →
            </span>
          </Link>
        </div>
      </section>

      {/* ── three segments ───────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          Who this is built for
        </div>
        <div className="grid gap-x-8 gap-y-8 pt-6 sm:grid-cols-3">
          {SEGMENTS.map((s) => (
            <div key={s.who} className="border-t border-hairline pt-4">
              <div className="text-[14px] font-semibold tracking-tight text-ink">{s.who}</div>
              <p className="pt-2 text-[12.5px] leading-relaxed text-muted">
                <span className="text-faint">The problem — </span>{s.need}
              </p>
              <p className="pt-2 text-[12.5px] leading-relaxed text-muted">
                <span className="text-accent font-medium">What you build — </span>{s.gets}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* ── what professionals build ─────────────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto max-w-5xl px-5 py-14">
          <div className="flex items-end justify-between pb-8">
            <div>
              <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                What professionals build here
              </div>
              <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
                Not a feature list — your workflow, running
              </h2>
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {BUILDS.map((b) => (
              <div key={b.k}
                className="rounded-xl border border-hairline bg-card p-5">
                <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-accent">
                  {b.k}
                </div>
                <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">
                  {b.t}
                </div>
                <p className="pt-2.5 text-[12.5px] italic leading-relaxed text-muted">
                  {b.q}
                </p>
                <p className="pt-2.5 text-[12.5px] leading-relaxed text-muted">
                  {b.a}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── the agentic desk ─────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          The agentic research desk
        </div>
        <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
          Agents that can't publish what they can't verify
        </h2>
        <p className="max-w-2xl pt-3 text-[13.5px] leading-relaxed text-muted">
          Every research crew runs four roles in sequence — each one
          journalised, so you can read the run the way you'd read a
          junior analyst's work papers. Verification is a step in the
          pipeline, not a disclaimer at the bottom.
        </p>
        <div className="grid gap-8 pt-8 sm:grid-cols-4">
          {AGENT_DESK.map((s) => (
            <div key={s.n} className="border-t border-hairline pt-4">
              <div className="font-mono text-[12px] text-accent">{s.n}</div>
              <div className="pt-1.5 text-[14.5px] font-semibold tracking-tight text-ink">
                {s.role}
              </div>
              <p className="pt-1.5 text-[12px] leading-relaxed text-muted">{s.d}</p>
            </div>
          ))}
        </div>
        <p className="pt-6 text-[12.5px] text-faint">
          The validator runs on its own pass through the data — it
          never takes the draft's word for a number.{' '}
          <Link href="/agents" className="text-accent hover:underline underline-offset-2">
            See a live research run →
          </Link>
        </p>
      </section>

      {/* ── professional workspace preview ───────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          The professional workspace
        </div>
        <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
          More than a login and a chatbot
        </h2>
        <div className="grid grid-cols-2 gap-3 pt-7 sm:grid-cols-3 lg:grid-cols-4">
          {WORKSPACE.map(([t, d]) => (
            <div key={t}
              className="rounded-xl border border-hairline bg-card p-4">
              <div className="text-[13px] font-semibold text-ink">{t}</div>
              <div className="pt-1 text-[11.5px] text-faint">{d}</div>
            </div>
          ))}
          <div className="flex items-center justify-center rounded-xl border border-dashed border-hairline bg-elevated/60 p-4 text-center">
            <span className="text-[11.5px] text-muted">
              Teams, permissions, audit history, exports & API — scoped
              to your firm
            </span>
          </div>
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
              <Link key={f.symbol} href={`/explore?sym=${f.symbol}`}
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
              <span className="pt-1 text-[12px] font-medium text-muted">Your coverage here</span>
              <span className="pt-0.5 text-[11px] text-faint">free account</span>
            </Link>
          </div>
        </div>
      </section>

      {/* ── the proposal model ───────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          Request a Custom Intelligence Solution
        </div>
        <h2 className="pt-2 max-w-xl text-xl font-semibold tracking-tight text-ink">
          Describe the requirement. We propose the build.
          You approve the scope.
        </h2>
        <div className="grid gap-8 pt-8 sm:grid-cols-3">
          {PROPOSAL_STEPS.map((s) => (
            <div key={s.n} className="border-t border-hairline pt-4">
              <div className="font-mono text-[12px] text-accent">{s.n}</div>
              <div className="pt-2 text-[14.5px] font-semibold tracking-tight text-ink">{s.t}</div>
              <p className="pt-1.5 text-[12.5px] leading-relaxed text-muted">{s.d}</p>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3 pt-9">
          <Link href="/customize?segment=professional"
            className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
            Request a Custom Solution →
          </Link>
          <span className="text-[12px] text-faint">
            Scoped to seats, coverage universe, cadence and data rights —
            priced in the proposal, not on a pricing page.
          </span>
        </div>
      </section>

      {/* ── CTA ──────────────────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 pb-16">
        <div className="rounded-2xl border border-hairline bg-card px-6 py-10 text-center sm:px-12">
          <h2 className="font-semibold tracking-tight text-ink"
            style={{ fontSize: 'clamp(1.5rem,3vw,2rem)', lineHeight: 1.1 }}>
            Other platforms give investors tools.
            <span className="text-accent"> EquityZoom lets you build the intelligence you actually need.</span>
          </h2>
          <p className="mx-auto max-w-lg pt-3 text-[13.5px] leading-relaxed text-muted">
            Your investment process deserves its own intelligence
            platform. Research your way. Monitor your way.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-6">
            <Link href="/pro"
              className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
              Explore Professional Solutions →
            </Link>
            <Link href="/customize"
              className="rounded-xl border border-hairline bg-card px-6 py-3 text-[13.5px] font-semibold text-ink transition-colors hover:border-ink/30">
              Build Your Own Intelligence
            </Link>
          </div>
          <p className="pt-5 text-[11px] text-faint">
            Research infrastructure, not investment advice. Facts,
            forecasts and interpretations are labeled distinctly. ·{' '}
            <Link href="/terms" className="underline underline-offset-2 hover:text-ink">Terms</Link>
          </p>
        </div>
      </section>

      {/* ── footer ───────────────────────────────────────────── */}
      <footer className="border-t border-hairline">
        <div className="mx-auto flex max-w-5xl flex-col items-start justify-between gap-3 px-5 py-6 sm:flex-row sm:items-center">
          <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-faint">
            EquityZoom — investment intelligence, built around your process
          </span>
          <div className="flex items-center gap-5 text-[11.5px] text-faint">
            <Link href="/pro" className="hover:text-ink">Professionals</Link>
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
