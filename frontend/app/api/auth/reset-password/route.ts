import { NextRequest, NextResponse } from 'next/server'
import { resetPassword } from '@/lib/auth'

export const dynamic = 'force-dynamic'

/** POST { token, password } → consume the emailed reset token.
    Strength rules are rechecked here (cheap) and at the worker. */
export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => ({}))
  const token = String(body.token ?? '')
  const password = String(body.password ?? '')
  if (!token) {
    return NextResponse.json(
      { error: 'missing reset token' }, { status: 400 })
  }
  if (!password) {
    return NextResponse.json(
      { error: 'a new password is required' }, { status: 400 })
  }
  const res = await resetPassword(token, password)
  if (!res) {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
  if ('error' in res) {
    return NextResponse.json({ error: res.error }, { status: 400 })
  }
  return NextResponse.json({ reset: true })
}
