import { NextResponse } from 'next/server'
import { getToken, resendVerification } from '@/lib/auth'

export const dynamic = 'force-dynamic'

/** POST → resend the verification email for the signed-in user. */
export async function POST() {
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
  const ok = await resendVerification(token)
  if (!ok) {
    return NextResponse.json({ error: 'resend failed' }, { status: 400 })
  }
  return NextResponse.json({ sent: true })
}
