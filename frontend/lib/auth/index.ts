/** Session auth — the public seam. AUTH_PROVIDER picks the backend
    ("local" = Postgres users + worker JWT; "supabase" = GoTrue) —
    swap providers by env, never by call-site edits.

    local flow: /api/auth/login|signup → provider.signIn/signUp → the
    worker mints a ~7d JWT held in the mp_token cookie. getToken()
    serves that session to worker-bound calls so data is per-user. */
import { cookies } from 'next/headers'
import { notFound } from 'next/navigation'
import { BASE } from '../api'
import { decodeClaims, expired } from './claims'
import { provider, sessionUserFromToken, AUTH_PROVIDER } from './provider'
import type {
  ResetResult, SessionUser, SignResult,
} from './types'

export { AUTH_PROVIDER, decodeClaims, expired, sessionUserFromToken }
export type { ResetResult, SessionUser, SignResult }

// ---- provider-dispatched auth flows --------------------------------

export function signIn(email: string, password: string) {
  return provider().signIn(email, password)
}

export function signUp(
  firstName: string, lastName: string, email: string, password: string,
) {
  return provider().signUp(firstName, lastName, email, password)
}

export function requestPasswordReset(email: string) {
  return provider().requestPasswordReset(email)
}

export function requestUsernameRecovery(email: string) {
  return provider().requestUsernameRecovery(email)
}

export function resetPassword(token: string, password: string) {
  return provider().resetPassword(token, password)
}

export function verifyEmail(token: string) {
  return provider().verifyEmail(token)
}

export function resendVerification(token: string) {
  return provider().resendVerification(token)
}

// ---- session cookie + worker-bound fetches --------------------------

export function setSessionCookie(token: string) {
  cookies().set('mp_token', token, {
    httpOnly: true, sameSite: 'lax', path: '/',
    maxAge: 60 * 60 * 24 * 7,
  })
}

export function clearSessionCookie() {
  try { cookies().delete('mp_token') } catch { /* render ctx */ }
}

/** Token for worker-bound calls — the signed-in user's session first,
    the provider's device-token path as a server-side fallback for
    contexts with no user (local only; supabase returns null). */
export async function getToken(): Promise<string | null> {
  const t = cookies().get('mp_token')?.value
  if (t && !expired(t)) return t
  return provider().deviceToken()
}

/** Who the current request is — the session cookie's claims, or
    'anonymous' when there's no session. No device-token fallback
    here: identity must never be silently assumed. */
export async function getUser(): Promise<SessionUser> {
  const token = cookies().get('mp_token')?.value ?? null
  return sessionUserFromToken(token) ?? { role: 'anonymous' }
}

/** In-page gate for admin surfaces — middleware redirects
    non-admins up front, but it is a routing convenience, not the
    security boundary: a guessed URL or a role-map miss must still
    never render the page. A non-admin gets the app's 404 ("this
    page doesn't exist") — the same treatment the platform gives a
    URL that was never there, so nothing confirms the surface
    exists. Call as the first line of an admin page component. */
export async function requireAdmin(): Promise<SessionUser> {
  const u = await getUser()
  if (u.role !== 'admin') notFound()
  return u
}

/** Authed fetch against the worker portfolio v2 API. */
export async function authedFetch(
  path: string, init: RequestInit = {},
): Promise<Response | null> {
  const token = await getToken()
  if (!token) return null
  try {
    return await fetch(`${BASE}/api/v2/portfolio${path}`, {
      ...init,
      headers: {
        ...(init.headers ?? {}),
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      cache: 'no-store',
      signal: init.signal ?? AbortSignal.timeout(60_000),
    })
  } catch {
    return null
  }
}
