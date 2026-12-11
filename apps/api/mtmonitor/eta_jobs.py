"""Bounded parallel routing; each completed MT commits independently."""
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
from sqlalchemy import select
from .config import settings
from .db import Session, Shipment, Tracking, DepotEta, RouteCache, Job, KV, set_kv
from .domain import calculate, iso
from .routing import route
from .services import (monitoring, eta_snapshots, restriction_revision, selected_gps,
                       eta_input_signature, calculate_eta_result)

# Bounded lock storage. Identical origin/destination requests share a calculation.
_route_locks=[threading.Lock() for _ in range(128)]

def shared_route(origin,destination,revision):
    key=hashlib.sha256(json.dumps([origin,destination,revision],sort_keys=True).encode()).hexdigest()
    with _route_locks[int(key[:8],16)%len(_route_locks)]:
        # The lock covers commit, so another MT sees the completed route cache.
        with Session.begin() as session:
            cached=session.get(RouteCache,key)
            if cached and cached.data.get('available'):
                return cached.data
            return route(session,origin,destination)

def calculate_and_save(row,previous,revision):
    result,stats=calculate_eta_result(row,previous,
        lambda a,b:shared_route(a,b,revision),revision)
    with Session.begin() as session:
        latest=session.scalar(select(Shipment).where(Shipment.plate==row['plate'],Shipment.active==True)
            .order_by(Shipment.shipment_at.desc()).limit(1))
        state=session.get(Tracking,row['shipment_id'])
        tracking=state.state if state else {}
        current_gps=selected_gps(session).get(row['plate'])
        actual=calculate(latest.source,tracking,datetime.now(timezone.utc))['actual'] if latest else 'IDLE'
        same=(latest is not None and latest.id==row['shipment_id']
              and eta_input_signature(actual,current_gps,tracking.get('destination'))==
                  eta_input_signature(row['actual'],row['gps'],row['tracking'].get('destination'))
              and restriction_revision(session)==revision)
        if not same:
            set_kv(session,'eta_dirty',{'requested':True})
            return {'plate':row['plate'],'discarded':True,**stats}
        record=session.get(DepotEta,row['shipment_id'])
        if record: record.data=result
        else: session.add(DepotEta(shipment_id=row['shipment_id'],data=result))
    return {'plate':row['plate'],'discarded':False,**stats}

def consume_refresh_request():
    with Session.begin() as session:
        marker=session.scalar(select(KV).where(KV.key=='eta_dirty').with_for_update())
        requested=bool(marker and marker.value.get('requested'))
        if requested: marker.value={}
        return requested

def refresh_etas_parallel(job_id=None):
    summary={'calculated':0,'eta_available':0,'eta_unavailable':0,'distance_reused':0,
             'superseded':0,'unavailable':[],'total':0,'concurrency':settings.eta_concurrency}
    latest_submitted={}
    with ThreadPoolExecutor(max_workers=settings.eta_concurrency,thread_name_prefix='eta-mt') as pool:
        futures={}
        def submit_latest():
            with Session() as session:
                rows=[r for r in monitoring(session)['rows'] if r['shipment_id']]
                previous=eta_snapshots(session);revision=restriction_revision(session)
            for row in rows:
                version=json.dumps([eta_input_signature(row['actual'],row['gps'],row['tracking'].get('destination')),revision],sort_keys=True)
                if latest_submitted.get(row['shipment_id'])==version: continue
                # Coalesce queued work for this MT to the newest coordinates.
                for future,old in list(futures.items()):
                    if old['shipment_id']==row['shipment_id'] and future.cancel():
                        futures.pop(future);summary['total']-=1
                latest_submitted[row['shipment_id']]=version
                futures[pool.submit(calculate_and_save,row,previous.get(row['shipment_id'],{}),revision)]=row
                summary['total']+=1
        submit_latest()
        while futures:
            completed,_=wait(futures,timeout=1,return_when=FIRST_COMPLETED)
            for future in completed:
                futures.pop(future)
                outcome=future.result()
                summary['calculated']+=1
                if outcome['discarded']: summary['superseded']+=1
                elif outcome['success']: summary['eta_available']+=1
                elif outcome['active']:
                    summary['eta_unavailable']+=1
                    summary['unavailable'].append({'plate':outcome['plate'],'reason':outcome['reason']})
                if outcome['reused'] and not outcome['discarded']: summary['distance_reused']+=1
                if job_id:
                    with Session.begin() as session:
                        job=session.get(Job,job_id)
                        if job: job.result=dict(summary)
            # Accept new requests while a slow MT is still running; do not wait for the batch.
            if consume_refresh_request(): submit_latest()
    return summary

def execute_eta_job(job_id):
    try:
        result=refresh_etas_parallel(job_id)
        with Session.begin() as session:
            job=session.get(Job,job_id);job.result=result;job.status='succeeded';job.error=None
            job.finished_at=iso(datetime.now(timezone.utc))
    except Exception as exc:
        with Session.begin() as session:
            job=session.get(Job,job_id);job.status='failed';job.error='Proses gagal: '+type(exc).__name__
            job.finished_at=iso(datetime.now(timezone.utc))
