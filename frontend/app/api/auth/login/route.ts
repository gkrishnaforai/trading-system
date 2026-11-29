import { NextRequest, NextResponse } from 'next/server'
import { signIn, setSessionCookie } from '@/lib/auth'
import { limitAuthIp, limitAuthKey } from '@/lib/ratelimit'

export const dynamic = 'force-dynamic'

/** POST { email, password } → session cookie + user, or an error the
    form can show. Provider-agnostic: lib/auth picks local|supabase.
    Two buckets: per-IP stops bulk stuffing; per-email stops a
    distributed guess-run against one account. */
export async function POST(req: NextRequest) {
  const ipBlocked = limitAuthIp(req, 'login', 10, 300)
  if (ipBlocked) return ipBlocked
  const body = await req.json().catch(() => ({}))
  const email = String(body.email ?? '').trim()
  const password = String(body.password ?? '')
  if (!email || !password) {
    return NextResponse.json(
      { error: 'email and password required' }, { status: 400 })
  }
  const acctBlocked = limitAuthKey('login', email.toLowerCase(), 5, 900)
  if (acctBlocked) return acctBlocked
  const res = await signIn(email, password)
  if (!res) {
    return NextResponse.json(
      { error: 'auth service unreachable' }, { status: 502 })
  }
  if ('error' in res) {
    return NextResponse.json({ error: res.error }, { status: 401 })
  }
  setSessionCookie(res.token)
  return NextResponse.json({ user: res.user })
}
