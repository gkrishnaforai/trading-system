'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import type { FeedbackItem } from '@/lib/admin'

const KIND_TONE: Record<string, string> = {
  bug: 'text-defensive',
  feature: 'text-accent',
  feedback: 'text-muted',
}
const STATUSES = ['new', 'triaged', 'planned', 'done', 'wontfix']

/** Feedback triage row — status transitions write through the
    role-gated /api/admin catch-all to the board router, where the
    worker re-checks the admin JWT. */
export function FeedbackRow({ item }: { item: FeedbackItem }) {
  const router = useRouter()
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(item.status ?? 'new')
  const [open, setOpen] = useState(false)

  async function patch(next: string) {
    setBusy(true)
    try {
      const res = await fetch(`/api/admin/feedback/${item.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: next }),
      })
      if (res.ok) {
        setStatus(next)
        router.refresh()
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="py-2">
      <div className="flex items-baseline justify-between gap-4 text-xs">
        <button
          onClick={() => setOpen(!open)}
          className="flex min-w-0 items-center gap-2 text-left"
        >
          <span className={`shrink-0 font-mono text-[10px] uppercase ${KIND_TONE[item.kind ?? ''] ?? 'text-faint'}`}>
            {item.kind}
          </span>
          <span className="truncate font-medium text-ink">{item.title}</span>
          {item.page_url && (
            <span className="truncate font-mono text-[10px] text-faint">
              {item.page_url}
            </span>
          )}
        </button>
        <span className="flex shrink-0 items-center gap-2">
          <span className="font-mono text-[10px] text-faint">
            {item.created_at
              ? new Date(item.created_at).toLocaleDateString('en-US',
                  { month: 'short', day: 'numeric' })
              : ''}
          </span>
          <select
            value={status}
            disabled={busy}
            onChange={(e) => patch(e.target.value)}
            className="rounded border border-hairline bg-transparent px-1 py-0.5 font-mono text-[10px] text-muted focus:border-accent focus:outline-none disabled:opacity-40"
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </span>
      </div>
      {open && item.body && (
        <p className="mt-1.5 whitespace-pre-wrap pl-4 text-[11px] leading-relaxed text-muted">
          {item.body}
        </p>
      )}
      {open && item.admin_note && (
        <p className="mt-1 pl-4 font-mono text-[10px] text-faint">
          note: {item.admin_note}
        </p>
      )}
    </div>
  )
}
