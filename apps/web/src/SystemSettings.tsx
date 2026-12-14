import { useEffect, useState } from 'react'
import { Activity, Radar, KeyRound, RefreshCw, Save, Server, Upload } from 'lucide-react'

type Props={system:any,busy:boolean,request:(path:string,method?:string,body?:unknown)=>Promise<any>,
  onAction:(action:()=>Promise<void>)=>Promise<void>,onRefresh:()=>Promise<void>,
  onNotify:(message:string)=>void,onQueue:(kind:string)=>Promise<void>,onManualImport:()=>void}
const stamp=(value?:string)=>value?new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',dateStyle:'medium',timeStyle:'short'}).format(new Date(value))+' WIB':'Belum tersedia'
const providers=[{field:'api_key_elnusa',label:'Elnusa GPS',name:'Elnusa'},
  {field:'api_key_petrofin',label:'Petrofin GPS',name:'Petrofin'},
  {field:'google_routes_api_key',label:'Google Routes',name:'Google Routes'}] as const

export function SystemSettings({system,busy,request,onAction,onRefresh,onNotify,onQueue,onManualImport}:Props){
  const [keys,setKeys]=useState({api_key_elnusa:'',api_key_petrofin:'',google_routes_api_key:''})
  const [connection,setConnection]=useState<{host:string,port:number,database:string,user:string,password:string}|null>(null)
  const [dirty,setDirty]=useState(false)
  useEffect(()=>{
    if(system?.siod&&!dirty)setConnection({host:system.siod.host,port:system.siod.port,database:system.siod.database,user:system.siod.user,password:''})
  },[system?.siod?.host,system?.siod?.port,system?.siod?.database,system?.siod?.user,dirty])
  const siod=system?.siod
  return <>
    <div className="settings-panels">
      <section className="panel settings-card">
        <div className="settings-title"><span className="settings-icon"><KeyRound size={21}/></span><div><h2>Pengaturan API</h2><p>Integrasi GPS armada dan perhitungan rute.</p></div></div>
        <form onSubmit={event=>{event.preventDefault();onAction(async()=>{
          const updates=Object.fromEntries(Object.entries(keys).filter(([,value])=>value.trim()).map(([key,value])=>[key,value.trim()]))
          if(!Object.keys(updates).length){onNotify('Isi API key yang ingin disimpan atau diganti.');return}
          await request('/system/integrations','PATCH',updates)
          setKeys({api_key_elnusa:'',api_key_petrofin:'',google_routes_api_key:''})
          await onRefresh();onNotify('Pengaturan API tersimpan. Berlaku tanpa restart.')
        })}}>
          {providers.map(provider=><div className="settings-field" key={provider.field}>
            <div className="settings-label"><label htmlFor={provider.field}>{provider.label}</label><span className={'badge '+(system?.configured?.[provider.name]?'green':'amber')}>{system?.configured?.[provider.name]?'Tersimpan':'Belum diisi'}</span></div>
            <input id={provider.field} type="password" autoComplete="new-password" spellCheck={false} maxLength={4096}
              value={keys[provider.field]} onChange={event=>setKeys({...keys,[provider.field]:event.target.value})}
              placeholder={system?.configured?.[provider.name]?'Isi hanya untuk mengganti API key':'Masukkan API key'}/>
            {provider.name!=='Google Routes'&&<small>{system?.providers?.[provider.name]?.error||`GPS terakhir berhasil: ${stamp(system?.providers?.[provider.name]?.last_success)}`}</small>}
          </div>)}
          <p className="settings-help">Kolom kosong mempertahankan API key sebelumnya. Nilai yang tersimpan tidak ditampilkan kembali.</p>
          <div className="settings-actions"><button className="primary" type="submit" disabled={busy}><Save size={15}/>Simpan pengaturan API</button><button type="button" disabled={busy} onClick={()=>onQueue('gps-sync')}><RefreshCw size={15}/>Sinkronisasi GPS</button></div>
        </form>
      </section>
      <section className="panel settings-card">
        <div className="settings-title"><span className="settings-icon"><Server size={21}/></span><div><h2>Pengaturan SIOD</h2><p>Akses server dan penarikan shipment otomatis.</p></div></div>
        <form onSubmit={event=>{event.preventDefault();if(!connection)return;onAction(async()=>{
          await request('/system/siod','PATCH',{host:connection.host.trim(),port:connection.port,database:connection.database.trim(),user:connection.user.trim(),...(connection.password?{password:connection.password}:{})})
          setConnection({...connection,password:''});setDirty(false);await onRefresh()
          onNotify('Pengaturan SIOD tersimpan. Dipakai pada penarikan berikutnya tanpa restart.')
        })}}>
          <div className="siod-connection-grid">
            <div className="settings-field"><label htmlFor="siod-host">Server SIOD</label><input id="siod-host" type="text" required maxLength={253} autoComplete="off" spellCheck={false} placeholder="Alamat IP atau hostname" value={connection?.host||''} onChange={event=>{if(connection){setConnection({...connection,host:event.target.value});setDirty(true)}}}/></div>
            <div className="settings-field"><label htmlFor="siod-port">Port</label><input id="siod-port" type="number" required min={1} max={65535} step={1} value={connection?.port??''} onChange={event=>{if(connection){setConnection({...connection,port:Number(event.target.value)});setDirty(true)}}}/></div>
          </div>
          <div className="settings-field"><label htmlFor="siod-database">Database SIOD</label><input id="siod-database" type="text" required maxLength={100} autoComplete="off" spellCheck={false} placeholder="Nama database SIOD" value={connection?.database||''} onChange={event=>{if(connection){setConnection({...connection,database:event.target.value});setDirty(true)}}}/></div>
          <div className="settings-field"><label htmlFor="siod-user">Username SIOD</label><input id="siod-user" type="text" required maxLength={100} autoComplete="off" value={connection?.user||''} onChange={event=>{if(connection){setConnection({...connection,user:event.target.value});setDirty(true)}}}/></div>
          <div className="settings-field"><div className="settings-label"><label htmlFor="siod-password">Password SIOD</label><span className={'badge '+(siod?.configured?'green':'amber')}>{siod?.configured?'Tersimpan':'Belum diisi'}</span></div><input id="siod-password" type="password" autoComplete="new-password" maxLength={4096} value={connection?.password||''} placeholder={siod?.configured?'Kosongkan jika password tidak diubah':'Masukkan password SIOD'} onChange={event=>{if(connection){setConnection({...connection,password:event.target.value});setDirty(true)}}}/></div>
          <p className="settings-help">Server diisi tanpa http:// atau nomor port. Password kosong mempertahankan password sebelumnya. Pengaturan berlaku untuk penarikan berikutnya.</p>
          <div className="settings-actions"><button type="submit" className="primary" disabled={busy||!connection}><Save size={15}/>Simpan pengaturan SIOD</button><button type="button" disabled={busy} onClick={()=>onQueue('siod-sync')}><RefreshCw size={15}/>Tarik SIOD sekarang</button></div>
        </form>
        <div className="siod-sync-status"><h3>Status penarikan shipment</h3><dl><dt>Jadwal</dt><dd>{siod?.enabled?'Aktif':'Nonaktif'}, setiap {Math.round((siod?.interval||600)/60)} menit</dd><dt>Database</dt><dd>{siod?.database||'Belum tersedia'}</dd><dt>Preset</dt><dd>{siod?.preset||'Belum tersedia'}</dd><dt>Terakhir berhasil</dt><dd>{stamp(siod?.status?.last_success)}</dd><dt>Shipment</dt><dd>{siod?.status?.rows??'Belum ada hasil'}</dd><dt>Jadwal berikutnya</dt><dd>{stamp(siod?.schedule?.next_run)}</dd></dl>
          {siod?.status?.ok===false&&<p className="settings-error">{siod.status.error}. Snapshot terakhir tetap digunakan.</p>}
          <details><summary>Impor cadangan</summary><p className="settings-help">Gunakan Excel hanya jika penarikan SIOD belum dapat digunakan.</p><button type="button" disabled={busy} onClick={onManualImport}><Upload size={15}/>Impor Excel cadangan</button></details>
        </div>
      </section>
    </div>
    {system?.radii&&<section className="panel settings-card radius-card"><div className="settings-title"><span className="settings-icon"><Radar size={21}/></span><div><h2>Radius lokasi</h2><p>Batas jarak untuk mendeteksi kendaraan di lokasi.</p></div></div>
      <form className="radius-form" key={JSON.stringify(system.radii)} onSubmit={event=>{
        event.preventDefault()
        const fields=new FormData(event.currentTarget)
        onAction(async()=>{
          await request('/system/radii','PATCH',{spbu:Number(fields.get('spbu')),depot:Number(fields.get('depot'))})
          await onRefresh();onNotify('Radius lokasi tersimpan.')
        })
      }}>
        <div className="radius-fields">{(['spbu','depot'] as const).map(key=><div key={key} className="settings-field">
          <label htmlFor={'radius-'+key}>{key==='spbu'?'SPBU':'Depot / TBBM'}</label>
          <div className="radius-value"><input aria-label={(key==='spbu'?'Radius SPBU':'Radius Depot / TBBM')+' dalam meter'} id={'radius-'+key} name={key} type="number" min="1" max="20015087" step="1" required defaultValue={system.radii[key]}/><span aria-hidden="true">meter</span></div>
        </div>)}</div>
        <div className="settings-actions"><button className="primary" disabled={busy}><Save size={15}/>Simpan radius</button></div>
      </form></section>}
    <section className="panel settings-runtime"><div className="settings-title"><Activity size={20}/><h2>Layanan lokal</h2></div><div className="runtime-values"><div><span>Database</span><strong>{system?.database||'Belum tersedia'}</strong></div><div><span>Worker heartbeat</span><strong>{stamp(system?.worker?.heartbeat)}</strong></div><div><span>Waktu host</span><strong>{stamp(system?.time)}</strong></div></div><div className="settings-actions"><button disabled={busy} onClick={()=>onQueue('tracking')}>Proses tracking</button><button disabled={busy} onClick={()=>onQueue('eta')}>Hitung ETA Depot</button></div></section>
    <section className="panel"><div className="panel-toolbar"><h2>Riwayat job</h2><span className="muted">Proses otomatis tetap berjalan tanpa browser</span></div><div className="table-scroll"><table><thead><tr><th>Job</th><th>Status</th><th>Diminta</th><th>Hasil / error</th></tr></thead><tbody>{system?.jobs?.map((job:any)=><tr key={job.id}><td>{job.kind}<small>{job.id.slice(0,8)}</small></td><td><span className={'badge '+(job.status==='succeeded'?'green':job.status==='failed'?'red':'amber')}>{job.status}</span></td><td>{stamp(job.requested_at)}</td><td className="job-result">{job.error||JSON.stringify(job.result)}</td></tr>)}</tbody></table></div></section>
  </>
}
