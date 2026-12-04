import Link from 'next/link'
import { redirect } from 'next/navigation'
import { LogoMark } from '@/components/logo'
import { UserAgents } from '@/components/user-agents'
import { getUser } from '@/lib/auth'

export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Agents — EquityZoom',
  description:
    'Run the agent crews shared with you — research, analysis, ' +
    'video scripts — on your own provider key.',
}

export default async function AgentsPage() {
  const user = await getUser()
  if (user.role === 'anonymous') {
    redirect('/signin?next=/agents')
  }
  const s = user.surfaces ?? []
  if (user.role !== 'admin' &&
      !s.includes('*') && !s.includes('agents')) {
    redirect('/')
  }
  return (
    <main className="bg-canvas">
      <div className="mx-auto max-w-3xl px-5 pt-14 pb-24 sm:pt-20">
        <Link href="/"
          className="inline-flex items-center gap-2 text-[12px] text-faint transition-colors hover:text-ink">
          <LogoMark size={14} /> EquityZoom
        </Link>

        <div className="pt-8">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Agents
          </div>
          <h1 className="pt-3 font-semibold text-ink"
            style={{ fontSize: 'clamp(1.7rem,4vw,2.4rem)',
                     lineHeight: 1.08, letterSpacing: '-0.025em' }}>
            Your <span className="text-accent">crews.</span>
          </h1>
          <p className="max-w-lg pt-4 text-[14px] leading-relaxed text-muted">
            Ordered agent pipelines shared with you — research,
            analysis, scripts. Runs bill to the provider key in
            your <Link href="/settings"
              className="text-accent underline underline-offset-2">
              settings</Link>; every step is traced below.
          </p>
        </div>

        <div className="pt-9">
          <UserAgents isAdmin={user.role === 'admin'} />
        </div>
      </div>
    </main>
  )
}
