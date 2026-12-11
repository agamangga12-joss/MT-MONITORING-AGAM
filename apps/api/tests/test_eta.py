from datetime import datetime,timezone,timedelta
from mtmonitor.db import Session,get_kv,set_kv,Vehicle,Shipment,Tracking
from mtmonitor.services import compute_etas
import mtmonitor.services as services
from mtmonitor.domain import iso

def test_eta_signature_tracks_position_not_timestamp_and_unloading_ignores_gps():
    dest={'lat':1,'lng':2}
    old={'lat':0,'lng':0,'gps_time':'2026-11-18T00:00:00+00:00'}
    newer={**old,'gps_time':'2026-11-18T00:02:00+00:00'}
    moved={**newer,'lat':.1}
    signature=services.eta_input_signature
    assert signature('OTW SPBU',old,dest)==signature('OTW SPBU',newer,dest)
    assert signature('OTW SPBU',old,dest)!=signature('OTW SPBU',moved,dest)
    assert signature('BONGKAR SPBU',old,dest)==signature('BONGKAR SPBU',moved,dest)

def test_one_vehicle_error_does_not_cancel_other_etas(monkeypatch):
    now=datetime.now(timezone.utc).isoformat()
    def row(plate):
        return {'plate':plate,'shipment_id':plate,'actual':'BONGKAR SPBU','gps':None,
                'tracking':{'destination':{'lat':0,'lng':0,'code':'1'}}}
    monkeypatch.setattr(services,'monitoring',lambda s:{'rows':[row('A'),row('B')]})
    calls=[]
    def route(s,a,b):
        calls.append(1)
        if len(calls)==1: raise KeyError('polyline')
        return {'available':True,'km':30}
    monkeypatch.setattr(services,'route',route)
    with Session.begin() as s:
        result=compute_etas(s)
        assert result['eta_available']==1 and result['eta_unavailable']==1
        etas=get_kv(s,'position_etas')
        assert etas['A']['eta'] is None and etas['A']['note']
        assert etas['B']['eta'] is not None

def seed_depot_eta(session):
    now=datetime.now(timezone.utc)
    source={'plate':'BM1','shipment_at':iso(now-timedelta(hours=2)),
            'gate_out':iso(now-timedelta(hours=1)),'returned_at':None,'distance':120,'destinations':['1']}
    destination={'lat':1,'lng':1,'code':'1'}
    session.add(Vehicle(plate='BM1',capacity=32))
    session.add(Shipment(id='trip1',plate='BM1',shipment_at=source['shipment_at'],source=source,active=True))
    session.add(Tracking(shipment_id='trip1',state={'destination':destination}))
    gps={'plate':'BM1','provider':'Elnusa','lat':.1,'lng':.2,'gps_time':iso(now),'fetched_at':iso(now)}
    set_kv(session,'gps_snapshot',{'rows':[gps]})
    old={'eta':iso(now+timedelta(hours=3)),'remaining_distance_km':85.5,
         'calculated_at':iso(now-timedelta(hours=1)),
         'signature':services.eta_input_signature('OTW SPBU',{'lat':0,'lng':0},destination),'source_actual':'OTW SPBU'}
    set_kv(session,'position_etas',{'trip1':old})
    return old

def test_moved_gps_and_expired_cache_keep_last_eta_and_distance():
    with Session.begin() as s: old=seed_depot_eta(s)
    with Session() as s:
        row=services.monitoring(s)['rows'][0]
        assert row['depot_eta']==old['eta'] and row['remaining_distance_km']==85.5
        assert row['eta_calculated_at']==old['calculated_at'] and row['eta_state']=='updating'

def test_failed_attempt_keeps_pair_then_success_replaces_both(monkeypatch):
    with Session.begin() as s: old=seed_depot_eta(s)
    monkeypatch.setattr(services,'route',lambda *args:{'available':False,'note':'Routing timeout'})
    with Session.begin() as s: services.compute_etas(s)
    with Session() as s:
        row=services.monitoring(s)['rows'][0]
        assert row['depot_eta']==old['eta'] and row['remaining_distance_km']==85.5
        assert row['eta_calculated_at']==old['calculated_at'] and row['eta_state']=='error'
        assert 'Routing timeout' in row['eta_note']
    monkeypatch.setattr(services,'route',lambda *args:{'available':True,'km':30})
    with Session.begin() as s: services.compute_etas(s)
    with Session() as s:
        row=services.monitoring(s)['rows'][0]
        assert row['remaining_distance_km']==60
        assert row['depot_eta']!=old['eta'] and row['eta_state']=='fresh'
        assert row['eta_calculated_at']!=old['calculated_at']

def test_new_shipment_never_inherits_previous_eta_and_returned_hides_it():
    with Session.begin() as s:
        old=seed_depot_eta(s);s.flush()
        first=s.get(Shipment,'trip1');source=dict(first.source)
        source['shipment_at']=iso(datetime.now(timezone.utc));source['gate_out']=source['shipment_at']
        s.add(Shipment(id='trip2',plate='BM1',shipment_at=source['shipment_at'],source=source,active=True))
    with Session() as s:
        row=services.monitoring(s)['rows'][0]
        assert row['shipment_id']=='trip2' and row['depot_eta'] is None and row['remaining_distance_km'] is None
    with Session.begin() as s:
        second=s.get(Shipment,'trip2');source=dict(second.source);source['returned_at']=source['shipment_at'];second.source=source
        set_kv(s,'position_etas',{'trip2':old})
    with Session() as s:
        row=services.monitoring(s)['rows'][0]
        assert row['actual']=='IDLE' and row['depot_eta'] is None and row['remaining_distance_km'] is None
