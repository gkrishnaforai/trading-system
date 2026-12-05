import { NextRequest, NextResponse } from 'next/server'
import { verifyEmail } from '@/lib/auth'
import { limitAuthIp } from '@/lib/ratelimit'

export const dynamic = 'force-dynamic'

/** POST { token } → provider consumes the emailed verification token.
    Returns { verified } or { error }. */
export async function POST(req: NextRequest) {
  const blocked = limitAuthIp(req, 'verify', 20, 900)
  if (blocked) return blocked
  const body = await req.json().catch(() => ({}))
  const token = String(body.token ?? '')
  if (!token) {
    return NextResponse.json({ error: 'missing token' }, { status: 400 })
  }
  try {
    const res = await verifyEmail(token)
    if (res === null) {
      return NextResponse.json(
        { error: 'could not reach the auth service — try again' },
        { status: 502 })
    }
    if ('error' in res) {
      // the worker's 4xx detail is user-safe by contract — it says
      // exactly what went wrong (expired link, wrong account, …)
      return NextResponse.json({ error: res.error }, { status: 400 })
    }
    return NextResponse.json({ verified: true })
  } catch {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
}
