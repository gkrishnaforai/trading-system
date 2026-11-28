'use client'

import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { Suspense, useState } from 'react'

const input =
  'w-full rounded-lg border border-hairline bg-canvas px-3 py-2.5 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none transition-colors'

function ResetForm() {
  const router = useRouter()
  const params = useSearchParams()
  const token = params.get('token') ?? ''
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (password !== confirm) {
      setErr('passwords don\u2019t match')
      return
    }
    setBusy(true)
    setErr(null)
    try {
      const res = await fetch('/api/auth/reset-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, password }),
      })
      const j = await res.json().catch(() => ({}))
      if (!res.ok) {
        setErr(j?.error ?? 'reset failed')
        return
      }
      setDone(true)
      setTimeout(() => router.push('/login'), 2500)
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
        New <span className="text-accent">password</span>
      </h1>
      {!token ? (
        <p className="pt-4 text-[13px] text-muted">
          This link is missing its token — request a fresh one from{' '}
          <Link href="/forgot-password" className="text-accent hover:underline">
            the reset page
          </Link>
          .
        </p>
      ) : done ? (
        <>
          <p className="pt-4 text-[13px] text-muted">
            Password updated — taking you to sign in.
          </p>
          <Link
            href="/login"
            className="mt-8 inline-block rounded-full bg-ink px-5 py-2 text-sm font-medium text-canvas hover:bg-accent"
          >
            Sign in now
          </Link>
        </>
      ) : (
        <>
          <p className="pt-2 text-[13px] text-muted">
            Pick a new password — this link works once and expires in
            1 hour.
          </p>
          <form onSubmit={submit} className="mt-8 space-y-3">
            <input
              type="password" required autoComplete="new-password"
              placeholder="new password" value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={input}
            />
            <input
              type="password" required autoComplete="new-password"
              placeholder="confirm password" value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              className={input}
            />
            {err && <p className="text-xs text-defensive">{err}</p>}
            <button
              type="submit" disabled={busy}
              className="w-full rounded-full bg-ink px-4 py-2.5 text-sm font-medium text-canvas transition-colors hover:bg-accent disabled:opacity-40"
            >
              {busy ? 'resetting…' : 'reset password'}
            </button>
          </form>
        </>
      )}
    </div>
  )
}

export default function ResetPasswordPage() {
  return (
    <main>
      <Suspense>
        <ResetForm />
      </Suspense>
    </main>
  )
}
