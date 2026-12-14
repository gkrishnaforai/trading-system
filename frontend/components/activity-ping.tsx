'use client'

import { useEffect } from 'react'

/** Journals a page view to the activity ledger — one beacon per
    mount. Renders nothing; sendBeacon survives navigation and never
    blocks paint. Reporting must never break the page it observes. */
export function ActivityPing({ path, sym, ref }: {
  path: string
  sym?: string
  ref?: string
}) {
  useEffect(() => {
    try {
      const body = JSON.stringify(
        sym || ref ? { path, sym, ref } : { path })
      const blob = new Blob([body], { type: 'application/json' })
      if (!navigator.sendBeacon?.('/api/activity', blob)) {
        fetch('/api/activity', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body,
          keepalive: true,
        }).catch(() => {})
      }
    } catch { /* an observer must never break the observed */ }
  }, [path, sym, ref])
  return null
}
