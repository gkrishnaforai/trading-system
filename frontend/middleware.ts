import { NextRequest, NextResponse } from 'next/server'
import { sessionUserFromToken } from '@/lib/auth/provider'

/** Route gate — reads the mp_token session cookie; the active
    provider's claim mapping turns it into a SessionUser (signature
    is verified worker-side on every authed call, so claims decode
    is enough for routing decisions).

    - no/expired session            → /login (auth pages stay open)
    - role 'basic'                  → /portfolio-equity + its APIs only
    - everything else               → pass through

    AUTH_PROVIDER swap (local→supabase) needs nothing here — the
    provider's claimsToUser owns the claim-shape differences. */

const PUBLIC_PATHS = ['/login', '/signup', '/terms', '/verify',
  '/forgot-password', '/forgot-username', '/reset-password']
const PUBLIC_API = ['/api/auth/', '/api/health']

/** Role → allowed surfaces. Group-2 advisory content (rankings,
    verdicts, scores, targets, forecasts, engine calls) is
    admin-only — everything else is the desk; the allowed sets below
    are the user-directed / factual-data surfaces plus the legal docs
    every user must be able to read. Fail-closed: an unrecognized
    role gets the basic surface. */
const BASIC_ALLOWED = [
  '/portfolio-equity',
  '/equity',
  '/calendar',
  '/api/portfolio/',
  '/api/me',
  '/api/auth/',
  '/api/health',
  '/terms',
]

/** advanced/super-user get the same factual read surface as basic —
    the calendar page strips verdict/guide/judge chips for non-admin
    (the events themselves are public information) and filters
    earnings to the viewer's own holdings. */
const ROLE_ALLOWED: Record<string, string[]> = {
  basic: BASIC_ALLOWED,
  advanced: BASIC_ALLOWED,
  'super-user': BASIC_ALLOWED,
  // admin: unrestricted — every Group-2 surface
}

export function middleware(req: NextRequest) {
  const path = req.nextUrl.pathname
  const token = req.cookies.get('mp_token')?.value ?? ''
  const session = token ? sessionUserFromToken(token) : null
  const valid = !!session

  const isPublicPage = PUBLIC_PATHS.some((p) => path.startsWith(p))
  const isPublicApi = PUBLIC_API.some((p) => path.startsWith(p))

  if (!valid) {
    // '/' is the signed-out landing page — page.tsx renders the
    // regime board for sessions and the landing for everyone else
    if (path === '/' || isPublicPage || isPublicApi)
      return NextResponse.next()
    // mutating/fetch calls must get an honest 401 — a 307 sends the
    // client POSTing into /login (a page route → 405), which masks a
    // dead session as a server error
    if (path.startsWith('/api/')) {
      return NextResponse.json(
        { error: 'session expired — sign in again' }, { status: 401 })
    }
    const url = req.nextUrl.clone()
    url.pathname = '/login'
    url.search = `?next=${encodeURIComponent(path + req.nextUrl.search)}`
    return NextResponse.redirect(url)
  }

  // signed-in visitors don't need the auth pages — /verify excepted:
  // the emailed link must run while logged in too
  const role = session?.role ?? 'basic'
  const home = role === 'admin' ? '/portfolio' : '/portfolio-equity'
  if (isPublicPage && !path.startsWith('/verify')) {
    const url = req.nextUrl.clone()
    url.pathname = home
    url.search = ''
    return NextResponse.redirect(url)
  }

  // /stock is the admin deep-dive — other roles get the same symbol
  // on the user research page instead of a dead bounce to home
  if (path === '/stock' && role !== 'admin') {
    const url = req.nextUrl.clone()
    url.pathname = '/equity'
    return NextResponse.redirect(url)
  }

  const allowed = ROLE_ALLOWED[role] ?? (
    role === 'admin' ? null : BASIC_ALLOWED)
  if (allowed &&
      !allowed.some((p) => path === p || path.startsWith(p))) {
    if (path.startsWith('/api/')) {
      return NextResponse.json(
        { error: 'not allowed for this role' }, { status: 403 })
    }
    const url = req.nextUrl.clone()
    url.pathname = home
    url.search = ''
    return NextResponse.redirect(url)
  }

  return NextResponse.next()
}

export const config = {
  // everything except Next internals and static assets
  matcher: ['/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|ico|webp|woff2?|ttf)).*)'],
}
