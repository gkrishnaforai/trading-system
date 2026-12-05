/** Auth provider contract — swap AUTH_PROVIDER env to change the
    backend; every call site talks to this interface, never to a
    provider's SDK/REST shape. */

export type SessionUser = {
  id?: string
  role: string
  username?: string
  email?: string
  emailVerified?: boolean
  /** role's grantable surfaces, stamped into the JWT at login from
      roles.permissions — edited in /admin/access, no DB hit here. */
  surfaces?: string[]
}

/** { token, user } on success | { error } clean reject | null = provider down. */
export type SignResult =
  { token: string; user: SessionUser } | { error: string } | null

export type ResetResult = { ok: true } | { error: string } | null

export interface AuthProvider {
  readonly id: string

  signIn(email: string, password: string): Promise<SignResult>
  signUp(firstName: string, lastName: string,
         email: string, password: string): Promise<SignResult>

  /** Recovery — always same-answer (anti-enumeration); provider
      decides whether mail leaves. */
  requestPasswordReset(email: string): Promise<boolean>
  requestUsernameRecovery(email: string): Promise<boolean>
  resetPassword(token: string, password: string): Promise<ResetResult>

  /** Email-ownership proof; token semantics are the provider's.
      ResetResult so the upstream's user-safe reason reaches the
      page — a collapsed boolean made every failure identical. */
  verifyEmail(token: string): Promise<ResetResult>
  resendVerification(token: string): Promise<boolean>

  /** Server-side session for internal callers with no user cookie —
      local's device account; most providers return null. */
  deviceToken(): Promise<string | null>

  /** JWT claims → SessionUser. Claim layout is provider-specific
      (local puts role/username flat; supabase nests them in
      app_metadata/user_metadata) — this is the ONLY place that
      knowledge lives. */
  claimsToUser(claims: Record<string, unknown>): SessionUser
}
