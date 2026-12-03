import { requireAdmin } from '@/lib/auth'
import { getRaw } from '@/lib/api'
import { FundamentalsCompare, type ComparePayload }
  from '@/components/fundamentals-compare'

export const dynamic = 'force-dynamic'

export default async function FundamentalsPage({
  searchParams,
}: { searchParams: { sym?: string } }) {
  await requireAdmin()
  const sym = (searchParams.sym ?? '').toUpperCase()
  const data = await getRaw<ComparePayload>(
    `/admin/validation/sec-fmp-compare?symbol=${encodeURIComponent(sym)}`,
    { fresh: true })
  return (
    <main className="mx-auto max-w-6xl px-5 pb-20">
      <header className="pt-6 pb-6">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Ops
        </div>
        <h1 className="pt-3 font-semibold text-display text-ink">
          Fundamentals <span className="text-accent">SEC ↔ FMP</span>
        </h1>
        <p className="pt-3 max-w-2xl text-[13px] leading-relaxed text-muted">
          Side-by-side: what the SEC resolver computes from XBRL filings
          vs what FMP reports. Same comparator as the nightly
          sec-fmp-parity gate — a green field means our number matches
          the provider's to the tolerance the gate enforces.
        </p>
      </header>
      <FundamentalsCompare data={data} sym={sym} />
    </main>
  )
}
