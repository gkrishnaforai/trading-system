import { requireAdmin } from '@/lib/auth'
import { jobCatalog, jobRuns, systemHealth, auditLog,
         jobQueueStatus, validationValidators, validationRuns,
         openFindings, feedbackItems, quarterBriefs, serviceCatalog,
         perfSummary, outcomeTone, customizationRequests, appErrors,
         type JobRow, type ServiceRow } from '@/lib/admin'
import { JobActions, RunAll, RecoveryActions }
  from '@/components/admin-jobs'
import { ValidationRuns, FindingRow }
  from '@/components/validation-console'
import { FeedbackRow } from '@/components/feedback-inbox'
import { AiBrief } from '@/components/ai-brief'
import { GuidanceBackfill } from '@/components/guidance-backfill'
import AdminFv from '@/components/admin-fv'
import { AdminLlm } from '@/components/admin-llm'
import { AdminPlatform } from '@/components/admin-platform'
import { AdminAdmit } from '@/components/admin-admit'
import { AppErrors } from '@/components/app-errors'

export const dynamic = 'force-dynamic'

function ago(iso?: string | null) {
  if (!iso) return 'never'
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000)
  if (s < 90) return `${Math.floor(s)}s ago`
  if (s < 5400) return `${Math.floor(s / 60)}m ago`
  if (s < 129600) return `${(s / 3600).toFixed(1)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

function until(iso?: string | null) {
  if (!iso) return '—'
  const s = (Date.parse(iso) - Date.now()) / 1000
  if (s < 0) return 'due'
  if (s < 5400) return `in ${Math.floor(s / 60)}m`
  if (s < 129600) return `in ${(s / 3600).toFixed(1)}h`
  return `in ${(s / 86400).toFixed(1)}d`
}

function fmtDur(s?: number | null) {
  if (s == null) return ''
  if (s < 90) return `${Math.round(s)}s`
  return `${(s / 60).toFixed(1)}m`
}

// completion clock time = ran_at + duration — what the user asked
// to SEE, not just "3h ago"
function completedAt(j: { last_run?: string | null; duration_s?: number | null }) {
  if (!j.last_run) return null
  const t = new Date(j.last_run)
  if (j.duration_s) t.setSeconds(t.getSeconds() + j.duration_s)
  return t.toLocaleString('en-US', {
    month: 'short', day: 'numeric', hour: 'numeric',
    minute: '2-digit', timeZone: 'America/New_York',
  }) + ' ET'
}

function JobRowView({ j }: { j: JobRow }) {
  const err = j.last_error
  return (
    <div className="grid grid-cols-12 items-start gap-3 py-3 border-b border-hairline/60 last:border-0">
      <div className="col-span-12 md:col-span-4 min-w-0">
        <div className="flex items-baseline gap-2">
          <span className="text-sm font-semibold text-ink">
            {j.label ?? j.name}
          </span>
          <span className="font-mono text-[10px] text-faint">{j.name}</span>
        </div>
        {j.purpose && (
          <p className="pt-0.5 text-xs text-muted leading-snug">{j.purpose}</p>
        )}
        {Array.isArray(j.depends_on) && j.depends_on.length > 0 && (
          <p className="pt-0.5 font-mono text-[10px] text-faint">
            deps: {j.depends_on.join(', ')}
          </p>
        )}
      </div>
      <div className="col-span-6 md:col-span-2 font-mono text-xs">
        {j.cron ? (
          <>
            <div className="text-ink">{j.cron}</div>
            <div className="text-[10px] text-faint">{j.timezone ?? 'UTC'} · next {until(j.next_run)}</div>
          </>
        ) : (
          <span className="text-faint">manual</span>
        )}
      </div>
      <div className="col-span-3 md:col-span-2 text-xs">
        <span className={`inline-flex items-center gap-1.5 ${j.enabled ? 'text-aggressive' : 'text-faint'}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${j.enabled ? 'bg-aggressive' : 'bg-faint'}`} />
          {j.enabled ? 'on' : 'off'}
        </span>
        {j.running ? (
          <div className="pt-1 font-mono text-[11px] text-accent">
            ● running · started {ago(j.started_at)}
          </div>
        ) : j.status === 'queued' ? (
          <div className="pt-1 font-mono text-[11px] text-caution">
            ◌ queued on ts:jobs — waiting for a worker
          </div>
        ) : (
          <div className={`pt-1 font-mono text-[11px] ${err ? 'text-defensive' : 'text-muted'}`}>
            {err ? '✗' : j.last_run ? '✓' : ''} {ago(j.last_run)}
            {j.duration_s != null && ` · ${fmtDur(j.duration_s)}`}
            {completedAt(j) && (
              <div className="pt-0.5 text-[10px] text-faint">
                done {completedAt(j)}
              </div>
            )}
          </div>
        )}
        {err && (
          <div className="pt-0.5 text-[10px] leading-snug text-defensive">
            {String(err).slice(0, 90)}
          </div>
        )}
      </div>
      <div className="col-span-3 md:col-span-4 flex justify-end">
        <JobActions name={j.name} enabled={!!j.enabled} cron={j.cron ?? null} />
      </div>
    </div>
  )
}

const SERVICE_TONE: Record<string, string> = {
  live: 'text-aggressive',
  planned: 'text-accent',
  blocked: 'text-caution',
  unwired: 'text-faint',
}

function ServiceRowView({ s }: { s: ServiceRow }) {
  return (
    <div className="grid grid-cols-12 items-start gap-3 py-2.5">
      <div className="col-span-12 md:col-span-5 min-w-0">
        <div className="flex items-baseline gap-2">
          <span className="text-sm font-medium text-ink">{s.name}</span>
          <span className={`font-mono text-[10px] ${SERVICE_TONE[s.status ?? ''] ?? 'text-muted'}`}>
            {s.status}
          </span>
        </div>
        {s.purpose && (
          <p className="pt-0.5 text-xs text-muted leading-snug">{s.purpose}</p>
        )}
        {s.note && (
          <p className="pt-0.5 text-[11px] text-faint leading-snug">{s.note}</p>
        )}
      </div>
      <div className="col-span-6 md:col-span-4 font-mono text-[10px]">
        {(s.writes_tables ?? []).length > 0 ? (
          (s.writes_tables ?? []).map((t) => (
            <span key={t} className={
              (s.missing_tables ?? []).includes(t)
                ? 'mr-2 inline-block text-caution'
                : 'mr-2 inline-block text-faint'}>
              {t}{(s.missing_tables ?? []).includes(t) ? ' ✗' : ''}
            </span>
          ))
        ) : (
          <span className="text-faint">—</span>
        )}
      </div>
      <div className="col-span-6 md:col-span-3 font-mono text-[10px] text-faint">
        {s.di_registered && <div>di-registered</div>}
        {(s.consumers ?? []).length > 0
          ? `${(s.consumers ?? []).length} consumer${(s.consumers ?? []).length === 1 ? '' : 's'}`
          : !s.di_registered && 'no consumers'}
      </div>
    </div>
  )
}

/** Page shell — the gate first (non-admin gets the app's 404), then
    the body under a server-side catch. An exception in a fetcher or
    an inline render expression previously surfaced as Next's opaque
    "server-side exception" digest; rendering the real message here
    is safe (admin-only) and tells the operator exactly which read
    path broke. */
export default async function AdminPage() {
  await requireAdmin()
  try {
    return await AdminContent()
  } catch (e) {
    return (
      <main className="mx-auto max-w-4xl px-5 pb-20">
        <section className="mt-10 rounded-xl border border-defensive/40 bg-card px-5 py-4">
          <span className="text-[11px] uppercase tracking-[0.2em] text-defensive">
            Admin console failed to load
          </span>
          <p className="pt-3 font-mono text-xs text-ink break-all">
            {e instanceof Error ? (e.stack ?? e.message) : String(e)}
          </p>
          <p className="pt-3 text-[12px] leading-relaxed text-muted">
            One read path threw — the message above is the real
            server-side exception. Refresh to retry; if it persists,
            this string is what to fix.
          </p>
        </section>
      </main>
    )
  }
}

/** One fetcher rejecting must not kill the console — degrade the
    section to its empty state instead. */
function safe<T>(p: Promise<T>, fb: T): Promise<T> {
  return p.catch(() => fb)
}

async function AdminContent() {
  const [jobs, runs, health, audit, queue, validators, vruns,
         findings, feedback, czreqs, briefs, services, perf, errs] =
    await Promise.all([
    safe(jobCatalog(), []), safe(jobRuns(20), []),
    safe(systemHealth(), null), safe(auditLog(40), []),
    safe(jobQueueStatus(), null), safe(validationValidators(), []),
    safe(validationRuns(20), []), safe(openFindings(100), []),
    safe(feedbackItems('new'), []),
    safe(customizationRequests('new'), []),
    safe(quarterBriefs(), []),
    safe(serviceCatalog(), []), safe(perfSummary(24), null),
    safe(appErrors(true, 50), []),
  ])

  const criticalOpen =
    findings.filter((f) => f.severity === 'fail').length

  const errors = jobs.filter((j) => j.last_error).length
  const scheduled = jobs.filter((j) => j.enabled && j.cron).length
  const silentMin = health?.heartbeat?.silent_min ?? null
  const queued = health?.queue?.pending ?? 0

  return (
    <main className="mx-auto max-w-4xl px-5 pb-20">
      <header className="pt-6 pb-6 flex items-end justify-between gap-4">
        <div>
          <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Ops
          </div>
          <h1 className="pt-3 font-semibold text-display text-ink">
            Admin <span className="text-accent">desk</span>
          </h1>
          <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
            {jobs.length} jobs · {scheduled} scheduled ·{' '}
            {errors > 0
              ? <span className="text-defensive">{errors} last-runs errored</span>
              : <span className="text-aggressive">all last-runs clean</span>}
          </p>
        </div>
        <div className="flex items-center gap-4">
          <a href="/admin/fundamentals"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            SEC↔FMP →
          </a>
          <a href="/admin/access"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            Access →
          </a>
          <a href="/admin/business"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            Business →
          </a>
          <a href="/admin/queue"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            Queue →
          </a>
          <a href="/admin/agents"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            Agents →
          </a>
          <RunAll />
        </div>
      </header>

      {/* system health — the ops heartbeat: scheduler silence, queue
          depth, provider failures, job errors. An off-box watchdog
          (uptime workflow) covers the case where the box itself is
          down and this page can't load at all. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          System
        </div>
        <div className="pt-3 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[13px]">
          <span className={
            silentMin == null ? 'text-faint'
            : silentMin <= 15 ? 'text-aggressive'
            : 'text-defensive'}>
            {silentMin == null
              ? 'heartbeat —'
              : silentMin <= 15
                ? `heartbeat ${Math.round(silentMin)}m ago`
                : `⚠ scheduler silent ${Math.round(silentMin)}m`}
          </span>
          <span className={
            queued <= 500_000 ? 'text-muted' : 'text-defensive'}>
            queue {queued >= 1_000_000
              ? `${(queued / 1_000_000).toFixed(1)}M`
              : queued >= 1_000 ? `${Math.round(queued / 1_000)}k`
              : queued} pending
          </span>
          <span className={
            (health?.job_errors_24h ?? 0) === 0
              ? 'text-muted' : 'text-caution'}>
            {health?.job_errors_24h ?? 0} job errors 24h
          </span>
          <span className={
            (health?.provider_failures_24h?.count ?? 0) <= 50
              ? 'text-muted' : 'text-caution'}>
            {health?.provider_failures_24h?.count ?? 0} provider fails 24h
          </span>
          <span className="text-faint">
            {health?.jobs_last_hour ?? 0} jobs/hr
          </span>
          <span className="ml-auto">
            <RecoveryActions pending={queued} />
          </span>
        </div>
      </section>

      {/* error ledger — every failure the UI shows (client + api 5xx)
          journaled into app_errors, grouped by signature. admin_note
          is the runbook: the fix that worked persists and shows the
          next time the signature fires. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Error runbook
          </span>
          <span className="font-mono text-[11px] text-faint">
            {errs.length} open · grouped by signature
          </span>
        </div>
        <AppErrors errors={errs} />
      </section>

      {/* slow requests — the request_perf_log ledger the timing
          middleware writes. Ranked by total wall-clock burned (n×avg)
          so the paths costing the most real time lead the list; p95
          separates 'consistently slow' from 'one-off stall'. This is
          the triage input for design fixes. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Slow requests
          </span>
          <span className="font-mono text-[11px] text-faint"
            title={perf?.dropped_since_boot
              ? `${perf.dropped_since_boot} rows dropped since boot — the journal sheds load rather than pile up during DB distress; a nonzero count here means the ledger under-counted the slow window`
              : 'buffered single-writer journal — rows dropped only under DB distress'}>
            &gt;1s · {perf?.hours ?? 24}h ·{' '}
            {perf?.by_path?.length ?? 0} routes
            {perf?.dropped_since_boot ? ` · ${perf.dropped_since_boot} dropped` : ''}
          </span>
        </div>
        {(perf?.by_path?.length ?? 0) === 0 ? (
          <p className="pt-3 text-[13px] text-muted">
            No requests over 1s in the window — or the ledger table
            hasn't been migrated on this deployment yet.
          </p>
        ) : (
          <>
            <div className="pt-3 overflow-x-auto">
              <table className="w-full text-[12px]">
                <thead>
                  <tr className="text-left font-mono text-[10px] uppercase tracking-wider text-faint">
                    <th className="pb-1.5 pr-4 font-normal">route</th>
                    <th className="pb-1.5 pr-4 font-normal text-right">n</th>
                    <th className="pb-1.5 pr-4 font-normal text-right">avg</th>
                    <th className="pb-1.5 pr-4 font-normal text-right">p95</th>
                    <th className="pb-1.5 pr-4 font-normal text-right">max</th>
                    <th className="pb-1.5 font-normal text-right">last</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline/60">
                  {perf!.by_path!.map((r, i) => (
                    <tr key={i}>
                      <td className="py-1.5 pr-4 font-mono text-ink">
                        <span className="mr-1.5 text-faint">{r.method}</span>
                        {r.route}
                      </td>
                      <td className="py-1.5 pr-4 text-right font-mono text-muted">
                        {r.n}
                      </td>
                      <td className={`py-1.5 pr-4 text-right font-mono ${
                        (r.avg_ms ?? 0) > 3000 ? 'text-defensive'
                        : (r.avg_ms ?? 0) > 1500 ? 'text-caution'
                        : 'text-muted'}`}>
                        {r.avg_ms != null
                          ? `${(r.avg_ms / 1000).toFixed(1)}s` : '—'}
                      </td>
                      <td className="py-1.5 pr-4 text-right font-mono text-muted">
                        {r.p95_ms != null
                          ? `${(r.p95_ms / 1000).toFixed(1)}s` : '—'}
                      </td>
                      <td className="py-1.5 pr-4 text-right font-mono text-muted">
                        {r.max_ms != null
                          ? `${(r.max_ms / 1000).toFixed(1)}s` : '—'}
                      </td>
                      <td className="py-1.5 text-right font-mono text-faint">
                        {ago(r.last_seen)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(perf?.recent?.length ?? 0) > 0 && (
              <div className="pt-3">
                <div className="text-[10px] uppercase tracking-[0.2em] text-faint">
                  Recent
                </div>
                <div className="divide-y divide-hairline/60">
                  {perf!.recent!.map((r, i) => (
                    <div key={i}
                      className="flex items-baseline justify-between gap-4 py-1 font-mono text-[11px]">
                      <span className="min-w-0 truncate text-muted">
                        <span className="text-faint">{r.method}</span>{' '}
                        {r.path}
                      </span>
                      <span className="shrink-0 text-faint">
                        {r.status ?? ''} ·{' '}
                        {r.ms != null
                          ? `${(r.ms / 1000).toFixed(1)}s` : ''} ·{' '}
                        {ago(r.ts)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </section>

      {/* LLM tier — which model/keys are in effect (db > env),
          classified probe (auth vs quota vs outage), breaker state,
          and the config write path. A dead or expired key fails every
          extractor silently as 'thin evidence' — this card makes the
          tier's health and control explicit. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            LLM
          </span>
          <span className="font-mono text-[11px] text-faint">
            db override → env → default
          </span>
        </div>
        <AdminLlm />
      </section>

      {/* platform — deployment-level knobs that resolve db → env →
          default. app_url feeds every link the mailer builds, so the
          domain is editable here instead of requiring a redeploy. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Platform
          </span>
          <span className="font-mono text-[11px] text-faint">
            db override → env → default
          </span>
        </div>
        <AdminPlatform />
      </section>

      {/* stream workers — the ts:jobs consumer group: how many
          executors are attached, what they're holding, and whether
          the backlog is draining. Reads via go-api's job-queue
          status (the compiled read tier). */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Workers
          </span>
          <span className="font-mono text-[11px] text-faint">
            ts:jobs · python-workers
          </span>
        </div>
        {(() => {
          const g = queue?.stream?.groups_info?.[0]
          const consumers =
            Object.values(queue?.stream?.consumers_by_group ?? {})
              .flat()
          const dlqLen = queue?.dlq?.length ?? 0
          if (!queue || queue.enabled === false || !queue.stream?.exists)
            return (
              <p className="pt-3 text-[13px] text-muted">
                {queue?.enabled === false
                  ? 'Job stream not enabled — jobs run in-process.'
                  : 'Stream metrics unavailable — workers may not be attached (compose profile "workers").'}
              </p>
            )
          return (
            <div className="pt-3 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-[13px]">
              <span className={
                (g?.consumers ?? 0) > 0 ? 'text-aggressive' : 'text-caution'}>
                {g?.consumers ?? 0} consumer{(g?.consumers ?? 0) === 1 ? '' : 's'}
              </span>
              <span className="text-muted">
                stream {queue.stream.length ?? 0} entries
              </span>
              <span className={
                (g?.lag ?? 0) > 0 ? 'text-caution' : 'text-muted'}>
                lag {g?.lag ?? 0}
              </span>
              <span className={
                (g?.pending ?? 0) > 0 ? 'text-caution' : 'text-muted'}>
                {g?.pending ?? 0} in-flight
              </span>
              <span className={
                dlqLen > 0 ? 'text-defensive' : 'text-muted'}>
                dlq {dlqLen}
              </span>
              {consumers.length > 0 && (
                <span className="w-full pt-1 font-mono text-[11px] text-faint">
                  {consumers.map((c) => (
                    <span key={c.name} className="mr-4 inline-block">
                      {c.name} · {c.pending} pend · idle {Math.round(c.idle_ms / 1000)}s
                    </span>
                  ))}
                </span>
              )}
              {(() => {
                // name the queue, not just its depth — ts:jobstate
                // markers make the catalog rows the live queue list
                const queued = jobs.filter((x) => x.status === 'queued')
                  .map((x) => x.name)
                const running = jobs.filter((x) => x.running)
                  .map((x) => x.name)
                return (queued.length > 0 || running.length > 0) && (
                  <div className="w-full pt-1 font-mono text-[11px] space-y-0.5">
                    {running.length > 0 && (
                      <div className="text-accent">
                        running: {running.join(', ')}
                      </div>
                    )}
                    {queued.length > 0 && (
                      <div className="text-caution">
                        queued: {queued.join(', ')}
                      </div>
                    )}
                  </div>
                )
              })()}
            </div>
          )
        })()}
        <div className="pt-3">
          <a href="/admin/queue"
             className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
            Queue watch → live ◌●✓ →
          </a>
        </div>
      </section>

      {/* data validation — each validator audits one pipeline layer
          (sec-ingestion → facts → resolver → statements → health →
          lineage + golden expected-values). Kicks are read-only
          unless repair is checked; findings persist until a scoped
          re-run resolves them. */}
      <section className="mb-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Data validation
          </span>
          <span className={`font-mono text-[11px] ${
            criticalOpen > 0 ? 'text-defensive' : 'text-faint'}`}>
            {findings.length} open · {criticalOpen} critical
          </span>
        </div>
        <div className="pt-3 grid grid-cols-2 gap-x-4 gap-y-1 md:grid-cols-4">
          {validators.map((v) => {
            const a = v.latest_attempt
            const inFlight = a && a.status !== 'completed'
            return (
            <div key={v.name} className="min-w-0 text-xs">
              <span className="font-mono text-[10px] text-faint">
                {v.name}
              </span>
              <div className={`font-medium ${outcomeTone(v.last_run?.outcome)}`}>
                {v.last_run?.outcome ?? 'never run'}
                {v.last_run?.scope_type && v.last_run.scope_type !== 'all' && (
                  <span className="ml-1 font-mono text-[10px] text-faint">scoped</span>
                )}
              </div>
              <div className="font-mono text-[10px] text-faint">
                {v.last_run
                  ? `${ago(v.last_run.started_at)} · ${v.last_run.findings_n ?? 0} findings`
                  : '—'}
              </div>
              {inFlight && (
                <div className={`font-mono text-[10px] ${a.status === 'failed' ? 'text-defensive' : 'text-caution'}`}>
                  {a.status} · {ago(a.started_at)}
                </div>
              )}
            </div>
            )
          })}
        </div>
        <ValidationRuns validators={validators.map((v) => v.name)} />
        {vruns.length > 0 && (
          <div className="pt-3 divide-y divide-hairline/60">
            {vruns.slice(0, 5).map((r) => (
              <div key={r.run_id ?? r.id}
                className="flex items-baseline justify-between gap-4 py-1 text-xs">
                <span className="flex min-w-0 items-center gap-2">
                  <span className={`font-mono text-[10px] ${outcomeTone(r.outcome)}`}>
                    {r.outcome ?? r.status}
                  </span>
                  <span className="font-medium text-ink">{r.validator}</span>
                  <span className="font-mono text-[10px] text-faint">
                    {r.triggered_by}
                  </span>
                </span>
                <span className="shrink-0 font-mono text-faint">
                  {ago(r.started_at)} · {r.findings_n ?? 0} findings
                </span>
              </div>
            ))}
          </div>
        )}
        {findings.length > 0 && (
          <div className="pt-3">
            <div className="text-[10px] uppercase tracking-[0.2em] text-faint">
              Open issues
            </div>
            <div className="divide-y divide-hairline/60">
              {findings.map((f) => <FindingRow key={f.id} f={f} />)}
            </div>
          </div>
        )}
      </section>

      {/* job catalog — schedule + run controls */}
      <section className="rounded-xl border border-hairline bg-card px-5 py-2">
        {jobs.length === 0 ? (
          <p className="py-6 text-sm text-muted">
            No jobs registered — the worker may be unreachable.
          </p>
        ) : (
          jobs.map((j) => <JobRowView key={j.name} j={j} />)
        )}
      </section>

      {/* service catalog — the DRY-check table. Every app/services
          module inventoried: purpose, consumers, write-tables, and
          status. 'planned' rows are the future-implementation base —
          check here before building a new service so nothing is
          duplicated. */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Service catalog
          </span>
          <span className="font-mono text-[11px] text-faint">
            {services.filter((s) => s.status === 'live').length} live ·{' '}
            {services.filter((s) => s.status === 'planned').length} planned ·{' '}
            {services.filter((s) => s.status === 'blocked').length} blocked
          </span>
        </div>
        <div className="pt-3 divide-y divide-hairline/60">
          {services.length === 0 && (
            <p className="py-2 text-sm text-muted">
              Catalog unavailable — the worker may be unreachable.
            </p>
          )}
          {services.map((s) => (
            <ServiceRowView key={s.name} s={s} />
          ))}
        </div>
      </section>

      {/* admit a symbol — the enriched admission path: the worker
          pulls company info, the ticker joins coverage (EDGAR facts,
          pipelines, scores) and every user's symbol search. */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Admit a symbol
          </span>
          <span className="font-mono text-[11px] text-faint">
            universe admission · joins coverage on next pass
          </span>
        </div>
        <div className="pt-3">
          <AdminAdmit />
        </div>
      </section>

      {/* recent dispatcher runs */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Recent runs
        </div>
        <div className="pt-3 divide-y divide-hairline/60">
          {runs.length === 0 && (
            <p className="text-sm text-muted py-2">No runs on record.</p>
          )}
          {runs.map((r, i) => (
            <div key={i} className="flex items-baseline justify-between gap-4 py-1.5 text-xs">
              <span className="flex items-center gap-2 min-w-0">
                <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${r.error ? 'bg-defensive' : 'bg-aggressive'}`} />
                <span className="font-medium text-ink">{r.name}</span>
                {r.error && (
                  <span className="truncate text-defensive">{String(r.error).slice(0, 80)}</span>
                )}
              </span>
              <span className="shrink-0 font-mono text-faint">
                {ago(r.ran_at)}
                {r.duration_s != null && ` · ${fmtDur(r.duration_s)}`}
              </span>
            </div>
          ))}
        </div>
      </section>

      {/* fair-value recompute */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <AdminFv />
      </section>

      {/* sign-ins + account actions — who did what, when */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Sign-ins &amp; actions
        </div>
        <div className="pt-3 divide-y divide-hairline/60">
          {audit.length === 0 && (
            <p className="text-sm text-muted py-2">No events on record.</p>
          )}
          {audit.map((a) => (
            <div key={a.id} className="flex items-baseline justify-between gap-4 py-1.5 text-xs">
              <span className="flex items-center gap-2 min-w-0">
                <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                  a.event?.includes('failed') ? 'bg-defensive' : 'bg-aggressive'}`} />
                <span className="font-medium text-ink">{a.event}</span>
                <span className="truncate text-muted">
                  {a.first_name || a.last_name
                    ? `${a.first_name ?? ''} ${a.last_name ?? ''}`.trim()
                    : a.email ?? '—'}
                  {a.email && (a.first_name || a.last_name) && (
                    <span className="text-faint"> · {a.email}</span>
                  )}
                  {a.role && <span className="text-faint"> · {a.role}</span>}
                </span>
              </span>
              <span className="shrink-0 font-mono text-faint">
                {a.ip && `${a.ip} · `}{ago(a.created_at)}
              </span>
            </div>
          ))}
        </div>
      </section>

      {/* AI quarterly brief — grounded packet → LLM → postcheck.
          flag-gated (AI_QUARTER_BRIEF); results ledger below. */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            AI quarterly brief
          </span>
          <span className="font-mono text-[11px] text-faint">
            {briefs.length} briefs · grounded by packet
          </span>
        </div>
        <AiBrief briefs={briefs} />
      </section>

      {/* filed guidance backfill — sec-filings with a deep window:
          walks 8-K item 2.02 releases through doc_extract so the
          Guidance card on /equity has history, not just next
          quarter's print. Deduped on accession; LLM spend is per
          new release only. */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Filed guidance backfill
          </span>
          <span className="font-mono text-[11px] text-faint">
            sec-filings · deduped per release
          </span>
        </div>
        <GuidanceBackfill />
      </section>

      {/* feedback inbox — user-submitted bugs/feedback/features from
          /feedback; status transitions PATCH through /api/admin */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Feedback inbox
          </span>
          <span className="font-mono text-[11px] text-faint">
            {feedback.length} new
          </span>
        </div>
        <div className="pt-2 divide-y divide-hairline/60">
          {feedback.length === 0 && (
            <p className="py-2 text-sm text-muted">
              Inbox zero — nothing new from users.
            </p>
          )}
          {feedback.map((item) => (
            <FeedbackRow key={item.id} item={item} />))}
        </div>
      </section>

      {/* customization requests — the 'build your own intelligence'
          intake from /customize; read-only surfacing for now, status
          moves via SQL until triage transitions are needed */}
      <section className="mt-6 rounded-xl border border-hairline bg-card px-5 py-4">
        <div className="flex items-baseline justify-between">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Customization requests
          </span>
          <span className="font-mono text-[11px] text-faint">
            {czreqs.length} new
          </span>
        </div>
        <div className="pt-2 divide-y divide-hairline/60">
          {czreqs.length === 0 && (
            <p className="py-2 text-sm text-muted">
              No requests yet — the intake lives at /customize.
            </p>
          )}
          {czreqs.map((r) => (
            <div key={r.id} className="py-2">
              <div className="flex items-baseline justify-between gap-4 text-xs">
                <span className="flex min-w-0 items-center gap-2">
                  <span className="shrink-0 font-mono text-[10px] uppercase text-accent">
                    {r.template}
                  </span>
                  <span className="truncate font-medium text-ink">
                    {r.name}
                  </span>
                  <span className="truncate font-mono text-[10px] text-faint">
                    {r.email}
                  </span>
                  {r.role && (
                    <span className="shrink-0 rounded border border-hairline px-1 font-mono text-[9.5px] uppercase text-faint">
                      {r.role}
                    </span>
                  )}
                  {r.firm && (
                    <span className="truncate font-mono text-[10px] text-muted">
                      {r.firm}
                    </span>
                  )}
                </span>
                <span className="flex shrink-0 items-center gap-2 font-mono text-[10px] text-faint">
                  {r.cadence && <span>{r.cadence}</span>}
                  {r.user_id && <span className="text-muted">acct</span>}
                  <span>
                    {r.created_at
                      ? new Date(r.created_at).toLocaleDateString('en-US',
                          { month: 'short', day: 'numeric' })
                      : ''}
                  </span>
                </span>
              </div>
              <p className="mt-1 whitespace-pre-wrap pl-4 text-[11px] leading-relaxed text-muted">
                {r.prompt}
                {r.focus && (
                  <span className="text-faint"> — watch: {r.focus}</span>
                )}
              </p>
            </div>
          ))}
        </div>
      </section>

      <footer className="mt-16 border-t border-hairline pt-6 text-[11px] text-faint">
        dispatcher ticks every 60s · cron uses each job's timezone ·
        paused jobs still accept manual runs · validation kicks are
        read-only unless repair is checked
      </footer>
    </main>
  )
}
