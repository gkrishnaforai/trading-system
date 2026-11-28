/** Provider registry — AUTH_PROVIDER picks the backend. PURE (no
    next/headers): middleware runs at the edge and needs the same
    claim normalization as server components. */
import { decodeClaims, expired } from './claims'
import { localProvider } from './local'
import { supabaseProvider } from './supabase'
import type { AuthProvider, SessionUser } from './types'

export const AUTH_PROVIDER = process.env.AUTH_PROVIDER ?? 'local'

const PROVIDERS: Record<string, AuthProvider> = {
  local: localProvider,
  supabase: supabaseProvider,
}

export function provider(): AuthProvider {
  return PROVIDERS[AUTH_PROVIDER] ?? PROVIDERS.local
}

/** Session cookie's claims → SessionUser via the active provider's
    claim mapping — null when there's no valid session. Shared by
    middleware (routing decisions) and getUser (page identity) so a
    claim-shape change lands in exactly one place. */
export function sessionUserFromToken(
  token: string | null,
): SessionUser | null {
  const claims = decodeClaims(token)
  if (!claims || expired(token)) return null
  return provider().claimsToUser(claims)
}
