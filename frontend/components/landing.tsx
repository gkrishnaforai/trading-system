import Link from 'next/link'
import { BASE } from '@/lib/api'
import { LogoMark } from '@/components/logo'

/** Individual-investor landing ("Studio" — dark hero, proof-first).
    The professionals version lives in landing-pro.tsx — it ships
    again when /pro is enabled. */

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

/* ── shared content ─────────────────────────────────────────── */

const BUILDS = [
  {
    k: 'YOUR OWN RESEARCH',
    t: 'A screener that thinks like you do',
    q: '"Show me companies with accelerating earnings, improving cash flow and a valuation that still makes sense in 2028."',
    a: 'Describe it in your words — it becomes a running screen with transparent criteria, scoring and evidence.',
  },
  {
    k: 'PORTFOLIO WATCH',
    t: 'Know the moment your thesis breaks',
    q: '"Tell me when a company I own starts deteriorating — fundamentals, valuation, or the story itself."',
    a: 'Your book is monitored continuously and you get evidence-backed alerts — not price noise.',
  },
  {
    k: 'INDUSTRY PULSE',
    t: 'Follow the themes you actually care about',
    q: '"Track AI infrastructure, semis and robotics — and show me who\'s gaining or losing ground."',
    a: 'Industry developments connected to company economics — theme to ticker, filings attached.',
  },
  {
    k: 'WEEKLY BRIEFING',
    t: 'Research that arrives on your schedule',
    q: '"Every Monday, summarize what changed across my holdings and watchlist — with the receipts."',
    a: 'Recurring reports with traceable sources and assumptions — every number links back to a filing.',
  },
  {
    k: 'RESEARCH CREWS',
    t: 'A desk of agents that shows its work',
    q: '"Each week, deep-dive the names where my thesis is at risk — filings, insiders, earnings quality."',
    a: 'Multi-agent crews research, verify and draft on your cadence — every claim re-checked before it reaches you.',
  },
]

const AGENT_DESK = [
  {
    n: '01', role: 'Researcher',
    d: 'Pulls SEC filings, canonical metrics and insider activity into an evidence packet. Just sourced numbers.',
  },
  {
    n: '02', role: 'Analyst',
    d: 'Builds the bull and bear case — every claim tagged to the metric and period it came from.',
  },
  {
    n: '03', role: 'Validator',
    d: 'Independently re-pulls every number. Each claim gets a verdict: VERIFIED, CONTRADICTED or UNVERIFIABLE.',
  },
  {
    n: '04', role: 'Writer',
    d: 'Drafts only what the gate lets through. Verification lives in the engine, not in a prompt.',
  },
]

const HOW_IT_WORKS = [
  { n: '01', t: 'Describe what you want watched', d: 'A small-cap growth screen. An earnings-deterioration alert on your book. An AI-infrastructure theme tracker. In your words.' },
  { n: '02', t: 'It becomes a running monitor', d: 'Your requirements turn into concrete criteria, coverage and a cadence — a build you approve before it runs.' },
  { n: '03', t: 'Evidence lands in your inbox', d: 'Scores, alerts and briefs arrive on schedule — every claim traceable back to the filing it came from.' },
]

const DESK_TILES = [
  ['Health Scores', 'company fundamentals, scored and explained'],
  ['Book Monitor', 'your positions, watched continuously'],
  ['Earnings Watch', 'the prints that move your names'],
  ['Industry Pulse', 'themes and competitors'],
  ['Alerts', 'thesis changes, not price noise'],
  ['Weekly Briefs', 'recurring research on your cadence'],
  ['Research Crews', 'agents that verify before they publish'],
  ['Your Keys', 'BYOK — your provider account, your spend'],
]

function FeaturedGrid({ featured }: { featured: Featured[] }) {
  return (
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
        <span className="pt-1 text-[12px] font-medium text-muted">Your names here</span>
        <span className="pt-0.5 text-[11px] text-faint">free account</span>
      </Link>
    </div>
  )
}

function LiveCard({ featured, dark = false }:
    { featured: Featured[]; dark?: boolean }) {
  const scored = featured.filter((f) => f.score != null)
  const live = scored.length
  const avg = live
    ? Math.round(scored.reduce((a, f) => a + (f.score ?? 0), 0) / live)
    : null
  const shell = dark
    ? 'rounded-2xl border border-white/15 bg-white/5 p-5'
    : 'rounded-2xl border border-hairline bg-elevated p-5'
  const rowCls = dark
    ? 'flex items-center justify-between rounded-lg border border-white/10 bg-white/5 px-3.5 py-2.5'
    : 'flex items-center justify-between rounded-lg border border-hairline bg-card px-3.5 py-2.5'
  const nameCls = dark ? 'text-white/50' : 'text-faint'
  return (
    <div className={shell}>
      <div className="flex items-center justify-between">
        <div className={`font-mono text-[10.5px] uppercase tracking-[0.18em] ${nameCls}`}>
          Live now — latest filed quarter
        </div>
        <LogoMark size={16} className={dark ? 'text-white' : 'text-ink'} />
      </div>
      <div className="mt-4 space-y-2.5">
        {featured.slice(0, 4).map((f) => (
          <div key={f.symbol} className={rowCls}>
            <div className="flex items-center gap-3">
              <span className={`font-mono text-[13px] font-semibold ${dark ? 'text-white' : 'text-ink'}`}>
                {f.symbol}
              </span>
              <span className={`hidden text-[12px] sm:inline ${nameCls}`}>
                {f.name ?? ''}
              </span>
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
      <div className={`mt-4 flex items-center justify-between border-t pt-3 ${dark ? 'border-white/10' : 'border-hairline'}`}>
        <span className={`text-[11.5px] ${nameCls}`}>
          {live ? `${live} of ${featured.length} scored` : 'waiting on data'}
          {avg != null && <> · avg <span className={`font-mono ${dark ? 'text-white' : 'text-ink'}`}>{avg}</span></>}
        </span>
        <span className={`font-mono text-[10.5px] uppercase tracking-wider ${nameCls}`}>
          SEC filings → scores
        </span>
      </div>
    </div>
  )
}

function ValidatorCard() {
  return (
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
  )
}

function BuildsSection() {
  return (
    <section className="border-y border-hairline bg-elevated/50">
      <div className="mx-auto max-w-5xl px-5 py-14">
        <div className="pb-8">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Build your own intelligence
          </div>
          <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
            Describe it once — it runs for you continuously
          </h2>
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
  )
}

function DeskSection() {
  return (
    <section className="mx-auto max-w-5xl px-5 py-14">
      <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
        Your desk
      </div>
      <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
        Everything a research desk does — in one place
      </h2>
      <div className="grid grid-cols-2 gap-3 pt-7 sm:grid-cols-3 lg:grid-cols-4">
        {DESK_TILES.map(([t, d]) => (
          <div key={t}
            className="rounded-xl border border-hairline bg-card p-4">
            <div className="text-[13px] font-semibold text-ink">{t}</div>
            <div className="pt-1 text-[11.5px] text-faint">{d}</div>
          </div>
        ))}
      </div>
    </section>
  )
}

function AgentsSection() {
  return (
    <section className="mx-auto max-w-5xl px-5 py-14">
      <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
        The research crew
      </div>
      <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
        Agents that can't publish what they can't verify
      </h2>
      <p className="max-w-2xl pt-3 text-[13.5px] leading-relaxed text-muted">
        Every research run moves through four roles in sequence — each
        one journalised, so you can read the work the way you'd review
        an analyst's notes. Verification is a step in the pipeline,
        not a disclaimer at the bottom.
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
        The validator runs its own pass through the data — it never
        takes the draft's word for a number.{' '}
        <Link href="/agents" className="text-accent hover:underline underline-offset-2">
          See a live research run →
        </Link>
      </p>
    </section>
  )
}

function ProofSection({ featured }: { featured: Featured[] }) {
  return (
    <section className="border-y border-hairline bg-elevated/50">
      <div className="mx-auto max-w-5xl px-5 py-12">
        <div className="flex items-end justify-between pb-6">
          <div>
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              Proof, not promises
            </div>
            <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
              The engine is already scoring companies
            </h2>
          </div>
          <div className="hidden text-[12px] text-faint sm:block">
            SEC EDGAR → canonical statements → scored legs
          </div>
        </div>
        <FeaturedGrid featured={featured} />
      </div>
    </section>
  )
}

function HowSection() {
  return (
    <section className="mx-auto max-w-5xl px-5 py-14">
      <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
        How it works
      </div>
      <h2 className="pt-2 max-w-xl text-xl font-semibold tracking-tight text-ink">
        Three steps from "I wish I could watch for that" to watching it
      </h2>
      <div className="grid gap-8 pt-8 sm:grid-cols-3">
        {HOW_IT_WORKS.map((s) => (
          <div key={s.n} className="border-t border-hairline pt-4">
            <div className="font-mono text-[12px] text-accent">{s.n}</div>
            <div className="pt-2 text-[14.5px] font-semibold tracking-tight text-ink">{s.t}</div>
            <p className="pt-1.5 text-[12.5px] leading-relaxed text-muted">{s.d}</p>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3 pt-9">
        <Link href="/customize"
          className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
          Build Your Own Intelligence →
        </Link>
        <span className="text-[12px] text-faint">
          Start from a template or describe it yourself — free account,
          no card.
        </span>
      </div>
    </section>
  )
}

function Footer() {
  return (
    <footer className="border-t border-hairline">
      <div className="mx-auto flex max-w-5xl flex-col items-start justify-between gap-3 px-5 py-6 sm:flex-row sm:items-center">
        <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-faint">
          EquityZoom — your own research desk
        </span>
        <div className="flex items-center gap-5 text-[11.5px] text-faint">
          <Link href="/customize" className="hover:text-ink">Customize</Link>
          <Link href="/terms" className="hover:text-ink">Terms</Link>
          <Link href="/login" className="hover:text-ink">Sign in</Link>
          <Link href="/signup" className="hover:text-ink">Get started</Link>
        </div>
      </div>
    </footer>
  )
}

/* ── variant B — "Studio": dark hero band, engine card floating on it ── */

function VariantB({ featured }: { featured: Featured[] }) {
  return (
    <main className="bg-canvas">
      <section className="bg-ink">
        <div className="mx-auto max-w-5xl px-5 pt-16 pb-20 sm:pt-24">
          <div className="grid gap-10 lg:grid-cols-[1.15fr_0.85fr] lg:items-center">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1">
                  <span className="h-1.5 w-1.5 rounded-full bg-aggressive" />
                  <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-white/50">
                    For individual investors
                  </span>
                </div>
                <div className="inline-flex items-center gap-2 rounded-full border border-accent/50 bg-white/5 px-3 py-1">
                  <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-accent">
                    Private beta
                  </span>
                </div>
              </div>
              <h1 className="pt-5 font-semibold text-white"
                style={{ fontSize: 'clamp(2.2rem,5vw,3.4rem)', lineHeight: 1.02, letterSpacing: '-0.035em' }}>
                Stop watching<br />
                tickers. Start<br />
                <span className="text-accent">watching companies.</span>
              </h1>
              <p className="max-w-md pt-5 text-[15px] leading-relaxed text-white/60">
                Build your own monitors, screens and briefs — agents
                that read the filings, verify every claim, and alert
                you only when something actually changed.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-7">
                <Link href="/signup"
                  className="rounded-xl bg-accent px-5 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
                  Get Started Free →
                </Link>
                <Link href="/customize"
                  className="rounded-xl border border-white/20 px-5 py-3 text-[13.5px] font-semibold text-white transition-colors hover:border-white/40">
                  Build Your Own Intelligence →
                </Link>
              </div>
              <p className="pt-4 text-[12px] text-white/40">
                Research infrastructure, not investment advice.{' '}
                <Link href="/login" className="text-white/70 underline underline-offset-2 hover:text-white">
                  Sign in
                </Link>
              </p>
            </div>
            <div>
              <LiveCard featured={featured} dark />
            </div>
          </div>
        </div>
      </section>
      <section className="mx-auto max-w-5xl px-5 -mt-8 pb-6">
        <ValidatorCard />
      </section>
      <ProofSection featured={featured} />
      <BuildsSection />
      <AgentsSection />
      <DeskSection />
      <HowSection />
      <FinalCta
        line1="Price apps show you what moved."
        line2="EquityZoom shows you what it means."
        sub="Your own research desk — filings in, verified intelligence out."
      />
      <Footer />
    </main>
  )
}

function FinalCta({ line1, line2, sub }: {
    line1: string; line2: string; sub: string }) {
  return (
    <section className="mx-auto max-w-5xl px-5 pb-16">
      <div className="rounded-2xl border border-hairline bg-card px-6 py-10 text-center sm:px-12">
        <h2 className="font-semibold tracking-tight text-ink"
          style={{ fontSize: 'clamp(1.5rem,3vw,2rem)', lineHeight: 1.15 }}>
          {line1}
          <span className="text-accent"> {line2}</span>
        </h2>
        <p className="mx-auto max-w-lg pt-3 text-[13.5px] leading-relaxed text-muted">
          {sub}
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-6">
          <Link href="/signup"
            className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
            Get Started Free →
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
  )
}

export async function Landing() {
  const featured = await featuredCompanies()
  return <VariantB featured={featured} />
}
