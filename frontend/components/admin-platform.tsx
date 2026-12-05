'use client'

import { useCallback, useEffect, useState } from 'react'
import { pickError } from '@/lib/errors'

type PlatformConfig = {
  app_url?: string
  source?: 'db' | 'env' | 'default'
  db_value?: string | null
  env_value?: string | null
  updated_by?: string | null
  updated_at?: string | null
  notes?: string | null
  config_read_error?: string | null
}

/** Platform card — the deployment-level knobs that resolve
    db → env → default. Today: app_url, which the mailer uses to
    build verification/reset links, so an admin can point emails at
    the real domain from here without a redeploy. */
export function AdminPlatform() {
  const [cfg, setCfg] = useState<PlatformConfig | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<string | null>(null)
  const [edit, setEdit] = useState(false)
  const [url, setUrl] = useState('')
  const [notes, setNotes] = useState('')

  const load = useCallback(async () => {
    try {
      const r = await fetch('/api/admin/platform/config',
        { cache: 'no-store' })
      if (!r.ok) { setErr(`status ${r.status}`); return }
      setCfg(await r.json()); setErr(null)
    } catch { setErr('worker unreachable') }
  }, [])

  useEffect(() => { load() }, [load])

  async function save(clear?: boolean) {
    setBusy(true); setMsg(null)
    try {
      const r = await fetch('/api/admin/platform/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(
          clear ? { app_url: '' }
                : { app_url: url.trim(), notes: notes.trim() }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) {
        setMsg(pickError(j, r.status))
      } else {
        setEdit(false)
      }
      await load()
    } catch { setMsg('worker unreachable')
    } finally { setBusy(false) }
  }

  const src = cfg?.source

  return (
    <div className="pt-2 space-y-2">
      {cfg?.config_read_error && (
        <p className="text-[11px] text-defensive">
          config read error: {cfg.config_read_error} — env layer only
        </p>
      )}
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-mono text-[13px] text-ink">
          {cfg?.app_url ?? '…'}
        </span>
        <span className={`rounded border px-1.5 py-px font-mono text-[10px] ${
          src === 'db' ? 'border-accent/50 text-accent'
                       : 'border-hairline text-faint'}`}>
          {src ?? '…'}
        </span>
        {cfg?.updated_by && src === 'db' && (
          <span className="text-[10px] text-faint">
            set by {cfg.updated_by}
            {cfg.updated_at ? ` · ${cfg.updated_at.slice(0, 16)}` : ''}
          </span>
        )}
      </div>
      <p className="text-[11px] text-muted">
        Links in verification, reset and welcome emails are built on
        this origin{cfg?.env_value ? ` — env fallback ${cfg.env_value}` : ''}.
      </p>
      {err && <p className="text-[11px] text-defensive">{err}</p>}
      {msg && <p className="text-[11px] text-defensive">{msg}</p>}

      {!edit ? (
        <div className="flex gap-2">
          <button
            onClick={() => { setUrl(cfg?.db_value ?? cfg?.app_url ?? '');
                             setNotes(cfg?.notes ?? ''); setEdit(true) }}
            className="rounded-md border border-hairline px-2.5 py-1 text-[11px] text-muted hover:text-ink hover:border-ink/30">
            edit url
          </button>
          {src === 'db' && (
            <button onClick={() => save(true)} disabled={busy}
              className="rounded-md border border-hairline px-2.5 py-1 text-[11px] text-faint hover:text-ink disabled:opacity-40">
              clear override
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2 rounded-lg border border-hairline px-3 py-2.5">
          <label className="block">
            <span className="text-[11px] text-faint">app url</span>
            <input value={url} onChange={(e) => setUrl(e.target.value)}
              placeholder="https://www.equityzoom.io"
              className="mt-0.5 w-full rounded-md border border-hairline bg-transparent px-2.5 py-1.5 font-mono text-[12px] text-ink placeholder:text-faint focus:border-accent focus:outline-none" />
          </label>
          <label className="block">
            <span className="text-[11px] text-faint">notes</span>
            <input value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="why this value — shows on the card"
              className="mt-0.5 w-full rounded-md border border-hairline bg-transparent px-2.5 py-1.5 text-[12px] text-ink placeholder:text-faint focus:border-accent focus:outline-none" />
          </label>
          <div className="flex gap-2">
            <button onClick={() => save()} disabled={busy}
              className="rounded-md border border-accent px-2.5 py-1 text-[11px] font-semibold text-accent hover:bg-accent/10 disabled:opacity-40">
              {busy ? 'saving…' : 'save'}
            </button>
            <button onClick={() => setEdit(false)}
              className="rounded-md border border-hairline px-2.5 py-1 text-[11px] text-muted hover:text-ink">
              cancel
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
