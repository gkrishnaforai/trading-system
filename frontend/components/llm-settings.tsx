'use client'

import { useEffect, useState } from 'react'
import { pickError } from '@/lib/errors'

interface CatalogModel {
  id: string
  label: string
  provider: string
  vision: boolean
}

interface Prefs {
  mode: 'platform' | 'byok'
  model: string | null
  provider: string | null
  base_url: string | null
  key_hint: string | null
  has_key: boolean
  enabled: boolean
  last_used_at: string | null
}

interface PrefsResponse {
  prefs: Prefs
  catalog: CatalogModel[]
  providers: string[]
  platform_providers: string[]
}

const input =
  'w-full rounded-md border border-edge bg-surface px-3 py-2 ' +
  'text-[13px] text-ink outline-none placeholder:text-faint ' +
  'focus:border-accent'

/** Model choice + BYOK — one row per user on the worker, edited here.
    platform mode (model pick rides our keys) is admin-only — the
    worker coerces non-admin saves to byok, and non-admin agents
    can't run at all without a stored key. */
export function LlmSettings({ isAdmin }: { isAdmin: boolean }) {
  const [data, setData] = useState<PrefsResponse | null>(null)
  const [loadErr, setLoadErr] = useState('')
  const [mode, setMode] = useState<'platform' | 'byok'>('platform')
  const [model, setModel] = useState('')
  const [provider, setProvider] = useState('openai')
  const [apiKey, setApiKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(
    null)

  useEffect(() => {
    fetch('/api/llm-prefs', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d: PrefsResponse) => {
        setData(d)
        setMode(isAdmin ? d.prefs.mode : 'byok')
        setModel(d.prefs.model ?? '')
        setProvider(d.prefs.provider ?? 'openai')
        setBaseUrl(d.prefs.base_url ?? '')
      })
      .catch((e) => setLoadErr(`couldn't load prefs (${e})`))
  }, [isAdmin])

  async function save() {
    setSaving(true)
    setMsg(null)
    try {
      const r = await fetch('/api/llm-prefs', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode,
          model: model || null,
          provider: mode === 'byok' ? provider : null,
          api_key: apiKey || undefined,
          base_url: baseUrl || null,
          enabled: true,
        }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) {
        setMsg({ ok: false, text: pickError(j, r.status) })
      } else {
        setMsg({ ok: true, text: 'saved — your next read uses this' })
        setData((d) => (d ? { ...d, prefs: j.prefs } : d))
        setApiKey('')
      }
    } catch (e) {
      setMsg({ ok: false, text: String(e) })
    } finally {
      setSaving(false)
    }
  }

  async function wipe() {
    if (!confirm('Remove your model prefs + stored key?')) return
    setSaving(true)
    try {
      await fetch('/api/llm-prefs', { method: 'DELETE' })
      setData((d) => (d
        ? { ...d, prefs: { ...d.prefs, mode: 'platform', model: null,
                           provider: null, base_url: null,
                           key_hint: null, has_key: false } }
        : d))
      setMode('platform')
      setModel('')
      setBaseUrl('')
      setMsg({ ok: true, text: 'cleared — back to platform defaults' })
    } finally {
      setSaving(false)
    }
  }

  if (loadErr) {
    return <p className="text-[13px] text-red">{loadErr}</p>
  }
  if (!data) {
    return <p className="text-[13px] text-faint">loading…</p>
  }

  const platformSet = new Set(data.platform_providers)
  const needsByokKey = mode === 'byok' && !apiKey && !data.prefs.has_key

  return (
    <div className="space-y-8">
      {/* ── mode (admins only — users always BYOK) ─────────────── */}
      {isAdmin ? (
        <div className="grid grid-cols-2 gap-3">
          {(['platform', 'byok'] as const).map((m) => (
            <button key={m} type="button" onClick={() => setMode(m)}
              className={`rounded-lg border px-4 py-3 text-left transition-colors ${
                mode === m
                  ? 'border-accent bg-accent/5'
                  : 'border-edge hover:border-faint'}`}>
              <div className="text-[13px] font-medium text-ink">
                {m === 'platform' ? 'Platform models' : 'Bring your own key'}
              </div>
              <div className="pt-1 text-[11.5px] leading-snug text-muted">
                {m === 'platform'
                  ? 'Use our provider accounts — pick any model below'
                  : 'Your provider key bills the spend to you'}
              </div>
            </button>
          ))}
        </div>
      ) : (
        <div className="rounded-lg border border-accent/40 bg-accent/5 px-4 py-3">
          <div className="text-[13px] font-medium text-ink">Bring your own key</div>
          <div className="pt-1 text-[11.5px] leading-snug text-muted">
            Your runs and reads bill to your provider account — pick
            any model below, it calls through your key.
          </div>
        </div>
      )}

      {/* ── model picker ─────────────────────────────────────── */}
      <div>
        <div className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-faint">
          Model
        </div>
        <div className="flex flex-wrap gap-2 pt-3">
          {data.catalog.map((m) => {
            const usable =
              mode === 'byok' || platformSet.has(m.provider)
            return (
              <button key={m.id} type="button" disabled={!usable}
                onClick={() => setModel(m.id)}
                title={usable
                  ? m.id
                  : `no platform ${m.provider} key — use BYOK`}
                className={`rounded-full border px-3.5 py-1.5 text-[12px] transition-colors ${
                  model === m.id
                    ? 'border-accent bg-accent/10 text-ink'
                    : usable
                      ? 'border-edge text-muted hover:border-faint hover:text-ink'
                      : 'cursor-not-allowed border-edge/50 text-faint/50'}`}>
                {m.label}
                {m.vision && (
                  <span className="pl-1.5 text-faint">· vision</span>)}
              </button>
            )
          })}
        </div>
        <p className="pt-2 text-[11.5px] text-faint">
          {model
            ? `active: ${model}`
            : 'no pick — the platform default (or admin override) applies'}
          {mode === 'platform' &&
            ' · greyed = no platform key for that provider'}
        </p>
      </div>

      {/* ── BYOK fields ──────────────────────────────────────── */}
      {mode === 'byok' && (
        <div className="space-y-4 rounded-lg border border-edge p-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-faint">
                Provider
              </span>
              <select value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className={`mt-1.5 ${input}`}>
                {data.providers.map((p) => (
                  <option key={p} value={p}>{p}</option>))}
              </select>
            </label>
            <label className="block">
              <span className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-faint">
                API key {data.prefs.has_key &&
                  `(stored ${data.prefs.key_hint})`}
              </span>
              <input type="password" value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={data.prefs.has_key
                  ? 'leave blank to keep stored key'
                  : 'sk-…'}
                autoComplete="off"
                className={`mt-1.5 ${input}`} />
            </label>
          </div>
          <label className="block">
            <span className="font-mono text-[10.5px] uppercase tracking-[0.16em] text-faint">
              Base URL <span className="normal-case">(optional — proxies/self-hosted)</span>
            </span>
            <input value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.openai.com/v1"
              className={`mt-1.5 ${input}`} />
          </label>
          <p className="text-[11.5px] leading-snug text-faint">
            Your key is stored server-side and only ever passed to the
            provider you picked — the last 4 characters are the only
            part the UI ever sees.
            {data.prefs.last_used_at &&
              ` Last used ${new Date(data.prefs.last_used_at)
                .toLocaleString()}.`}
          </p>
        </div>
      )}

      {/* ── actions ──────────────────────────────────────────── */}
      <div className="flex items-center gap-3">
        <button type="button" onClick={save}
          disabled={saving || needsByokKey}
          className="rounded-md bg-accent px-4 py-2 text-[13px] font-medium text-white transition-opacity disabled:opacity-40">
          {saving ? 'saving…' : 'save settings'}
        </button>
        {data.prefs.has_key || data.prefs.model ? (
          <button type="button" onClick={wipe} disabled={saving}
            className="text-[12.5px] text-faint transition-colors hover:text-red disabled:opacity-40">
            clear all
          </button>
        ) : null}
        {msg && (
          <span className={`text-[12.5px] ${msg.ok ? 'text-green' : 'text-red'}`}>
            {msg.text}
          </span>
        )}
      </div>
    </div>
  )
}
