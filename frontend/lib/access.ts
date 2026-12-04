/** Surface catalog — the frontend's half of roles.permissions.
    The worker's app/access.SURFACES is the DB-validated grant set;
    this map renders it (href + label, in nav order). Keep both lists
    aligned — a surface absent here can be granted but won't link. */
export const SURFACE_LINKS: {
  id: string; href: string; label: string
}[] = [
  { id: 'portfolio-equity', href: '/portfolio-equity', label: 'Equity' },
  { id: 'equity', href: '/equity', label: 'Fundamentals' },
  { id: 'calendar', href: '/calendar', label: 'Calendar' },
  { id: 'earnings', href: '/earnings', label: 'Earnings' },
  { id: 'feedback', href: '/feedback', label: 'Feedback' },
  { id: 'regime', href: '/', label: 'Regime' },
  { id: 'board', href: '/board', label: 'Board' },
  { id: 'themes', href: '/themes', label: 'Themes' },
  { id: 'cycle', href: '/cycle', label: 'Cycle' },
  { id: 'etf', href: '/etf', label: 'ETF' },
  { id: 'readiness', href: '/readiness', label: 'Ready' },
  { id: 'plan', href: '/plan', label: 'Plan' },
  { id: 'receipts', href: '/receipts', label: 'Receipts' },
  { id: 'portfolio', href: '/portfolio', label: 'Portfolio' },
  { id: 'desk', href: '/desk', label: 'Desk' },
  { id: 'insights', href: '/insights', label: 'Insights' },
  { id: 'alerts', href: '/alerts', label: 'Alerts' },
  { id: 'hold', href: '/hold', label: 'Hold' },
  { id: 'brain', href: '/brain', label: 'Brain' },
  { id: 'research', href: '/research', label: 'Research' },
  { id: 'stock', href: '/stock', label: 'Stock' },
  { id: 'apis', href: '/apis', label: 'APIs' },
  { id: 'agents', href: '/agents', label: 'Agents' },
  { id: 'settings', href: '/settings', label: 'Settings' },
]

export function linksFor(surfaces: string[] | undefined | null,
                         isAdmin: boolean) {
  if (isAdmin || (surfaces ?? []).includes('*'))
    return SURFACE_LINKS
  const granted = new Set(surfaces ?? [])
  return SURFACE_LINKS.filter((l) => granted.has(l.id))
}
