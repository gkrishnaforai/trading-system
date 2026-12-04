import { NextRequest, NextResponse } from 'next/server'
import { getToken, sessionUserFromToken } from '@/lib/auth'
import { BASE } from '@/lib/api'
import { rateLimit, clientIp, tooManyRequests }
  from '@/lib/ratelimit'

/** POST /api/chart-read -> <worker>/api/v1/board/chart-read
    Signed-in users only, 12 reads/hour/IP — each call is an LLM
    vision completion, so the wall lives here not in the worker
    (worker stays open for internal surfaces, same pattern as
    /api/admin). */
export async function POST(req: NextRequest) {
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'sign in to read charts' }, { status: 401 },
    )
  }
  // the 'chart' surface is the grant — middleware lets any session
  // reach this proxy (see ALWAYS_ALLOWED), so the claim check lives
  // here: admin, '*', or 'chart' in the JWT's surfaces
  const su = sessionUserFromToken(token)
  if (su && su.role !== 'admin' &&
      !(su.surfaces ?? []).includes('*') &&
      !(su.surfaces ?? []).includes('chart')) {
    return NextResponse.json(
      { error: 'chart read not enabled for this account' },
      { status: 403 },
    )
  }
  const rl = rateLimit(`chartread:${clientIp(req)}`, 12, 3600)
  if (!rl.ok) return tooManyRequests(rl.retryAfter)
  try {
    const res = await fetch(`${BASE}/api/v1/board/chart-read`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: await req.text(),
      cache: 'no-store',
      // vision completions run slower than text — give the model room
      signal: AbortSignal.timeout(120_000),
    })
    const text = await res.text()
    return new NextResponse(text, {
      status: res.status,
      headers: {
        'Content-Type':
          res.headers.get('Content-Type') ?? 'application/json',
      },
    })
  } catch (e) {
    return NextResponse.json(
      { error: `worker unreachable: ${String(e)}` }, { status: 502 },
    )
  }
}
