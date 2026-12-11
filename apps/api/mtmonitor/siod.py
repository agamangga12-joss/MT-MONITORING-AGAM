"""Read-only SIOD fetch, full validation, then atomic snapshot publication."""
import io
import pickle
import re
import socket
import tempfile
import time
import uuid
from pathlib import Path
from datetime import datetime,timezone
from sqlalchemy import select
from .config import settings,ROOT
from .db import Session,Batch,Job,get_kv,set_kv
from .domain import iso
from .secrets import integration_key,siod_connection
from .importer import parse_excel,ImportErrorDetail,norm,HEADERS
from .shipment_batches import commit_snapshot,preview_summary,normalized_hash
from .vendor.siod_export import Client,decode_response,discover,shipment_date_domain,save_xlsx

class SiodError(ValueError): pass

def normalize_siod_timestamps(titles,rows):
    date_headers={norm(HEADERS[i]) for i in (1,2,8)}
    indexes=[i for i,title in enumerate(titles) if norm(title) in date_headers]
    normalized=[];count=0
    for row in rows:
        if not isinstance(row,(list,tuple)): raise SiodError('Format baris ekspor SIOD tidak valid')
        copy=list(row)
        for index in indexes:
            if index>=len(copy): continue
            value=copy[index]
            if isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{1,6}',value):
                try: copy[index]=datetime.fromisoformat(value).replace(microsecond=0).strftime('%Y-%m-%d %H:%M:%S');count+=1
                except ValueError: pass  # Normal file validation will reject the invalid calendar value.
        normalized.append(copy)
    return normalized,count

class DeadlineSocket:
    def __init__(self,connection,deadline): self.connection=connection;self.deadline=deadline
    def recv(self,size):
        remaining=self.deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('Batas waktu SIOD terlampaui')
        self.connection.settimeout(min(settings.siod_rpc_timeout,remaining))
        return self.connection.recv(size)

class ScheduledClient(Client):
    def __init__(self,password,connection=None):
        connection=connection or siod_connection()
        super().__init__(connection['host'],connection['port'],connection['database'],connection['user'],password,settings.siod_rpc_timeout)
        self.deadline=time.monotonic()+settings.siod_total_timeout
    def request(self,args):
        remaining=self.deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('Batas waktu SIOD terlampaui')
        timeout=min(settings.siod_rpc_timeout,remaining)
        payload=pickle.dumps([tuple(args),None],protocol=2)
        with socket.create_connection((self.host,self.port),timeout) as connection:
            connection.settimeout(timeout)
            connection.sendall(('%8d'%len(payload)).encode('ascii')+b'0'+payload)
            return decode_response(DeadlineSocket(connection,self.deadline))

def fetch_siod():
    connection=siod_connection()
    password=connection['password']
    if not password: raise SiodError('Password SIOD belum diisi di Status Sistem')
    if settings.siod_datetime_storage not in ('utc','jakarta'): raise SiodError('Konfigurasi waktu SIOD tidak valid')
    client=ScheduledClient(password,connection)
    try:
        client.login()
        context,model,fields,titles,status=discover(client,settings.siod_preset)
        definitions=client.call(model,'fields_get',[],context)
        dates,start,end=shipment_date_domain(definitions,storage=settings.siod_datetime_storage)
        domain=[(status['field'],'=',status['value']),*dates]
        ids=client.call(model,'search',domain,0,settings.siod_max_records+1,False,context)
        if not isinstance(ids,list) or any(type(i) is not int for i in ids): raise SiodError('Daftar shipment SIOD tidak valid')
        if len(ids)>settings.siod_max_records: raise SiodError('Jumlah shipment melewati batas; penarikan dibatalkan agar tidak terpotong')
        if not ids: raise SiodError('SIOD mengembalikan hasil kosong; snapshot terakhir dipertahankan')
        result=client.call(model,'export_data',ids,fields,dict(context,import_compat=False))
        if not isinstance(result,dict) or not isinstance(result.get('datas'),list): raise SiodError('Format ekspor SIOD tidak dikenali')
        rows=result['datas']
        if not rows or len(rows)>20000 or len(titles)>201: raise SiodError('Ukuran snapshot SIOD kosong atau melewati batas validasi')
        rows,fractional_count=normalize_siod_timestamps(titles,rows)
        folder=ROOT/'outputs/siod-tmp';folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path=save_xlsx(Path(tmp),titles,rows)
            normalized=parse_excel(path.read_bytes(),'SIOD.xlsx')
        return normalized,{'connection_revision':connection['revision'],'preset':settings.siod_preset,'status_filter':'Proses Pengiriman',
                           'from_wib':start.isoformat(),'through_wib':end.isoformat(),'source_records':len(ids),
                           'datetime_precision':'seconds','fractional_timestamps_normalized':fractional_count}
    except ImportErrorDetail: raise
    except SiodError: raise
    except (TimeoutError,socket.timeout): raise SiodError('Koneksi SIOD melewati batas waktu; periksa VPN/jaringan kantor') from None
    except (ConnectionError,OSError): raise SiodError('Server SIOD tidak dapat dihubungi; periksa VPN/jaringan kantor') from None
    except Exception: raise SiodError('Penarikan SIOD gagal; periksa login, hak akses, preset, atau kompatibilitas server') from None
    finally: client.password='';password=''

def import_siod_snapshot(job_id):
    key='siod-sync:'+job_id
    with Session() as session:
        existing=session.scalar(select(Batch).where(Batch.idempotency_key==key,Batch.status=='committed'))
        if existing: return {'saved':True,'batch_id':existing.id,'rows':len(existing.rows),'recovered':True}
    rows,metadata=fetch_siod()
    digest=normalized_hash(rows)
    with Session.begin() as session:
        if metadata.get('connection_revision',siod_connection()['revision'])!=siod_connection()['revision']:
            raise SiodError('Pengaturan SIOD berubah selama penarikan; hasil lama tidak diterapkan, tunggu penarikan berikutnya')
        # Same lock as manual import; compare and publish within this transaction.
        from sqlalchemy import text
        if session.bind.dialect.name=='postgresql': session.execute(text('SELECT pg_advisory_xact_lock(734821)'))
        active=get_kv(session,'active_batch',{})
        previous=session.get(Batch,active.get('id')) if active.get('id') else None
        unchanged=bool(previous and normalized_hash(previous.rows)==digest)
        if unchanged: result={'saved':True,'batch_id':previous.id,'unchanged':True,'rows':len(rows)}
        else:
            summary=preview_summary(session,rows);summary.update(source='SIOD',**metadata)
            batch=Batch(id=uuid.uuid4().hex,filename='SIOD otomatis',file_hash=digest,rows=rows,summary=summary)
            session.add(batch);session.flush()
            result={**commit_snapshot(session,batch,key),'unchanged':False,'rows':len(rows)}
        now=iso(datetime.now(timezone.utc))
        set_kv(session,'siod_status',{'ok':True,'last_success':now,'last_attempt':now,
               'rows':len(rows),'unchanged':unchanged,'batch_id':result['batch_id'],**metadata})
        return {**result,**metadata}

def execute_siod_job(job_id):
    started=time.monotonic()
    try:
        result=import_siod_snapshot(job_id)
        with Session.begin() as session:
            job=session.get(Job,job_id);job.result=result;job.status='succeeded';job.error=None
            job.finished_at=iso(datetime.now(timezone.utc))
    except Exception as error:
        message=str(error) if isinstance(error,(SiodError,ImportErrorDetail)) else 'Sinkronisasi SIOD gagal; snapshot terakhir tetap dipertahankan'
        with Session.begin() as session:
            job=session.get(Job,job_id);job.status='failed';job.error=message
            job.finished_at=iso(datetime.now(timezone.utc))
            job.result={'saved':False,'duration_seconds':round(time.monotonic()-started,2)}
            if isinstance(error,ImportErrorDetail): job.result={**job.result,'field_errors':error.errors[:50]}
            previous=get_kv(session,'siod_status',{})
            set_kv(session,'siod_status',{**previous,'ok':False,'last_attempt':job.finished_at,'error':message})
