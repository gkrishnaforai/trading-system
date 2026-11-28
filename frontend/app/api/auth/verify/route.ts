import { NextRequest, NextResponse } from 'next/server'
import { verifyEmail } from '@/lib/auth'

export const dynamic = 'force-dynamic'

/** POST { token } → provider consumes the emailed verification token.
    Returns { verified } or { error }. */
export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => ({}))
  const token = String(body.token ?? '')
  if (!token) {
    return NextResponse.json({ error: 'missing token' }, { status: 400 })
  }
  try {
    const ok = await verifyEmail(token)
    if (!ok) {
      return NextResponse.json(
        { error: 'verification failed' }, { status: 400 })
    }
    return NextResponse.json({ verified: true })
  } catch {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
}
