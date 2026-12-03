import { NextRequest, NextResponse } from 'next/server'
import { getToken } from '@/lib/auth'
import { BASE } from '@/lib/api'

/** POST /api/customize -> <worker>/api/v1/board/public/customize-request
    Anonymous-friendly intake — the point is lead capture, so no
    session required. Forwards the session Bearer when one exists so
    the worker could link the account later. */
export async function POST(req: NextRequest) {
  const body = await req.text()
  const token = await getToken().catch(() => null)
  try {
    const res = await fetch(
      `${BASE}/api/v1/board/public/customize-request`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body,
        cache: 'no-store',
        signal: AbortSignal.timeout(15_000),
      })
    const j = await res.json().catch(() => ({}))
    if (!res.ok) {
      return NextResponse.json(
        { error: j?.detail ?? 'request rejected' }, { status: res.status })
    }
    return NextResponse.json(j)
  } catch {
    return NextResponse.json(
      { error: 'service unreachable' }, { status: 502 })
  }
}
