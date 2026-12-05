/** UI error contract — every failure a user can see funnels here.

    Two jobs:
      1. friendlyError — map (status, body) → copy a person can act
         on. 4xx `detail` strings pass through (the worker writes
         them for users); 5xx and transport failures get fixed copy —
         internals never render.
      2. reportError — journal the incident to /api/errors so the
         admin runbook sees what users actually hit. Best-effort:
         reporting must never mask or recurse into the error itself.
*/

const STATUS_COPY: Record<number, string> = {
  400: 'That request didn\u2019t look right — please try again.',
  401: 'Your session expired — sign in again to continue.',
  403: 'You don\u2019t have access to that.',
  404: 'That page or data wasn\u2019t found.',
  405: 'That action isn\u2019t available right now.',
  409: 'That conflicts with existing data — refresh and try again.',
  422: 'That request didn\u2019t look right — please refresh and try again.',
  429: 'Too many requests — wait a moment and try again.',
  502: 'The service is unreachable right now — try again in a moment.',
  503: 'The service is temporarily down — try again in a moment.',
  504: 'That took too long — try again in a moment.',
}

const GENERIC =
  'Something went wrong on our side — we\u2019ve logged it and will look into it.'

/** Some endpoints write structured detail — {message, used, limit,
    upgrade_to} for plan limits. The user's copy lives in .message;
    the rest of the dict is machine context. */
function detailMessage(detail: unknown): string | null {
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object') {
    const m = (detail as { message?: unknown }).message
    if (typeof m === 'string') return m
  }
  return null
}

/** The text a user sees for a failed Response. For 4xx the worker's
    `detail` is author-written for users and passes through; for 5xx
    the server already sanitized and may attach a `ref` we surface so
    a report joins to the ledger row. */
export async function friendlyError(res: Response): Promise<string> {
  let body: { detail?: unknown; error?: unknown; ref?: string } = {}
  const text = await res.text().catch(() => '')
  try { body = text ? JSON.parse(text) : {} } catch { /* non-JSON */ }

  const detail = detailMessage(body.detail)
    ?? (typeof body.error === 'string' ? body.error : null)

  // a dead session is a redirect, not a message — bounce to login and
  // give the caller the copy in case the navigation is delayed
  if (res.status === 401 && typeof window !== 'undefined') {
    const next = window.location.pathname + window.location.search
    window.location.assign(
      `/login?next=${encodeURIComponent(next)}&reason=expired`)
    return STATUS_COPY[401]
  }

  let msg: string
  if (res.status < 500 && detail && detail.length < 200)
    msg = detail
  else
    msg = STATUS_COPY[res.status] ?? GENERIC
  if (body.ref) msg += ` (ref ${body.ref})`

  if (res.status !== 401) {           // the redirect IS the report
    reportError({
      kind: 'client', apiPath: res.url, httpStatus: res.status,
      message: msg,
      detail: { raw: (detail ?? text).slice(0, 1500) },
    })
  }
  return msg
}

/** Same contract for call sites that already parsed the body —
    pickError(j, res.status). 5xx never shows detail; the ref still
    surfaces. Server-side failures are journaled; a 4xx detail was
    written for the user and stays. */
export function pickError(j: unknown, status?: number): string {
  const b = (j ?? {}) as {
    detail?: unknown; error?: unknown; ref?: string }
  const detail = detailMessage(b.detail)
    ?? (typeof b.error === 'string' ? b.error : null)
  const s = status ?? 0
  let msg: string
  if (s >= 500 || !detail || detail.length >= 200)
    msg = STATUS_COPY[s] ?? GENERIC
  else
    msg = detail
  if (b.ref) msg += ` (ref ${b.ref})`
  if (s >= 500) {
    reportError({
      kind: 'client', httpStatus: s, message: msg,
      detail: { raw: String(detail ?? '').slice(0, 1500) },
    })
  }
  return msg
}

/** Network-throw variant — fetch rejected (offline, DNS, timeout). */
export function networkError(e: unknown): string {
  reportError({
    kind: 'client', message: 'Network problem — check your '
      + 'connection and try again.',
    detail: { raw: String(e).slice(0, 500) },
  })
  return 'Network problem — check your connection and try again.'
}

export type ErrorReport = {
  kind?: 'client' | 'boundary' | 'contract'
  pagePath?: string
  apiPath?: string
  httpStatus?: number
  message: string
  detail?: Record<string, unknown>
  ref?: string
}

/** Fire-and-forget POST to the ledger. Failure is swallowed — an
    error reporter that errors is worse than no reporter. */
export function reportError(r: ErrorReport) {
  try {
    const payload = {
      kind: r.kind ?? 'client',
      page_path: r.pagePath ??
        (typeof window !== 'undefined' ? window.location.pathname : ''),
      api_path: r.apiPath ?? '',
      http_status: r.httpStatus ?? null,
      message: r.message.slice(0, 300),
      detail: r.detail ?? {},
      ref: r.ref ?? '',
    }
    fetch('/api/errors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      keepalive: true,          // survives the 401→login navigation
    }).catch(() => {})
  } catch { /* never recurse */ }
}
