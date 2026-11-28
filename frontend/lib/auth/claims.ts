/** JWT claim helpers — PURE, no next/headers: middleware (edge) and
    lib/session (node) share these. Signature verification happens
    upstream (worker verifies on every authed call); decode is enough
    for routing/display decisions. atob works in both runtimes —
    Buffer does not exist at the edge. */

export function decodeClaims(
  token: string | null,
): Record<string, unknown> | null {
  if (!token) return null
  try {
    const seg = token.split('.')[1]
    const b64 = seg.replace(/-/g, '+').replace(/_/g, '/')
    const pad = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
    return JSON.parse(atob(pad))
  } catch {
    return null
  }
}

export function expired(token: string | null, skewS = 60): boolean {
  const exp = decodeClaims(token)?.exp
  if (typeof exp !== 'number') return true
  return exp * 1000 <= Date.now() + skewS * 1000
}
