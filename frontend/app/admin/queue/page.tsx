import { requireAdmin } from '@/lib/auth'
import { QueueWatch } from '@/components/queue-watch'

export const dynamic = 'force-dynamic'

export default async function QueuePage() {
  await requireAdmin()
  return (
    <main className="mx-auto max-w-4xl px-5 pb-20">
      <header className="pt-6 pb-6">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Ops · <a href="/admin" className="hover:text-accent">admin</a>
        </div>
        <h1 className="pt-3 font-semibold text-display text-ink">
          Queue <span className="text-accent">watch</span>
        </h1>
        <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
          Live job flight board — every kick and scheduled fire renders
          its lifecycle here: ◌ queued → ● running → ✓ done. Entries
          drop once finished; the ledger tail keeps the permanent
          record. Polls only while this page is open.
        </p>
      </header>
      <QueueWatch />
    </main>
  )
}
