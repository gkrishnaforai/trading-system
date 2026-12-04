/** EquityZoom mark — a rising tape zigzag ending in an up-right arrow.
    Ink strokes carry `currentColor`; the arrowhead is the accent. */
export function LogoMark({ size = 20, className = '' }:
    { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" fill="none"
      className={className} aria-hidden="true">
      <path d="M4 28 L12 11 L18 20 L29 9.5"
        stroke="currentColor" strokeWidth="3.8"
        strokeLinecap="round" strokeLinejoin="round" />
      <path d="M21 9.5 H30 V18.5"
        stroke="#EA580C" strokeWidth="3.8"
        strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** Pre-release marker — rides the wordmark while the platform is in
    shared-with-members beta. Remove the prop (and this component)
    at GA. */
export function BetaChip() {
  return (
    <span className="rounded border border-accent/50 px-1.5 py-px font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-accent">
      Beta
    </span>
  )
}

export function Logo({ size = 20, dark = false, muted = false,
    beta = false }:
    { size?: number; dark?: boolean; muted?: boolean; beta?: boolean }) {
  const tone = muted ? 'text-faint' : dark ? 'text-white' : 'text-ink'
  return (
    <span className="inline-flex items-center gap-2">
      <LogoMark size={size} className={tone} />
      <span
        className={`font-semibold tracking-[-0.02em] ${tone}`}
        style={{ fontSize: `${(size * 0.86).toFixed(1)}px` }}>
        Equity<span className="text-accent">Zoom</span>
      </span>
      {beta && <BetaChip />}
    </span>
  )
}
