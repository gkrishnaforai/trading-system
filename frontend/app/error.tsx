'use client'
import Link from 'next/link'
import { useEffect } from 'react'
import { LogoMark } from '@/components/logo'
import { reportError } from '@/lib/errors'

/** Root error boundary — replaces Next's opaque "Application error"
    fallback with a readable panel. Server-side exceptions surface
    here with a digest that matches the frontend container's stderr
    log; client/hydration errors carry the real message. reset()
    re-renders the segment in place. The report joins it to the
    app_errors runbook — this page IS the failure worth triaging. */
export default function Error({
  error, reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    reportError({
      kind: 'boundary',
      message: error.message ?? 'render failure',
      detail: {
        raw: (error.stack ?? '').slice(0, 1500),
        digest: error.digest ?? '',
      },
    })
  }, [error])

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
        Something went wrong on our side — your data is fine. Retry
        usually fixes it; if it keeps happening, the reference below
        lets support find the exact cause.
      </p>
      {error.digest && (
        <p className="pt-2 font-mono text-[11px] text-faint">
          reference {error.digest}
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
