/** local provider — our Postgres users table + worker-issued JWT.
    Auth calls go to the worker's /users/* routes; the worker mints a
    ~7d JWT held in the mp_token cookie. */
import { BASE } from '../api'
import type {
  AuthProvider, ResetResult, SessionUser, SignResult,
} from './types'

const USERNAME = process.env.MP_LOCAL_USERNAME ?? 'trader'
const PASSWORD = process.env.MP_LOCAL_PASSWORD ?? 'marketpulse-local'
const EMAIL = process.env.MP_LOCAL_EMAIL ?? 'trader@local.dev'

async function postJson(path: string, body: unknown) {
  return fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    cache: 'no-store',
    signal: AbortSignal.timeout(20_000),
  })
}

async function call(path: string, body: unknown): Promise<SignResult> {
  try {
    const res = await postJson(path, body)
    const j = (await res.json().catch(() => ({}))) as {
      access_token?: string
      detail?: string | Array<{ msg?: string }>
      user?: { role?: string; username?: string; email?: string }
    }
    if (!res.ok || !j.access_token) {
      const d = j.detail
      return {
        error: typeof d === 'string' ? d
          : Array.isArray(d) ? (d[0]?.msg ?? 'request failed')
          : 'request failed',
      }
    }
    return {
      token: j.access_token,
      user: {
        role: j.user?.role ?? 'basic',
        username: j.user?.username,
        email: j.user?.email,
      },
    }
  } catch {
    return null
  }
}

export const localProvider: AuthProvider = {
  id: 'local',

  signIn: (email, password) =>
    call('/api/v2/portfolio/users/login',
         { username: email, password }),

  signUp: (firstName, lastName, email, password) =>
    call('/api/v2/portfolio/users/signup', {
      first_name: firstName, last_name: lastName, email, password,
    }),

  requestPasswordReset: async (email) => {
    try {
      return (await postJson(
        '/api/v2/portfolio/users/forgot-password', { email })).ok
    } catch { return false }
  },

  requestUsernameRecovery: async (email) => {
    try {
      return (await postJson(
        '/api/v2/portfolio/users/forgot-username', { email })).ok
    } catch { return false }
  },

  resetPassword: async (token, password): Promise<ResetResult> => {
    try {
      const res = await postJson(
        '/api/v2/portfolio/users/reset-password', { token, password })
      const j = (await res.json().catch(() => ({}))) as {
        detail?: string }
      if (!res.ok) return { error: j.detail ?? 'reset failed' }
      return { ok: true }
    } catch { return null }
  },

  verifyEmail: async (token): Promise<ResetResult> => {
    try {
      const res = await postJson(
        '/api/v2/portfolio/users/verify', { token })
      const j = (await res.json().catch(() => ({}))) as {
        detail?: string; verified?: boolean }
      if (!res.ok) {
        // worker 4xx details are user-safe by contract — pass through
        console.warn('verify-email rejected:', res.status, j)
        return { error: j.detail ?? 'verification failed' }
      }
      return { ok: true }
    } catch (e) {
      console.warn('verify-email unreachable:', e)
      return null
    }
  },

  resendVerification: async (token) => {
    try {
      return (await fetch(
        `${BASE}/api/v2/portfolio/users/resend-verification`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}` },
          cache: 'no-store',
          signal: AbortSignal.timeout(20_000),
        })).ok
    } catch { return false }
  },

  /** Device-account login — the pre-auth shim for server-to-worker
      calls with no user session (internal callers, pre-login
      contexts). MP_DEVICE_ACCOUNT_AUTH=off disables. */
  deviceToken: async () => {
    if (process.env.MP_DEVICE_ACCOUNT_AUTH === 'off') return null
    try {
      let res = await postJson('/api/v2/portfolio/users/login',
        { username: USERNAME, password: PASSWORD })
      if (res.status === 400 || res.status === 401) {
        await postJson('/api/v2/portfolio/users/register', {
          username: USERNAME, email: EMAIL,
          password: PASSWORD, full_name: 'EquityZoom',
        })
        res = await postJson('/api/v2/portfolio/users/login',
          { username: USERNAME, password: PASSWORD })
      }
      if (!res.ok) return null
      const j = (await res.json()) as { access_token?: string }
      return j.access_token ?? null
    } catch {
      return null
    }
  },

  /** local claims are flat: sub/role/username/email/email_verified. */
  claimsToUser: (claims): SessionUser => ({
    id: claims.sub ? String(claims.sub) : undefined,
    role: String(claims.role ?? 'basic'),
    username: claims.username ? String(claims.username) : undefined,
    email: claims.email ? String(claims.email) : undefined,
    emailVerified: Boolean(claims.email_verified),
    surfaces: Array.isArray(claims.surfaces)
      ? claims.surfaces.map(String)
      : undefined,
  }),
}
