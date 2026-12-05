/** supabase provider — GoTrue REST directly (no SDK dependency).
    Flip with AUTH_PROVIDER=supabase + SUPABASE_URL + SUPABASE_ANON_KEY
    (the anon key is safe server-side; user calls carry the session
    JWT the same as local — the worker verifies it provider-side).

    Claim layout differs from local: role lives in app_metadata.role,
    username in user_metadata.username — claimsToUser is the only
    place that mapping exists. */
import type {
  AuthProvider, ResetResult, SessionUser, SignResult,
} from './types'

const SUPA_URL = (process.env.SUPABASE_URL ??
  process.env.NEXT_PUBLIC_SUPABASE_URL ?? '').replace(/\/$/, '')
const KEY = process.env.SUPABASE_ANON_KEY ??
  process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? ''

function req(path: string, body: unknown, bearer?: string) {
  return fetch(`${SUPA_URL}/auth/v1${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      apikey: KEY,
      ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
    },
    body: JSON.stringify(body),
    cache: 'no-store',
    signal: AbortSignal.timeout(20_000),
  })
}

type SupaSession = {
  access_token?: string
  user?: {
    id?: string; email?: string
    app_metadata?: { role?: string }
    user_metadata?: { username?: string; first_name?: string }
  }
  error_description?: string
  msg?: string
}

function sessionUser(u: SupaSession['user']): SessionUser {
  return {
    id: u?.id,
    role: u?.app_metadata?.role ?? 'basic',
    username: u?.user_metadata?.username ?? u?.user_metadata?.first_name,
    email: u?.email,
  }
}

async function sign(res: Response): Promise<SignResult> {
  const j = (await res.json().catch(() => ({}))) as SupaSession
  if (!res.ok || !j.access_token) {
    return { error: j.error_description ?? j.msg ?? 'sign-in failed' }
  }
  return { token: j.access_token, user: sessionUser(j.user) }
}

export const supabaseProvider: AuthProvider = {
  id: 'supabase',

  signIn: (email, password) =>
    req('/token?grant_type=password', { email, password }).then(sign)
      .catch(() => null),

  signUp: async (firstName, lastName, email, password) => {
    try {
      // GoTrue returns the session directly when confirm-email is off;
      // when on, there's no access_token and the user must verify
      // first — surface that as a clean error, not a fake session.
      const res = await req('/signup', {
        email, password,
        data: { first_name: firstName, last_name: lastName,
                username: `${firstName}${lastName}` },
      })
      return sign(res)
    } catch { return null }
  },

  requestPasswordReset: async (email) => {
    try { return (await req('/recover', { email })).ok }
    catch { return false }
  },

  // Supabase signs in by email — there is no username to recover;
  // same-answer shape preserved so the flow can't enumerate.
  requestUsernameRecovery: async (_email) => true,

  /** The emailed recovery link carries a one-time access_token — that
      token IS the bearer for the password write. */
  resetPassword: async (token, password): Promise<ResetResult> => {
    try {
      const res = await fetch(`${SUPA_URL}/auth/v1/user`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          apikey: KEY, Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ password }),
        cache: 'no-store',
        signal: AbortSignal.timeout(20_000),
      })
      if (!res.ok) {
        const j = await res.json().catch(() => ({})) as { msg?: string }
        return { error: j.msg ?? 'reset failed' }
      }
      return { ok: true }
    } catch { return null }
  },

  /** Email-link verification is handled by the Supabase-hosted
      redirect — the app only consumes the session it lands with. */
  verifyEmail: async (_token) => ({ ok: true }),

  resendVerification: async (_token) => {
    // GoTrue /resend wants { type, email } — our signature carries the
    // session token; the user's email is inside it.
    try {
      const seg = _token.split('.')[1]
      const b64 = seg.replace(/-/g, '+').replace(/_/g, '/')
      const claims = JSON.parse(
        atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4)))
      const email = claims.email
      if (!email) return false
      return (await req('/resend',
        { type: 'signup', email: String(email) })).ok
    } catch { return false }
  },

  // no device account in Supabase — server-internal callers need a
  // service-role token managed outside this seam if ever required.
  deviceToken: async () => null,

  claimsToUser: (claims): SessionUser => {
    const appMeta = (claims.app_metadata ?? {}) as Record<string, unknown>
    const userMeta = (claims.user_metadata ?? {}) as Record<string, unknown>
    return {
      id: claims.sub ? String(claims.sub) : undefined,
      role: String(appMeta.role ?? 'basic'),
      username: userMeta.username ? String(userMeta.username) : undefined,
      email: claims.email ? String(claims.email) : undefined,
      emailVerified: Boolean(claims.email_confirmed_at),
    }
  },
}
