import { NextRequest, NextResponse } from 'next/server'
import { getToken, getUser } from '@/lib/auth'
import { BASE } from '@/lib/api'

/** /api/admin-stocks -> <worker>/api/v1/stocks/add
    Admin-only: admits a new symbol into the universe — the enriched
    path (worker pulls company info from Yahoo). The portfolio
    routers' own proxy can't reach the stocks prefix, hence the
    dedicated route. */
export async function POST(req: NextRequest) {
  const { role } = await getUser()
  if (role !== 'admin') {
    return NextResponse.json(
      { error: 'admin access required' }, { status: 403 },
    )
  }
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'auth unavailable' }, { status: 502 },
    )
  }
  try {
    const res = await fetch(`${BASE}/api/v1/stocks/add`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: await req.text(),
      cache: 'no-store',
      signal: AbortSignal.timeout(25_000),
    })
    const text = await res.text()
    return new NextResponse(text, {
      status: res.status,
      headers: { 'Content-Type': 'application/json' },
    })
  } catch {
    return NextResponse.json(
      { error: 'worker unreachable' }, { status: 502 },
    )
  }
}
