import { requireAdmin } from '@/lib/auth'
import { businessOverview, businessTriggers, businessFormD,
         businessLeadership, businessProducts, businessIndustries,
         businessConfig, jobCatalog, type JobRow } from '@/lib/admin'
import { JobActions } from '@/components/admin-jobs'
import { ProductManager, BusinessConfigForm, BackfillKick,
         CompanyBrowser } from '@/components/admin-business'
import { DeckSection, DeckStat } from '@/components/deck'

export const dynamic = 'force-dynamic'

function safe<T>(p: Promise<T>, fb: T): Promise<T> {
  return p.catch(() => fb)
}

function ago(iso?: string | null) {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (s < 90) return `${Math.round(s)}s`
  if (s < 5400) return `${Math.round(s / 60)}m`
  if (s < 129600) return `${(s / 3600).toFixed(1)}h`
  return `${Math.round(s / 86400)}d`
}

const fmtM = (v?: number | null) =>
  v == null ? '—' : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B`
    : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M`
    : `$${Math.round(v / 1e3)}K`

/** Jobs on the business pipeline — the ones this page schedules. */
const BIZ_JOBS = new Set([
  'trigger-scan', 'formd-scan', 'formd-backfill',
  'formd-enrich', 'persona-scan',
])

function BizJobRow({ j }: { j: JobRow }) {
  const err = j.last_error
  return (
    <div className="grid grid-cols-12 items-start gap-3 py-2">
      <div className="col-span-5 md:col-span-4 min-w-0">
        <div className="text-sm font-medium text-ink truncate">
          {j.label ?? j.name}
        </div>
        <div className="font-mono text-[10px] text-faint">{j.name}</div>
      </div>
      <div className="col-span-4 md:col-span-2 font-mono text-[11px] text-muted">
        {j.cron ?? 'manual'}
      </div>
      <div className="col-span-3 md:col-span-2 text-xs">
        <span className={j.enabled ? 'text-aggressive' : 'text-faint'}>
          {j.enabled ? '● on' : '○ off'}
        </span>
        <div className={`pt-0.5 font-mono text-[10px] ${err ? 'text-defensive' : 'text-muted'}`}>
          {err ? `✗ ${ago(j.last_run)}` : j.last_run ? `✓ ${ago(j.last_run)}` : 'never ran'}
        </div>
      </div>
      <div className="col-span-12 md:col-span-4 flex justify-end">
        <JobActions name={j.name} enabled={!!j.enabled} cron={j.cron ?? null} />
      </div>
    </div>
  )
}

async function BusinessContent() {
  const [ov, trigs, formd, leaders, products, inds, cfg, jobs] =
    await Promise.all([
      safe(businessOverview(), null),
      safe(businessTriggers(40), []),
      safe(businessFormD(40), []),
      safe(businessLeadership(40), []),
      safe(businessProducts(), []),
      safe(businessIndustries(), []),
      safe(businessConfig(), null),
      safe(jobCatalog(), []),
    ])

  const bizJobs = jobs.filter((j) => BIZ_JOBS.has(j.name))
  const cats = ov?.triggers_by_category_30d ?? {}

  return (
    <main className="mx-auto max-w-4xl px-5 pb-20">
      <header className="pt-6 pb-6 flex items-end justify-between gap-4">
        <div>
          <div className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Ops
          </div>
          <h1 className="pt-3 font-semibold text-display text-ink">
            Admin <span className="text-accent">business</span>
          </h1>
          <p className="pt-3 max-w-xl text-[13px] leading-relaxed text-muted">
            filings → signals → persona angles.{' '}
            {ov?.triggers_7d ?? 0} triggers this week ·{' '}
            {ov?.form_d_total ?? 0} Form D raises ledgered ·{' '}
            {ov?.active_products ?? 0} active subscriber products
          </p>
        </div>
        <a href="/admin"
          className="text-[11px] font-semibold uppercase tracking-wider text-muted hover:text-accent transition-colors">
          ← Admin
        </a>
      </header>

      <section className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
        <DeckStat label="triggers / 7d"
          value={String(ov?.triggers_7d ?? 0)} />
        <DeckStat label="Form D / 30d"
          value={String(ov?.form_d_30d ?? 0)} />
        <DeckStat label="exec moves / 30d"
          value={String(ov?.leadership_30d ?? 0)} />
        <DeckStat label="domains resolved"
          value={`${ov?.domains?.w ?? 0}/${ov?.domains?.n ?? 0}`} />
      </section>

      <DeckSection title="pipeline — schedule + run"
        right={<span className="font-mono text-[10px] text-faint">
          {bizJobs.length} jobs</span>}>
        <div className="divide-y divide-hairline/60">
          {bizJobs.map((j) => <BizJobRow key={j.name} j={j} />)}
        </div>
      </DeckSection>

      <DeckSection title="Form D seed — state scope"
        right={<span className="font-mono text-[10px] text-faint">
          backfill never alerts</span>}>
        <BackfillKick />
      </DeckSection>

      <DeckSection title="engine config"
        right={<span className="font-mono text-[10px] text-faint">
          live at next run</span>}>
        <BusinessConfigForm config={cfg?.config ?? {}} />
      </DeckSection>

      <DeckSection title="subscriber products"
        right={<span className="font-mono text-[10px] text-faint">
          persona translate targets</span>}>
        <ProductManager items={products} industries={inds} />
      </DeckSection>

      <DeckSection title="signal triggers — 30d"
        right={<span className="font-mono text-[10px] text-faint">
          {Object.entries(cats).map(([k, v]) => `${k}:${v}`).join('  ')}
        </span>}>
        <div className="divide-y divide-hairline/60">
          {trigs.map((t) => (
            <div key={t.id} className="grid grid-cols-12 gap-3 py-2">
              <div className="col-span-5 min-w-0">
                <span className="font-mono text-[12px] text-ink">
                  {t.symbol ?? '—'}
                </span>
                <span className="mx-2 text-faint">·</span>
                <span className="text-[12px] text-muted">{t.rule_id}</span>
                {!!t.persons?.length && (
                  <div className="pt-0.5 text-[10px] text-accent">
                    {t.persons.map((p) => p.name).join(', ')}
                  </div>
                )}
              </div>
              <div className="col-span-3 font-mono text-[11px] text-muted">
                {t.metric ?? t.form_type ?? ''}
                {t.delta_pct != null && ` ${t.delta_pct > 0 ? '+' : ''}${Number(t.delta_pct).toFixed(0)}%`}
              </div>
              <div className="col-span-2 text-[11px] text-faint">
                {t.category}
                {!!t.claims_n && <span className="text-accent"> +{t.claims_n} claims</span>}
              </div>
              <div className="col-span-2 text-right font-mono text-[10px] text-faint">
                {ago(t.created_at)} · {t.severity}
              </div>
            </div>
          ))}
          {!trigs.length &&
            <div className="py-3 text-[11px] text-faint">no triggers in window</div>}
        </div>
      </DeckSection>

      <DeckSection title="company directory — every issuer"
        right={<span className="font-mono text-[10px] text-faint">
          one row per CIK · latest offering</span>}>
        <CompanyBrowser />
      </DeckSection>

      <DeckSection title="Form D raises — recent filings"
        right={<span className="font-mono text-[10px] text-faint">
          startups + funds · websites joined</span>}>
        <div className="divide-y divide-hairline/60">
          {formd.map((o) => (
            <div key={o.accn ?? o.cik}
              className="grid grid-cols-12 gap-3 py-2">
              <div className="col-span-5 min-w-0">
                <div className="truncate text-[12px] text-ink">
                  {o.website
                    ? <a href={`https://${o.website}`} target="_blank"
                        rel="noreferrer" className="hover:text-accent">
                        {o.issuer_name}</a>
                    : o.issuer_name}
                  {o.website && !o.verified &&
                    <span className="ml-1 text-[9px] text-caution">unverified</span>}
                </div>
                <div className="font-mono text-[10px] text-faint">
                  {o.industry_group ?? '—'} · {[o.city, o.state_or_country].filter(Boolean).join(', ')}
                </div>
              </div>
              <div className="col-span-3 font-mono text-[11px] text-muted">
                {fmtM(o.amount_sold)} sold
                <div className="text-[10px] text-faint">
                  {o.investor_count ?? '—'} investors · {o.is_pooled_fund ? 'fund' : 'opco'}
                </div>
              </div>
              <div className="col-span-2 font-mono text-[10px] text-faint">
                {o.phone ?? ''}
              </div>
              <div className="col-span-2 text-right font-mono text-[10px] text-faint">
                {o.filing_date}
              </div>
            </div>
          ))}
          {!formd.length &&
            <div className="py-3 text-[11px] text-faint">
              none yet — kick formd-backfill above to seed CA/NY
            </div>}
        </div>
      </DeckSection>

      <DeckSection title="executive moves — leadership_changes">
        <div className="divide-y divide-hairline/60">
          {leaders.map((l, i) => (
            <div key={`${l.accn}-${l.person_name}-${i}`}
              className="grid grid-cols-12 gap-3 py-2">
              <div className="col-span-4 min-w-0">
                <span className="text-[12px] text-ink">{l.person_name}</span>
                <span className="ml-2 text-[10px] text-faint">{l.person_title}</span>
              </div>
              <div className="col-span-2 font-mono text-[11px]">
                <span className={l.change_type === 'departure' ? 'text-defensive' : 'text-aggressive'}>
                  {l.change_type}
                </span>
              </div>
              <div className="col-span-4 text-[11px] text-muted truncate">
                {l.symbol} {l.effective ? `· ${l.effective}` : ''}
              </div>
              <div className="col-span-2 text-right font-mono text-[10px] text-faint">
                {l.filing_date}
              </div>
            </div>
          ))}
          {!leaders.length &&
            <div className="py-3 text-[11px] text-faint">none yet</div>}
        </div>
      </DeckSection>
    </main>
  )
}

export default async function Page() {
  await requireAdmin()
  return <BusinessContent />
}
