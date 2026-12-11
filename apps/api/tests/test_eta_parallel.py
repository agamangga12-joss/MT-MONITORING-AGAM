import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from mtmonitor.db import Session, Vehicle, Shipment, Tracking, DepotEta, RouteCache, set_kv, get_kv
from mtmonitor.domain import iso
import mtmonitor.eta_jobs as jobs
from mtmonitor.services import eta_snapshots, enqueue

def seed(count=2):
    now=datetime.now(timezone.utc);gps=[]
    with Session.begin() as s:
        for i in range(1,count+1):
            plate=f'BM{i}'
            source={'plate':plate,'shipment_at':iso(now-timedelta(hours=2)),
                'gate_out':iso(now-timedelta(hours=1)),'returned_at':None,'distance':120,'destinations':['1']}
            s.add(Vehicle(plate=plate,capacity=32))
            s.add(Shipment(id=plate,plate=plate,shipment_at=source['shipment_at'],source=source,active=True))
            s.add(Tracking(shipment_id=plate,state={'destination':{'code':'1','lat':1,'lng':1}}))
            gps.append({'plate':plate,'provider':'Elnusa','lat':i/10,'lng':.2,'gps_time':iso(now),'fetched_at':iso(now)})
        set_kv(s,'gps_snapshot',{'rows':gps})

def test_mt_requests_overlap_and_unchanged_coordinates_never_route_again(monkeypatch):
    seed();monkeypatch.setattr(jobs.settings,'eta_concurrency',2)
    barrier=threading.Barrier(2,timeout=5);calls=[]
    def router(origin,destination,revision):
        calls.append(origin)
        if origin['lat']<1: barrier.wait()
        return {'available':True,'km':30}
    monkeypatch.setattr(jobs,'shared_route',router)
    first=jobs.refresh_etas_parallel()
    assert first['eta_available']==2 and len(calls)==4
    with Session.begin() as s:
        snapshot=get_kv(s,'gps_snapshot')
        for g in snapshot['rows']: g['gps_time']=iso(datetime.now(timezone.utc))
        set_kv(s,'gps_snapshot',snapshot)
    calls.clear()
    second=jobs.refresh_etas_parallel()
    assert second['distance_reused']==2 and calls==[]
    # Only the moved MT requires a route refresh.
    with Session.begin() as s:
        snapshot=get_kv(s,'gps_snapshot');snapshot['rows'][0]['lat']=.15
        set_kv(s,'gps_snapshot',snapshot)
    monkeypatch.setattr(jobs,'shared_route',lambda *args:(calls.append(1) or {'available':True,'km':40}))
    third=jobs.refresh_etas_parallel()
    assert third['distance_reused']==1 and len(calls)==2

def test_fast_mt_is_committed_while_slow_mt_is_still_running(monkeypatch):
    seed();monkeypatch.setattr(jobs.settings,'eta_concurrency',2)
    slow_started=threading.Event();release=threading.Event();fast_saved=threading.Event();new_request_started=threading.Event()
    original=jobs.calculate_and_save
    def router(origin,destination,revision):
        if origin['lat']==.15: new_request_started.set()
        if origin['lat']==.2:
            slow_started.set();assert release.wait(8)
        return {'available':True,'km':30}
    def save(*args):
        result=original(*args)
        if args[0]['plate']=='BM1': fast_saved.set()
        return result
    monkeypatch.setattr(jobs,'shared_route',router);monkeypatch.setattr(jobs,'calculate_and_save',save)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(jobs.refresh_etas_parallel)
        try:
            assert slow_started.wait(5) and fast_saved.wait(5)
            with Session() as s:
                assert s.get(DepotEta,'BM1').data['remaining_distance_km']==60
                assert s.get(DepotEta,'BM2') is None
            assert not future.done()
            with Session.begin() as s:
                snapshot=get_kv(s,'gps_snapshot');snapshot['rows'][0]['lat']=.15
                set_kv(s,'gps_snapshot',snapshot);set_kv(s,'eta_dirty',{'requested':True})
            assert new_request_started.wait(5), 'A new MT request must start before the slow MT finishes'
        finally: release.set()
        assert future.result(timeout=8)['eta_available']==3

def test_shared_spbu_leg_is_requested_once_even_when_cache_expired(monkeypatch):
    origin={'lat':1,'lng':1};destination={'lat':2,'lng':2};revision=[];calls=[]
    key=hashlib.sha256(json.dumps([origin,destination,revision],sort_keys=True).encode()).hexdigest()
    def router(session,a,b):
        calls.append(1);data={'available':True,'km':12}
        session.add(RouteCache(key=key,data=data,expires_at='2000-01-01T00:00:00+00:00'))
        return data
    monkeypatch.setattr(jobs,'route',router)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:jobs.shared_route(origin,destination,revision),range(4)))
    assert len(calls)==1 and all(result['km']==12 for result in results)

def test_obsolete_request_never_overwrites_previous_pair(monkeypatch):
    seed(1)
    from mtmonitor.services import monitoring
    with Session() as s: row=monitoring(s)['rows'][0]
    previous={'eta':'2099-01-01T00:00:00+00:00','remaining_distance_km':90}
    with Session.begin() as s:
        s.add(DepotEta(shipment_id='BM1',data=previous))
        snapshot=get_kv(s,'gps_snapshot');snapshot['rows'][0]['lat']=.9;set_kv(s,'gps_snapshot',snapshot)
    monkeypatch.setattr(jobs,'shared_route',lambda *args:{'available':True,'km':30})
    assert jobs.calculate_and_save(row,previous,[])['discarded']
    with Session() as s:
        assert s.get(DepotEta,'BM1').data==previous
        assert get_kv(s,'eta_dirty')['requested']

def test_request_during_running_job_marks_one_rerun():
    with Session.begin() as s:
        first=enqueue(s,'eta');first.status='running';s.flush()
        second=enqueue(s,'eta')
        assert second.id==first.id and get_kv(s,'eta_dirty')['requested']
