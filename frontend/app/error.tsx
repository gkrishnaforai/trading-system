'use client'
import Link from 'next/link'
import { LogoMark } from '@/components/logo'

/** Root error boundary — replaces Next's opaque "Application error"
    fallback with a readable panel. Server-side exceptions surface
    here with a digest that matches the frontend container's stderr
    log; client/hydration errors carry the real message. reset()
    re-renders the segment in place. */
export default function Error({
  error, reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <main className="mx-auto flex max-w-3xl flex-col items-center px-5 pb-20 pt-24 text-center">
      <LogoMark className="h-10 w-10 text-ink" />
      <div className="pt-8 font-mono text-[11px] uppercase tracking-[0.2em] text-defensive">
        something broke
      </div>
      <h1 className="pt-3 font-semibold text-display text-ink">
        This surface hit an error.
      </h1>
      <p className="mx-auto max-w-md pt-3 text-sm leading-relaxed text-muted">
        {error.message && error.message !== 'An error occurred in the Server Components render.'
          ? error.message
          : 'An unexpected error occurred while rendering this page.'}
      </p>
      {error.digest && (
        <p className="pt-2 font-mono text-[11px] text-faint">
          digest {error.digest} — grep the frontend container log
          for the matching stack
        </p>
      )}
      <div className="mt-8 flex items-center gap-3">
        <button
          onClick={reset}
          className="rounded-lg bg-ink px-5 py-2.5 text-sm font-medium text-canvas transition-opacity hover:opacity-85">
          Retry
        </button>
        <Link
          href="/"
          className="rounded-lg border border-hairline px-5 py-2.5 text-sm text-muted hover:text-ink">
          Back to EquityZoom
        </Link>
      </div>
    </main>
  )
}
