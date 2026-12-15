'use client'

import { useEffect, useState } from 'react'
import { resError } from '@/lib/admin'

/** /admin/access — users, roles, and per-role permissions in one
    place; no DB edits needed. Reads + writes ride /api/admin/*
    (the admin-gated proxy → worker /api/v1/board/access/*).
    Surfaces edit applies to JWTs issued from now on — live sessions
    keep their stamped claims until re-login. */

type Catalog = {
  surfaces: Record<string, string>
  notifications: Record<string, string>
  alert_classes?: Record<string, string>
}
type AccessUser = {
  id: string; username?: string; email?: string
  first_name?: string; last_name?: string; role?: string
  alert_classes?: string[] | null
  is_active?: boolean; email_verified?: boolean
  last_login?: string | null
  verify_deadline?: string | null
  active_sessions?: number
  last_session?: {
    ip?: string | null; device?: string | null
    country?: string | null; city?: string | null; at?: string | null
  } | null
}
type SessionRow = {
  id: number; created_at?: string; last_seen_at?: string | null
  ip?: string | null; device_label?: string | null
  ip_country?: string | null; ip_city?: string | null
  revoked_at?: string | null
}
type AuditEvent = {
  event?: string; ip?: string | null; created_at?: string
  detail?: Record<string, unknown> | null
}
type FeaturedRow = { symbol: string; ord?: number; enabled?: boolean }
type AccessRole = {
  name: string; rank?: number; description?: string
  permissions?: { surfaces?: string[]; notifications?: Record<string, boolean>;
                  alert_classes?: string[] }
}

export function AccessAdmin() {
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [users, setUsers] = useState<AccessUser[]>([])
  const [roleNames, setRoleNames] = useState<string[]>([])
  const [roles, setRoles] = useState<AccessRole[]>([])
  const [err, setErr] = useState('')
  const [saved, setSaved] = useState('')
  const [openUser, setOpenUser] = useState<string | null>(null)
  const [activity, setActivity] = useState<{
    sessions: SessionRow[]; events: AuditEvent[]
  } | null>(null)
  const [featured, setFeatured] = useState<FeaturedRow[]>([])
  const [newSym, setNewSym] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)

  async function load() {
    try {
      const [c, u, r, f] = await Promise.all([
        fetch('/api/admin/access/catalog').then((x) => x.json()),
        fetch('/api/admin/access/users').then((x) => x.json()),
        fetch('/api/admin/access/roles').then((x) => x.json()),
        fetch('/api/admin/access/featured-symbols').then((x) => x.json()),
      ])
      setCatalog(c)
      setUsers(u?.users ?? [])
      setRoleNames(u?.roles ?? [])
      setRoles(r?.roles ?? [])
      setFeatured(f?.items ?? [])
    } catch {
      setErr('could not load access data')
    }
  }
  useEffect(() => { load().catch(() => {}) }, [])

  async function toggleActivity(u: AccessUser) {
    if (openUser === u.id) return setOpenUser(null)
    setOpenUser(u.id)
    setActivity(null)
    const res = await fetch(`/api/admin/access/users/${u.id}/activity`)
    setActivity(res.ok ? await res.json() : { sessions: [], events: [] })
  }

  async function revokeAll(u: AccessUser) {
    const res = await fetch(
      `/api/admin/access/users/${u.id}/sessions/revoke-all`,
      { method: 'POST' })
    if (!res.ok) return setErr(await resError(res))
    note(`signed out all sessions for ${u.email ?? u.username} — they can sign back in; use 'active' off to block`)
    setOpenUser(null)
    load().catch(() => {})
  }

  async function revokeOne(u: AccessUser, sid: number) {
    const res = await fetch(
      `/api/admin/access/users/${u.id}/sessions/${sid}/revoke`,
      { method: 'POST' })
    if (!res.ok) return setErr(await resError(res))
    const r2 = await fetch(`/api/admin/access/users/${u.id}/activity`)
    setActivity(r2.ok ? await r2.json() : { sessions: [], events: [] })
    load().catch(() => {})
  }

  async function saveFeatured() {
    const res = await fetch('/api/admin/access/featured-symbols', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        items: featured.map((f, i) => ({
          symbol: f.symbol, ord: i, enabled: f.enabled !== false,
        })),
      }),
    })
    if (!res.ok) return setErr(await resError(res))
    note('featured roster saved')
    load().catch(() => {})
  }

  function note(msg: string) {
    setSaved(msg)
    setTimeout(() => setSaved(''), 2500)
  }

  async function resendVerification(u: AccessUser) {
    const res = await fetch(
      `/api/admin/access/users/${u.id}/resend-verification`,
      { method: 'POST' })
    if (!res.ok) return setErr(await resError(res))
    const j = await res.json().catch(() => ({}))
    note(j?.sent === false
      ? `link for ${u.email} landed in the worker log — smtp not configured`
      : `verification resent to ${u.email}`)
  }

  async function deleteUser(u: AccessUser) {
    if (confirmDelete !== u.id) {
      setConfirmDelete(u.id)
      setTimeout(() => setConfirmDelete(null), 4000)
      return
    }
    setConfirmDelete(null)
    const res = await fetch(`/api/admin/access/users/${u.id}`,
      { method: 'DELETE' })
    if (!res.ok) return setErr(await resError(res))
    note(`deleted ${u.email}`)
    setOpenUser(null)
    load().catch(() => {})
  }

  async function patchUser(u: AccessUser, patch: Record<string, unknown>) {
    const res = await fetch(`/api/admin/access/users/${u.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    })
    if (!res.ok) return setErr(await resError(res))
    note(`saved ${u.email}`)
    load().catch(() => {})
  }

  async function putRole(r: AccessRole,
                         perms: AccessRole['permissions']) {
    const res = await fetch(`/api/admin/access/roles/${r.name}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(perms),
    })
    if (!res.ok) return setErr(await resError(res))
    note(`saved role ${r.name}`)
    load().catch(() => {})
  }

  const surfIds = Object.keys(catalog?.surfaces ?? {})
  const notifIds = Object.keys(catalog?.notifications ?? {})

  return (
    <div className="space-y-8">
      {err && (
        <p className="rounded-lg border border-defensive/40 bg-card px-4 py-2 text-xs text-defensive">
          {err}
        </p>
      )}
      {saved && (
        <p className="font-mono text-[11px] text-aggressive">{saved}</p>
      )}

      {/* users — role + active, no SQL */}
      <section>
        <div className="pb-2 text-[11px] uppercase tracking-[0.2em] text-faint">
          Users · {users.length}
        </div>
        <div className="divide-y divide-hairline/60 rounded-xl border border-hairline bg-card px-4">
          {users.map((u) => (
            <div key={u.id}
              className="grid grid-cols-12 items-center gap-3 py-2.5 text-sm">
              <div className="col-span-12 min-w-0 md:col-span-5">
                <div className="truncate font-medium text-ink">
                  {u.email ?? u.username}
                </div>
                <div className="truncate text-[11px] text-faint">
                  {[u.first_name, u.last_name].filter(Boolean).join(' ')
                    || u.username}
                  {u.email_verified ? ' · verified' : (
                    u.verify_deadline
                      ? ` · unverified — pauses ${new Date(u.verify_deadline).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}`
                      : ' · unverified')}
                  {u.last_login
                    ? ` · last login ${new Date(u.last_login).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}`
                    : ' · never logged in'}
                </div>
                {u.last_session && (
                  <div className="truncate pt-0.5 text-[11px] text-faint">
                    last sign-in {[u.last_session.device,
                      [u.last_session.city, u.last_session.country]
                        .filter(Boolean).join(', '),
                      u.last_session.ip].filter(Boolean).join(' · ')}
                    {(u.active_sessions ?? 0) > 0 &&
                      ` · ${u.active_sessions} live`}
                  </div>
                )}
              </div>
              <div className="col-span-6 md:col-span-3">
                <select
                  value={u.role ?? 'basic'}
                  title="role changes sign the user out — new permissions take effect on their next login"
                  onChange={(e) => patchUser(u, { role: e.target.value })}
                  className="w-full rounded-md border border-hairline bg-canvas px-2 py-1 text-xs text-ink"
                >
                  {roleNames.map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </select>
                {catalog?.alert_classes && (() => {
                  const ceiling =
                    roles.find((r) => r.name === u.role)
                      ?.permissions?.alert_classes ?? []
                  const explicit = u.alert_classes
                  // inheriting: show the role ceiling dimmed — the
                  // classes must be VISIBLE even before customizing
                  const shown = explicit ?? ceiling
                  return (
                    <div className="pt-1.5"
                      title="alert classes this seat receives. 'role default' = inherits the role ceiling; customize narrows it — an override can never exceed the role.">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        {Object.keys(catalog.alert_classes).map((c) => (
                          <label key={c}
                            className={`flex items-center gap-1 font-mono text-[9px] ${explicit == null ? 'text-faint' : 'cursor-pointer text-muted'}`}>
                            <input type="checkbox"
                              checked={shown.includes(c)}
                              disabled={explicit == null}
                              onChange={(e) => {
                                const cur = shown
                                const next = e.target.checked
                                  ? [...cur, c]
                                  : cur.filter((x) => x !== c)
                                patchUser(u, { alert_classes: next })
                              }}
                              className="accent-current" />
                            {c}
                          </label>
                        ))}
                        {explicit != null ? (
                          <button
                            onClick={() =>
                              patchUser(u, { alert_classes: null })}
                            className="font-mono text-[9px] text-faint hover:text-ink">
                            inherit
                          </button>
                        ) : (
                          <span className="font-mono text-[9px] text-faint">
                            role default ·{' '}
                            <button
                              onClick={() =>
                                patchUser(u, {
                                  alert_classes: [...ceiling],
                                })}
                              className="underline hover:text-ink">
                              customize
                            </button>
                          </span>
                        )}
                      </div>
                    </div>
                  )
                })()}
              </div>
              <div className="col-span-6 md:col-span-4 flex items-center gap-3">
                <label className="flex cursor-pointer items-center gap-2 text-xs text-muted"
                  title="off blocks new logins AND revokes every live session immediately">
                  <input
                    type="checkbox"
                    checked={!!u.is_active}
                    onChange={(e) =>
                      patchUser(u, { is_active: e.target.checked })}
                    className="accent-current"
                  />
                  active
                </label>
                <button onClick={() => toggleActivity(u)}
                  className="rounded border border-line/60 px-1.5 py-px font-mono text-[10px] text-muted hover:text-ink">
                  {openUser === u.id ? 'hide' : 'activity'}
                </button>
                {!u.email_verified && (
                  <button onClick={() => resendVerification(u)}
                    title="send the confirm-email link again"
                    className="rounded border border-line/60 px-1.5 py-px font-mono text-[10px] text-muted hover:text-ink">
                    resend
                  </button>
                )}
                {(u.active_sessions ?? 0) > 0 && (
                  <button onClick={() => revokeAll(u)}
                    title="sign out everywhere — every live token dies on its next request. They CAN sign back in: use 'active' off to block the account."
                    className="rounded border border-defensive/40 px-1.5 py-px font-mono text-[10px] text-defensive">
                    sign out all
                  </button>
                )}
                <button onClick={() => deleteUser(u)}
                  title={confirmDelete === u.id
                    ? 'click again to permanently delete'
                    : 'delete account — sessions + row removed'}
                  className="rounded border border-defensive/40 px-1.5 py-px font-mono text-[10px] text-defensive">
                  {confirmDelete === u.id ? 'confirm?' : 'delete'}
                </button>
              </div>
              {openUser === u.id && (
                <div className="col-span-12 rounded-lg border border-line/40 bg-canvas px-3 py-2.5">
                  <div className="text-[10px] uppercase tracking-wider text-faint">
                    sign-in activity{activity ? '' : ' — loading…'}
                  </div>
                  {(activity?.sessions.length ?? 0) > 0 && (
                    <table className="mt-1.5 w-full text-[11px]">
                      <tbody>
                        {activity!.sessions.map(s => (
                          <tr key={s.id} className="border-t border-line/30">
                            <td className="py-1 pr-2 font-mono text-muted whitespace-nowrap">
                              {s.created_at
                                ? new Date(s.created_at)
                                    .toLocaleString('en-US',
                                      { month: 'short', day: 'numeric',
                                        hour: 'numeric',
                                        minute: '2-digit' })
                                : '—'}
                            </td>
                            <td className="py-1 pr-2 text-muted">
                              {s.device_label ?? '—'}
                            </td>
                            <td className="py-1 pr-2 font-mono text-muted">
                              {s.ip ?? '—'}
                            </td>
                            <td className="py-1 pr-2 text-muted">
                              {[s.ip_city, s.ip_country]
                                .filter(Boolean).join(', ')}
                            </td>
                            <td className="py-1 pr-2 font-mono text-faint whitespace-nowrap">
                              {s.last_seen_at
                                ? `seen ${new Date(s.last_seen_at)
                                    .toLocaleString('en-US',
                                      { month: 'short', day: 'numeric',
                                        hour: 'numeric',
                                        minute: '2-digit' })}`
                                : ''}
                            </td>
                            <td className="py-1 text-right">
                              {s.revoked_at
                                ? <span className="font-mono text-[10px] text-defensive">revoked</span>
                                : <button
                                    onClick={() => revokeOne(u, s.id)}
                                    className="rounded border border-defensive/40 px-1.5 py-px font-mono text-[10px] text-defensive">
                                    revoke
                                  </button>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                  {activity && activity.sessions.length === 0 && (
                    <div className="pt-1 text-[11px] text-faint">
                      no journaled sessions yet — rows appear from the
                      user's next sign-in.
                    </div>
                  )}
                  {(activity?.events.length ?? 0) > 0 && (
                    <div className="mt-2 border-t border-line/30 pt-1.5">
                      <div className="text-[10px] uppercase tracking-wider text-faint">
                        auth events
                      </div>
                      <div className="pt-1 space-y-0.5">
                        {activity!.events.slice(0, 12).map((e, i) => (
                          <div key={i}
                            className="flex gap-2 font-mono text-[10px]">
                            <span className={
                              e.event === 'login' ? 'text-aggressive'
                              : /fail|deny|revoke|disable/i.test(e.event ?? '')
                                ? 'text-defensive' : 'text-muted'}>
                              {e.event}
                            </span>
                            <span className="text-faint">
                              {e.ip ?? ''}
                            </span>
                            <span className="ml-auto text-faint">
                              {e.created_at
                                ? new Date(e.created_at)
                                    .toLocaleString('en-US',
                                      { month: 'short', day: 'numeric',
                                        hour: 'numeric',
                                        minute: '2-digit' })
                                : ''}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
          {users.length === 0 && (
            <p className="py-4 text-sm text-muted">No users found.</p>
          )}
        </div>
      </section>

      {/* featured roster — the symbols the public landing + /explore
          show. Order is display order; disabling hides without
          deleting. Edits are live immediately (no deploy). */}
      <section>
        <div className="pb-2 text-[11px] uppercase tracking-[0.2em] text-faint">
          Featured companies · public roster
        </div>
        <div className="rounded-xl border border-hairline bg-card px-4 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {featured.map((f, i) => (
              <span key={f.symbol}
                className={`flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[11px] ${
                  f.enabled === false
                    ? 'border-hairline text-faint'
                    : 'border-line/60 text-ink'}`}>
                <button onClick={() => setFeatured(featured.map(x =>
                    x.symbol === f.symbol
                      ? { ...x, enabled: x.enabled === false }
                      : x))}
                  title={f.enabled === false ? 'hidden — click to enable' : 'visible — click to hide'}
                  className={f.enabled === false
                    ? 'text-faint' : 'text-aggressive'}>
                  {f.enabled === false ? '○' : '●'}
                </button>
                {f.symbol}
                {i > 0 && (
                  <button onClick={() => {
                      const n = [...featured]
                      ;[n[i - 1], n[i]] = [n[i], n[i - 1]]
                      setFeatured(n)
                    }} title="move earlier"
                    className="text-faint hover:text-ink">←</button>
                )}
                {i < featured.length - 1 && (
                  <button onClick={() => {
                      const n = [...featured]
                      ;[n[i], n[i + 1]] = [n[i + 1], n[i]]
                      setFeatured(n)
                    }} title="move later"
                    className="text-faint hover:text-ink">→</button>
                )}
                <button onClick={() => setFeatured(featured.filter(x =>
                    x.symbol !== f.symbol))}
                  title="remove from roster"
                  className="text-faint hover:text-defensive">
                  ×
                </button>
              </span>
            ))}
            <input
              value={newSym}
              onChange={e => setNewSym(e.target.value.toUpperCase())}
              onKeyDown={e => {
                if (e.key === 'Enter' && newSym.trim()) {
                  setFeatured([...featured,
                    { symbol: newSym.trim(), enabled: true }])
                  setNewSym('')
                }
              }}
              placeholder="+ add symbol"
              className="w-28 rounded border border-line/60 bg-transparent px-1.5 py-0.5 font-mono text-[11px] text-ink placeholder:text-faint focus:outline-none"
            />
            <button onClick={saveFeatured}
              className="ml-auto rounded-md bg-accent px-2.5 py-1 text-[11px] font-medium text-white">
              save roster
            </button>
          </div>
          <p className="pt-2 text-[10px] text-faint">
            order = display order on the landing strip and /explore —
            a symbol needs journaled health rows to render a score.
          </p>
        </div>
      </section>

      {/* roles — surfaces + notifications per role */}
      <section>
        <div className="pb-2 text-[11px] uppercase tracking-[0.2em] text-faint">
          Roles · surfaces &amp; notifications
        </div>
        <div className="space-y-3">
          {roles.map((r) => {
            const perms = r.permissions ?? {}
            const surfs = new Set(perms.surfaces ?? [])
            const all = surfs.has('*')
            const notifs = perms.notifications ?? {}
            return (
              <div key={r.name}
                className="rounded-xl border border-hairline bg-card px-4 py-3">
                <div className="flex items-baseline justify-between">
                  <span className="text-sm font-semibold text-ink">
                    {r.name}
                    <span className="ml-2 font-mono text-[10px] text-faint">
                      rank {r.rank}
                    </span>
                  </span>
                  <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-muted">
                    <input
                      type="checkbox"
                      checked={all}
                      onChange={(e) => putRole(r, {
                        ...perms,
                        surfaces: e.target.checked ? ['*'] : [],
                      })}
                      className="accent-current"
                    />
                    unrestricted
                  </label>
                </div>
                {r.description && (
                  <p className="pt-0.5 text-[11px] text-faint">
                    {r.description}
                  </p>
                )}
                {!all && (
                  <div className="pt-2 grid grid-cols-2 gap-x-4 gap-y-1 md:grid-cols-4">
                    {surfIds.map((sid) => (
                      <label key={sid}
                        className="flex cursor-pointer items-center gap-1.5 text-[11px] text-muted">
                        <input
                          type="checkbox"
                          checked={surfs.has(sid)}
                          onChange={(e) => {
                            const next = new Set(surfs)
                            if (e.target.checked) next.add(sid)
                            else next.delete(sid)
                            next.delete('*')
                            putRole(r, {
                              ...perms,
                              surfaces: [...next],
                            })
                          }}
                          className="accent-current"
                        />
                        {catalog?.surfaces?.[sid] ?? sid}
                      </label>
                    ))}
                  </div>
                )}
                <div className="pt-2 flex flex-wrap gap-x-4 gap-y-1 border-t border-hairline/60 mt-2">
                  <span className="text-[10px] uppercase tracking-wider text-faint pt-0.5">
                    notify
                  </span>
                  {notifIds.map((nid) => (
                    <label key={nid}
                      className="flex cursor-pointer items-center gap-1.5 text-[11px] text-muted">
                      <input
                        type="checkbox"
                        checked={!!notifs[nid]}
                        onChange={(e) => putRole(r, {
                          ...perms,
                          notifications: {
                            ...notifs, [nid]: e.target.checked,
                          },
                        })}
                        className="accent-current"
                      />
                      {catalog?.notifications?.[nid] ?? nid}
                    </label>
                  ))}
                </div>
              </div>
            )
          })}
        </div>
        <p className="pt-3 text-[11px] text-faint">
          Surface changes apply to sessions issued from now on — users
          see them after their next sign-in.
        </p>
      </section>
    </div>
  )
}
