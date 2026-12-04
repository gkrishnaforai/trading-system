import { NextRequest, NextResponse } from 'next/server'
import { getToken } from '@/lib/auth'
import { BASE } from '@/lib/api'

/** /api/agents/<path> -> <worker>/api/v1/board/agents/<path>
    Signed-in gate (not admin — /api/admin covers that). ONLY the
    /agents/my* surface proxies through here: the worker's admin
    /agents endpoints (catalog, CRUD, kicks) are open server-side
    because the /api/admin proxy is their gate — forwarding them
    here would hand every signed-in user builder access. */
async function proxy(
  req: NextRequest,
  { params }: { params: { path: string[] } },
) {
  const path = params.path.join('/')
  if (path !== 'my' && !path.startsWith('my/')) {
    return NextResponse.json(
      { error: 'not allowed' }, { status: 403 },
    )
  }
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'sign in required' }, { status: 401 },
    )
  }
  const target =
    `${BASE}/api/v1/board/agents/${path}${req.nextUrl.search}`
  const body = ['GET', 'HEAD'].includes(req.method)
    ? undefined : await req.text()
  try {
    const res = await fetch(target, {
      method: req.method,
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(60_000),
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

export async function GET(
  req: NextRequest,
  ctx: { params: { path: string[] } },
) { return proxy(req, ctx) }
export async function POST(
  req: NextRequest,
  ctx: { params: { path: string[] } },
) { return proxy(req, ctx) }
export async function PUT(
  req: NextRequest,
  ctx: { params: { path: string[] } },
) { return proxy(req, ctx) }
export async function DELETE(
  req: NextRequest,
  ctx: { params: { path: string[] } },
) { return proxy(req, ctx) }
