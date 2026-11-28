'use client'

import Link from 'next/link'
import { useState } from 'react'

const input =
  'w-full rounded-lg border border-hairline bg-canvas px-3 py-2.5 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none transition-colors'

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      const res = await fetch('/api/auth/forgot-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      })
      const j = await res.json().catch(() => ({}))
      if (!res.ok) {
        setErr(j?.error ?? 'something went wrong')
        return
      }
      setSent(true)
    } catch {
      setErr('could not reach the auth service')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-sm flex-col justify-center px-5 pb-20">
      <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
        Osprey Desk
      </div>
      <h1 className="pt-3 font-semibold text-display text-ink">
        Reset <span className="text-accent">password</span>
      </h1>
      {sent ? (
        <>
          <p className="pt-4 text-[13px] text-muted">
            If an account exists for{' '}
            <span className="font-mono text-ink">{email}</span>, a reset
            link is on its way — it works once and expires in 1 hour.
          </p>
          <Link
            href="/login"
            className="mt-8 inline-block rounded-full bg-ink px-5 py-2 text-sm font-medium text-canvas hover:bg-accent"
          >
            Back to sign in
          </Link>
        </>
      ) : (
        <>
          <p className="pt-2 text-[13px] text-muted">
            Enter the email on your account — we&apos;ll send a reset
            link.
          </p>
          <form onSubmit={submit} className="mt-8 space-y-3">
            <input
              type="email" required autoComplete="email"
              placeholder="email" value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={input}
            />
            {err && <p className="text-xs text-defensive">{err}</p>}
            <button
              type="submit" disabled={busy}
              className="w-full rounded-full bg-ink px-4 py-2.5 text-sm font-medium text-canvas transition-colors hover:bg-accent disabled:opacity-40"
            >
              {busy ? 'sending…' : 'send reset link'}
            </button>
          </form>
          <p className="pt-6 text-center text-xs text-faint">
            Remembered it?{' '}
            <Link href="/login" className="text-accent hover:underline">
              sign in
            </Link>
          </p>
        </>
      )}
    </div>
  )
}
