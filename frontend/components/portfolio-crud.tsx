'use client'

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useState } from 'react'
import { pickError } from '@/lib/errors'
import { SymbolSearch } from '@/components/symbol-search'

const input =
  'rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none transition-colors'
const btn =
  'rounded-full bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:bg-accent transition-colors disabled:opacity-40'

type CallResult = { ok: boolean; error?: string; data?: any }

/** a 401 means the session died under the cookie — send the user to
    login rather than leaving a cryptic error in place */
function toLogin() {
  window.location.href = '/login?next=' +
    encodeURIComponent(window.location.pathname)
}

async function call(
  path: string, method: string, body?: unknown,
): Promise<CallResult> {
  try {
    const res = await fetch(`/api/portfolio/${path}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
    if (res.status === 401) { toLogin(); return { ok: false } }
    const j = await res.json().catch(() => ({}))
    if (res.ok) return { ok: true, data: j }
    return { ok: false, error: pickError(j, res.status) }
  } catch {
    return { ok: false, error: 'network error — is the cockpit up?' }
  }
}

/** Book rail — every book as a card chip; the system book first. */
/** Book picker — a compact select instead of the horizontal card
    rail. Keeps "The book" as the aggregate first option. */
export function BookSelect({ options, selected, base = '/portfolio' }: {
  options: {
    id: string; name: string; portfolio_type?: string
    holdings_count?: number; is_default?: boolean
  }[]
  selected?: string | null
  base?: string
}) {
  const router = useRouter()
  return (
    <div className="relative flex-1 min-w-0">
      <select
        value={selected ?? ''}
        onChange={(e) => {
          const v = e.target.value
          router.push(v ? `${base}?p=${v}` : base)
        }}
        className="w-full appearance-none rounded-xl border border-hairline bg-card px-3.5 py-2.5 pr-9 text-sm font-medium text-ink shadow-[0_0_0_1px_rgba(234,88,12,0.12)] focus:border-accent focus:outline-none transition-colors"
      >
        <option value="">
          The book — all positions ({options.length} books)
        </option>
        {options.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name} · {p.portfolio_type ?? 'book'} ·{' '}
            {p.holdings_count ?? 0} pos{p.is_default ? ' · default' : ''}
          </option>
        ))}
      </select>
      <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[10px] text-faint">
        ▾
      </span>
    </div>
  )
}

export function BookRail({ options, selected }: {
  options: {
    id: string; name: string; portfolio_type?: string
    holdings_count?: number; total_invested?: number
  }[]
  selected?: string | null
}) {
  const card = (active: boolean) =>
    `group flex min-w-[9rem] flex-col gap-0.5 rounded-xl border px-3.5 py-2.5 transition-all ${active
      ? 'border-accent/60 bg-accent/[0.06] shadow-[0_0_0_1px_rgba(234,88,12,0.25),0_4px_18px_-6px_rgba(234,88,12,0.35)]'
      : 'border-hairline bg-card hover:border-faint/60 hover:shadow-sm'
    }`
  return (
    <div className="flex gap-2 overflow-x-auto pb-1">
      <Link href="/portfolio" className={card(!selected)}>
        <span className="text-sm font-medium text-ink">The book</span>
        <span className="font-mono text-[10px] uppercase tracking-wider text-faint">
          system · all books
        </span>
      </Link>
      {options.map((p) => (
        <Link
          key={p.id}
          href={`/portfolio?p=${p.id}`}
          className={card(selected === p.id)}
        >
          <span className="truncate text-sm font-medium text-ink">
            {p.name}
          </span>
          <span className="font-mono text-[10px] uppercase tracking-wider text-faint">
            {p.portfolio_type ?? 'book'} · {p.holdings_count ?? 0} pos
          </span>
        </Link>
      ))}
    </div>
  )
}

export function NewPortfolioForm({ used, limit, upgrade }: {
  used: number; limit: number; upgrade?: string | null
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()
  const full = used >= limit

  // one tap — no name question. The book lands as "Book N" and is
  // renamed in place later; asking "what do I call it?" up front is
  // the classic empty-form stall (brokerages auto-name, you rename).
  const create = async () => {
    if (full || busy) return
    setBusy(true)
    setErr(null)
    const res = await call('portfolios', 'POST', {
      name: `Book ${used + 1}`,
      portfolio_type: 'custom',
      currency: 'USD',
    })
    setBusy(false)
    if (res.ok) {
      const id = res.data?.id
      if (id) router.push(`${window.location.pathname}?p=${id}`)
      router.refresh()
    } else {
      setErr(res.error ?? 'create failed')
    }
  }

  return (
    <span className="flex items-center gap-2">
      <button
        onClick={create}
        disabled={full || busy}
        title={full
          ? `${limit} books on this plan — ${upgrade === 'admin'
              ? 'contact your admin for more'
              : upgrade ? `${upgrade} unlocks more` : 'contact your admin'}`
          : 'create a book'}
        className={`group flex items-center gap-2 self-stretch rounded-xl px-3.5 text-[12.5px] font-semibold transition-all ${full
          ? 'border border-hairline text-faint'
          : 'border-2 border-accent bg-accent/10 text-accent hover:bg-accent/20 hover:shadow-[0_0_14px_rgba(234,88,12,0.45)]'
          }`}
      >
        <span className={`text-sm leading-none ${full ? '' : 'text-accent'}`}>
          ＋
        </span>
        <span>{busy ? 'creating…' : full ? `${used}/${limit} books` : 'New book'}</span>
      </button>
      {err && <span className="max-w-[14rem] truncate text-xs text-defensive" title={err}>{err}</span>}
    </span>
  )
}

/** Pencil → inline rename — auto-named books ("Book 2") get real
    names where they live. PATCH /portfolios/{id}. */
export function RenameBook({ id, name }: { id: string; name: string }) {
  const [editing, setEditing] = useState(false)
  const [val, setVal] = useState(name)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()

  if (!editing) {
    return (
      <button
        onClick={() => { setVal(name); setEditing(true) }}
        title="rename this book"
        className="rounded-md px-1.5 py-0.5 text-sm text-muted hover:text-accent transition-colors"
      >✎</button>
    )
  }
  return (
    <form
      className="flex items-center gap-1.5"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!val.trim() || busy) return
        setBusy(true); setErr(null)
        const res = await call(`portfolios/${id}`, 'PATCH', { name: val.trim() })
        setBusy(false)
        if (res.ok) { setEditing(false); router.refresh() }
        else setErr(res.error ?? 'rename failed')
      }}
    >
      <input
        className={`${input} w-32 py-0.5 text-xs`}
        value={val} onChange={(e) => setVal(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === 'Escape' && setEditing(false)}
      />
      <button className="text-[11px] text-accent hover:underline" disabled={busy || !val.trim()}>
        {busy ? '…' : 'save'}
      </button>
      <button type="button" onClick={() => setEditing(false)}
        className="text-[11px] text-faint hover:text-ink">✕</button>
      {err && <span className="text-[11px] text-defensive">{err}</span>}
    </form>
  )
}

/** Add a stock to this book — pick from the admitted universe. Admins
    (canAdmit) may also type a raw ticker, which vivifies it system-wide. */
export function AddHoldingForm({ portfolioId, used, limit, upgrade, canAdmit }: {
  portfolioId: string
  used?: number | null
  limit?: number | null
  upgrade?: string | null
  canAdmit?: boolean
}) {
  const [sym, setSym] = useState('')
  const [shares, setShares] = useState('')
  const [cost, setCost] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()

  const atCap = limit != null && used != null && used >= limit

  const submit = async () => {
    if (!sym.trim() || busy) return
    if (!portfolioId) {
      setErr('Create a book first — positions live inside one.')
      return
    }
    // client-side wall — same number the worker would 403 on, minus
    // the round trip
    if (atCap) {
      setErr(`This book is full — ${used}/${limit} positions. ` +
             (upgrade === 'admin'
               ? 'Contact your admin for more room.'
               : upgrade
                 ? `Upgrade to ${upgrade} for more room, or contact your admin.`
                 : 'Contact your admin for more room.'))
      return
    }
    setBusy(true)
    setErr(null)
    const res = await fetch(
      `/api/portfolio/portfolios/${portfolioId}/holdings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        symbol: sym.trim().toUpperCase(),
        asset_type: 'stock',
        shares_held: Number(shares) || 0,
        average_cost: Number(cost) || 0,
      }),
    })
    setBusy(false)
    if (res.status === 401) { toLogin(); return }
    if (res.ok) {
      setSym(''); setShares(''); setCost('')
      router.refresh()
    } else {
      const j = await res.json().catch(() => ({}))
      setErr(pickError(j, res.status))
    }
  }

  return (
    <div className="rounded-xl border border-hairline bg-card px-4 py-3.5">
      <div className="flex items-baseline justify-between">
        <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
          Add a position
        </span>
        <span className="flex items-baseline gap-3">
          {limit != null && used != null && (
            <span className={`font-mono text-[10px] ${
              atCap ? 'text-caution' : 'text-faint'}`}>
              {used}/{limit} stocks{atCap && upgrade
                ? ` · ${upgrade === 'admin'
                    ? 'contact admin for more'
                    : `${upgrade} for more`}` : ''}
            </span>
          )}
          {sym && (
            <span className="font-mono text-[11px] text-accent">{sym}</span>
          )}
        </span>
      </div>
      <div className="pt-2.5">
        <SymbolSearch
          onPick={(s) => setSym(s)}
          placeholder={sym || 'search ticker or company…'}
          allowRaw={canAdmit}
        />
      </div>
      <form
        className="flex flex-wrap items-center gap-2 pt-2.5"
        onSubmit={(e) => { e.preventDefault(); submit() }}
      >
        <input
          className={`${input} w-24`} placeholder="shares"
          value={shares} onChange={(e) => setShares(e.target.value)}
        />
        <input
          className={`${input} w-28`} placeholder="avg cost $"
          value={cost} onChange={(e) => setCost(e.target.value)}
        />
        <button className={btn} disabled={busy || !sym.trim() || atCap}
          title={atCap ? 'book is full — see the counter above' : undefined}>
          {busy ? '…' : `＋ add ${sym || ''}`}
        </button>
        {err && <span className="text-xs text-defensive">{err}</span>}
      </form>
    </div>
  )
}

/** System-book entry point to holdings CRUD — pick a target book,
    then the same add-position form. The union "book" view stays
    read-only; positions live inside a book. */
export function AddPositionDock({ books, limit, upgrade, canAdmit }: {
  books: { id: string; name: string; holdings_count?: number }[]
  limit?: number | null
  upgrade?: string | null
  canAdmit?: boolean
}) {
  const [target, setTarget] = useState(books[0]?.id ?? '')
  if (books.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-hairline px-5 py-4 text-xs text-muted">
        No books yet — hit <span className="font-semibold text-accent">＋ New book</span>{' '}
        above, then add positions to it here.
      </div>
    )
  }
  const targetBook = books.find((b) => b.id === target)
  return (
    <div className="space-y-2">
      {books.length > 1 && (
        <div className="flex items-center gap-2 px-1">
          <span className="text-[11px] uppercase tracking-[0.2em] text-faint">
            Add to
          </span>
          <select
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className="rounded-md border border-hairline bg-canvas px-2 py-1 text-xs text-ink focus:border-accent focus:outline-none"
          >
            {books.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
      )}
      <AddHoldingForm key={target} portfolioId={target}
        used={targetBook?.holdings_count} limit={limit}
        upgrade={upgrade} canAdmit={canAdmit} />
    </div>
  )
}

/** Armed delete for a book — two taps, auto-disarms, routes home. */
export function DeleteBookButton({ id, name }: { id: string; name: string }) {
  const [arm, setArm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()

  useEffect(() => {
    if (!arm) return
    const t = setTimeout(() => setArm(false), 6000)
    return () => clearTimeout(t)
  }, [arm])

  if (arm) {
    return (
      <span className="inline-flex items-center gap-2.5">
        <span className="text-xs text-defensive">
          delete “{name}” + its positions?
        </span>
        <button
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            setErr(null)
            const res = await call(`portfolios/${id}`, 'DELETE')
            setBusy(false)
            if (res.ok) {
              router.push('/portfolio')
              router.refresh()
            } else {
              setErr(res.error ?? 'delete failed')
              setArm(false)
            }
          }}
          className="rounded-full bg-defensive px-2.5 py-0.5 text-[11px] font-semibold text-canvas disabled:opacity-40"
        >
          {busy ? '…' : 'yes, delete'}
        </button>
        <button
          disabled={busy}
          onClick={() => setArm(false)}
          className="text-[11px] font-medium text-faint hover:text-ink"
        >
          no
        </button>
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-2">
      <button
        onClick={() => setArm(true)}
        className="text-[11px] font-medium text-faint hover:text-defensive transition-colors"
      >
        delete book
      </button>
      {err && <span className="text-[11px] text-defensive">{err}</span>}
    </span>
  )
}

export function HoldingRow({ p, h, detailBase = '/equity' }: {
  p: string
  h: {
    symbol: string; shares_held?: number; average_cost?: number
    notes?: string | null; company_name?: string | null
  }
  detailBase?: string
}) {
  const [edit, setEdit] = useState(false)
  const [arm, setArm] = useState(false)
  const [shares, setShares] = useState(String(h.shares_held ?? ''))
  const [cost, setCost] = useState(String(h.average_cost ?? ''))
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const router = useRouter()
  const sym = h.symbol.toUpperCase()

  // armed delete auto-reverts — a stray ✕ tap can't leave a loaded gun
  useEffect(() => {
    if (!arm) return
    const t = setTimeout(() => setArm(false), 6000)
    return () => clearTimeout(t)
  }, [arm])

  return (
    <div className="flex items-center justify-between gap-3 py-2.5 text-sm">
      <div className="flex items-center gap-3 min-w-0">
        <Link
          href={`${detailBase}?sym=${encodeURIComponent(sym)}`}
          className="font-mono text-sm font-semibold text-ink hover:text-accent"
        >
          {sym}
        </Link>
        {h.company_name && (
          <span className="truncate text-xs text-muted">
            {h.company_name}
          </span>
        )}
      </div>
      {edit ? (
        <form
          className="flex items-center gap-2"
          onSubmit={async (e) => {
            e.preventDefault()
            if (busy) return
            setBusy(true)
            setErr(null)
            const res = await call(
              `portfolios/${p}/holdings/${sym}`, 'PUT', {
              shares_held: Number(shares) || 0,
              average_cost: Number(cost) || 0,
            })
            setBusy(false)
            if (res.ok) {
              setEdit(false)
              router.refresh()
            } else {
              setErr(res.error ?? 'save failed')
            }
          }}
        >
          <input className={`${input} w-24`} value={shares}
            onChange={(e) => setShares(e.target.value)} />
          <input className={`${input} w-24`} value={cost}
            onChange={(e) => setCost(e.target.value)} />
          <button className={btn} disabled={busy}>
            {busy ? '…' : 'save'}
          </button>
          <button type="button" onClick={() => setEdit(false)}
            className="text-faint hover:text-ink">✕</button>
          {err && (
            <span className="max-w-[14rem] truncate text-xs text-defensive" title={err}>
              {err}
            </span>
          )}
        </form>
      ) : arm ? (
        <div className="flex items-center gap-2.5">
          <span className="text-xs text-defensive">
            remove {sym}?
          </span>
          <button
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              setErr(null)
              const res = await call(
                `portfolios/${p}/holdings/${sym}`, 'DELETE')
              setBusy(false)
              if (res.ok) {
                setArm(false)
                router.refresh()
              } else {
                setErr(res.error ?? 'delete failed')
              }
            }}
            className="rounded-full bg-defensive px-2.5 py-0.5 text-[11px] font-semibold text-canvas transition-opacity disabled:opacity-40"
          >
            {busy ? '…' : 'yes'}
          </button>
          <button
            disabled={busy}
            onClick={() => setArm(false)}
            className="text-[11px] font-medium text-faint hover:text-ink"
          >
            no
          </button>
          {err && (
            <span className="max-w-[12rem] truncate text-xs text-defensive" title={err}>
              {err}
            </span>
          )}
        </div>
      ) : (
        <div className="flex items-center gap-3 font-mono text-xs text-muted">
          <span>{h.shares_held ?? '—'} sh</span>
          <span>@ ${Number(h.average_cost ?? 0).toFixed(2)}</span>
          <button
            onClick={() => setEdit(true)}
            className="font-sans text-[11px] font-medium text-faint hover:text-accent"
          >edit</button>
          <button
            onClick={() => setArm(true)}
            className="font-sans text-[11px] font-medium text-faint hover:text-defensive"
          >remove</button>
        </div>
      )}
    </div>
  )
}
