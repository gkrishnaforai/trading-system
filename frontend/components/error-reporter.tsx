'use client'

import { useEffect } from 'react'
import { reportError } from '@/lib/errors'

/** Global client error reporter — unhandled exceptions and rejected
    promises the components never caught still reach the runbook.
    Mounted once in the root layout; invisible. Dedupes bursts so a
    render-loop exception writes one ledger row, not hundreds. */
export function ErrorReporter() {
  useEffect(() => {
    const seen = new Map<string, number>()
    const dedupe = (key: string) => {
      const n = (seen.get(key) ?? 0) + 1
      seen.set(key, n)
      if (seen.size > 50) seen.clear()     // bound the map
      return n === 1                        // first of its kind reports
    }
    const onError = (e: ErrorEvent) => {
      if (!dedupe(`e:${e.message}`)) return
      reportError({
        kind: 'client', message: e.message ?? 'Unhandled error',
        detail: { raw: `${e.filename ?? ''}:${e.lineno ?? ''}`.slice(0, 200) },
      })
    }
    const onRejection = (e: PromiseRejectionEvent) => {
      const raw = e.reason instanceof Error
        ? (e.reason.stack ?? e.reason.message)
        : String(e.reason)
      if (!dedupe(`r:${raw.slice(0, 120)}`)) return
      reportError({
        kind: 'client',
        message: (e.reason instanceof Error
          ? e.reason.message : String(e.reason)).slice(0, 200) ||
          'Unhandled promise rejection',
        detail: { raw: raw.slice(0, 1500) },
      })
    }
    window.addEventListener('error', onError)
    window.addEventListener('unhandledrejection', onRejection)
    return () => {
      window.removeEventListener('error', onError)
      window.removeEventListener('unhandledrejection', onRejection)
    }
  }, [])
  return null
}
