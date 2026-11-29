import { NextRequest, NextResponse } from 'next/server'
import { getToken, getUser } from '@/lib/auth'
import { BASE } from '@/lib/api'

/** POST /api/feedback -> <worker>/api/v1/board/feedback
    User-scoped intake — forwards the session Bearer so the worker
    records which account filed the report. */
export async function POST(req: NextRequest) {
  const { role } = await getUser()
  if (role === 'anonymous') {
    return NextResponse.json(
      { error: 'sign in to send feedback' }, { status: 401 })
  }
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'auth unavailable' }, { status: 502 })
  }
  const body = await req.text()
  try {
    const res = await fetch(`${BASE}/api/v1/board/feedback`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(15_000),
    })
    const text = await res.text()
    return new NextResponse(text, {
      status: res.status,
      headers: { 'Content-Type': 'application/json' },
    })
  } catch {
    return NextResponse.json(
      { error: 'feedback service unreachable' }, { status: 502 })
  }
}
