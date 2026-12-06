import { authedFetch } from './auth'

export type Portfolio = {
  id: string
  name: string
  description?: string | null
  portfolio_type?: string
  initial_capital?: number
  currency?: string
  holdings_count?: number
  total_invested?: number
  is_default?: boolean
  created_at?: string
}

export type Holding = {
  id: string
  symbol: string
  asset_type?: string
  shares_held?: number
  average_cost?: number
  total_cost?: number
  status?: string
  notes?: string | null
  company_name?: string | null
  sector?: string | null
}

export async function listPortfolios(): Promise<Portfolio[]> {
  const res = await authedFetch('/portfolios')
  if (!res?.ok) {
    console.warn(
      `[portfolio] list failed: ${res ? res.status : 'no response (auth?)'}`,
    )
    return []
  }
  try {
    const j = await res.json()
    return Array.isArray(j) ? j : []
  } catch {
    return []
  }
}

export type PortfolioLimits = {
  role?: string
  used_portfolios?: number
  max_portfolios?: number | null
  max_holdings_per_portfolio?: number | null
  default_initial_capital?: number
  upgrade_to?: string | null
}

export async function portfolioLimits(): Promise<PortfolioLimits | null> {
  const res = await authedFetch('/portfolios/limits')
  if (!res?.ok) return null
  try {
    return (await res.json()) as PortfolioLimits
  } catch {
    return null
  }
}

export async function listHoldings(id: string): Promise<Holding[]> {
  const res = await authedFetch(`/portfolios/${id}/holdings`)
  if (!res?.ok) {
    console.warn(`[portfolio] holdings ${id} failed: ${res?.status}`)
    return []
  }
  try {
    const j = await res.json()
    return Array.isArray(j) ? j : []
  } catch {
    return []
  }
}

/** Error-aware reads — the plain list*() fns above collapse failure
    into []/null, which renders identically to a genuinely empty book.
    Pages that must tell 'load failed' apart from 'nothing held' use
    these; the error string is for admin surfaces, pages decide how
    much to show. */
export type PortResult<T> = { items: T[]; error: string | null }

export async function listPortfoliosRes(): Promise<PortResult<Portfolio>> {
  const res = await authedFetch('/portfolios')
  if (!res?.ok)
    return {
      items: [],
      error: res ? `HTTP ${res.status}` : 'no response (auth or network)',
    }
  try {
    const j = await res.json()
    return { items: Array.isArray(j) ? j : [], error: null }
  } catch {
    return { items: [], error: 'unreadable response' }
  }
}

export async function listHoldingsRes(
  id: string,
): Promise<PortResult<Holding>> {
  const res = await authedFetch(`/portfolios/${id}/holdings`)
  if (!res?.ok)
    return { items: [], error: res ? `HTTP ${res.status}` : 'no response' }
  try {
    const j = await res.json()
    return { items: Array.isArray(j) ? j : [], error: null }
  } catch {
    return { items: [], error: 'unreadable response' }
  }
}

/** The caller's tracked symbols — holdings ∪ watchlist, resolved
    server-side from auth. Single seam for every personalized
    surface (calendar filter, alert scope). */
export async function myUniverse(): Promise<string[]> {
  const res = await authedFetch('/universe')
  if (!res?.ok) return []
  try {
    const j = await res.json()
    return (j?.symbols ?? []).map((s: unknown) => String(s).toUpperCase())
  } catch {
    return []
  }
}
