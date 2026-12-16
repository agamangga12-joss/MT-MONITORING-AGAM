import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Truck, LogIn, Plus, Pencil, Trash2, X, Search, Wrench, CheckCircle2, AlertTriangle, ChevronDown, UserCog } from 'lucide-react'

export type User = { id: string, username: string, name: string, role: string, role_label: string, active: boolean, created_at?: string, pages?: string[] }
type Request = <T = any>(path: string, method?: string, body?: unknown) => Promise<T>
type Repair = { id: string, plate: string, description: string, est_return: string, started_at: string, created_by: string, finished_at: string | null, finished_by: string | null, overdue: boolean }

export const ROLE_OPTIONS = [
  { value: 'admin', label: 'Admin', hint: 'Akses penuh, termasuk Kelola Akun' },
  { value: 'dispatcher', label: 'Dispatcher', hint: 'User: memantau operasi' },
  { value: 'rtso', label: 'RTSO', hint: 'User: memantau operasi' },
  { value: 'mekanik', label: 'Mekanik', hint: 'User: mengelola Daftar MT Rusak' },
]
export const canManageRepairs = (user: User) => user.role === 'admin' || user.role === 'mekanik'

const dateTime = (v?: string | null) => v ? new Intl.DateTimeFormat('id-ID', { timeZone: 'Asia/Jakarta', dateStyle: 'medium', timeStyle: 'short' }).format(new Date(v)) + ' WIB' : '-'

/* ---------- Login ---------- */
export function LoginPage({ onLoggedIn }: { onLoggedIn: (user: User) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      const res = await fetch('/api/v1/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.message || 'Login gagal. Coba lagi.')
      onLoggedIn(data.user)
    } catch (err) { setError((err as Error).message); setPassword('') }
    finally { setBusy(false) }
  }
  return <main className="login-page">
    <form className="login-card" onSubmit={submit} aria-labelledby="login-title">
      <div className="brand-icon"><Truck size={23} /></div>
      <h1 id="login-title">Masuk ke MT Monitoring</h1>
      <p>Gunakan akun yang diberikan oleh admin.</p>
      {error && <div className="alert error" role="alert"><AlertTriangle size={18} /><span>{error}</span></div>}
      <label className="field">Username
        <input autoFocus required autoComplete="username" autoCapitalize="none" spellCheck={false} value={username} onChange={e => setUsername(e.target.value)} />
      </label>
      <label className="field">Password
        <input required type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} />
      </label>
      <button className="primary login-submit" disabled={busy || !username || !password}><LogIn size={16} />{busy ? 'Memeriksa…' : 'Masuk'}</button>
    </form>
  </main>
}

/* ---------- Searchable dropdown ---------- */
export function SearchSelect({ options, value, onChange, placeholder, label }: { options: string[], value: string, onChange: (v: string) => void, placeholder?: string, label: string }) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [index, setIndex] = useState(0)
  const root = useRef<HTMLDivElement>(null)
  const norm = (s: string) => s.toUpperCase().replace(/[^A-Z0-9]/g, '')
  const shown = useMemo(() => options.filter(o => norm(o).includes(norm(text))), [options, text])
  useEffect(() => {
    const close = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', close); return () => document.removeEventListener('pointerdown', close)
  }, [])
  const pick = (v: string) => { onChange(v); setText(''); setOpen(false) }
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setIndex(i => Math.min(i + 1, shown.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setIndex(i => Math.max(i - 1, 0)) }
    else if (e.key === 'Enter' && open) { e.preventDefault(); if (shown[index]) pick(shown[index]) }
    else if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false) }
  }
  return <div className="combo" ref={root}>
    <div className="combo-input">
      <input role="combobox" aria-expanded={open} aria-controls="combo-list" aria-autocomplete="list" aria-label={label}
        placeholder={value || placeholder} value={open ? text : value} autoComplete="off" spellCheck={false}
        onFocus={() => { setOpen(true); setText(''); setIndex(0) }} onClick={() => setOpen(true)}
        onChange={e => { setText(e.target.value); setOpen(true); setIndex(0) }} onKeyDown={onKey} />
      <ChevronDown size={15} aria-hidden />
    </div>
    {open && <ul id="combo-list" role="listbox" className="combo-list">
      {shown.length === 0 && <li className="combo-empty">Tidak ada MT yang cocok di Master MT</li>}
      {shown.map((o, i) => <li key={o} role="option" aria-selected={o === value} className={(i === index ? 'hover ' : '') + (o === value ? 'selected' : '')}
        onPointerDown={e => { e.preventDefault(); pick(o) }} onMouseEnter={() => setIndex(i)}>{o}</li>)}
    </ul>}
    {/* keeps native form validation working: a plate must be chosen */}
    <input className="combo-required" tabIndex={-1} aria-hidden required value={value} onChange={() => { }} />
  </div>
}

/* ---------- Daftar MT Rusak ---------- */
export function RepairPage({ request, user, master, busy, onAction, onNotify, onChanged }: {
  request: Request, user: User, master: { plate: string, active: boolean }[], busy: boolean,
  onAction: (fn: () => Promise<void>) => Promise<void>, onNotify: (s: string) => void, onChanged: () => Promise<void> | void
}) {
  const [tab, setTab] = useState<'open' | 'history'>('open')
  const [open, setOpen] = useState<Repair[]>([])
  const [history, setHistory] = useState<Repair[]>([])
  const [query, setQuery] = useState('')
  const [modal, setModal] = useState(false)
  const [form, setForm] = useState({ plate: '', description: '', est_return: '' })
  const [formError, setFormError] = useState('')
  const editable = canManageRepairs(user)
  async function refresh() { const [a, b] = await Promise.all([request('/repairs'), request('/repairs/history')]); setOpen(a); setHistory(b) }
  useEffect(() => { onAction(refresh) }, [])
  const plates = useMemo(() => master.filter(m => m.active && !open.some(r => r.plate === m.plate)).map(m => m.plate), [master, open])
  const list = (tab === 'open' ? open : history).filter(r => [r.plate, r.description, r.created_by, r.finished_by || ''].join(' ').toLowerCase().includes(query.toLowerCase()))
  async function save(e: React.FormEvent) {
    e.preventDefault(); setFormError('')
    try {
      await request('/repairs', 'POST', form)
      setModal(false); setForm({ plate: '', description: '', est_return: '' })
      await refresh(); await onChanged(); onNotify('MT ditambahkan ke Daftar MT Rusak. Status di Monitoring: Maintenance.')
    } catch (err) { setFormError((err as Error).message) }
  }
  function finish(r: Repair) {
    if (!confirm(`Tandai perbaikan ${r.plate} selesai? MT akan dikeluarkan dari daftar ini, masuk ke riwayat, dan statusnya kembali normal di Monitoring.`)) return
    onAction(async () => { await request(`/repairs/${r.id}/finish`, 'POST'); await refresh(); await onChanged(); onNotify(`Perbaikan ${r.plate} selesai dan tercatat di riwayat.`) })
  }
  return <>
    <section className="panel">
      <div className="panel-toolbar">
        <h2>{tab === 'open' ? 'MT dalam perbaikan' : 'Riwayat perbaikan'} <span className="count-chip">{(tab === 'open' ? open : history).length}</span></h2>
        <div className="toolbar-actions">
          <div className="search"><Search size={15} /><input placeholder="Cari no. polisi, kerusakan…" aria-label="Cari MT rusak" value={query} onChange={e => setQuery(e.target.value)} /></div>
          {editable && tab === 'open' && <button className="primary" onClick={() => { setFormError(''); setModal(true) }}><Plus size={17} />Tambah MT Rusak</button>}
        </div>
      </div>
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'open'} className={tab === 'open' ? 'active' : ''} onClick={() => setTab('open')}>Dalam Perbaikan ({open.length})</button>
        <button role="tab" aria-selected={tab === 'history'} className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>Riwayat Perbaikan ({history.length})</button>
      </div>
      <div className="table-scroll"><table>
        <thead><tr><th>No. Polisi</th><th>Deskripsi Kerusakan</th><th>Masuk Perbaikan</th><th>Est. Kembali Operasi</th>{tab === 'history' ? <><th>Selesai</th><th>Diselesaikan oleh</th></> : <><th>Dicatat oleh</th>{editable && <th>Aksi</th>}</>}</tr></thead>
        <tbody>{list.map(r => <tr key={r.id}>
          <td><strong>{r.plate}</strong></td>
          <td className="wrap">{r.description}</td>
          <td>{dateTime(r.started_at)}</td>
          <td>{dateTime(r.est_return)}{tab === 'open' && r.overdue && <span className="badge red overdue"><i />Terlambat</span>}</td>
          {tab === 'history' ? <><td>{dateTime(r.finished_at)}</td><td>{r.finished_by}</td></> : <><td>{r.created_by}</td>
            {editable && <td><button className="finish-button" disabled={busy} onClick={() => finish(r)}><CheckCircle2 size={15} />SELESAI PERBAIKAN</button></td>}</>}
        </tr>)}</tbody>
      </table>
        {list.length === 0 && <div className="empty"><Wrench size={32} /><h3>{query ? 'Tidak ada hasil' : tab === 'open' ? 'Tidak ada MT dalam perbaikan' : 'Belum ada riwayat perbaikan'}</h3>
          <p>{query ? 'Coba kata kunci lain.' : tab === 'open' ? (editable ? 'Tambahkan MT yang rusak agar statusnya menjadi Maintenance di Monitoring.' : 'Semua MT beroperasi normal.') : 'MT yang selesai diperbaiki akan tercatat di sini.'}</p></div>}
      </div>
    </section>
    {modal && <div className="modal-backdrop" onKeyDown={e => { if (e.key === 'Escape') setModal(false) }}>
      <section className="modal" role="dialog" aria-modal="true" aria-label="Tambah MT Rusak">
        <div className="modal-title"><h2>Tambah MT Rusak</h2><button onClick={() => setModal(false)} aria-label="Tutup"><X size={18} /></button></div>
        <form onSubmit={save}>
          {formError && <div className="alert error" role="alert"><AlertTriangle size={18} /><span>{formError}</span></div>}
          <label className="field">No. Polisi
            <SearchSelect label="No. Polisi" options={plates} value={form.plate} placeholder="Pilih atau cari no. polisi" onChange={v => setForm({ ...form, plate: v })} />
          </label>
          <label className="field">Deskripsi Kerusakan
            <textarea required maxLength={500} rows={3} value={form.description} placeholder="Contoh: Rem blong, ganti kampas" onChange={e => setForm({ ...form, description: e.target.value })} />
          </label>
          <label className="field">Est. Kembali Operasi (WIB)
            <input required type="datetime-local" value={form.est_return} onChange={e => setForm({ ...form, est_return: e.target.value })} />
          </label>
          <div className="modal-actions"><button type="button" onClick={() => setModal(false)}>Batal</button><button className="primary" disabled={busy}>Simpan</button></div>
        </form>
      </section>
    </div>}
  </>
}

/* ---------- Kelola Akun (admin) ---------- */
type Draft = { id?: string, username: string, name: string, password: string, role: string, active: boolean }
const emptyDraft: Draft = { username: '', name: '', password: '', role: 'dispatcher', active: true }

export function AccountManager({ request, me, busy, onAction, onNotify }: {
  request: Request, me: User, busy: boolean, onAction: (fn: () => Promise<void>) => Promise<void>, onNotify: (s: string) => void
}) {
  const [users, setUsers] = useState<User[]>([])
  const [draft, setDraft] = useState<Draft | null>(null)
  const [formError, setFormError] = useState('')
  const [query, setQuery] = useState('')
  const [tab, setTab] = useState<'accounts' | 'access'>('accounts')
  async function refresh() { setUsers(await request('/users')) }
  useEffect(() => { onAction(refresh) }, [])
  const shown = users.filter(u => [u.username, u.name, u.role_label].join(' ').toLowerCase().includes(query.toLowerCase()))
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!draft) return; setFormError('')
    try {
      if (draft.id) await request('/users/' + draft.id, 'PATCH', { name: draft.name, role: draft.role, active: draft.active, ...(draft.password ? { password: draft.password } : {}) })
      else await request('/users', 'POST', { username: draft.username, name: draft.name, password: draft.password, role: draft.role, active: draft.active })
      setDraft(null); await refresh(); onNotify(draft.id ? 'Akun diperbarui.' : 'Akun dibuat.')
    } catch (err) { setFormError((err as Error).message) }
  }
  function remove(u: User) {
    if (!confirm(`Hapus akun "${u.username}"? Akun tidak bisa login lagi dan tindakan ini tidak dapat dibatalkan.`)) return
    onAction(async () => { await request('/users/' + u.id, 'DELETE'); await refresh(); onNotify(`Akun ${u.username} dihapus.`) })
  }
  return <>
    <div className="tabs" role="tablist">
      <button role="tab" aria-selected={tab === 'accounts'} className={tab === 'accounts' ? 'active' : ''} onClick={() => setTab('accounts')}>Akun</button>
      <button role="tab" aria-selected={tab === 'access'} className={tab === 'access' ? 'active' : ''} onClick={() => setTab('access')}>Akses Halaman per Peran</button>
    </div>
    {tab === 'access' && <RoleAccessPanel request={request} busy={busy} onAction={onAction} onNotify={onNotify} />}
    {tab === 'accounts' && <section className="panel">
      <div className="panel-toolbar">
        <h2>Akun terdaftar <span className="count-chip">{users.length}</span></h2>
        <div className="toolbar-actions">
          <div className="search"><Search size={15} /><input placeholder="Cari username atau nama…" aria-label="Cari akun" value={query} onChange={e => setQuery(e.target.value)} /></div>
          <button className="primary" onClick={() => { setFormError(''); setDraft({ ...emptyDraft }) }}><Plus size={17} />Tambah Akun</button>
        </div>
      </div>
      <div className="table-scroll"><table>
        <thead><tr><th>Username</th><th>Nama</th><th>Peran</th><th>Status</th><th>Aksi</th></tr></thead>
        <tbody>{shown.map(u => <tr key={u.id}>
          <td><strong>{u.username}</strong>{u.id === me.id && <span className="badge neutral you"><i />Anda</span>}</td>
          <td>{u.name || '-'}</td>
          <td><span className={'badge ' + (u.role === 'admin' ? 'green' : 'neutral')}><i />{u.role_label}</span></td>
          <td>{u.active ? 'Aktif' : 'Nonaktif'}</td>
          <td><button className="icon-button" aria-label={'Edit ' + u.username} onClick={() => { setFormError(''); setDraft({ id: u.id, username: u.username, name: u.name, password: '', role: u.role, active: u.active }) }}><Pencil size={15} /></button>
            <button className="icon-button danger" disabled={busy || u.id === me.id} title={u.id === me.id ? 'Tidak dapat menghapus akun sendiri' : 'Hapus ' + u.username} aria-label={'Hapus ' + u.username} onClick={() => remove(u)}><Trash2 size={15} /></button></td>
        </tr>)}</tbody>
      </table>
        {shown.length === 0 && <div className="empty compact"><UserCog size={28} /><p>Tidak ada akun yang cocok.</p></div>}
      </div>
    </section>}
    {draft && <div className="modal-backdrop" onKeyDown={e => { if (e.key === 'Escape') setDraft(null) }}>
      <section className="modal" role="dialog" aria-modal="true" aria-label={draft.id ? 'Edit akun' : 'Tambah akun'}>
        <div className="modal-title"><h2>{draft.id ? 'Edit akun ' + draft.username : 'Tambah akun'}</h2><button onClick={() => setDraft(null)} aria-label="Tutup"><X size={18} /></button></div>
        <form onSubmit={save}>
          {formError && <div className="alert error" role="alert"><AlertTriangle size={18} /><span>{formError}</span></div>}
          {!draft.id && <label className="field">Username<input required autoFocus autoComplete="off" autoCapitalize="none" spellCheck={false} minLength={3} maxLength={50} value={draft.username} onChange={e => setDraft({ ...draft, username: e.target.value })} /></label>}
          <label className="field">Nama<input maxLength={100} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
          <label className="field">{draft.id ? 'Password baru (kosongkan bila tidak diubah)' : 'Password'}
            <input type="password" autoComplete="new-password" required={!draft.id} minLength={6} maxLength={128} value={draft.password} onChange={e => setDraft({ ...draft, password: e.target.value })} /></label>
          <label className="field">Peran
            <select value={draft.role} disabled={draft.id === me.id} onChange={e => setDraft({ ...draft, role: e.target.value })}>
              {ROLE_OPTIONS.map(r => <option key={r.value} value={r.value}>{r.label} · {r.hint}</option>)}
            </select></label>
          <label className="check"><input type="checkbox" checked={draft.active} disabled={draft.id === me.id} onChange={e => setDraft({ ...draft, active: e.target.checked })} />Akun aktif (dapat login)</label>
          <div className="modal-actions"><button type="button" onClick={() => setDraft(null)}>Batal</button><button className="primary" disabled={busy}>Simpan</button></div>
        </form>
      </section>
    </div>}
  </>
}

/* ---------- Akses halaman per peran ---------- */
type Access = { pages: { id: string, label: string }[], roles: Record<string, string[]> }

function RoleAccessPanel({ request, busy, onAction, onNotify }: {
  request: Request, busy: boolean, onAction: (fn: () => Promise<void>) => Promise<void>, onNotify: (s: string) => void
}) {
  const [data, setData] = useState<Access | null>(null)
  const [draft, setDraft] = useState<Record<string, string[]>>({})
  const editable = ROLE_OPTIONS.filter(r => r.value !== 'admin')
  useEffect(() => { onAction(async () => { const a: Access = await request('/role-access'); setData(a); setDraft(a.roles) }) }, [])
  if (!data) return <section className="panel"><div className="empty compact"><p>Memuat pengaturan akses…</p></div></section>
  const has = (role: string, page: string) => (draft[role] || []).includes(page)
  const toggle = (role: string, page: string) => setDraft(d => ({ ...d, [role]: has(role, page) ? d[role].filter(p => p !== page) : [...(d[role] || []), page] }))
  const dirty = editable.some(r => [...(draft[r.value] || [])].sort().join() !== [...(data.roles[r.value] || [])].sort().join())
  function save() {
    onAction(async () => {
      const body = Object.fromEntries(editable.map(r => [r.value, draft[r.value] || []]))
      const a: Access = await request('/role-access', 'PATCH', { roles: body })
      setData(a); setDraft(a.roles); onNotify('Akses halaman diperbarui. Berlaku saat pengguna memuat ulang halaman atau login kembali.')
    })
  }
  return <section className="panel">
    <div className="panel-toolbar">
      <h2>Akses halaman per peran</h2>
      <div className="toolbar-actions">
        <button disabled={!dirty || busy} onClick={() => setDraft(data.roles)}>Batalkan</button>
        <button className="primary" disabled={!dirty || busy} onClick={save}>Simpan perubahan</button>
      </div>
    </div>
    <p className="muted" style={{ padding: '0 16px' }}>Centang halaman yang boleh dibuka tiap peran. Admin selalu memiliki akses penuh, dan Kelola Akun hanya untuk Admin.</p>
    <div className="table-scroll"><table>
      <thead><tr><th>Halaman</th><th>Admin</th>{editable.map(r => <th key={r.value}>{r.label}</th>)}</tr></thead>
      <tbody>{data.pages.map(p => <tr key={p.id}>
        <td><strong>{p.label}</strong></td>
        <td><input type="checkbox" checked disabled aria-label={`Admin: ${p.label}`} /></td>
        {editable.map(r => <td key={r.value}><input type="checkbox" checked={has(r.value, p.id)} disabled={busy} onChange={() => toggle(r.value, p.id)} aria-label={`${r.label}: ${p.label}`} /></td>)}
      </tr>)}
        <tr><td><strong>Kelola Akun</strong></td><td><input type="checkbox" checked disabled aria-label="Admin: Kelola Akun" /></td>{editable.map(r => <td key={r.value}><input type="checkbox" disabled aria-label={`${r.label}: Kelola Akun`} /></td>)}</tr>
      </tbody>
    </table></div>
  </section>
}
