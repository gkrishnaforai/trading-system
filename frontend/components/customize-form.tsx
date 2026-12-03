'use client'

import { useState } from 'react'

export const TEMPLATES = [
  {
    id: 'future-leaders',
    name: 'Future Leaders',
    desc: 'Identify emerging companies and accelerating industries before consensus catches up.',
    seed: 'Find the next generation of leaders in ',
  },
  {
    id: 'portfolio-guardian',
    name: 'Portfolio Guardian',
    desc: 'Monitor your holdings for fundamental deterioration, valuation risk and changing conditions.',
    seed: 'Watch my holdings for ',
  },
  {
    id: 'opportunity-radar',
    name: 'Opportunity Radar',
    desc: 'Find attractive entry points using business quality, valuation and technical confirmation.',
    seed: 'Alert me when quality companies in ',
  },
  {
    id: 'custom',
    name: 'Fully custom',
    desc: 'Describe exactly what you need — a watchlist rule, a research engine, a monitoring system.',
    seed: '',
  },
] as const

const CADENCES = [
  ['daily', 'Daily — every session'],
  ['weekly', 'Weekly digest'],
  ['event-driven', 'Event-driven — only when something changes'],
  ['continuous', 'Continuous — intraday + extended hours'],
] as const

const ROLES = [
  ['fund-manager', 'Fund manager / portfolio manager'],
  ['ria', 'RIA / wealth advisor'],
  ['analyst', 'Independent analyst / research team'],
  ['individual', 'Individual investor'],
  ['other', 'Other'],
] as const

/** Customization intake — "build your own intelligence" request.
    Posts through /api/customize to the worker's public endpoint.
    Anonymous-friendly: name+email are the contact path; 'website'
    is the honeypot (bots fill it, humans never see it). */
export function CustomizeForm(
  { initialTemplate, initialPrompt, initialFocus, initialRole,
    initialName, initialEmail, professional }:
  { initialTemplate?: string; initialPrompt?: string;
    initialFocus?: string; initialRole?: string;
    initialName?: string; initialEmail?: string;
    professional?: boolean }) {
  const valid = TEMPLATES.some((t) => t.id === initialTemplate)
  const validRole = ROLES.some((r) => r[0] === initialRole)
  const [template, setTemplate] =
    useState<string>(valid ? initialTemplate! : 'future-leaders')
  const [prompt, setPrompt] = useState(initialPrompt ?? '')
  const [focus, setFocus] = useState(initialFocus ?? '')
  const [cadence, setCadence] = useState('event-driven')
  const [role, setRole] =
    useState<string>(validRole ? initialRole! : '')
  const [firm, setFirm] = useState('')
  const [name, setName] = useState(initialName ?? '')
  const [email, setEmail] = useState(initialEmail ?? '')
  const [state, setState] =
    useState<'idle' | 'busy' | 'sent' | 'err'>('idle')
  const [err, setErr] = useState<string | null>(null)

  function pick(id: string) {
    setTemplate(id)
    const t = TEMPLATES.find((x) => x.id === id)
    if (t?.seed && !prompt.trim()) setPrompt(t.seed)
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (prompt.trim().length < 10 || !name.trim() || !email.trim()
        || (professional && !role))
      return
    setState('busy')
    setErr(null)
    // honeypot — named like a normal field, hidden from humans
    const hp =
      document.getElementById('cz-website') as HTMLInputElement | null
    try {
      const res = await fetch('/api/customize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          email: email.trim(),
          role: role || null,
          firm: firm.trim() || null,
          template,
          prompt: prompt.trim(),
          focus: focus.trim() || null,
          cadence,
          website: hp?.value || null,
          context: {
            page_url: document.referrer || window.location.href,
            ua: navigator.userAgent,
          },
        }),
      })
      const j = await res.json().catch(() => ({}))
      if (!res.ok) {
        setErr(j?.error ?? j?.detail ??
          `couldn't submit (${res.status}) — please try again`)
        setState('err')
        return
      }
      setState('sent')
    } catch {
      setErr('service unreachable — try again in a moment')
      setState('err')
    }
  }

  if (state === 'sent') {
    return (
      <div className="rounded-2xl border border-hairline bg-card px-6 py-10 text-center">
        <p className="text-[15px] font-semibold text-ink">
          Request received.
        </p>
        <p className="mx-auto max-w-sm pt-3 text-[13px] leading-relaxed text-muted">
          A human reads every request and comes back with a concrete
          proposal — what the desk would watch, which signals it would
          compute, and how it would reach you. Expect a reply at
          <span className="font-medium text-ink"> {email}</span>.
        </p>
      </div>
    )
  }

  const input =
    'w-full rounded-xl border border-hairline bg-card px-4 py-3 ' +
    'text-[13.5px] text-ink placeholder:text-faint ' +
    'focus:border-accent/50 focus:outline-none'

  return (
    <form onSubmit={submit} className="space-y-6">
      {/* template pick */}
      <div>
        <div className="pb-3 font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          01 · Start from a template
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          {TEMPLATES.map((t) => {
            const on = template === t.id
            return (
              <button key={t.id} type="button" onClick={() => pick(t.id)}
                className={`rounded-xl border p-4 text-left transition-colors ${
                  on ? 'border-accent bg-card'
                     : 'border-hairline bg-card hover:border-ink/25'}`}>
                <div className="flex items-center justify-between">
                  <span className="text-[13.5px] font-semibold text-ink">
                    {t.name}
                  </span>
                  <span className={`h-2 w-2 rounded-full ${
                    on ? 'bg-accent' : 'bg-hairline'}`} />
                </div>
                <p className="pt-1.5 text-[12.5px] leading-relaxed text-muted">
                  {t.desc}
                </p>
              </button>
            )
          })}
        </div>
      </div>

      {/* the ask */}
      <div>
        <div className="pb-3 font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          02 · What do you want to understand?
        </div>
        <textarea value={prompt}
          onChange={(e) => setPrompt(e.target.value)} rows={4}
          placeholder="Describe the companies, themes, signals or portfolio intelligence you need — in your own words."
          className={input} />
        <input value={focus}
          onChange={(e) => setFocus(e.target.value)}
          placeholder="Specific names, themes or signals to watch (optional) — e.g. NVDA, grid infrastructure, insider selling"
          className={`${input} mt-3`} />
      </div>

      {/* cadence + contact */}
      <div>
        <div className="pb-3 font-mono text-[10.5px] uppercase tracking-[0.18em] text-faint">
          03 · Cadence & contact
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <select value={cadence}
            onChange={(e) => setCadence(e.target.value)}
            className={input}>
            {CADENCES.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
          <select value={role}
            onChange={(e) => setRole(e.target.value)}
            className={`${input} ${role ? '' : 'text-faint'}`}>
            <option value="">
              {professional ? 'Your role (required)' : 'Your role (optional)'}
            </option>
            {ROLES.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
        </div>
        <div className="grid gap-3 pt-3 sm:grid-cols-2">
          <input value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Your name" className={input} required />
          <input value={email} type="email"
            onChange={(e) => setEmail(e.target.value)}
            placeholder={professional
              ? 'Work email for the proposal' : 'Email for the proposal'}
            className={input} required />
        </div>
        {(professional || firm) && (
          <input value={firm}
            onChange={(e) => setFirm(e.target.value)}
            placeholder="Firm / practice (optional)"
            className={`${input} mt-3`} />
        )}
        {/* honeypot — hidden from humans, irresistible to bots */}
        <input id="cz-website" type="text" tabIndex={-1}
          autoComplete="off" aria-hidden="true"
          className="absolute left-[-9999px] h-0 w-0 opacity-0" />
      </div>

      {err && (
        <p className="rounded-lg border border-defensive/30 bg-defensive/5 px-4 py-2.5 text-[12.5px] text-defensive">
          {err}
        </p>
      )}

      <button type="submit"
        disabled={state === 'busy' ||
          prompt.trim().length < 10 || !name.trim() || !email.trim()
          || (professional && !role)}
        className="w-full rounded-xl bg-accent px-5 py-3.5 text-[14px] font-semibold text-white transition-colors hover:bg-accent/90 disabled:opacity-40">
        {state === 'busy' ? 'Sending…' : 'Request my intelligence →'}
      </button>
      <p className="text-center text-[11.5px] text-faint">
        Reviewed by a human, not routed to a bot. Research tooling, not
        investment advice.
      </p>
    </form>
  )
}
