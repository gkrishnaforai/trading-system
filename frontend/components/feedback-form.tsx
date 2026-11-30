'use client'

import { useState } from 'react'

const KINDS = [
  ['bug', 'Report a bug', 'something looks wrong or broken'],
  ['feedback', 'Feedback', 'what works, what doesn\'t'],
  ['feature', 'Request a feature', 'something you wish this did'],
] as const

/** Submit-only intake — posts through /api/feedback (session Bearer)
    to the board router. No tracker: the user gets a receipt, admin
    triages on /admin. page_url + UA are captured automatically so a
    bug report lands with context. */
export function FeedbackForm() {
  const [kind, setKind] = useState<string>('bug')
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [state, setState] = useState<'idle' | 'busy' | 'sent' | 'err'>('idle')
  const [err, setErr] = useState<string | null>(null)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    if (title.trim().length < 3) return
    setState('busy')
    setErr(null)
    try {
      const res = await fetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind,
          title: title.trim(),
          body: body.trim() || null,
          page_url: document.referrer || window.location.href,
          context: { ua: navigator.userAgent },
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
      <div className="rounded-xl border border-hairline bg-card px-5 py-8 text-center">
        <p className="text-sm font-medium text-ink">Received.</p>
        <p className="pt-2 text-[13px] leading-relaxed text-muted">
          Every report is reviewed by a human. If it reports a data
          problem it gets checked against the validation pipeline —
          wrong numbers get re-scored, not ignored.
        </p>
      </div>
    )
  }

  return (
    <form onSubmit={submit}
      className="rounded-xl border border-hairline bg-card px-5 py-5 space-y-4">
      <div className="grid grid-cols-3 gap-2">
        {KINDS.map(([k, label, hint]) => (
          <button
            key={k}
            type="button"
            onClick={() => setKind(k)}
            className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
              kind === k
                ? 'border-accent bg-accent/5'
                : 'border-hairline hover:border-muted'}`}
          >
            <div className={`text-[12px] font-medium ${
              kind === k ? 'text-accent' : 'text-ink'}`}>
              {label}
            </div>
            <div className="pt-0.5 text-[10px] leading-snug text-faint">
              {hint}
            </div>
          </button>
        ))}
      </div>
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        required
        minLength={3}
        maxLength={200}
        placeholder={kind === 'bug'
          ? 'What\'s wrong? (e.g. COHR coverage shows 1%)'
          : 'Give it a title'}
        className="w-full rounded-md border border-hairline bg-transparent px-3 py-2 text-[13px] text-ink placeholder:text-faint focus:border-accent focus:outline-none"
      />
      <textarea
        value={body}
        onChange={(e) => setBody(e.target.value)}
        rows={5}
        maxLength={4000}
        placeholder={kind === 'bug'
          ? 'What did you expect to see? Which symbol/page? Any detail helps us reproduce it.'
          : 'The more specific, the more useful.'}
        className="w-full rounded-md border border-hairline bg-transparent px-3 py-2 text-[13px] leading-relaxed text-ink placeholder:text-faint focus:border-accent focus:outline-none"
      />
      <div className="flex items-center justify-between">
        <span className="text-[10px] text-faint">
          {err ? <span className="text-defensive">{err}</span>
            : 'we capture the page + browser automatically'}
        </span>
        <button
          type="submit"
          disabled={state === 'busy' || title.trim().length < 3}
          className="rounded-md border border-accent px-4 py-1.5 text-[12px] font-semibold text-accent hover:bg-accent/10 disabled:opacity-40 transition-colors"
        >
          {state === 'busy' ? 'sending…' : 'send'}
        </button>
      </div>
    </form>
  )
}
