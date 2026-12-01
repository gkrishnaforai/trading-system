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

const CAPABILITIES = [
  {
    n: '01',
    t: 'Company health, scored quarterly',
    d: 'Coverage-gated 0–100 score built leg-by-leg from canonical SEC statements — cash flow, leverage, quality — never a black-box rating.',
  },
  {
    n: '02',
    t: 'Filing obligations, tracked',
    d: 'The desk knows what each company owes the SEC and when — pending, filed, overdue — so a missing 10-Q never hides from you.',
  },
  {
    n: '03',
    t: 'Narrative vs. numbers',
    d: 'MD&A claims and risk-factor language extracted from filings and set against the metrics they describe.',
  },
  {
    n: '04',
    t: 'Watchlists, books, alerts',
    d: 'Your tracked names form a book; health moves, filing events and thesis changes surface as alerts instead of noise.',
  },
]

const STEPS = [
  { n: '1', t: 'We read the filings', d: 'Every 10-K, 10-Q and 8-K lands from EDGAR — canonicalized into statements, ratios and obligations.' },
  { n: '2', t: 'The desk scores them', d: 'Deterministic legs roll up into a health score with evidence attached — you can audit every point.' },
  { n: '3', t: 'You decide', d: 'Scores, obligations and deltas sit in front of you. The desk informs; it never recommends.' },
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
                SEC-EDGAR fundamentals desk
              </span>
            </div>
            <h1 className="pt-5 font-semibold text-ink"
              style={{ fontSize: 'clamp(2.1rem,5vw,3.4rem)', lineHeight: 1.04, letterSpacing: '-0.03em' }}>
              Look past the price.<br />
              <span className="text-accent">Understand the company.</span>
            </h1>
            <p className="max-w-md pt-5 text-[15px] leading-relaxed text-muted">
              EquityZoom reads every filing a company makes and turns it
              into an auditable health score — obligations, earnings
              quality, cash flow, leverage. The evidence stays attached.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-7">
              <Link href="/signup"
                className="rounded-xl bg-accent px-5 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
                Explore companies →
              </Link>
              <Link href="/login"
                className="rounded-xl border border-hairline bg-card px-5 py-3 text-[13.5px] font-semibold text-ink transition-colors hover:border-ink/30">
                Sign in
              </Link>
            </div>
            <p className="pt-4 text-[12px] text-faint">
              Free to start — the seven featured companies are open to everyone.
            </p>
          </div>

          {/* live desk card — real scores, not an illustration */}
          <div className="rounded-2xl border border-hairline bg-elevated p-5">
            <div className="flex items-center justify-between">
              <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                Featured — latest filed quarter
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
              <span className="font-mono text-[10.5px] uppercase tracking-wider text-faint">live</span>
            </div>
          </div>
        </div>
      </section>

      {/* ── featured companies ───────────────────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto max-w-5xl px-5 py-12">
          <div className="flex items-end justify-between pb-6">
            <div>
              <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
                Open research
              </div>
              <h2 className="pt-2 text-xl font-semibold tracking-tight text-ink">
                Seven companies, scored from their filings
              </h2>
            </div>
            <div className="hidden text-[12px] text-faint sm:block">
              Deterministic scores · SEC EDGAR only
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
              <span className="pt-1 text-[12px] font-medium text-muted">Every other ticker</span>
              <span className="pt-0.5 text-[11px] text-faint">requires an account</span>
            </Link>
          </div>
        </div>
      </section>

      {/* ── capabilities ─────────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-14">
        <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          What the desk reads
        </div>
        <div className="grid gap-x-8 gap-y-8 pt-6 sm:grid-cols-2">
          {CAPABILITIES.map((c) => (
            <div key={c.n} className="border-t border-hairline pt-4">
              <div className="font-mono text-[11px] text-accent">{c.n}</div>
              <div className="pt-2 text-[15px] font-semibold tracking-tight text-ink">{c.t}</div>
              <p className="pt-1.5 text-[13px] leading-relaxed text-muted">{c.d}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── how it works ─────────────────────────────────────── */}
      <section className="border-y border-hairline bg-elevated/50">
        <div className="mx-auto max-w-5xl px-5 py-12">
          <div className="grid gap-8 sm:grid-cols-3">
            {STEPS.map((s) => (
              <div key={s.n} className="flex gap-3.5">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-hairline bg-card font-mono text-[11px] font-semibold text-accent">
                  {s.n}
                </span>
                <div>
                  <div className="text-[13.5px] font-semibold text-ink">{s.t}</div>
                  <p className="pt-1 text-[12.5px] leading-relaxed text-muted">{s.d}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── CTA ──────────────────────────────────────────────── */}
      <section className="mx-auto max-w-5xl px-5 py-16">
        <div className="rounded-2xl border border-hairline bg-card px-6 py-10 text-center sm:px-12">
          <h2 className="font-semibold tracking-tight text-ink"
            style={{ fontSize: 'clamp(1.5rem,3vw,2rem)', lineHeight: 1.1 }}>
            See everything. <span className="text-accent">Decide yourself.</span>
          </h2>
          <p className="mx-auto max-w-md pt-3 text-[13.5px] leading-relaxed text-muted">
            Track your own book — health scores, filing obligations and
            earnings quality on every name you hold or watch.
          </p>
          <div className="flex items-center justify-center gap-3 pt-6">
            <Link href="/signup"
              className="rounded-xl bg-accent px-6 py-3 text-[13.5px] font-semibold text-white transition-colors hover:bg-accent/90">
              Create free account →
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
            EquityZoom
          </span>
          <div className="flex items-center gap-5 text-[11.5px] text-faint">
            <Link href="/terms" className="hover:text-ink">Terms</Link>
            <Link href="/login" className="hover:text-ink">Sign in</Link>
            <Link href="/signup" className="hover:text-ink">Get started</Link>
          </div>
        </div>
      </footer>
    </main>
  )
}
