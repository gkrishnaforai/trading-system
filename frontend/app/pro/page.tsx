import Link from 'next/link'
import { LogoMark } from '@/components/logo'

export const metadata = {
  title: 'Professional Solutions — EquityZoom',
  description:
    'Custom research engines, portfolio intelligence and industry ' +
    'monitoring for fund managers, RIAs and research teams.',
}

const SAMPLE = (
  <span className="rounded border border-hairline bg-elevated px-1.5 py-0.5 font-mono text-[9.5px] uppercase tracking-wider text-faint">
    sample
  </span>
)

const BUILDS = [
  {
    k: 'CUSTOM RESEARCH ENGINE',
    t: 'Build your own investment research model',
    q: '"I want to identify companies with accelerating earnings, improving cash flow, increasing market share and attractive 2028 valuations."',
    a: 'A configurable research workflow with transparent criteria, scoring and evidence — your model, operating continuously against every filing and session.',
  },
  {
    k: 'PORTFOLIO INTELLIGENCE',
    t: 'Monitor what matters across your portfolios',
    q: '"Alert me when the fundamentals of a portfolio company deteriorate, when valuation becomes excessive or when a thesis changes."',
    a: 'Continuous monitoring across every holding — evidence-backed alerts with the filing, the leg and the delta attached.',
  },
  {
    k: 'INDUSTRY INTELLIGENCE',
    t: 'See where capital and demand are moving',
    q: '"Track AI inference, semiconductors, power infrastructure and robotics. Identify companies gaining or losing competitive advantage."',
    a: 'Industry developments mapped to individual company economics — capex plans, customer concentration and demand evidence reconciled to filings.',
  },
  {
    k: 'CUSTOM REPORTING',
    t: 'Research delivered in your preferred format',
    q: '"Generate a weekly portfolio risk report and a monthly industry outlook using my own investment criteria."',
    a: 'Recurring reports on your cadence with traceable sources and assumptions — consistent enough to send to a client or an IC.',
  },
]

const WORKSPACE = [
  ['My Investment Models', 'Custom screening and scoring — your criteria, versioned'],
  ['Portfolio Intelligence', 'Holdings and exposure monitoring across every mandate'],
  ['Company Research', 'Financial health, filings and forecasts with evidence attached'],
  ['Industry Intelligence', 'Themes, competitors and demand mapped to company economics'],
  ['Alerts & Events', 'Thesis changes and material developments, journaled'],
  ['Research Reports', 'Recurring and custom reports, reproducible'],
  ['Team Workspace', 'Shared research, permissions and audit history'],
]

const CONTROLS = [
  'Source citations on every claim — reported facts, forecasts and interpretations are labeled distinctly',
  'Reproducible research: every score traces to canonical SEC statements and the legs that produced it',
  'User permissions, confidentiality controls and audit history',
  'Client-group segmentation for advisors — one client\'s holdings never visible to another',
]

function SampleAlert({ sym, note, delta, tone }:
  { sym: string; note: string; delta: string; tone: 'warn' | 'bad' | 'good' }) {
  const cls = tone === 'bad' ? 'text-defensive'
    : tone === 'warn' ? 'text-caution' : 'text-aggressive'
  return (
    <div className="flex items-center justify-between rounded-lg border border-hairline bg-card px-3 py-2">
      <div className="flex items-center gap-2.5 min-w-0">
        <span className="font-mono text-[12px] font-semibold text-ink">{sym}</span>
        <span className="truncate text-[11.5px] text-muted">{note}</span>
      </div>
      <span className={`shrink-0 font-mono text-[11px] ${cls}`}>{delta}</span>
    </div>
  )
}

export default function ProPage() {
  return (
    <main className="bg-canvas">
      <div className="mx-auto max-w-5xl px-5 pt-14 pb-16 sm:pt-20">
        <Link href="/"
          className="inline-flex items-center gap-2 text-[12px] text-faint transition-colors hover:text-ink">
          <LogoMark size={14} /> EquityZoom
        </Link>

        {/* hero */}
        <div className="pt-10">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Investment intelligence — for professionals
          </div>
          <h1 className="max-w-2xl pt-4 font-semibold text-ink"
            style={{ fontSize: 'clamp(1.9rem,4.2vw,2.9rem)',
                     lineHeight: 1.07, letterSpacing: '-0.028em' }}>
            Your investment process deserves its own
            <span className="text-accent"> intelligence platform.</span>
          </h1>
          <p className="max-w-xl pt-5 text-[14.5px] leading-relaxed text-muted">
            Research your way. Monitor your way. Invest with greater
            clarity — customized research, company intelligence,
            portfolio monitoring and investment signals built around
            the way you work.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-7">
            <Link href="/customize?segment=professional"
              className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
              Request a Custom Solution →
            </Link>
            <a href="#demos"
              className="rounded-xl border border-hairline bg-card px-6 py-3 text-[13.5px] font-semibold text-ink transition-colors hover:border-ink/30">
              See it working ↓
            </a>
          </div>
        </div>

        {/* what professionals build */}
        <div className="pt-16">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            What you can build
          </div>
          <div className="grid gap-4 pt-6 sm:grid-cols-2">
            {BUILDS.map((b) => (
              <div key={b.k}
                className="rounded-xl border border-hairline bg-card p-5">
                <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-accent">
                  {b.k}
                </div>
                <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">{b.t}</div>
                <p className="pt-2.5 text-[12.5px] italic leading-relaxed text-muted">{b.q}</p>
                <p className="pt-2.5 text-[12.5px] leading-relaxed text-muted">{b.a}</p>
              </div>
            ))}
          </div>
        </div>

        {/* demos — clearly labeled samples */}
        <div id="demos" className="scroll-mt-8 pt-16">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Three demonstrations — sample data, real mechanics
          </div>
          <div className="grid gap-4 pt-6 lg:grid-cols-3">

            {/* fund manager demo */}
            <div className="rounded-2xl border border-hairline bg-elevated/60 p-5">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                  Fund Manager
                </span>
                {SAMPLE}
              </div>
              <div className="pt-3 text-[14px] font-semibold text-ink">
                Small-cap quality growth engine
              </div>
              <p className="pt-1.5 text-[12px] leading-relaxed text-muted">
                Custom model — four legs, your weights:
              </p>
              <div className="space-y-1.5 pt-3">
                {[
                  ['Earnings acceleration', '40%'],
                  ['FCF margin trend', '25%'],
                  ['Insider accumulation', '20%'],
                  ['Valuation vs growth', '15%'],
                ].map(([k, w]) => (
                  <div key={k}
                    className="flex items-center justify-between rounded-lg border border-hairline bg-card px-3 py-1.5 text-[11.5px]">
                    <span className="text-muted">{k}</span>
                    <span className="font-mono text-ink">{w}</span>
                  </div>
                ))}
              </div>
              <p className="pt-3 text-[11.5px] leading-relaxed text-faint">
                Scores 800 names nightly; thesis-change alerts journal
                the evidence with each call.
              </p>
            </div>

            {/* RIA demo */}
            <div className="rounded-2xl border border-hairline bg-elevated/60 p-5">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                  RIA / Advisor
                </span>
                {SAMPLE}
              </div>
              <div className="pt-3 text-[14px] font-semibold text-ink">
                Multi-portfolio health monitor
              </div>
              <p className="pt-1.5 text-[12px] leading-relaxed text-muted">
                This week's deterioration alerts across client books:
              </p>
              <div className="space-y-1.5 pt-3">
                <SampleAlert sym="ABC" note="held in 12 client accounts — health leg broke"
                  delta="74 → 61" tone="bad" />
                <SampleAlert sym="XYZ" note="leverage crossed your threshold"
                  delta="watch" tone="warn" />
                <SampleAlert sym="DEF" note="10-Q obligation now overdue"
                  delta="file event" tone="warn" />
              </div>
              <p className="pt-3 text-[11.5px] leading-relaxed text-faint">
                Client-group segmentation: each book sees only its own
                holdings and research.
              </p>
            </div>

            {/* research team demo */}
            <div className="rounded-2xl border border-hairline bg-elevated/60 p-5">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                  Research Team
                </span>
                {SAMPLE}
              </div>
              <div className="pt-3 text-[14px] font-semibold text-ink">
                AI-infrastructure competitive map
              </div>
              <p className="pt-1.5 text-[12px] leading-relaxed text-muted">
                Theme demand → company economics, evidence journaled:
              </p>
              <div className="space-y-1.5 pt-3">
                <SampleAlert sym="NVDA" note="inference demand leg — 3rd confirm"
                  delta="▲" tone="good" />
                <SampleAlert sym="PWR-GRID" note="utility capex evidence — utility filings"
                  delta="▲" tone="good" />
                <SampleAlert sym="NET-OPT" note="share shift — competitor 10-K claims"
                  delta="▼" tone="bad" />
              </div>
              <p className="pt-3 text-[11.5px] leading-relaxed text-faint">
                Teams share the same evidence ledger — claims cite the
                filing, the leg and the date.
              </p>
            </div>
          </div>
        </div>

        {/* workspace */}
        <div className="pt-16">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            The professional workspace
          </div>
          <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
            What you see after signing in
          </h2>
          <div className="grid gap-3 pt-6 sm:grid-cols-2">
            {WORKSPACE.map(([t, d]) => (
              <div key={t}
                className="flex items-baseline gap-3 rounded-xl border border-hairline bg-card px-4 py-3.5">
                <span className="shrink-0 text-[13px] font-semibold text-ink">{t}</span>
                <span className="text-[12px] leading-relaxed text-muted">{d}</span>
              </div>
            ))}
          </div>
          <p className="pt-4 text-[12px] leading-relaxed text-muted">
            For firms: multi-user teams, model versioning, approval
            workflows, audit history, exports and API access — scoped
            in your proposal.
          </p>
        </div>

        {/* professional controls */}
        <div className="pt-14">
          <div className="rounded-2xl border border-hairline bg-elevated/50 p-6">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
              Built for professional controls
            </div>
            <ul className="space-y-2.5 pt-4">
              {CONTROLS.map((c) => (
                <li key={c} className="flex gap-2.5 text-[13px] leading-relaxed text-muted">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-accent" />
                  {c}
                </li>
              ))}
            </ul>
            <p className="pt-4 text-[11.5px] leading-relaxed text-faint">
              EquityZoom is research software infrastructure — it does
              not provide individualized securities recommendations.
              Data licensing and commercial use terms are part of every
              proposal.
            </p>
          </div>
        </div>

        {/* proposal flow */}
        <div className="pt-16">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            How a custom engagement works
          </div>
          <div className="grid gap-8 pt-6 sm:grid-cols-3">
            {[
              ['01', 'Describe the requirement',
               'A custom screening engine, a deterioration monitor, an industry map — in your words, your criteria.'],
              ['02', 'We propose the build',
               'Deliverables, coverage universe, update cadence, data rights and a recurring price — a concrete scope.'],
              ['03', 'You approve, we build',
               'Nothing runs until you sign off on the scope. Your workspace goes live with the agreed coverage.'],
            ].map(([n, t, d]) => (
              <div key={n} className="border-t border-hairline pt-4">
                <div className="font-mono text-[12px] text-accent">{n}</div>
                <div className="pt-2 text-[14.5px] font-semibold tracking-tight text-ink">{t}</div>
                <p className="pt-1.5 text-[12.5px] leading-relaxed text-muted">{d}</p>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3 pt-9">
            <Link href="/customize?segment=professional"
              className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
              Request a Custom Intelligence Solution →
            </Link>
            <span className="text-[12px] text-faint">
              Typically a reply with a concrete scope — not a sales deck.
            </span>
          </div>
        </div>

        <p className="pt-14 text-center text-[12px] text-faint">
          Research infrastructure, not investment advice. ·{' '}
          <Link href="/terms" className="underline underline-offset-2 hover:text-ink">Terms</Link>
          {' '}· <Link href="/" className="hover:text-ink">← Back to EquityZoom</Link>
        </p>
      </div>
    </main>
  )
}
