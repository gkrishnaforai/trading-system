import { BASE } from '@/lib/api'
import Link from 'next/link'

export const dynamic = 'force-dynamic'

// explore — the signed-out peek at what the health engine produces:
// real quarterly scores, verdicts and trends for the featured roster.
// Thin by design (admin-controlled symbol list, no dossier internals)
// so it demos the product without giving the desk away.

type FeaturedRow = {
  symbol: string; name?: string | null; sector?: string | null
  score?: number | null; verdict?: string | null
  trend?: string | null; score_delta?: number | null
  period_end?: string | null
}
type HealthResp = {
  symbol: string; name?: string | null; sector?: string | null
  spot?: number | null; spot_date?: string | null
  history?: {
    period_end: string; score: number | null; verdict: string | null
    trend: string | null; score_delta: number | null
  }[]
}

async function getFeatured(): Promise<FeaturedRow[]> {
  try {
    const res = await fetch(
      `${BASE}/api/v1/board/public/featured-health`,
      { cache: 'no-store', signal: AbortSignal.timeout(15_000) })
    if (!res.ok) return []
    return ((await res.json()).featured ?? []) as FeaturedRow[]
  } catch { return [] }
}

async function getHealth(sym: string): Promise<HealthResp | null> {
  try {
    const res = await fetch(
      `${BASE}/api/v1/board/public/featured/${sym}/health`,
      { cache: 'no-store', signal: AbortSignal.timeout(15_000) })
    if (!res.ok) return null
    return (await res.json()) as HealthResp
  } catch { return null }
}

const verdictTone = (v?: string | null) =>
  /strong|healthy|robust/i.test(v ?? '') ? 'text-aggressive'
  : /fragile|weak|risk|deterior/i.test(v ?? '') ? 'text-defensive'
  : 'text-caution'
const trendArrow = (t?: string | null) =>
  /improv|rising|up/i.test(t ?? '') ? '↑'
  : /declin|fall|down|deterior/i.test(t ?? '') ? '↓' : '→'

export default async function ExplorePage(
  { searchParams }: { searchParams: { sym?: string } }) {
  const featured = await getFeatured()
  const sym = (searchParams.sym ?? featured[0]?.symbol ?? '').toUpperCase()
  const h = sym ? await getHealth(sym) : null
  const latest = h?.history?.[0]

  return (
    <main className="mx-auto max-w-3xl px-5 py-10">
      <div className="text-[11px] uppercase tracking-[0.25em] text-faint">
        Featured company health — live from the engine
      </div>
      <h1 className="pt-2 text-2xl font-semibold text-ink">
        See what a health dossier looks like
      </h1>
      <p className="pt-2 max-w-xl text-sm text-muted">
        Real scores computed from filed financials — refreshed quarterly.
        The full dossier (thesis, valuation scenarios, tape signals) is
        inside the product; this is the shape of it.
      </p>

      {/* roster — the admin-editable featured set */}
      <div className="pt-5 flex flex-wrap gap-1.5">
        {featured.map(f => (
          <a key={f.symbol} href={`/explore?sym=${f.symbol}`}
            className={`rounded border px-2 py-1 font-mono text-[11px] transition-colors ${
              f.symbol === sym
                ? 'border-accent/60 bg-accent/10 text-accent'
                : 'border-line/60 text-muted hover:text-ink'}`}
            title={f.name ?? f.symbol}>
            {f.symbol}
            {f.score != null &&
              <span className="text-faint"> {f.score}</span>}
          </a>
        ))}
      </div>

      {h ? (
        <section className="mt-5 rounded-xl border border-hairline bg-card px-5 py-4">
          <div className="flex items-baseline justify-between">
            <div>
              <span className="font-mono text-lg font-semibold text-ink">
                {h.symbol}
              </span>
              {h.name && <span className="ml-2 text-sm text-muted">{h.name}</span>}
              {h.sector &&
                <span className="ml-2 text-[11px] text-faint">{h.sector}</span>}
            </div>
            {h.spot != null &&
              <span className="font-mono text-xs text-muted">
                ${h.spot.toLocaleString('en-US', { maximumFractionDigits: 2 })}
              </span>}
          </div>

          {latest && (
            <div className="pt-3 flex items-baseline gap-5">
              <div className="font-mono text-3xl font-semibold text-ink">
                {latest.score ?? '—'}
                <span className="text-sm font-normal text-faint"> /100</span>
              </div>
              <div className="text-sm">
                <span className={verdictTone(latest.verdict)}>
                  {latest.verdict ?? '—'}
                </span>
                <span className="ml-2 text-muted">
                  {trendArrow(latest.trend)} {latest.trend ?? ''}
                </span>
                {latest.score_delta != null &&
                  <span className="ml-2 font-mono text-xs text-faint">
                    {latest.score_delta > 0 ? '+' : ''}{latest.score_delta} q/q
                  </span>}
              </div>
            </div>
          )}

          {(h.history?.length ?? 0) > 1 && (
            <table className="mt-4 w-full text-[11px]">
              <thead>
                <tr className="text-left text-[10px] uppercase tracking-wider text-faint">
                  <th className="py-1 font-normal">quarter</th>
                  <th className="py-1 font-normal">score</th>
                  <th className="py-1 font-normal">verdict</th>
                  <th className="py-1 font-normal">trend</th>
                  <th className="py-1 font-normal">Δ</th>
                </tr>
              </thead>
              <tbody>
                {h.history!.map(r => (
                  <tr key={r.period_end} className="border-t border-line/30">
                    <td className="py-1 font-mono text-muted">{r.period_end}</td>
                    <td className="py-1 font-mono text-ink">{r.score ?? '—'}</td>
                    <td className={`py-1 ${verdictTone(r.verdict)}`}>
                      {r.verdict ?? '—'}
                    </td>
                    <td className="py-1 text-muted">
                      {trendArrow(r.trend)} {r.trend ?? '—'}
                    </td>
                    <td className="py-1 font-mono text-muted">
                      {r.score_delta != null
                        ? `${r.score_delta > 0 ? '+' : ''}${r.score_delta}`
                        : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : (
        <p className="mt-6 text-sm text-muted">
          {sym ? `${sym} isn't on the featured roster.` :
            'No featured companies scored yet.'}
        </p>
      )}

      <div className="mt-6 rounded-xl border border-accent/30 bg-card px-5 py-4 flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm text-muted">
          The full dossier — tape signals, valuation scenarios, thesis
          tracking, alerts — is inside.
        </div>
        <div className="flex gap-2">
          <Link href="/signup"
            className="rounded-md bg-accent px-3 py-1.5 text-xs font-medium text-white">
            Create account
          </Link>
          <Link href="/login"
            className="rounded-md border border-line px-3 py-1.5 text-xs text-muted">
            Sign in
          </Link>
        </div>
      </div>
    </main>
  )
}
