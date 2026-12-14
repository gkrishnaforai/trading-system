import { cookies } from 'next/headers'
import { NextRequest, NextResponse } from 'next/server'
import { BASE } from '@/lib/api'

export const dynamic = 'force-dynamic'

/** Page-activity ingest — forwards view pings to the worker's
    user_audit_log. The session token rides along when present so the
    worker (not the client) decides attribution — a ping can't
    impersonate anyone. Anonymous views still count. */
export async function POST(req: NextRequest) {
  let body: unknown
  try { body = await req.json() } catch {
    return NextResponse.json({ ok: false }, { status: 400 })
  }
  try {
    const token = cookies().get('mp_token')?.value
    await fetch(`${BASE}/api/v1/board/activity`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: AbortSignal.timeout(8_000),
    })
  } catch { /* the ledger being down must not 5xx the ping */ }
  return NextResponse.json({ ok: true })
}
