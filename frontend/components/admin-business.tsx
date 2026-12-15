'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import type { BizProduct } from '@/lib/admin'

const inputCls =
  'rounded-md border border-hairline bg-canvas px-2 py-1 font-mono ' +
  'text-[11px] text-ink outline-none focus:border-accent'
const btnCls =
  'rounded-md border border-accent px-2 py-1 text-[11px] font-medium ' +
  'text-accent hover:bg-accent/10 disabled:opacity-40'

/** Niche presets — the showcase verticals, each with the pitch
    description that makes the angle LLM write in their language. */
const VERTICAL_PRESETS: Record<string, { label: string; desc: string }> = {
  recruiting: {
    label: 'Recruiting / exec search',
    desc: 'retained executive search and staffing placements',
  },
  insurance: {
    label: 'Insurance — D&O/EPLI',
    desc: 'commercial insurance — D&O, EPLI, benefits programs',
  },
  commercial_real_estate: {
    label: 'Commercial real estate',
    desc: 'office/industrial leasing and tenant representation',
  },
  law: {
    label: 'Corporate law',
    desc: 'securities and M&A counsel for private companies',
  },
  accounting: {
    label: 'Accounting / audit',
    desc: 'audit readiness and outsourced accounting services',
  },
}

/** Subscriber product registry — the persona_translate targeting
    surface. A product = vertical + what you sell + coverage
    (industries/states/raise floor) + which plays it wants. */
export function ProductManager({ items, industries }: {
  items: BizProduct[]
  industries: string[]
}) {
  const router = useRouter()
  const [vertical, setVertical] = useState('recruiting')
  const [desc, setDesc] = useState('')
  const [plays, setPlays] = useState<string[]>(['acquisition', 'sourcing'])
  const [covInds, setCovInds] = useState<string[]>([])
  const [covStates, setCovStates] = useState('')
  const [minSold, setMinSold] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState('')

  const flip = (p: string) =>
    setPlays((cur) => cur.includes(p)
      ? cur.filter((x) => x !== p)
      : [...cur, p])

  const act = async (key: string, fn: () => Promise<Response>) => {
    setBusy(key); setMsg('')
    try {
      const res = await fn()
      setMsg(res.ok ? 'saved ✓' : `error ${res.status}`)
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(null)
    }
  }

  const create = () => act('new', () =>
    fetch('/api/admin/business/products', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        vertical, product_desc: desc, play_types: plays,
        industries: covInds,
        states: covStates.split(',').map((s) => s.trim())
          .filter(Boolean),
        min_sold: minSold ? Number(minSold) : null,
      }),
    }))
  const toggle = (p: BizProduct) => act(`t${p.id}`, () =>
    fetch(`/api/admin/business/products/${p.id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ active: !p.active }),
    }))
  const del = (p: BizProduct) => act(`d${p.id}`, () =>
    fetch(`/api/admin/business/products/${p.id}`, { method: 'DELETE' }))

  return (
    <div>
      <div className="grid grid-cols-12 items-end gap-3 border-b border-hairline pb-3">
        <label className="col-span-4 md:col-span-2">
          <span className="text-[11px] text-faint">vertical</span>
          <select value={vertical}
            onChange={(e) => {
              setVertical(e.target.value)
              const preset = VERTICAL_PRESETS[e.target.value]
              if (preset && !desc) setDesc(preset.desc)
            }}
            className={`mt-0.5 w-full ${inputCls}`}>
            {Object.entries(VERTICAL_PRESETS).map(([k, v]) => (
              <option key={k} value={k}>{v.label}</option>
            ))}
          </select>
        </label>
        <label className="col-span-8 md:col-span-6">
          <span className="text-[11px] text-faint">what you sell (goes verbatim into the angle prompt)</span>
          <input value={desc} onChange={(e) => setDesc(e.target.value)}
            placeholder="e.g. retained executive search for CFO/VP-Eng"
            className={`mt-0.5 w-full ${inputCls}`} />
        </label>
        <div className="col-span-8 md:col-span-3 flex items-center gap-3">
          {['acquisition', 'sourcing'].map((p) => (
            <label key={p} className="flex items-center gap-1.5 text-[11px] text-muted">
              <input type="checkbox" checked={plays.includes(p)}
                onChange={() => flip(p)} className="accent-accent" />
              {p}
            </label>
          ))}
        </div>
        <div className="col-span-4 md:col-span-1 flex justify-end">
          <button onClick={create}
            disabled={busy === 'new' || !desc.trim() || !plays.length}
            className={btnCls}>add</button>
        </div>
        <div className="col-span-12 flex flex-wrap items-end gap-4 pt-1">
          <div>
            <span className="text-[11px] text-faint">
              industries <span className="text-faint/70">(blank = all)</span>
            </span>
            <div className="mt-0.5 flex max-w-lg flex-wrap gap-x-3 gap-y-1">
              {industries.slice(0, 12).map((i) => (
                <label key={i}
                  className="flex cursor-pointer items-center gap-1 font-mono text-[9px] text-muted">
                  <input type="checkbox" checked={covInds.includes(i)}
                    onChange={(e) => setCovInds(e.target.checked
                      ? [...covInds, i]
                      : covInds.filter((x) => x !== i))}
                    className="accent-accent" />
                  {i}
                </label>
              ))}
              {!industries.length && (
                <span className="font-mono text-[9px] text-faint">
                  none yet — backfill first</span>
              )}
            </div>
          </div>
          <label>
            <span className="text-[11px] text-faint">
              states <span className="text-faint/70">(blank = all)</span>
            </span>
            <input value={covStates}
              onChange={(e) => setCovStates(e.target.value)}
              placeholder="CA,NY"
              className={`mt-0.5 block w-24 ${inputCls}`} />
          </label>
          <label>
            <span className="text-[11px] text-faint">
              min raise <span className="text-faint/70">($)</span>
            </span>
            <input value={minSold}
              onChange={(e) => setMinSold(e.target.value)}
              placeholder="1000000"
              className={`mt-0.5 block w-28 ${inputCls}`} />
          </label>
        </div>
      </div>
      {items.map((p) => (
        <div key={p.id} className="grid grid-cols-12 items-center gap-3 py-2">
          <div className="col-span-12 md:col-span-7 min-w-0">
            <span className="text-[12px] text-ink">{p.vertical}</span>
            <span className="mx-2 text-faint">·</span>
            <span className="text-[12px] text-muted">{p.product_desc}</span>
          </div>
          <div className="col-span-6 md:col-span-2 font-mono text-[10px] text-faint">
            {(p.play_types ?? []).join(' + ')}
            {(!!p.industries?.length || !!p.states?.length || p.min_sold) && (
              <div className="pt-0.5 text-faint/80">
                {[
                  p.industries?.length ? `${p.industries.length} ind` : null,
                  p.states?.length ? p.states.join(',') : null,
                  p.min_sold ? `≥$${(Number(p.min_sold) / 1e6).toFixed(1)}M` : null,
                ].filter(Boolean).join(' · ')}
              </div>
            )}
          </div>
          <div className="col-span-6 md:col-span-3 flex items-center justify-end gap-2">
            <button onClick={() => toggle(p)} disabled={busy === `t${p.id}`}
              className={`font-mono text-[11px] ${p.active ? 'text-aggressive' : 'text-faint'}`}>
              {p.active ? '● active' : '○ paused'}
            </button>
            <button onClick={() => del(p)} disabled={busy === `d${p.id}`}
              className="text-[11px] text-faint hover:text-defensive">✕</button>
          </div>
        </div>
      ))}
      {!items.length && (
        <div className="py-3 text-[11px] text-faint">
          no subscriber products — persona_translate idles until one exists
        </div>
      )}
      {msg && <div className="pt-1 font-mono text-[10px] text-faint">{msg}</div>}
    </div>
  )
}

type CfgSpec = {
  key: string
  label: string
  hint?: string
  kind: 'text' | 'number' | 'csv' | 'bool' | 'json'
}

const CFG_SPECS: CfgSpec[] = [
  { key: 'triggers.disabled', label: 'muted rules', kind: 'csv',
    hint: 'rule_ids comma-separated — e.g. rev_decline_yoy' },
  { key: 'triggers.cooldown_days', label: 'cooldown overrides', kind: 'json',
    hint: '{"restructuring_presence": 30}' },
  { key: 'persona.max_pairs', label: 'persona pairs / run', kind: 'number',
    hint: 'LLM cost bound' },
  { key: 'persona.days', label: 'persona lookback days', kind: 'number' },
  { key: 'persona.formd_days', label: 'Form D angle window', kind: 'number',
    hint: 'funding signals decay ~60d' },
  { key: 'persona.llm', label: 'LLM-written angles', kind: 'bool',
    hint: 'off = deterministic pitch composer (default)' },
  { key: 'formd_enrich.llm', label: 'LLM domain guesses', kind: 'bool',
    hint: 'off = wikidata+guess only; LLM candidates are verified anyway' },
  { key: 'formd.alert_min_sold', label: 'Form D alert floor ($ sold)', kind: 'number',
    hint: '$0/dust raises are not leads; NULL sold still alerts' },
  { key: 'formd.alert_pooled', label: 'alert on fund raises', kind: 'bool',
    hint: 'VC dry-powder signal' },
  { key: 'formd.states', label: 'backfill states', kind: 'csv',
    hint: '10-state default; ALL = no filter' },
  { key: 'formd_enrich.limit', label: 'domains / enrich run', kind: 'number' },
  { key: 'leads.contact_level', label: 'lead contact level', kind: 'text',
    hint: 'names | none | full — names strips filed phones (default)' },
]

function parse(spec: CfgSpec, raw: string): unknown {
  switch (spec.kind) {
    case 'number': return raw === '' ? 0 : Number(raw)
    case 'csv': return raw.split(',').map((s) => s.trim()).filter(Boolean)
    case 'bool': return raw === 'true'
    case 'json': return raw ? JSON.parse(raw) : {}
    default: return raw
  }
}

function render(v: unknown): string {
  if (Array.isArray(v)) return v.join(', ')
  if (v && typeof v === 'object') return JSON.stringify(v)
  return String(v ?? '')
}

/** Engine knobs — business_config rows read live at run start; a
    bad value degrades to the code default, never breaks the run. */
export function BusinessConfigForm({ config }: {
  config: Record<string, unknown>
}) {
  const router = useRouter()
  const [form, setForm] = useState<Record<string, string>>(() =>
    Object.fromEntries(CFG_SPECS.map((s) =>
      [s.key, render(config[s.key])])))
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  const save = async () => {
    setBusy(true); setMsg('')
    try {
      const updates: Record<string, unknown> = {}
      for (const spec of CFG_SPECS) {
        updates[spec.key] = parse(spec, form[spec.key] ?? '')
      }
      const res = await fetch('/api/admin/business/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ config: updates }),
      })
      setMsg(res.ok ? 'saved ✓ — live at next run'
                    : `error ${res.status}`)
      router.refresh()
    } catch (e) {
      setMsg(e instanceof SyntaxError
        ? 'invalid JSON in a field' : 'worker unreachable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <div className="grid grid-cols-1 gap-x-6 gap-y-3 md:grid-cols-2">
        {CFG_SPECS.map((spec) => (
          <label key={spec.key} className="block">
            <span className="text-[11px] text-faint">
              {spec.label}
              <span className="text-faint/60"> · {spec.key}</span>
              {spec.hint &&
                <span className="text-faint/70"> — {spec.hint}</span>}
            </span>
            {spec.kind === 'bool' ? (
              <select
                value={form[spec.key] ?? 'true'}
                onChange={(e) =>
                  setForm({ ...form, [spec.key]: e.target.value })}
                className={`mt-0.5 w-full ${inputCls}`}>
                <option value="true">on</option>
                <option value="false">off</option>
              </select>
            ) : (
              <input
                value={form[spec.key] ?? ''}
                onChange={(e) =>
                  setForm({ ...form, [spec.key]: e.target.value })}
                className={`mt-0.5 w-full ${inputCls}`} />
            )}
          </label>
        ))}
      </div>
      <div className="flex items-center gap-3 pt-3">
        <button onClick={save} disabled={busy} className={btnCls}>
          save config
        </button>
        {msg &&
          <span className="font-mono text-[10px] text-faint">{msg}</span>}
      </div>
    </div>
  )
}

type Company = {
  cik: string
  issuer_name?: string
  industry_group?: string | null
  is_pooled_fund?: boolean
  amount_sold?: number | null
  investor_count?: number | null
  city?: string | null
  state_or_country?: string | null
  filing_date?: string | null
  phone?: string | null
  website?: string | null
  verified?: boolean | null
}

const fmtSold = (v?: number | null) =>
  v == null ? '—' : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B`
    : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M`
    : `$${Math.round(v / 1e3)}K`

/** The deduped company directory — every issuer the backfill+scan
    has ledgered, one row per CIK (latest offering). Searchable,
    state-filtered, paginated — the 'all company names' list. */
export function CompanyBrowser() {
  const [q, setQ] = useState('')
  const [state, setState] = useState('')
  const [pooled, setPooled] = useState(-1)
  const [page, setPage] = useState(0)
  const [data, setData] = useState<{
    items: Company[]; total: number; limit: number
  } | null>(null)
  const [err, setErr] = useState('')
  const LIMIT = 50

  const load = (pg: number, query = q, st = state, pl = pooled) => {
    const params = new URLSearchParams({
      q: query, state: st, pooled: String(pl),
      limit: String(LIMIT), offset: String(pg * LIMIT),
    })
    fetch(`/api/admin/business/companies?${params}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(setData)
      .catch(() => setErr('directory unavailable'))
  }
  // initial + requery on filter change (reset to page 0)
  useEffect(() => { load(0) }, [q, state, pooled])
  useEffect(() => { load(page) }, [page])

  const pages = data ? Math.max(1, Math.ceil(data.total / LIMIT)) : 1

  return (
    <div>
      <div className="flex flex-wrap items-end gap-3 pb-3">
        <label>
          <span className="text-[11px] text-faint">name search</span>
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }}
            placeholder="Databricks…"
            className={`mt-0.5 block w-44 ${inputCls}`} />
        </label>
        <label>
          <span className="text-[11px] text-faint">state</span>
          <select value={state}
            onChange={(e) => { setState(e.target.value); setPage(0) }}
            className={`mt-0.5 block ${inputCls}`}>
            <option value="">all</option>
            <option value="CA">CA</option>
            <option value="NY">NY</option>
          </select>
        </label>
        <label>
          <span className="text-[11px] text-faint">kind</span>
          <select value={pooled}
            onChange={(e) => { setPooled(Number(e.target.value)); setPage(0) }}
            className={`mt-0.5 block ${inputCls}`}>
            <option value={-1}>all</option>
            <option value={0}>operating cos</option>
            <option value={1}>funds</option>
          </select>
        </label>
        <div className="ml-auto font-mono text-[10px] text-faint">
          {data ? `${data.total.toLocaleString()} companies` : ''}
        </div>
      </div>

      <div className="divide-y divide-hairline/60 border-t border-hairline">
        {(data?.items ?? []).map((o) => (
          <div key={o.cik} className="grid grid-cols-12 gap-3 py-2">
            <div className="col-span-5 min-w-0">
              <div className="truncate text-[12px] text-ink">
                {o.website
                  ? <a href={`https://${o.website}`} target="_blank"
                      rel="noreferrer" className="hover:text-accent">
                      {o.issuer_name}</a>
                  : o.issuer_name}
                {o.website && !o.verified &&
                  <span className="ml-1 text-[9px] text-caution">
                    unverified</span>}
              </div>
              <div className="font-mono text-[10px] text-faint">
                {[o.industry_group,
                  [o.city, o.state_or_country].filter(Boolean).join(', ')]
                  .filter(Boolean).join(' · ')}
              </div>
            </div>
            <div className="col-span-3 font-mono text-[11px] text-muted">
              {fmtSold(o.amount_sold)} sold
              <div className="text-[10px] text-faint">
                {o.investor_count ?? '—'} investors ·{' '}
                {o.is_pooled_fund ? 'fund' : 'opco'}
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
        {!data?.items?.length && (
          <div className="py-3 text-[11px] text-faint">
            {err || 'no companies — run the backfill seed above'}
          </div>
        )}
      </div>

      {pages > 1 && (
        <div className="flex items-center gap-3 pt-2">
          <button onClick={() => setPage(Math.max(0, page - 1))}
            disabled={page === 0} className={btnCls}>← prev</button>
          <span className="font-mono text-[10px] text-faint">
            {page + 1} / {pages}
          </span>
          <button onClick={() => setPage(Math.min(pages - 1, page + 1))}
            disabled={page >= pages - 1} className={btnCls}>next →</button>
        </div>
      )}
    </div>
  )
}

/** Backfill kick — states/quarters ride the refresh seam's params
    query-param; the job itself decides the quarter default. */
export function BackfillKick() {
  const router = useRouter()
  const [states, setStates] = useState('CA,NY,MA,TX,WA,CO,IL,FL,GA,NC')
  const [quarters, setQuarters] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')

  const kick = async () => {
    setBusy(true); setMsg('')
    const params: Record<string, string> = {}
    if (states.trim()) params.states = states.trim()
    if (quarters.trim()) params.quarters = quarters.trim()
    try {
      const res = await fetch(
        `/api/admin/refresh/formd-backfill?params=${
          encodeURIComponent(JSON.stringify(params))}`,
        { method: 'POST' })
      const j = await res.json().catch(() => null)
      setMsg(res.ok
        ? `${j?.status ?? 'kicked'} ✓ — no alerts fire on backfill`
        : `error ${res.status}`)
      router.refresh()
    } catch {
      setMsg('worker unreachable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap items-end gap-3">
      <label>
        <span className="text-[11px] text-faint">states</span>
        <input value={states} onChange={(e) => setStates(e.target.value)}
          className={`mt-0.5 block w-32 ${inputCls}`} />
      </label>
      <label>
        <span className="text-[11px] text-faint">
          quarters <span className="text-faint/70">(blank = last 2 — e.g. 2026q2,2026q3)</span>
        </span>
        <input value={quarters}
          onChange={(e) => setQuarters(e.target.value)}
          placeholder="2026q3"
          className={`mt-0.5 block w-44 ${inputCls}`} />
      </label>
      <button onClick={kick} disabled={busy} className={btnCls}>
        seed formd-backfill
      </button>
      {msg &&
        <span className="font-mono text-[10px] text-faint">{msg}</span>}
    </div>
  )
}
