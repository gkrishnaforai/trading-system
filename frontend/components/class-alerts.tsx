'use client'

import { useEffect, useState } from 'react'

/** /alerts for non-admin seats — the class-scoped feed: persona
    angles matched to their products, the shared Form D raise stream,
    and the equity signal inbox when their class includes it. What
    renders is decided server-side by the seat's alert_classes — the
    component just displays what the feed returned. */

type PersonaAlert = {
  id: number
  play_type?: string
  angle?: string
  quote?: string | null
  person_name?: string | null
  person_title?: string | null
  vertical?: string
  symbol?: string | null
  category?: string
  rule_id?: string
  severity?: string
  created_at?: string
}

type FormDItem = {
  id: number
  title?: string
  detail?: {
    issuer?: string; industry?: string; sold?: number | null
    geo?: string | null; persons?: string[]
    investors?: number | null; pooled?: boolean
  } | null
  source_timestamp?: string
  created_at?: string
}

type EquityItem = {
  id: number
  symbol?: string | null
  event_type?: string
  direction?: string
  materiality?: string
  title?: string
  created_at?: string
}

type Feed = {
  classes?: string[]
  industries?: string[]
  items?: EquityItem[]
  formd?: FormDItem[]
  persona?: PersonaAlert[]
}

function ago(ts?: string) {
  if (!ts) return ''
  const m = Math.max(0, Math.round((Date.now() - Date.parse(ts)) / 60000))
  if (m < 60) return `${m}m`
  if (m < 1440) return `${Math.round(m / 60)}h`
  return `${Math.round(m / 1440)}d`
}

const fmtM = (v?: number | null) =>
  v == null ? '' : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B`
    : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${Math.round(v / 1e3)}K`

function PersonaRow({ a }: { a: PersonaAlert }) {
  return (
    <div className="py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-accent/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-accent">
          {a.play_type}
        </span>
        <span className="font-mono text-[11px] text-ink">
          {a.symbol ?? '—'}
        </span>
        <span className="text-[10px] text-faint">
          {a.category?.replace(/_/g, ' ')} · {a.vertical}
        </span>
        {a.person_name && (
          <span className="text-[11px] text-accent">
            {a.person_name}{a.person_title ? `, ${a.person_title}` : ''}
          </span>
        )}
        <span className="ml-auto font-mono text-[10px] text-faint">
          {ago(a.created_at)}
        </span>
      </div>
      {a.angle && <div className="pt-1.5 text-sm text-ink">{a.angle}</div>}
      {a.quote && (
        <div className="pt-1 border-l-2 border-hairline pl-3 text-xs italic text-muted">
          “{a.quote}”
        </div>
      )}
    </div>
  )
}

function FormDRow({ a }: { a: FormDItem }) {
  const d = a.detail ?? {}
  return (
    <div className="py-3">
      <div className="flex items-baseline justify-between gap-3">
        <div className="min-w-0">
          <span className="text-sm font-medium text-ink">
            {d.issuer ?? a.title}
          </span>
          <span className="ml-2 font-mono text-[11px] text-muted">
            {fmtM(d.sold)}{d.pooled ? ' · fund' : ''}
          </span>
        </div>
        <span className="font-mono text-[10px] text-faint">
          {ago(a.created_at)}
        </span>
      </div>
      <div className="pt-0.5 text-[11px] text-muted">
        {[d.industry, d.geo].filter(Boolean).join(' · ')}
        {d.investors != null && ` · ${d.investors} investors`}
      </div>
      {!!d.persons?.length && (
        <div className="pt-0.5 text-[11px] text-accent">
          {d.persons.join(' · ')}
        </div>
      )}
    </div>
  )
}

const IND_KEY = 'ez-alert-industry'

function pickDefaultIndustry(industries: string[]): string {
  // 'technology' is the recruiting flagship — match whichever real
  // Form D value carries it ('Other Technology' shows in data more
  // often than bare 'Technology')
  const hit = industries.find((i) =>
    i.toLowerCase().includes('technolog'))
  return hit ?? ''
}

export function ClassAlerts() {
  const [feed, setFeed] = useState<Feed | null>(null)
  const [err, setErr] = useState('')
  // null = untouched (first visit → resolve the tech default from
  // the industries list); '' = user picked 'all'
  const [industry, setIndustry] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null
    return window.localStorage.getItem(IND_KEY)
  })

  useEffect(() => {
    const q = industry ? `?industry=${encodeURIComponent(industry)}`
                       : ''
    fetch(`/api/alerts/feed${q}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((f: Feed) => {
        setFeed(f)
        // first visit: default to the technology bucket so the feed
        // opens on the highest-signal vertical — 'all' clears it
        if (industry === null) {
          const d = pickDefaultIndustry(f.industries ?? [])
          setIndustry(d)
          window.localStorage.setItem(IND_KEY, d)
        }
      })
      .catch(() => setErr('feed unavailable'))
  }, [industry])

  const pickIndustry = (v: string) => {
    setIndustry(v)
    window.localStorage.setItem(IND_KEY, v)
  }

  if (err)
    return <p className="py-8 text-sm text-muted">{err}</p>
  if (!feed)
    return <p className="py-8 text-sm text-muted">loading…</p>

  const persona = feed.persona ?? []
  const formd = feed.formd ?? []
  const items = feed.items ?? []

  return (
    <div>
      {!!feed.industries?.length && (
        <div className="mb-5 flex items-center gap-3">
          <label className="text-[11px] uppercase tracking-wider text-faint"
            htmlFor="alert-industry">
            company type
          </label>
          <select id="alert-industry"
            value={industry ?? ''}
            onChange={(e) => pickIndustry(e.target.value)}
            className="rounded-md border border-hairline bg-canvas px-2 py-1 font-mono text-[11px] text-ink outline-none focus:border-accent">
            <option value="">all industries</option>
            {(feed.industries ?? []).map((i) => (
              <option key={i} value={i}>{i}</option>
            ))}
          </select>
        </div>
      )}
      {!!persona.length && (
        <section className="mb-6">
          <div className="pb-2 text-[11px] uppercase tracking-wider text-faint">
            Your angles — matched to your products
          </div>
          <div className="divide-y divide-hairline/60 border-t border-hairline">
            {persona.map((a) => <PersonaRow key={a.id} a={a} />)}
          </div>
        </section>
      )}

      {!!formd.length && (
        <section className="mb-6">
          <div className="pb-2 text-[11px] uppercase tracking-wider text-faint">
            Fresh Form D raises
          </div>
          <div className="divide-y divide-hairline/60 border-t border-hairline">
            {formd.map((a) => <FormDRow key={a.id} a={a} />)}
          </div>
        </section>
      )}

      {!!items.length && (
        <section className="mb-6">
          <div className="pb-2 text-[11px] uppercase tracking-wider text-faint">
            Signal feed
          </div>
          <div className="divide-y divide-hairline/60 border-t border-hairline">
            {items.map((a) => (
              <div key={a.id} className="py-3 flex items-baseline gap-3">
                <span className="font-mono text-[12px] text-ink">
                  {a.symbol ?? '—'}
                </span>
                <span className="text-[10px] text-faint">
                  {a.event_type?.replace(/_/g, ' ')}
                </span>
                <span className="text-sm text-ink truncate">{a.title}</span>
                <span className="ml-auto font-mono text-[10px] text-faint">
                  {ago(a.created_at)}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      {!persona.length && !formd.length && !items.length && (
        <p className="py-8 text-sm text-muted">
          Nothing yet — your alert classes ({(feed.classes ?? []).join(', ') || 'none'})
          have no fresh signals. The pipeline scans daily.
        </p>
      )}
    </div>
  )
}
