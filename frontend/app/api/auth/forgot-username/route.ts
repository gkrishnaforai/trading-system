import { NextRequest, NextResponse } from 'next/server'
import { requestUsernameRecovery } from '@/lib/auth'
import { limitAuthIp } from '@/lib/ratelimit'

export const dynamic = 'force-dynamic'

/** POST { email } → email the account's username to that address.
    Same always-200 answer as the reset flow. */
export async function POST(req: NextRequest) {
  const blocked = limitAuthIp(req, 'forgot-username', 5, 900)
  if (blocked) return blocked
  const body = await req.json().catch(() => ({}))
  const email = String(body.email ?? '').trim().toLowerCase()
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return NextResponse.json(
      { error: 'a valid email is required' }, { status: 400 })
  }
  const ok = await requestUsernameRecovery(email)
  if (!ok) {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
  return NextResponse.json({ sent: true })
}
