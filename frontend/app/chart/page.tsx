import { getUser } from '@/lib/auth'
import { ChartRead } from '@/components/chart-read'

export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Chart read — EquityZoom',
  description:
    'Upload a chart or paste a link — get the non-obvious read and ' +
    'why it matters to a retail investor.',
}

export default async function ChartPage() {
  const user = await getUser()
  const signedIn = user.role !== 'anonymous'
  // the 'chart' surface (roles.permissions via /admin/access) grants
  // the page — admins and '*' roles see it unrestricted
  const enabled = user.role === 'admin' ||
    (user.surfaces ?? []).includes('chart') ||
    (user.surfaces ?? []).includes('*')
  return (
    <main className="mx-auto max-w-2xl px-5 pb-20">
      <header className="pt-6 pb-6">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Lens
        </div>
        <h1 className="pt-3 font-semibold text-display text-ink">
          Chart <span className="text-accent">read</span>
        </h1>
        <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
          Upload a chart or paste a link — the read answers what&apos;s
          non-obvious about it and why an average US stock investor
          should care, with caveats on what the chart might hide.
        </p>
      </header>
      {signedIn && enabled ? <ChartRead /> : signedIn ? (
        <section className="rounded-xl border border-hairline bg-card px-5 py-8 text-center">
          <p className="text-[13px] text-muted">
            Chart read isn&apos;t enabled on your account — ask your
            admin to grant the <span className="font-mono text-[12px] text-ink">chart</span> surface.
          </p>
        </section>
      ) : (
        <section className="rounded-xl border border-hairline bg-card px-5 py-8 text-center">
          <p className="text-[13px] text-muted">
            Sign in to read charts — each analysis is a live model call.
          </p>
          <a href="/login"
             className="mt-4 inline-block rounded-md border border-accent px-4 py-2 text-[12px] font-semibold text-accent hover:bg-accent/10">
            Sign in
          </a>
        </section>
      )}
    </main>
  )
}
