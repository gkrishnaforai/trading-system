import Link from 'next/link'
import { CustomizeForm } from '@/components/customize-form'
import { LogoMark } from '@/components/logo'
import { getUser } from '@/lib/auth'

export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Build your own intelligence — EquityZoom',
  description:
    'Describe the companies, themes, signals or portfolio intelligence ' +
    'you need. A research system built around your rules.',
}

export default async function CustomizePage({
  searchParams,
}: { searchParams: { template?: string; prompt?: string;
                     focus?: string; role?: string;
                     segment?: string } }) {
  const professional = searchParams.segment === 'professional'
  const user = await getUser()
  const signedIn = user.role !== 'anonymous'
  return (
    <main className="bg-canvas">
      <div className="mx-auto max-w-2xl px-5 pt-14 pb-20 sm:pt-20">
        <Link href="/"
          className="inline-flex items-center gap-2 text-[12px] text-faint transition-colors hover:text-ink">
          <LogoMark size={14} /> EquityZoom
        </Link>

        <div className="pt-8">
          <div className="font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
            Build your own intelligence
          </div>
          <h1 className="pt-3 font-semibold text-ink"
            style={{ fontSize: 'clamp(1.7rem,4vw,2.4rem)',
                     lineHeight: 1.08, letterSpacing: '-0.025em' }}>
            Tell the desk what you
            <span className="text-accent"> want to understand.</span>
          </h1>
          <p className="max-w-lg pt-4 text-[14px] leading-relaxed text-muted">
            {signedIn
              ? <>Request a feature or a custom build for your workspace —
                  describe what you need and we come back with a scope
                  and a price. Build it, approve it, it's yours.</>
              : <>Not another stock screener — a research system built around
                  your rules. Start from a template, describe what matters,
                  and we come back with exactly what the desk would watch.</>}
          </p>
        </div>

        <div className="pt-9">
          <CustomizeForm
            initialTemplate={searchParams.template}
            initialPrompt={searchParams.prompt}
            initialFocus={searchParams.focus}
            initialRole={searchParams.role}
            initialName={signedIn ? user.username : undefined}
            initialEmail={signedIn ? user.email : undefined}
            professional={professional} />
        </div>

        <p className="pt-8 text-center text-[12px] text-faint">
          {signedIn
            ? <>Linked to your account — requests you make are scoped to
                your workspace.{' '}
                <span className="text-ink">Your rules.</span></>
            : <>Already have an account?{' '}
                <Link href="/login"
                  className="text-accent hover:underline underline-offset-2">
                  Sign in
                </Link>
                {' '}· Your investment intelligence.{' '}
                <span className="text-ink">Your rules.</span></>}
        </p>
      </div>
    </main>
  )
}
