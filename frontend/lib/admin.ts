import { getRaw } from './api'
import { friendlyError } from './errors'

export type JobRow = {
  name: string
  label?: string
  purpose?: string
  kind?: string
  cron?: string | null
  timezone?: string | null
  enabled?: boolean
  depends_on?: string[] | null
  priority?: number
  last_run?: string | null
  last_error?: string | null
  duration_s?: number | null
  next_run?: string | null
  running?: boolean
  started_at?: string | null
  status?: string | null        // 'queued' rides ts:jobstate between kick and pickup
}

export type JobRun = {
  name: string
  ran_at?: string
  duration_s?: number | null
  error?: string | null
  result?: unknown
}

// -- validation console ------------------------------------------------------

export type ValidationRun = {
  id?: number
  run_id?: string
  validator?: string
  outcome?: string | null
  status?: string
  checks_run?: number | null
  checks_failed?: number | null
  findings_n?: number | null
  triggered_by?: string
  started_at?: string
  completed_at?: string | null
  duration_s?: number | null
  error?: string | null
  scope_type?: string | null
}

export type ValidatorRow = {
  name: string
  label?: string
  last_run?: ValidationRun | null
  latest_attempt?: ValidationRun | null
}

export type ValidationFinding = {
  id?: number
  run_id?: string
  validator?: string
  rule?: string
  severity?: string
  entity_type?: string
  entity_id?: string
  fingerprint?: string
  expected?: unknown
  actual?: unknown
  detail?: Record<string, unknown>
  evidence_refs?: Record<string, unknown>
  suggested_action?: string | null
  created_at?: string
}

const OUTCOME_TONE: Record<string, string> = {
  pass: 'text-aggressive',
  pass_with_warnings: 'text-caution',
  fail: 'text-defensive',
  insufficient_data: 'text-faint',
}

/** Pure tone map — lives in a server-safe module (not a 'use
    client' file) because server components call it during render;
    a client reference is only usable as a JSX component. */
export function outcomeTone(outcome?: string | null) {
  return OUTCOME_TONE[outcome ?? ''] ?? 'text-muted'
}

export async function validationValidators(): Promise<ValidatorRow[]> {
  const j = await getRaw<{ validators?: ValidatorRow[] }>(
    '/admin/validation/validators', { fresh: true })
  return j?.validators ?? []
}

export async function validationRuns(limit = 20): Promise<ValidationRun[]> {
  const j = await getRaw<{ runs?: ValidationRun[] }>(
    `/admin/validation/runs?limit=${limit}`, { fresh: true })
  return j?.runs ?? []
}

export async function openFindings(limit = 100): Promise<ValidationFinding[]> {
  const j = await getRaw<{ findings?: ValidationFinding[] }>(
    `/admin/validation/findings?open_only=1&limit=${limit}`,
    { fresh: true })
  return j?.findings ?? []
}

// -- service catalog (the DRY-check reference) --------------------------------

export type ServiceRow = {
  name: string
  purpose?: string
  status?: string          // live | blocked | unwired | planned
  writes_tables?: string[]
  missing_tables?: string[]
  consumers?: string[]
  di_registered?: boolean
  note?: string
}

export async function serviceCatalog(): Promise<ServiceRow[]> {
  const j = await getRaw<{ services?: ServiceRow[] }>(
    '/admin/service-catalog', { fresh: true })
  return j?.services ?? []
}

// -- feedback inbox ----------------------------------------------------------

export type FeedbackItem = {
  id: number
  user_id?: string | null
  kind?: string
  title?: string
  body?: string | null
  page_url?: string | null
  status?: string
  admin_note?: string | null
  created_at?: string
}

export async function feedbackItems(status?: string): Promise<FeedbackItem[]> {
  const j = await getRaw<{ items?: FeedbackItem[] }>(
    `/admin/feedback${status ? `?status=${status}` : ''}`,
    { fresh: true })
  return j?.items ?? []
}

// -- customization requests — 'build your own intelligence' intake -----------

export type CustomizeRequestItem = {
  id: number
  user_id?: string | null
  name?: string
  email?: string
  role?: string | null
  firm?: string | null
  template?: string
  prompt?: string
  focus?: string | null
  cadence?: string | null
  status?: string
  admin_note?: string | null
  created_at?: string
}

export async function customizationRequests(
  status?: string): Promise<CustomizeRequestItem[]> {
  const j = await getRaw<{ items?: CustomizeRequestItem[] }>(
    `/admin/customization-requests${status ? `?status=${status}` : ''}`,
    { fresh: true })
  return j?.items ?? []
}

// -- AI quarterly briefs -----------------------------------------------------

export type QuarterBrief = {
  symbol?: string
  period_end?: string
  version?: number
  brief?: {
    headline?: string
    summary?: string
    reported?: { metric?: string; value?: unknown;
                 evidence?: string }[]
    guidance?: { claim?: string; direction?: string;
                 evidence?: string }[]
    sentiment?: { label?: string; signals?: string[] }
    dividend?: { per_share?: number | null;
                 change?: string | null;
                 coverage?: number | null }
    gaps?: string[]
  }
  model?: string
  status?: string
  dropped_claims?: unknown[] | null
  created_at?: string
}

export async function quarterBriefs(symbols?: string,
                                    limit = 50): Promise<QuarterBrief[]> {
  const j = await getRaw<{ briefs?: QuarterBrief[] }>(
    `/admin/quarter-briefs?limit=${limit}` +
      (symbols ? `&symbols=${encodeURIComponent(symbols)}` : ''),
    { fresh: true })
  return j?.briefs ?? []
}

/** Error body for a failed kick — delegates to the shared contract:
    status-mapped friendly copy, 4xx detail passthrough, 401 → login
    redirect, and every shown error journaled to the runbook ledger.
    Named resError for the dozens of existing call sites. */
export async function resError(res: Response): Promise<string> {
  return friendlyError(res)
}

export async function jobCatalog(): Promise<JobRow[]> {
  const j = await getRaw<{ jobs?: JobRow[] }>(
    '/api/v1/board/jobs/catalog', { fresh: true })
  return j?.jobs ?? []
}

export async function jobRuns(limit = 25): Promise<JobRun[]> {
  const j = await getRaw<{ runs?: JobRun[] }>(
    `/api/v1/board/jobs/runs?limit=${limit}`, { fresh: true })
  return j?.runs ?? []
}

// -- app_errors — the UI/API error ledger (admin runbook) -------------

export type AppError = {
  id?: number
  signature?: string
  kind?: string               // client | boundary | api | contract
  ref?: string | null
  page_path?: string | null
  api_path?: string | null
  http_status?: number | null
  message?: string | null
  detail?: Record<string, unknown>
  user_id?: string | null
  email?: string | null
  role?: string | null
  occurrences?: number
  first_seen?: string
  last_seen?: string
  resolved_at?: string | null
  resolved_by?: string | null
  resolution_note?: string | null
  admin_note?: string | null
}

export async function appErrors(openOnly = true,
                                limit = 50): Promise<AppError[]> {
  const j = await getRaw<{ errors?: AppError[] }>(
    `/api/v1/board/errors?open_only=${openOnly ? 1 : 0}` +
    `&limit=${limit}`, { fresh: true })
  return j?.errors ?? []
}

export async function resolveAppError(
  id: number, note?: string): Promise<boolean> {
  const res = await fetch(`/api/admin/errors/${id}/resolve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note: note ?? '' }),
  })
  return res.ok
}

export async function noteAppError(
  id: number, note: string): Promise<boolean> {
  const res = await fetch(`/api/admin/errors/${id}/note`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ note }),
  })
  return res.ok
}

export type AuditEvent = {
  id?: number
  user_id?: string | null
  email?: string | null
  event?: string
  detail?: Record<string, unknown>
  ip?: string | null
  user_agent?: string | null
  created_at?: string
  first_name?: string | null
  last_name?: string | null
  role?: string | null
}

export async function auditLog(limit = 40): Promise<AuditEvent[]> {
  const j = await getRaw<{ events?: AuditEvent[] }>(
    `/api/v1/board/audit-log?limit=${limit}`, { fresh: true })
  return j?.events ?? []
}

export type SystemHealth = {
  heartbeat?: { last_job_at?: string | null; silent_min?: number | null }
  queue?: { pending?: number; failed?: number }
  provider_failures_24h?: { count?: number; providers?: number }
  job_errors_24h?: number
  jobs_last_hour?: number
}

export async function systemHealth(): Promise<SystemHealth | null> {
  return getRaw<SystemHealth>(
    '/api/v1/board/system-health', { fresh: true })
}

export type PerfPath = {
  route?: string | null
  method?: string | null
  n?: number
  avg_ms?: number | null
  p95_ms?: number | null
  max_ms?: number | null
  last_seen?: string | null
}

export type PerfRecent = {
  ts?: string | null
  method?: string | null
  path?: string | null
  route?: string | null
  ms?: number | null
  status?: number | null
}

export type PerfSummary = {
  hours?: number
  by_path?: PerfPath[]
  recent?: PerfRecent[]
  dropped_since_boot?: number
}

export async function perfSummary(hours = 24): Promise<PerfSummary | null> {
  return getRaw<PerfSummary>(
    `/api/v1/board/perf?hours=${hours}`, { fresh: true })
}

// ---- go-api reads (the compiled read tier) --------------------------------
// Server-side fetch to the docker-internal service — the reference
// pattern for new go-api-backed surfaces.

const GO_BASE =
  process.env.GO_API_URL ?? 'http://localhost:8000'

export type QueueConsumer = {
  name: string
  pending: number
  idle_ms: number
  inactive: number
}

export type JobQueueStatus = {
  enabled?: boolean
  message?: string
  stream?: {
    exists?: boolean
    length?: number
    groups?: number
    groups_info?: {
      name: string; consumers: number; pending: number
      lag?: number; last_delivered_id?: string
    }[]
    consumers_by_group?: Record<string, QueueConsumer[]>
    error?: string
  } | null
  dlq?: { exists?: boolean; length?: number } | null
  server_ts?: string
}

export async function jobQueueStatus(): Promise<JobQueueStatus | null> {
  try {
    const r = await fetch(`${GO_BASE}/api/v1/admin/job-queue/status`,
      { cache: 'no-store' })
    if (!r.ok) return null
    return (await r.json()) as JobQueueStatus
  } catch { return null }
}

// -- business alerts (admin/business) ----------------------------------------

export type BizTrigger = {
  id: number
  symbol?: string | null
  rule_id?: string
  category?: string
  severity?: string
  period_end?: string | null
  accn?: string | null
  form_type?: string | null
  metric?: string | null
  value?: number | null
  delta_pct?: number | null
  created_at?: string
  persons?: { name?: string; title?: string; change?: string }[] | null
  claims_n?: number | null
}

export type BizFormD = {
  cik: string
  accn?: string | null
  issuer_name?: string
  industry_group?: string | null
  is_pooled_fund?: boolean
  amount_sold?: number | null
  offering_amount?: number | null
  investor_count?: number | null
  city?: string | null
  state_or_country?: string | null
  filing_date?: string | null
  sale_date?: string | null
  phone?: string | null
  website?: string | null
  verified?: boolean | null
}

export type BizLeader = {
  symbol?: string | null
  person_name?: string
  person_title?: string | null
  change_type?: string | null
  effective?: string | null
  filing_date?: string | null
  accn?: string | null
}

export type BizProduct = {
  id: number
  user_id?: string
  vertical?: string
  product_desc?: string
  play_types?: string[]
  industries?: string[] | null
  states?: string[] | null
  min_sold?: number | null
  active?: boolean
  created_at?: string
}

export type BizOverview = {
  triggers_7d?: number
  triggers_by_category_30d?: Record<string, number>
  form_d_total?: number
  form_d_30d?: number
  leadership_30d?: number
  persona_alerts?: number
  active_products?: number
  domains?: { w?: number; n?: number }
}

export type BizConfig = {
  config: Record<string, unknown>
  defaults: Record<string, unknown>
}

export async function businessOverview(): Promise<BizOverview | null> {
  return getRaw<BizOverview>(
    '/api/v1/board/business/overview', { fresh: true })
}

export async function businessTriggers(limit = 40): Promise<BizTrigger[]> {
  const j = await getRaw<{ items?: BizTrigger[] }>(
    `/api/v1/board/business/triggers?limit=${limit}`, { fresh: true })
  return j?.items ?? []
}

export async function businessFormD(limit = 40): Promise<BizFormD[]> {
  const j = await getRaw<{ items?: BizFormD[] }>(
    `/api/v1/board/business/formd?limit=${limit}`, { fresh: true })
  return j?.items ?? []
}

export async function businessLeadership(limit = 40): Promise<BizLeader[]> {
  const j = await getRaw<{ items?: BizLeader[] }>(
    `/api/v1/board/business/leadership?limit=${limit}`, { fresh: true })
  return j?.items ?? []
}

export async function businessProducts(): Promise<BizProduct[]> {
  const j = await getRaw<{ items?: BizProduct[] }>(
    '/api/v1/board/business/products', { fresh: true })
  return j?.items ?? []
}

export async function businessIndustries(): Promise<string[]> {
  const j = await getRaw<{ industries?: string[] }>(
    '/api/v1/board/business/products', { fresh: true })
  return j?.industries ?? []
}

export async function businessConfig(): Promise<BizConfig | null> {
  return getRaw<BizConfig>('/api/v1/board/business/config',
                           { fresh: true })
}
