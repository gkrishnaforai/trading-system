'use client'

import { useCallback, useEffect, useState } from 'react'
import { pickError } from '@/lib/errors'

/** LLM control surface — reads /api/admin/llm/status (journaled
    state), mutates via /api/admin/llm/{config,probe,breaker/reset}.
    Keys are write-only: the API returns masked hints, a saved key
    is only replaced when a new value is typed (blank = keep,
    "clear" = remove). */

type Probe = {
  model?: string; status?: string; error_kind?: string | null
  error?: string | null; latency_ms?: number; source?: string
  created_at?: string; checked_at?: number
}

type LlmConfig = {
  enabled?: boolean; model?: string
  openai_api_key?: string | null; anthropic_api_key?: string | null
  litellm_proxy_url?: string | null; litellm_master_key?: string | null
  updated_by?: string; updated_at?: string; notes?: string
  sources?: Record<string, string>
  config_read_error?: string
}

type LlmStatus = {
  config: LlmConfig
  breaker: { open?: boolean; consecutive_fails?: number }
  last_probe?: Probe | null
  probes: Probe[]
  recent_errors: { model?: string; error?: string;
                   latency_ms?: number; occurred_at?: string }[]
}

const SRC: Record<string, string> = {
  db: 'admin', env: 'env', default: 'default', unset: 'not set',
}

function statusTone(s?: string) {
  if (s === 'up') return 'text-aggressive'
  if (s === 'down') return 'text-defensive'
  return 'text-caution'
}

const KIND_HINT: Record<string, string> = {
  auth: 'key invalid or expired — rotate it below',
  quota: 'billing/quota exhausted — top up the provider account',
  rate_limit: 'rate limited — transient, or lower call volume',
  timeout: 'provider slow/unreachable — check provider status',
  network: 'connectivity/provider outage — check provider status',
  breaker_open: 'circuit tripped after repeated failures — fix the cause, then reset',
  disabled: 'admin disabled — no LLM calls are being made',
  unconfigured: 'no key or proxy configured anywhere',
  unknown: 'unclassified failure — see raw error',
}

export function AdminLlm() {
  const [st, setSt] = useState<LlmStatus | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [probeModel, setProbeModel] = useState('')
  const [edit, setEdit] = useState(false)
  const [form, setForm] = useState<Record<string, string>>({})

  const load = useCallback(async () => {
    try {
      const r = await fetch('/api/admin/llm/status', { cache: 'no-store' })
      if (!r.ok) { setErr(`status ${r.status}`); return }
      setSt(await r.json()); setErr(null)
    } catch { setErr('worker unreachable') }
  }, [])

  useEffect(() => { load() }, [load])

  async function act(key: string, path: string, body?: object) {
    setBusy(key); setMsg(null)
    try {
      const r = await fetch(`/api/admin/llm/${path}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body ?? {}),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok || j?.ok === false) {
        setMsg(pickError(j, r.status))
      } else if (path === 'probe') {
        setMsg(j.status === 'up'
          ? `probe ok — ${j.model} · ${j.latency_ms}ms`
          : `probe failed — ${j.error_kind ?? 'unknown'}`)
      }
      await load()
      return j
    } catch { setMsg('worker unreachable'); return null
    } finally { setBusy(null) }
  }

  const cfg = st?.config
  const lp = st?.last_probe

  async function save() {
    // Tri-state: only fields the admin touched are sent; keys left
    // blank are simply omitted (keep), the literal "clear" empties.
    const body: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(form)) {
      if (v === undefined) continue
      body[k] = v === 'clear' ? '' : v
    }
    body.enabled = form.enabled === 'false' ? false : true
    const j = await act('save', 'config', body)
    if (j?.ok) setEdit(false)
  }

  function openEdit() {
    setForm({
      model: cfg?.model ?? '',
      openai_api_key: '', anthropic_api_key: '',
      litellm_proxy_url: cfg?.sources?.litellm_proxy_url === 'db'
        ? cfg?.litellm_proxy_url ?? '' : '',
      litellm_master_key: '',
      notes: cfg?.notes ?? '',
      enabled: String(cfg?.enabled !== false),
    })
    setEdit(true)
  }

  const fld = (k: string, label: string, hint?: string,
               placeholder?: string) => (
    <label className="block">
      <span className="text-[11px] text-faint">{label}
        {hint && <span className="text-faint/70"> — {hint}</span>}
        {cfg?.sources?.[k] &&
          <span className="ml-1 text-accent/70">
            [{SRC[cfg.sources[k]] ?? cfg.sources[k]}]</span>}
      </span>
      <input
        value={form[k] ?? ''}
        onChange={(e) => setForm({ ...form, [k]: e.target.value })}
        placeholder={placeholder}
        autoComplete="off"
        className="mt-0.5 w-full rounded-md border border-hairline bg-canvas px-2 py-1 font-mono text-[11px] text-ink outline-none focus:border-accent"
      />
    </label>
  )

  return (
    <div className="pt-2">
      {err && <p className="py-2 text-sm text-defensive">{err}</p>}
      {!st && !err && <p className="py-2 text-sm text-muted">loading…</p>}

      {st && (
        <>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
            <span className={`font-semibold ${cfg?.enabled === false ? 'text-caution' : statusTone(lp?.status)}`}>
              {cfg?.enabled === false ? 'disabled' : (lp?.status ?? 'unprobed')}
            </span>
            <span className="text-ink">
              model <span className="font-mono text-[12px]">{cfg?.model ?? '—'}</span>
              <span className="ml-1 text-[11px] text-faint">[{SRC[cfg?.sources?.model ?? ''] ?? '—'}]</span>
            </span>
            <span className="text-muted">
              openai <span className="font-mono text-[11px]">{cfg?.openai_api_key ?? '—'}</span>
            </span>
            <span className="text-muted">
              anthropic <span className="font-mono text-[11px]">{cfg?.anthropic_api_key ?? '—'}</span>
            </span>
            {cfg?.litellm_proxy_url && (
              <span className="text-muted">
                proxy <span className="font-mono text-[11px]">{cfg.litellm_proxy_url}</span>
              </span>
            )}
            {st.breaker?.open && (
              <span className="rounded border border-defensive/50 px-1.5 py-0.5 text-[11px] text-defensive">
                circuit open
              </span>
            )}
          </div>

          {lp?.status && lp.status !== 'up' && (
            <p className="mt-2 text-[12px] text-caution">
              {KIND_HINT[lp.error_kind ?? 'unknown'] ?? lp.error_kind}
              {lp.error && <span className="block mt-0.5 font-mono text-[11px] text-faint">{lp.error}</span>}
            </p>
          )}
          {lp?.status === 'up' && lp.checked_at && (
            <p className="mt-2 text-[11px] text-faint">
              last probe {new Date(lp.checked_at * 1000).toLocaleString()} · {lp.latency_ms}ms
            </p>
          )}
          {cfg?.config_read_error && (
            <p className="mt-1 text-[11px] text-caution">
              config read error: {cfg.config_read_error} — env layer only
            </p>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            <input
              value={probeModel}
              onChange={(e) => setProbeModel(e.target.value)}
              placeholder={cfg?.model ?? 'model to probe'}
              className="w-44 rounded-md border border-hairline bg-canvas px-2 py-1 font-mono text-[11px] text-ink outline-none focus:border-accent"
            />
            <button
              onClick={() => act('probe', 'probe',
                probeModel ? { model: probeModel } : {})}
              disabled={busy === 'probe'}
              className="rounded-md border border-accent px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent/10 disabled:opacity-40"
            >{busy === 'probe' ? 'probing…' : 'test now'}</button>
            <button
              onClick={() => act('reset', 'breaker/reset')}
              disabled={busy === 'reset'}
              className="rounded-md border border-hairline px-2 py-1 text-[11px] text-muted hover:text-ink hover:border-faint disabled:opacity-40"
            >reset breaker</button>
            <button
              onClick={openEdit}
              className="rounded-md border border-hairline px-2 py-1 text-[11px] text-muted hover:text-ink hover:border-faint"
            >edit config</button>
            {msg && <span className="ml-2 text-[11px] text-muted">{msg}</span>}
          </div>

          {edit && (
            <div className="mt-4 grid gap-3 rounded-lg border border-hairline bg-canvas/50 p-3 md:grid-cols-2">
              {fld('model', 'model', 'e.g. gpt-4o-mini, claude-sonnet-4-5',
                   'leave blank for default')}
              {fld('openai_api_key', 'openai api key',
                   `saved: ${cfg?.openai_api_key ?? 'none'} · blank keeps`,
                   'sk-… or "clear"')}
              {fld('anthropic_api_key', 'anthropic api key',
                   `saved: ${cfg?.anthropic_api_key ?? 'none'} · blank keeps`,
                   'sk-ant-… or "clear"')}
              {fld('litellm_proxy_url', 'litellm proxy url',
                   'blank keeps · "clear" removes', 'https://…')}
              {fld('litellm_master_key', 'litellm master key',
                   `saved: ${cfg?.litellm_master_key ?? 'none'} · blank keeps`,
                   'sk-… or "clear"')}
              {fld('notes', 'notes', 'why this config — shows on the card')}
              <label className="flex items-center gap-2 md:col-span-2">
                <input
                  type="checkbox"
                  checked={form.enabled !== 'false'}
                  onChange={(e) => setForm({ ...form, enabled: String(e.target.checked) })}
                  className="accent-[var(--accent)]"
                />
                <span className="text-[12px] text-ink">
                  enabled — uncheck to gate every LLM call (kill-switch)
                </span>
              </label>
              <div className="flex gap-1.5 md:col-span-2">
                <button
                  onClick={save}
                  disabled={busy === 'save'}
                  className="rounded-md border border-accent px-3 py-1 text-[11px] font-medium text-accent hover:bg-accent/10 disabled:opacity-40"
                >{busy === 'save' ? 'saving…' : 'save config'}</button>
                <button
                  onClick={() => setEdit(false)}
                  className="rounded-md border border-hairline px-3 py-1 text-[11px] text-muted hover:text-ink"
                >cancel</button>
              </div>
            </div>
          )}

          {(st.recent_errors?.length ?? 0) > 0 && (
            <div className="mt-4">
              <span className="text-[11px] uppercase tracking-[0.15em] text-faint">
                recent call failures
              </span>
              <div className="mt-1 divide-y divide-hairline/50">
                {st.recent_errors.slice(0, 5).map((e, i) => (
                  <div key={i} className="flex items-baseline gap-3 py-1 text-[11px]">
                    <span className="text-faint whitespace-nowrap">
                      {e.occurred_at ? new Date(e.occurred_at).toLocaleString() : ''}
                    </span>
                    <span className="font-mono text-muted">{e.model}</span>
                    <span className="truncate text-defensive/90">{e.error}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
