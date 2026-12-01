import { requireAdmin } from '@/lib/auth'
import { AccessAdmin } from '@/components/access-admin'

export const dynamic = 'force-dynamic'

export default async function AccessPage() {
  await requireAdmin()
  return (
    <main className="mx-auto max-w-4xl px-5 pb-20">
      <header className="pt-6 pb-6">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Ops
        </div>
        <h1 className="pt-3 font-semibold text-display text-ink">
          Access <span className="text-accent">control</span>
        </h1>
        <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
          Users, roles, and what each role can reach — surfaces gate the
          nav + middleware; notification classes gate what lands in their
          inbox. No SQL required.
        </p>
      </header>
      <AccessAdmin />
    </main>
  )
}
