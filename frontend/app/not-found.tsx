import Link from 'next/link'
import { LogoMark } from '@/components/logo'

export default function NotFound() {
  return (
    <main className="mx-auto flex max-w-3xl flex-col items-center px-5 pb-20 pt-24 text-center">
      <LogoMark className="h-10 w-10 text-ink" />
      <div className="pt-8 font-mono text-[11px] uppercase tracking-[0.2em] text-faint">
        404
      </div>
      <h1 className="pt-3 font-semibold text-display text-ink">
        This page doesn&rsquo;t exist.
      </h1>
      <p className="mx-auto max-w-md pt-3 text-sm leading-relaxed text-muted">
        The link may be mistyped or outdated. Check the address, or head back
        to the desk.
      </p>
      <Link
        href="/"
        className="mt-8 inline-block rounded-lg bg-ink px-5 py-2.5 text-sm font-medium text-canvas transition-opacity hover:opacity-85"
      >
        Back to EquityZoom
      </Link>
    </main>
  )
}
