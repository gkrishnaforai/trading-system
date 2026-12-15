'use client'

import { useEffect, useState } from 'react'

/** /alerts for non-admin seats — the class-scoped feed: persona
    angles matched to their products, the shared Form D raise stream,
    and the equity signal inbox when their class includes it. What
    renders is decided server-side by the seat's alert_classes — the
    component just displays what the feed returned. */

type RelatedPerson = {
  name?: string
  relationships?: string[]
}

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
  source?: string
  accn?: string | null
  intent?: boolean
  offering_amount?: number | null
  phone?: string | null
  city?: string | null
  state_or_country?: string | null
  amount_sold?: number | null
  related_persons?: RelatedPerson[] | null
  officer_count?: number | null
  website?: string | null
  verified?: boolean | null
  created_at?: string
}

type FormDItem = {
  id: number
  title?: string
  detail?: {
    issuer?: string; industry?: string; sold?: number | null
    geo?: string | null; persons?: string[]
    investors?: number | null; pooled?: boolean
    accn?: string
  } | null
  // contact surface — joined live from the offering + issuer rows
  industry_group?: string | null
  city?: string | null
  state_or_country?: string | null
  amount_sold?: number | null
  offering_amount?: number | null
  intent?: boolean
  phone?: string | null
  related_persons?: RelatedPerson[] | null
  officer_count?: number | null
  website?: string | null
  verified?: boolean | null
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

/** The act-on-it block: named officers/directors + site (the lead
    is the company — person data is minimised per leads.contact_level;
    under 'none' persons collapse to an officer count). */
function ContactLine({ persons, officerCount, phone, website, verified }: {
  persons?: RelatedPerson[] | null
  officerCount?: number | null
  phone?: string | null
  website?: string | null
  verified?: boolean | null
}) {
  const named = (persons ?? [])
    .filter((p) => p?.name)
    .slice(0, 3)
    .map((p) => {
      const role = (p.relationships ?? [])[0]
      return role ? `${p.name} (${role})` : p.name!
    })
  if (!named.length && !officerCount && !phone && !website) return null
  return (
    <div className="pt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px]">
      <span className="text-faint">contact</span>
      {named.map((n) => (
        <span key={n} className="text-accent">{n}</span>
      ))}
      {!named.length && !!officerCount && (
        <span className="text-muted">
          {officerCount} officer{officerCount === 1 ? '' : 's'} on filing
        </span>
      )}
      {phone && <span className="font-mono text-muted">{phone}</span>}
      {website && (
        <a href={`https://${website}`} target="_blank" rel="noreferrer"
          className="font-mono text-muted hover:text-accent">
          {website}{!verified && ' ·unverified'}
        </a>
      )}
    </div>
  )
}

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
        {a.intent && (
          <span className="rounded border border-caution/40 px-1.5 py-px font-mono text-[9px] uppercase tracking-wide text-caution">
            intent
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
      <ContactLine
        persons={a.source === 'formd' ? a.related_persons
          : a.person_name ? [{ name: a.person_name,
                               relationships: [a.person_title ?? ''] }]
          : null}
        officerCount={a.officer_count}
        phone={a.phone} website={a.website} verified={a.verified} />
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
            {a.intent && a.offering_amount
              ? `target ${fmtM(a.offering_amount)}`
              : fmtM(d.sold)}{d.pooled ? ' · fund' : ''}
          </span>
          {a.intent && (
            <span className="ml-2 rounded border border-caution/40 px-1.5 py-px font-mono text-[9px] uppercase tracking-wide text-caution">
              intent · pre-sale
            </span>
          )}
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
      <ContactLine persons={a.related_persons}
        officerCount={a.officer_count} phone={a.phone}
        website={a.website} verified={a.verified} />
    </div>
  )
}

const IND_KEY = 'ez-alert-industry'
const INTENT_KEY = 'ez-alert-intent'
const INTENT_MODES = [
  { v: 'all', label: 'all raises' },
  { v: 'closed', label: 'closed raises' },
  { v: 'intent', label: 'intent to raise' },
] as const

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
  const [mode, setMode] = useState<string>(() => {
    if (typeof window === 'undefined') return 'all'
    return window.localStorage.getItem(INTENT_KEY) ?? 'all'
  })

  useEffect(() => {
    const p = new URLSearchParams()
    if (industry) p.set('industry', industry)
    p.set('intent', mode)
    fetch(`/api/alerts/feed?${p}`)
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
  }, [industry, mode])

  const pickIndustry = (v: string) => {
    setIndustry(v)
    window.localStorage.setItem(IND_KEY, v)
  }
  const pickMode = (v: string) => {
    setMode(v)
    window.localStorage.setItem(INTENT_KEY, v)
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
          {/* raise-kind radio — 'intent to raise' is the pre-sale
              filing stream: the signal Crunchbase can't index */}
          <div className="ml-4 flex items-center gap-3" role="radiogroup"
            aria-label="raise kind">
            {INTENT_MODES.map((m) => (
              <label key={m.v}
                className="flex cursor-pointer items-center gap-1.5 text-[11px] text-muted">
                <input type="radio" name="alert-intent" value={m.v}
                  checked={mode === m.v}
                  onChange={() => pickMode(m.v)}
                  className="accent-accent" />
                {m.label}
              </label>
            ))}
          </div>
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

      {/* business-feed disclosure — public-record lead data + the
          outreach-law responsibility statement. The global footer
          covers securities; this is the lead-data regime. */}
      <div className="mt-8 border-t border-hairline pt-4 space-y-1 text-[10px] leading-relaxed text-faint">
        <p>
          Business alerts are assembled from public SEC filings (Form
          D, 8-K) — officer names and roles were filed by issuers and
          may be stale; filed phone numbers are withheld. Verify
          against the source filing before acting; AI angles are
          starting points, not verified facts.
        </p>
        <p>
          A listed person or company is not an endorsement. Outreach
          compliance — CAN-SPAM, TCPA, do-not-call rules, privacy law —
          is your responsibility.{' '}
          <a href="/terms#leadgen" className="underline hover:text-accent">
            Terms — business alerts &amp; lead data
          </a>
        </p>
      </div>
    </div>
  )
}
