'use client'

import { useEffect } from 'react'
import { reportError } from '@/lib/errors'

/** Root boundary — a crash in the root layout itself. Must render
    its own <html>/<body>; styling degrades to unstyled but legible,
    which is correct for the last-resort path. */
export default function GlobalError({
  error, reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    reportError({
      kind: 'boundary',
      message: error.message ?? 'root render failure',
      detail: {
        raw: (error.stack ?? '').slice(0, 1500),
        digest: error.digest ?? '',
      },
    })
  }, [error])

  return (
    <html lang="en">
      <body style={{
        fontFamily: 'system-ui, sans-serif', padding: '4rem 2rem',
        textAlign: 'center', color: '#111', background: '#fff',
      }}>
        <h1 style={{ fontSize: '1.25rem' }}>Something went wrong</h1>
        <p style={{ color: '#666', fontSize: '0.9rem' }}>
          We&apos;ve logged the error and will look into it.
          {error.digest && ` (ref ${error.digest})`}
        </p>
        <button
          onClick={reset}
          style={{
            marginTop: '1rem', padding: '0.5rem 1rem',
            fontSize: '0.85rem', cursor: 'pointer',
          }}
        >
          Try again
        </button>
      </body>
    </html>
  )
}
