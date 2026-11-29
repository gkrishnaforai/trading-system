import { NextRequest, NextResponse } from 'next/server'
import { requestPasswordReset } from '@/lib/auth'
import { limitAuthIp, limitAuthKey } from '@/lib/ratelimit'

export const dynamic = 'force-dynamic'

/** POST { email } → email a reset link. The worker answers
    identically whether or not the account exists — the UI message
    mirrors that so this route can't enumerate accounts either.
    Per-email cap stops reset-link bombing of one victim. */
export async function POST(req: NextRequest) {
  const ipBlocked = limitAuthIp(req, 'forgot-password', 5, 900)
  if (ipBlocked) return ipBlocked
  const body = await req.json().catch(() => ({}))
  const email = String(body.email ?? '').trim().toLowerCase()
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return NextResponse.json(
      { error: 'a valid email is required' }, { status: 400 })
  }
  const emBlocked = limitAuthKey('forgot-password', email, 3, 900)
  if (emBlocked) return emBlocked
  const ok = await requestPasswordReset(email)
  if (!ok) {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
  return NextResponse.json({ sent: true })
}
