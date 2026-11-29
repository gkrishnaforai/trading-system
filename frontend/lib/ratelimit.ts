import { NextRequest, NextResponse } from 'next/server'

type Bucket = { count: number; resetAt: number }
const buckets = new Map<string, Bucket>()

/** Fixed-window limiter, in-memory — fine because the frontend runs as
    one container; a restart resets the counters, which only loosens
    briefly. Returns { ok } or { ok: false, retryAfter } seconds. */
export function rateLimit(key: string, limit: number, windowSec: number):
    { ok: true } | { ok: false; retryAfter: number } {
  const now = Date.now()
  if (buckets.size > 10_000) {
    for (const [k, b] of buckets) {
      if (b.resetAt <= now) buckets.delete(k)
    }
  }
  const b = buckets.get(key)
  if (!b || b.resetAt <= now) {
    buckets.set(key, { count: 1, resetAt: now + windowSec * 1000 })
    return { ok: true }
  }
  b.count += 1
  if (b.count > limit) {
    return { ok: false, retryAfter: Math.ceil((b.resetAt - now) / 1000) }
  }
  return { ok: true }
}

export function clientIp(req: NextRequest): string {
  // Traefik appends the real client IP last — an attacker-supplied XFF
  // value lands earlier in the list, so the LAST entry is trusted.
  const fwd = req.headers.get('x-forwarded-for')
  return fwd?.split(',').pop()?.trim()
      || req.headers.get('x-real-ip') || 'unknown'
}

export function tooManyRequests(retryAfter: number) {
  return NextResponse.json(
    { error: `too many attempts — retry in ${retryAfter}s` },
    { status: 429, headers: { 'Retry-After': String(retryAfter) } })
}

/** IP-keyed check for auth routes. Returns the 429 response to send,
    or null when the request may proceed. */
export function limitAuthIp(req: NextRequest, scope: string,
    limit: number, windowSec: number) {
  const r = rateLimit(`${scope}:${clientIp(req)}`, limit, windowSec)
  return r.ok ? null : tooManyRequests(r.retryAfter)
}

/** Identity-keyed check (email/token) — bounds an attack that rotates
    IPs against one account, at the cost of a throttling-DoS a real user
    can outwait. Same contract as limitAuthIp. */
export function limitAuthKey(scope: string, key: string,
    limit: number, windowSec: number) {
  const r = rateLimit(`${scope}:${key}`, limit, windowSec)
  return r.ok ? null : tooManyRequests(r.retryAfter)
}
