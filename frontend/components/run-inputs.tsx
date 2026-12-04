'use client'

import { useState } from 'react'

export interface InputField {
  key: string
  type: 'symbols' | 'select' | 'text'
  label: string
  options?: string[]
  required?: boolean
}

const inp =
  'w-full rounded-md border border-edge bg-surface px-3 py-1.5 ' +
  'text-[12.5px] text-ink outline-none placeholder:text-faint ' +
  'focus:border-accent'

const SYM_OK = /^[A-Za-z][A-Za-z0-9.\-]{0,9}$/

/** Structured crew-run inputs — the engine derives the field list
    from the crew's {inputs.*} template tokens, so a form renders
    itself: symbols -> ticker chips, focus -> select, everything
    else -> text. 'guidance' always rides as an optional free line. */
export function RunInputs({ fields, value, onChange }: {
  fields: InputField[]
  value: Record<string, unknown>
  onChange: (v: Record<string, unknown>) => void
}) {
  const [symDraft, setSymDraft] = useState('')
  const [symErr, setSymErr] = useState('')

  const set = (k: string, v: unknown) =>
    onChange({ ...value, [k]: v })

  function addSymbols(field: InputField, raw: string) {
    const toks = raw.split(/[\s,]+/).filter(Boolean)
    if (!toks.length) return
    const bad = toks.filter((t) => !SYM_OK.test(t))
    if (bad.length) {
      setSymErr(`not a ticker: ${bad.join(', ')}`)
      return
    }
    setSymErr('')
    const cur = Array.isArray(value[field.key])
      ? (value[field.key] as string[]) : []
    const merged = [...new Set(
      [...cur, ...toks.map((t) => t.toUpperCase())])].slice(0, 10)
    set(field.key, field.key === 'symbol' ? merged[0] ?? '' : merged)
    setSymDraft('')
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {fields.map((f) => (
        <label key={f.key}
          className={`block ${f.type === 'text' || f.type === 'symbols'
            ? 'sm:col-span-2' : ''}`}>
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
            {f.label}{f.required ? ' *' : ''}
          </span>

          {f.type === 'symbols' && (
            <div className="mt-1">
              <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-edge bg-surface px-2 py-1.5 focus-within:border-accent">
                {(Array.isArray(value[f.key])
                  ? (value[f.key] as string[]) : []).map((s) => (
                  <span key={s}
                    className="inline-flex items-center gap-1 rounded-full bg-accent/10 px-2 py-0.5 font-mono text-[11px] text-ink">
                    {s}
                    <button type="button"
                      onClick={() => set(f.key,
                        (value[f.key] as string[])
                          .filter((x) => x !== s))}
                      className="text-faint hover:text-red">✕</button>
                  </span>))}
                <input
                  className="min-w-24 flex-1 bg-transparent font-mono text-[12px] text-ink outline-none placeholder:text-faint"
                  placeholder="CRDO, COHR…"
                  value={symDraft}
                  onChange={(e) => setSymDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ',') {
                      e.preventDefault()
                      addSymbols(f, symDraft)
                    }
                  }}
                  onBlur={() => symDraft && addSymbols(f, symDraft)} />
              </div>
              {symErr &&
                <span className="pt-0.5 text-[10.5px] text-red">{symErr}</span>}
            </div>
          )}

          {f.type === 'select' && (
            <select className={`mt-1 ${inp}`}
              value={String(value[f.key] ?? '')}
              onChange={(e) => set(f.key, e.target.value)}>
              <option value="">choose…</option>
              {(f.options ?? []).map((o) =>
                <option key={o} value={o}>{o}</option>)}
            </select>
          )}

          {f.type === 'text' && (
            <input className={`mt-1 ${inp}`}
              value={String(value[f.key] ?? '')}
              onChange={(e) => set(f.key, e.target.value)}
              placeholder={f.key === 'guidance'
                ? 'e.g. keep it under 90 seconds, more on risks'
                : f.label} />
          )}
        </label>
      ))}
    </div>
  )
}
