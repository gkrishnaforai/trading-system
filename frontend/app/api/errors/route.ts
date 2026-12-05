import { cookies } from 'next/headers'
import { NextRequest, NextResponse } from 'next/server'
import { BASE } from '@/lib/api'

export const dynamic = 'force-dynamic'

/** Client error ingest — forwards the UI's failure reports to the
    worker's app_errors ledger. The session token rides along when
    present so the worker (not the client) decides attribution —
    a report can't impersonate anyone. Reporting is anonymous-safe:
    logged-out users' errors count too. */
export async function POST(req: NextRequest) {
  let body: unknown
  try { body = await req.json() } catch {
    return NextResponse.json({ ok: false }, { status: 400 })
  }
  try {
    // the raw cookie, not getToken() — its device-account fallback
    // would misattribute logged-out users' errors
    const token = cookies().get('mp_token')?.value
    await fetch(`${BASE}/api/v1/board/errors`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: AbortSignal.timeout(8_000),
    })
  } catch { /* the ledger being down must not 5xx the reporter */ }
  return NextResponse.json({ ok: true })
}
