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
}
type AccessUser = {
  id: string; username?: string; email?: string
  first_name?: string; last_name?: string; role?: string
  is_active?: boolean; email_verified?: boolean
  last_login?: string | null
}
type AccessRole = {
  name: string; rank?: number; description?: string
  permissions?: { surfaces?: string[]; notifications?: Record<string, boolean> }
}

export function AccessAdmin() {
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [users, setUsers] = useState<AccessUser[]>([])
  const [roleNames, setRoleNames] = useState<string[]>([])
  const [roles, setRoles] = useState<AccessRole[]>([])
  const [err, setErr] = useState('')
  const [saved, setSaved] = useState('')

  async function load() {
    try {
      const [c, u, r] = await Promise.all([
        fetch('/api/admin/access/catalog').then((x) => x.json()),
        fetch('/api/admin/access/users').then((x) => x.json()),
        fetch('/api/admin/access/roles').then((x) => x.json()),
      ])
      setCatalog(c)
      setUsers(u?.users ?? [])
      setRoleNames(u?.roles ?? [])
      setRoles(r?.roles ?? [])
    } catch {
      setErr('could not load access data')
    }
  }
  useEffect(() => { load().catch(() => {}) }, [])

  function note(msg: string) {
    setSaved(msg)
    setTimeout(() => setSaved(''), 2500)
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
                  {u.email_verified ? ' · verified' : ' · unverified'}
                  {u.last_login
                    ? ` · last login ${new Date(u.last_login).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}`
                    : ' · never logged in'}
                </div>
              </div>
              <div className="col-span-6 md:col-span-3">
                <select
                  value={u.role ?? 'basic'}
                  onChange={(e) => patchUser(u, { role: e.target.value })}
                  className="w-full rounded-md border border-hairline bg-canvas px-2 py-1 text-xs text-ink"
                >
                  {roleNames.map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </select>
              </div>
              <div className="col-span-6 md:col-span-4 flex items-center gap-2">
                <label className="flex cursor-pointer items-center gap-2 text-xs text-muted">
                  <input
                    type="checkbox"
                    checked={!!u.is_active}
                    onChange={(e) =>
                      patchUser(u, { is_active: e.target.checked })}
                    className="accent-current"
                  />
                  active
                </label>
              </div>
            </div>
          ))}
          {users.length === 0 && (
            <p className="py-4 text-sm text-muted">No users found.</p>
          )}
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
