import { NextRequest, NextResponse } from 'next/server'
import { sessionUserFromToken } from '@/lib/auth/provider'
import { decodeClaims } from '@/lib/auth/claims'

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
  '/forgot-password', '/forgot-username', '/reset-password',
  '/customize', '/pro', '/explore']
const PUBLIC_API = ['/api/auth/', '/api/health', '/api/customize',
  // anonymous-safe ingest — logged-out users' errors count too
  '/api/errors']
/** Auth-only pages a live session should bounce out of — distinct
    from PUBLIC_PATHS, which includes the open intake/marketing
    surfaces (/customize, /pro) that signed-in users may also use. */
const AUTH_PAGES = ['/login', '/signup', '/forgot-password',
  '/forgot-username', '/reset-password']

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

/** Fallback floor — used only for sessions issued before the
    'surfaces' JWT claim existed. The live gate is the claim (stamped
    from roles.permissions at login; /admin/access edits apply on
    next login). Keep this = basic; never widen it. */
const ROLE_ALLOWED: Record<string, string[]> = {
  basic: BASIC_ALLOWED,
  advanced: BASIC_ALLOWED,
  'super-user': BASIC_ALLOWED,
  // admin: unrestricted — every Group-2 surface
}

/** Always-on prefixes regardless of surfaces — the plumbing every
    session needs (whoami, data-mode banner, feedback intake).
    /api/llm-prefs rides here too: BYOK prefs are strictly the
    caller's own row — there's no surface to grant for editing
    yourself. */
const ALWAYS_ALLOWED = [
  '/api/me', '/api/auth/', '/api/health', '/api/data-mode',
  '/api/feedback', '/feedback', '/terms', '/api/portfolio/',
  '/customize', '/api/customize', '/pro', '/api/llm-prefs',
  // every session must be able to journal the errors it sees —
  // a surface-restricted user still hits failures
  '/api/errors',
  // the emailed verify link must run while logged in too — the
  // signed token IS the credential (it proves inbox ownership and
  // names which account to confirm), so every role passes. Without
  // this a restricted user clicking the email gets bounced to home
  // before the page can POST — "the link did nothing".
  '/verify',
  // the 'chart' surface grants /chart the page; this proxy route
  // enforces the same claim server-side (its own 403, not
  // middleware's) since '/api/chart/' wouldn't match 'chart-read'
  '/api/chart-read',
]

function allowedPaths(u: { role?: string; surfaces?: string[] } | null) {
  const role = u?.role ?? 'basic'
  if (role === 'admin' || (u?.surfaces ?? []).includes('*')) return null
  if (Array.isArray(u?.surfaces)) {
    return [
      ...ALWAYS_ALLOWED,
      // a surface grants its page AND its API namespace —
      // 'agents' → /agents + /api/agents/*; surface-specific
      // proxies enforce their own scope inside that prefix
      ...u.surfaces.flatMap((s) => [`/${s}`, `/api/${s}/`]),
      '/portfolio-equity',  // home — never strand a user
    ]
  }
  return ROLE_ALLOWED[role] ?? BASIC_ALLOWED
}

/** Sliding-session policy — a token older than this many seconds
    gets swapped for a fresh mint on the next request. Active users
    never hit the hard expiry (email-style); idle past the token
    lifetime still lands on /login. The worker's refresh endpoint
    re-stamps role/surfaces, so permission changes propagate on the
    next refresh instead of waiting for a full re-login. */
const REFRESH_AFTER_S = 24 * 3600
const WORKER =
  process.env.WORKER_URL || process.env.NEXT_PUBLIC_WORKER_URL ||
  'http://localhost:8001'

async function maybeRefresh(
  token: string, res: NextResponse,
): Promise<void> {
  const iat = decodeClaims(token)?.iat
  if (typeof iat !== 'number' ||
      Date.now() / 1000 - iat < REFRESH_AFTER_S) return
  try {
    const r = await fetch(
      `${WORKER}/api/v2/portfolio/users/session/refresh`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(5_000),
      })
    if (!r.ok) return                    // old token still works —
                                         // refresh is opportunistic
    const j = (await r.json()) as { access_token?: string }
    if (j.access_token) {
      res.cookies.set('mp_token', j.access_token, {
        httpOnly: true, sameSite: 'lax', path: '/',
        maxAge: 60 * 60 * 24 * 7,
      })
    }
  } catch { /* worker unreachable — the session rolls on anyway */ }
}

export async function middleware(req: NextRequest) {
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
  // the emailed link must run while logged in too. The open intake
  // pages (/customize, /pro) stay reachable for sessions — a signed-in
  // user may still request a build.
  const role = session?.role ?? 'basic'
  // home is the seat's product, not a shared page: a business seat
  // lands on its class feed — portfolio-equity is an equities
  // artifact that would only confuse a recruiter
  const home = role === 'admin' ? '/portfolio'
    : role === 'business' ? '/alerts' : '/portfolio-equity'
  if (AUTH_PAGES.some((p) => path.startsWith(p))) {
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

  const allowed = allowedPaths(session)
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

  const res = NextResponse.next()
  await maybeRefresh(token, res)
  return res
}

export const config = {
  // everything except Next internals and static assets
  matcher: ['/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|ico|webp|woff2?|ttf)).*)'],
}
