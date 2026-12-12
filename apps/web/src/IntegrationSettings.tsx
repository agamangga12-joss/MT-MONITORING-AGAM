import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Copy, KeyRound, Plus, ShieldCheck, Trash2, X } from 'lucide-react'

type Key={id:string,name:string,prefix:string,created_at:string}
type Access={modes:{api_key:boolean,trusted_host:boolean},keys:Key[],trusted_hosts:string[],endpoint:string}
type Props={busy:boolean,request:(path:string,method?:string,body?:unknown)=>Promise<any>,
  onAction:(action:()=>Promise<void>)=>Promise<void>,onNotify:(message:string)=>void}
const stamp=(value?:string)=>value?new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',dateStyle:'medium',timeStyle:'short'}).format(new Date(value))+' WIB':'—'

export function IntegrationSettings({busy,request,onAction,onNotify}:Props){
  const [access,setAccess]=useState<Access|null>(null)
  const [naming,setNaming]=useState(false)
  const [name,setName]=useState('')
  const [created,setCreated]=useState<(Key&{key:string})|null>(null)
  const keyField=useRef<HTMLInputElement>(null)
  useEffect(()=>{request('/system/api-access').then(setAccess).catch(()=>{})},[])
  useEffect(()=>{if(created)keyField.current?.select()},[created])

  const modes=access?.modes
  const url=`${window.location.origin}${access?.endpoint||'/api/v1/monitoring/posisi'}`
  const sample=`curl -H "X-API-Key: <API key Anda>" ${url}`
  const setMode=(field:'api_key'|'trusted_host',value:boolean)=>{
    if(!modes)return
    onAction(async()=>{
      setAccess(await request('/system/api-access','PATCH',{...modes,[field]:value}))
      onNotify('Mode keamanan tersimpan. Berlaku langsung tanpa restart.')
    })
  }
  async function copy(text:string,label:string){
    try{await navigator.clipboard.writeText(text);onNotify(label+' disalin.')}
    catch{onNotify('Browser tidak mengizinkan salin otomatis. Pilih teks lalu salin manual.')}
  }
  const options=[
    {field:'api_key' as const,title:'API key',text:'Request dari mana pun diterima bila menyertakan API key yang valid pada header X-API-Key.'},
    {field:'trusted_host' as const,title:'Trusted host',text:`Request diterima bila alamat host ada dalam daftar terpercaya: ${access?.trusted_hosts.join(', ')||'localhost'}.`}]
  const onlyOne=modes?[modes.api_key,modes.trusted_host].filter(Boolean).length===1:true

  return <>
    <section className="panel settings-card">
      <div className="settings-title"><span className="settings-icon"><ShieldCheck size={21}/></span><div><h2>Mode keamanan API Posisi MT</h2><p>Pilih cara request diizinkan mengakses <code>{access?.endpoint||'/api/v1/monitoring/posisi'}</code>. Bila keduanya aktif, salah satu yang terpenuhi sudah cukup.</p></div></div>
      <div className="mode-options" role="group" aria-label="Mode keamanan">
        {options.map(option=>{const checked=!!modes?.[option.field];return <label key={option.field} className={'mode-option'+(checked?' on':'')}>
          <input type="checkbox" checked={checked} disabled={busy||!modes||(checked&&onlyOne)} onChange={event=>setMode(option.field,event.target.checked)}/>
          <span><strong>{option.title}</strong><small>{option.text}</small></span>
        </label>})}
      </div>
      <p className="settings-help">Minimal satu mode harus aktif. Halaman web dan endpoint pengelolaan lain tetap hanya bisa dibuka dari host terpercaya; API key hanya berlaku untuk API Posisi MT.</p>
      {modes?.api_key&&!modes.trusted_host&&!access?.keys.length&&<p className="settings-error"><AlertTriangle size={13}/> Hanya mode API key yang aktif dan belum ada API key. Semua request ke API Posisi MT akan ditolak sampai Anda membuat key.</p>}
    </section>

    <section className="panel">
      <div className="panel-toolbar"><h2>API key <span className="count-chip">{access?.keys.length??0}</span></h2><button className="primary" disabled={busy||!access} onClick={()=>{setName('');setNaming(true)}}><Plus size={16}/>Generate API</button></div>
      {access?.keys.length?<div className="table-scroll"><table><thead><tr><th>Nama</th><th>Key</th><th>Dibuat</th><th>Aksi</th></tr></thead><tbody>{access.keys.map(k=><tr key={k.id}>
        <td><strong>{k.name}</strong></td><td><code className="key-prefix">{k.prefix}••••••••</code></td><td>{stamp(k.created_at)}</td>
        <td><button className="icon-button danger" disabled={busy} title={'Hapus '+k.name} aria-label={'Hapus API key '+k.name} onClick={()=>{
          if(confirm(`Hapus API key "${k.name}"? Sistem yang memakainya langsung kehilangan akses.`))onAction(async()=>{setAccess(await request('/system/api-access/keys/'+k.id,'DELETE'));onNotify('API key dihapus.')})
        }}><Trash2 size={15}/></button></td></tr>)}</tbody></table></div>
        :<div className="empty"><KeyRound size={32}/><h3>Belum ada API key</h3><p>Tekan Generate API untuk membuat key bagi sistem yang akan memanggil API Posisi MT.</p></div>}
    </section>

    <section className="panel settings-card">
      <div className="settings-title"><span className="settings-icon"><KeyRound size={21}/></span><div><h2>Cara memakai</h2><p>Kirim key pada header <code>X-API-Key</code> atau <code>Authorization: Bearer</code>.</p></div></div>
      <div className="code-block"><code>{sample}</code><button type="button" aria-label="Salin contoh perintah" onClick={()=>copy(sample,'Contoh perintah')}><Copy size={14}/>Salin</button></div>
      <p className="settings-help">Dari komputer lain, ganti alamat di atas dengan IP atau nama server aplikasi ini. Respons berupa array JSON berisi <code>no_polisi</code>, <code>eta_depot</code>, dan <code>posisi_aktual</code>.</p>
    </section>

    {naming&&<div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="Generate API key">
      <div className="modal-title"><h2>Generate API key</h2><button onClick={()=>setNaming(false)} aria-label="Tutup"><X size={18}/></button></div>
      <form onSubmit={event=>{event.preventDefault();onAction(async()=>{
        const result=await request('/system/api-access/keys','POST',{name:name.trim()})
        setAccess(result);setCreated(result.created);setNaming(false)
      })}}>
        <label>Nama pemakai key<input required autoFocus maxLength={60} value={name} placeholder="Contoh: Dashboard ERP" onChange={event=>setName(event.target.value)}/></label>
        <p className="settings-help">Nama membantu Anda mengenali sistem yang memakai key ini.</p>
        <div className="actions"><button type="button" onClick={()=>setNaming(false)}>Batal</button><button className="primary" type="submit" disabled={busy||!name.trim()}>Generate</button></div>
      </form>
    </section></div>}

    {created&&<div className="modal-backdrop"><section className="modal" role="dialog" aria-modal="true" aria-label="API key baru">
      <div className="modal-title"><h2>API key "{created.name}" dibuat</h2></div>
      <div className="notice">Salin key ini sekarang. Demi keamanan key hanya ditampilkan sekali dan tidak dapat dilihat lagi.</div>
      <div className="key-reveal"><input ref={keyField} readOnly aria-label="API key" value={created.key} onFocus={event=>event.currentTarget.select()}/><button type="button" className="primary" onClick={()=>copy(created.key,'API key')}><Copy size={14}/>Salin</button></div>
      <div className="actions"><button onClick={()=>setCreated(null)}>Selesai</button></div>
    </section></div>}
  </>
}
