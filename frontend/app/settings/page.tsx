import Link from 'next/link'
import { redirect } from 'next/navigation'
import { LlmSettings } from '@/components/llm-settings'
import { LogoMark } from '@/components/logo'
import { getUser } from '@/lib/auth'

export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Model settings — EquityZoom',
  description:
    'Pick the model your AI reads run on, or bring your own ' +
    'provider key so the spend lands on your account.',
}

export default async function SettingsPage() {
  const user = await getUser()
  if (user.role === 'anonymous') {
    redirect('/signin?next=/settings')
  }
  const s = user.surfaces ?? []
  if (user.role !== 'admin' &&
      !s.includes('*') && !s.includes('settings')) {
    redirect('/')
  }
  return (
    <main className="bg-canvas">
      <div className="mx-auto max-w-2xl px-5 pt-14 pb-20 sm:pt-20">
        <Link href="/"
          className="inline-flex items-center gap-2 text-[12px] text-faint transition-colors hover:text-ink">
          <LogoMark size={14} /> EquityZoom
        </Link>

        <div className="pt-8">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Settings
          </div>
          <h1 className="pt-3 font-semibold text-ink"
            style={{ fontSize: 'clamp(1.7rem,4vw,2.4rem)',
                     lineHeight: 1.08, letterSpacing: '-0.025em' }}>
            Your models, <span className="text-accent">your key.</span>
          </h1>
          <p className="max-w-lg pt-4 text-[14px] leading-relaxed text-muted">
            {user.role === 'admin'
              ? <>Pick which model powers your AI reads (chart read,
                  and agent outputs as they land) — or bring your own
                  provider key and the spend bills to your account
                  instead of ours.</>
              : <>Add your own provider key — your agent runs and AI
                  reads bill to your account. Your key is stored
                  server-side and only ever passed to the provider
                  you pick.</>}
          </p>
        </div>

        <div className="pt-9">
          <LlmSettings isAdmin={user.role === 'admin'} />
        </div>
      </div>
    </main>
  )
}
