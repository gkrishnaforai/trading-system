import Link from 'next/link'
import { redirect } from 'next/navigation'
import { AgentBuilder } from '@/components/admin-agents'
import { LogoMark } from '@/components/logo'
import { getUser } from '@/lib/auth'

export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Agents — EquityZoom admin',
  description:
    'Build agents and crews on the agent engine: personas, tools, ' +
    'ordered pipelines, schedules, runs and evals.',
}

export default async function AdminAgentsPage() {
  const { role } = await getUser()
  if (role !== 'admin') {
    redirect('/')
  }
  return (
    <main className="bg-canvas">
      <div className="mx-auto max-w-5xl px-5 pt-10 pb-24">
        <div className="flex items-center justify-between">
          <Link href="/admin"
            className="inline-flex items-center gap-2 text-[12px] text-faint transition-colors hover:text-ink">
            <LogoMark size={14} /> ← admin
          </Link>
          <div className="flex gap-4 text-[12px]">
            <Link href="/admin/queue"
              className="text-faint transition-colors hover:text-ink">
              Queue →
            </Link>
          </div>
        </div>

        <div className="pt-6">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Agent engine
          </div>
          <h1 className="pt-2 font-semibold text-ink"
            style={{ fontSize: 'clamp(1.6rem,3.5vw,2.2rem)',
                     lineHeight: 1.08, letterSpacing: '-0.025em' }}>
            Agents &amp; crews.
          </h1>
          <p className="max-w-xl pt-3 text-[13.5px] leading-relaxed text-muted">
            An agent is a persona + prompt + model + tools. A crew is an
            ordered pipeline of agents the engine runs through LangGraph
            — orchestrated between steps, free to choose tools inside
            each step. Runs journal every step; drafts stay private
            until published.
          </p>
        </div>

        <div className="pt-8">
          <AgentBuilder />
        </div>
      </div>
    </main>
  )
}
