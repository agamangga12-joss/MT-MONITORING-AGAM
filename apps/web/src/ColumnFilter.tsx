import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Filter, Search, X } from 'lucide-react'

type Props = {
  label: string
  options: string[]
  selected?: string[]
  onApply: (values: string[] | undefined) => void
}

export function ColumnFilter({ label, options, selected, onApply }: Props) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [draft, setDraft] = useState<Set<string>>(new Set())
  const [position, setPosition] = useState({ top: 0, left: 0 })
  const button = useRef<HTMLButtonElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const all = useRef<HTMLInputElement>(null)
  const values = [...new Set([...options, ...(selected || [])])].sort((a, b) =>
    a.localeCompare(b, 'id', { numeric: true }))
  const visible = values.filter(value =>
    (value === '—' ? '(Kosong)' : value).toLocaleLowerCase('id').includes(query.toLocaleLowerCase('id')))
  const checkedCount = values.filter(value => draft.has(value)).length

  function close() {
    setOpen(false)
    button.current?.focus()
  }

  function show() {
    const rect = button.current!.getBoundingClientRect()
    setPosition({
      top: Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 440)),
      left: Math.max(8, Math.min(rect.right - 290, window.innerWidth - 298)),
    })
    setQuery('')
    setDraft(new Set(selected ?? values))
    setOpen(true)
  }

  useEffect(() => {
    if (!open) return
    search.current?.focus()
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); close() }
    }
    const resize = () => close()
    window.addEventListener('keydown', escape)
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('keydown', escape)
      window.removeEventListener('resize', resize)
    }
  }, [open])

  useEffect(() => {
    if (all.current) all.current.indeterminate = checkedCount > 0 && checkedCount < values.length
  }, [open, checkedCount, values.length])

  return <>
    <button ref={button} type="button" className={'column-filter-button' + (selected !== undefined ? ' is-filtered' : '')}
      aria-label={'Filter ' + label} aria-haspopup="dialog" aria-expanded={open}
      title={selected !== undefined ? `Filter aktif: ${selected.length} nilai dipilih` : 'Pilih nilai ' + label}
      onClick={show}><Filter size={13} fill={selected !== undefined ? 'currentColor' : 'none'} /></button>
    {open && createPortal(<div className="column-filter-backdrop" onClick={close}>
      <section className="column-filter-menu" role="dialog" aria-label={'Filter kolom ' + label}
        style={position} onClick={event => event.stopPropagation()}>
        <div className="column-filter-title"><strong>{label}</strong><button type="button" aria-label="Tutup filter" onClick={close}><X size={15}/></button></div>
        <div className="column-filter-search"><Search size={15}/><input ref={search} aria-label={'Cari nilai ' + label}
          placeholder="Cari nilai dalam kolom…" value={query} onChange={event => setQuery(event.target.value)} /></div>
        <div className="column-filter-tools">
          <label><input ref={all} type="checkbox" checked={values.length > 0 && checkedCount === values.length}
            onChange={event => setDraft(event.target.checked ? new Set(values) : new Set())}/>Pilih semua</label>
          <button type="button" onClick={() => setDraft(new Set())}>Kosongkan</button>
        </div>
        <div className="column-filter-values">
          {visible.map(value => <label key={value} title={value}>
            <input type="checkbox" checked={draft.has(value)} onChange={event => {
              const next = new Set(draft)
              if (event.target.checked) next.add(value)
              else next.delete(value)
              setDraft(next)
            }}/><span>{value === '—' ? '(Kosong)' : value}</span>
          </label>)}
          {!visible.length && <p>Tidak ada nilai yang cocok.</p>}
        </div>
        <div className="column-filter-count">{checkedCount} dari {values.length} nilai dipilih</div>
        <div className="column-filter-actions">
          <button type="button" onClick={() => { onApply(undefined); close() }}>Reset</button>
          <button type="button" onClick={close}>Batal</button>
          <button type="button" className="primary" onClick={() => {
            onApply(values.every(value => draft.has(value)) ? undefined : [...draft])
            close()
          }}>Terapkan</button>
        </div>
      </section>
    </div>, document.body)}
  </>
}
