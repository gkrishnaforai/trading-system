'use client'

import { useState } from 'react'
import { pickError } from '@/lib/errors'

type Verdict = {
  symbol?: string
  timeframe?: string
  pattern?: {
    detected?: string
    classification_confidence?: string
    upper_boundary?: string
    lower_boundary?: string
    boundaries_parallel?: boolean | string
    touches?: { upper?: number; lower?: number }
    levels?: { price: number; touches: number }[]
  }
  trend?: { primary?: string; short_term?: string;
            reversal_confirmed?: boolean }
  breakout?: { status?: string; upside_trigger?: number;
               downside_trigger?: number;
               volume_confirmation?: string }
  context?: { market_regime?: string; relative_strength?: string }
  publication?: { status?: string }
}

type Analysis = {
  headline?: string | null
  what_it_shows?: string | null
  why_interesting?: string | null
  investor_takeaway?: string | null
  caveats?: string | null
  symbols?: string[] | null
  subject?: string | null
  analysis_mode?: string | null
  verdict?: Verdict | null
}

/** Chart read — upload a chart image or paste a link; the worker's
    vision pass returns a structured 'why it matters' for a retail
    investor. File → base64 client-side (the API proxy speaks JSON),
    ~4.5MB ceiling matching the worker's cap. */
export function ChartRead() {
  const [img, setImg] = useState<{ b64: string; mime: string;
                                   preview: string } | null>(null)
  const [url, setUrl] = useState('')
  const [hint, setHint] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [out, setOut] = useState<Analysis | null>(null)

  function onFile(f: File | undefined) {
    if (!f) return
    if (f.size > 4.5 * 1024 * 1024) {
      setErr('image too large — keep it under 4.5MB')
      return
    }
    const r = new FileReader()
    r.onload = () => {
      const dataUrl = String(r.result)
      setImg({ b64: dataUrl.split(',')[1] ?? '',
               mime: f.type || 'image/png',
               preview: dataUrl })
      setErr(null)
    }
    r.readAsDataURL(f)
  }

  async function analyze() {
    setBusy(true)
    setErr(null)
    setOut(null)
    const body: Record<string, unknown> = {}
    if (img) { body.image_b64 = img.b64; body.mime = img.mime }
    else if (url.trim()) body.url = url.trim()
    else { setErr('upload a chart or paste a link'); setBusy(false); return }
    if (hint.trim()) body.hint = hint.trim()
    try {
      const res = await fetch('/api/chart-read', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      })
      const j = await res.json().catch(() => ({}))
      if (!res.ok) {
        setErr(pickError(j, res.status))
      } else {
        setOut(j as Analysis)
      }
    } catch {
      setErr('service unreachable')
    } finally {
      setBusy(false)
    }
  }

  const field = 'w-full rounded-md border border-hairline bg-transparent ' +
    'px-3 py-2 text-[13px] text-ink placeholder:text-faint ' +
    'focus:border-accent focus:outline-none'

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-hairline bg-card px-5 py-4 space-y-3">
        <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-faint px-4 py-8 text-center transition-colors hover:border-accent">
          <input type="file" accept="image/*" className="hidden"
                 onChange={(e) => onFile(e.target.files?.[0])} />
          {img ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={img.preview} alt="chart"
                 className="max-h-48 rounded object-contain" />
          ) : (
            <>
              <span className="text-[13px] text-muted">
                Drop a chart image here, or click to upload
              </span>
              <span className="pt-1 font-mono text-[10px] text-faint">
                png · jpg · webp — under 4.5MB
              </span>
            </>
          )}
        </label>
        <div className="flex items-center gap-3">
          <span className="text-[10px] uppercase tracking-wider text-faint">
            or link
          </span>
          <input value={url} onChange={(e) => setUrl(e.target.value)}
                 placeholder="https://… (image link or a page with the chart)"
                 className={field} />
        </div>
        <input value={hint} onChange={(e) => setHint(e.target.value)}
               placeholder="optional — what should we look at? (e.g. 'is this breadth divergence real?')"
               className={field} />
        <div className="flex items-center gap-3">
          <button onClick={analyze} disabled={busy}
                  className="rounded-md border border-accent px-3 py-1.5 text-[12px] font-semibold text-accent hover:bg-accent/10 disabled:opacity-40 transition-colors">
            {busy ? 'reading…' : 'analyze chart'}
          </button>
          {err && <span className="text-[11px] text-defensive">{err}</span>}
        </div>
      </section>

      {out && (
        <section className="rounded-xl border border-hairline bg-card px-5 py-4 space-y-3">
          {out.headline && (
            <h2 className="text-[15px] font-semibold text-ink">
              {out.headline}
            </h2>
          )}
          {(out.symbols?.length || out.subject) && (
            <div className="flex flex-wrap gap-1.5">
              {out.subject && (
                <span className="rounded border border-hairline px-1.5 py-0.5 font-mono text-[10px] text-faint">
                  {out.subject}
                </span>
              )}
              {(out.symbols ?? []).map((s) => (
                <a key={s} href={`/stock?sym=${encodeURIComponent(s)}`}
                   className="rounded border border-accent/40 px-1.5 py-0.5 font-mono text-[10px] text-accent hover:bg-accent/10">
                  {s}
                </a>
              ))}
            </div>
          )}
          {out.analysis_mode === 'screenshot_only' && !out.verdict && (
            <p className="rounded border border-hairline px-2.5 py-1.5 text-[11px] text-faint">
              screenshot-only read — no price series could be verified,
              so pattern claims are provisional
            </p>
          )}
          {out.verdict && (
            <div className="rounded-lg border border-hairline px-3 py-2.5">
              <div className="flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-[0.15em] text-faint">
                  deterministic verdict · {out.verdict.symbol}
                  {out.verdict.timeframe ? ` · ${out.verdict.timeframe}` : ''}
                </span>
                <span className={`font-mono text-[10px] font-semibold ${
                  out.verdict.publication?.status === 'VERIFIED'
                    ? 'text-accent' : 'text-defensive'}`}>
                  {out.verdict.publication?.status ?? 'REQUIRES_VALIDATION'}
                </span>
              </div>
              {([
                ['pattern',
                 `${out.verdict.pattern?.detected ?? '—'} · ${out.verdict.pattern?.classification_confidence ?? ''}` +
                 ` · upper ${out.verdict.pattern?.upper_boundary ?? '?'} / lower ${out.verdict.pattern?.lower_boundary ?? '?'}` +
                 ` · touches ${out.verdict.pattern?.touches?.upper ?? 0}+${out.verdict.pattern?.touches?.lower ?? 0}` +
                 ` · parallel ${String(out.verdict.pattern?.boundaries_parallel)}`],
                ['trend',
                 `${out.verdict.trend?.primary ?? '—'} · short ${out.verdict.trend?.short_term ?? '—'}` +
                 ` · reversal ${out.verdict.trend?.reversal_confirmed ? 'confirmed' : 'not confirmed'}`],
                ['breakout',
                 `${out.verdict.breakout?.status ?? '—'}` +
                 ` · up ${out.verdict.breakout?.upside_trigger ?? '?'} / dn ${out.verdict.breakout?.downside_trigger ?? '?'}` +
                 ` · vol ${out.verdict.breakout?.volume_confirmation ?? 'UNKNOWN'}`],
                ['context',
                 `regime ${out.verdict.context?.market_regime ?? 'UNKNOWN'} · RS ${out.verdict.context?.relative_strength ?? 'UNKNOWN'}`],
              ] as const).map(([k, v]) => (
                <div key={k} className="flex gap-2 pt-1 font-mono text-[10.5px] leading-relaxed">
                  <span className="w-16 shrink-0 text-faint">{k}</span>
                  <span className="text-muted">{v}</span>
                </div>
              ))}
            </div>
          )}
          {([
            ['what it shows', out.what_it_shows],
            ['why it matters', out.why_interesting],
            ['investor takeaway', out.investor_takeaway],
            ['caveats', out.caveats],
          ] as const).map(([label, text]) =>
            text ? (
              <div key={label}>
                <div className="text-[10px] uppercase tracking-[0.15em] text-faint">
                  {label}
                </div>
                <p className="pt-1 text-[13px] leading-relaxed text-muted">
                  {text}
                </p>
              </div>
            ) : null)}
        </section>
      )}
    </div>
  )
}
