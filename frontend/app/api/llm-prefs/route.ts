import { NextRequest, NextResponse } from 'next/server'
import { getToken } from '@/lib/auth'
import { BASE } from '@/lib/api'

/** /api/llm-prefs -> <worker>/api/v1/board/llm-prefs
    Signed-in gate: model picker + BYOK are per-user — the token
    identifies whose prefs these are. Reads/writes proxy through. */
async function proxy(req: NextRequest) {
  const token = await getToken()
  if (!token) {
    return NextResponse.json(
      { error: 'sign in required' }, { status: 401 },
    )
  }
  const body = ['GET', 'HEAD'].includes(req.method)
    ? undefined : await req.text()
  try {
    const res = await fetch(`${BASE}/api/v1/board/llm-prefs`, {
      method: req.method,
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(30_000),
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

export async function GET(req: NextRequest) { return proxy(req) }
export async function PUT(req: NextRequest) { return proxy(req) }
export async function DELETE(req: NextRequest) { return proxy(req) }
