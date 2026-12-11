"""Shared atomic snapshot replacement for Excel upload and scheduled SIOD pulls."""
import hashlib
import json
from sqlalchemy import select,text
from .db import Batch,Shipment,Vehicle,Spbu,Audit,set_kv
from .services import enqueue

class SnapshotConflict(ValueError): pass

def normalized_hash(rows):
    values=[]
    for row in rows:
        value={k:v for k,v in row.items() if k!='source_row'}
        value['destinations']=sorted(value['destinations'])
        values.append(value)
    values.sort(key=lambda row:row['id'])
    return hashlib.sha256(json.dumps(values,sort_keys=True,ensure_ascii=True).encode()).hexdigest()

def preview_summary(session,rows):
    master=set(session.scalars(select(Vehicle.plate).where(Vehicle.active==True)))
    stations=set(session.scalars(select(Spbu.code).where(Spbu.active==True)))
    old=set(session.scalars(select(Shipment.id).where(Shipment.active==True)))
    new={r['id'] for r in rows}
    return {'rows':len(rows),'added':len(new-old),'updated':len(new&old),'removed':len(old-new),
            'unknown_vehicles':sorted({r['plate'] for r in rows}-master),
            'unknown_spbus':sorted({c for r in rows for c in r['destinations']}-stations)}

def commit_snapshot(session,batch,key):
    if session.bind.dialect.name=='postgresql': session.execute(text('SELECT pg_advisory_xact_lock(734821)'))
    existing=session.scalar(select(Batch).where(Batch.idempotency_key==key))
    if existing and existing.id!=batch.id: raise SnapshotConflict('Idempotency key digunakan untuk batch lain')
    if batch.status=='committed':
        return {'saved':True,'batch_id':batch.id,'summary':batch.summary,'already_committed':True}
    if not batch.rows: raise ValueError('Snapshot kosong tidak boleh mengganti data operasional')
    for shipment in session.scalars(select(Shipment).where(Shipment.active==True)): shipment.active=False
    for source in batch.rows:
        shipment=session.get(Shipment,source['id'])
        if shipment: shipment.source=source;shipment.active=True
        else: session.add(Shipment(id=source['id'],plate=source['plate'],shipment_at=source['shipment_at'],source=source))
    batch.status='committed';batch.idempotency_key=key
    set_kv(session,'active_batch',{'id':batch.id})
    session.add(Audit(action='shipment_snapshot_committed',data={'batch_id':batch.id,'summary':batch.summary}))
    job=enqueue(session,'tracking')
    return {'saved':True,'batch_id':batch.id,'summary':batch.summary,'job_id':job.id}
