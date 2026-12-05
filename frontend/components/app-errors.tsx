'use client'

import { useState } from 'react'
import {
  noteAppError, resolveAppError, type AppError,
} from '@/lib/admin'

function ago(iso?: string | null) {
  if (!iso) return '—'
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000)
  if (s < 90) return `${Math.floor(s)}s ago`
  if (s < 5400) return `${Math.floor(s / 60)}m ago`
  if (s < 129600) return `${(s / 3600).toFixed(1)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

const KIND_TONE: Record<string, string> = {
  client: 'text-accent',
  boundary: 'text-defensive',
  api: 'text-caution',
  contract: 'text-muted',
}

/** One ledger row + expandable runbook. The note persists across
    resolves — it's the fix that worked last time this signature
    fired, shown the next time it recurs. */
function ErrorRow({ e, onDone }: {
  e: AppError
  onDone: (msg: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState(e.admin_note ?? '')
  const [busy, setBusy] = useState(false)

  async function act(fn: () => Promise<boolean>, ok: string) {
    setBusy(true)
    try {
      onDone((await fn()) ? ok : 'request failed — try again')
    } finally { setBusy(false) }
  }

  const raw = typeof e.detail?.raw === 'string'
    ? String(e.detail.raw).slice(0, 400) : null

  return (
    <div className="border-b border-hairline/60 py-2.5 last:border-0">
      <div
        className="grid cursor-pointer grid-cols-12 items-start gap-3"
        onClick={() => setOpen(!open)}
      >
        <div className="col-span-12 min-w-0 md:col-span-6">
          <div className="flex items-baseline gap-2">
            <span className={`font-mono text-[10px] uppercase ${KIND_TONE[e.kind ?? ''] ?? 'text-muted'}`}>
              {e.kind}
            </span>
            <span className="truncate text-[12.5px] font-medium text-ink">
              {e.message}
            </span>
          </div>
          <div className="pt-0.5 font-mono text-[10px] text-faint">
            {e.api_path || e.page_path || '—'}
            {e.ref && <span className="ml-2">ref {e.ref}</span>}
            {e.email && <span className="ml-2">{e.email}</span>}
          </div>
        </div>
        <div className="col-span-4 text-right font-mono text-[11px] text-muted md:col-span-2">
          ×{e.occurrences ?? 1}
        </div>
        <div className="col-span-4 font-mono text-[11px] text-faint md:col-span-2">
          {e.http_status && <span className="mr-2">{e.http_status}</span>}
          {ago(e.last_seen)}
        </div>
        <div className="col-span-4 flex justify-end md:col-span-2">
          <button
            disabled={busy}
            onClick={(ev) => {
              ev.stopPropagation()
              act(() => resolveAppError(e.id!), 'resolved')
            }}
            className="text-[11px] font-medium text-muted transition-colors hover:text-aggressive disabled:opacity-50"
          >
            resolve
          </button>
        </div>
      </div>
      {open && (
        <div className="pt-2 pl-1">
          {raw && (
            <pre className="max-h-28 overflow-auto rounded-md bg-panel/70 p-2 font-mono text-[10px] leading-relaxed text-muted whitespace-pre-wrap">
              {raw}
            </pre>
          )}
          <div className="flex items-start gap-2 pt-2">
            <textarea
              value={note}
              onChange={(ev) => setNote(ev.target.value)}
              onClick={(ev) => ev.stopPropagation()}
              placeholder="runbook — what fixed this last time"
              rows={2}
              className="w-full rounded-md border border-hairline bg-canvas px-2 py-1 text-[11.5px] text-ink placeholder:text-faint focus:border-accent focus:outline-none"
            />
            <button
              disabled={busy}
              onClick={(ev) => {
                ev.stopPropagation()
                act(() => noteAppError(e.id!, note), 'note saved')
              }}
              className="shrink-0 text-[11px] font-medium text-muted transition-colors hover:text-accent disabled:opacity-50"
            >
              save note
            </button>
          </div>
          {e.resolution_note && (
            <p className="pt-1 text-[10.5px] text-faint">
              last resolved: {e.resolution_note}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

export function AppErrors({ errors }: { errors: AppError[] }) {
  const [msg, setMsg] = useState('')
  if (errors.length === 0) {
    return (
      <p className="pt-3 text-[13px] text-muted">
        No open errors — the ledger is clean.
      </p>
    )
  }
  return (
    <div>
      {msg && (
        <p className="pt-2 font-mono text-[11px] text-accent">{msg}</p>
      )}
      {errors.map((e) => (
        <ErrorRow key={e.id} e={e} onDone={setMsg} />
      ))}
    </div>
  )
}

