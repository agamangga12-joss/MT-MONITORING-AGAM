from datetime import datetime,timedelta,timezone
import pytest
from mtmonitor.domain import *

def shipment(**kw):
    return dict(plate='BM1234AB',shipment_at='2026-11-18T01:00:00+00:00',gate_out='2026-11-18T01:00:00+00:00',returned_at=None,distance=240,destinations=['1','2'],**kw)
def test_rth_and_baseline():
    r=calculate(shipment(),{},dt('2026-11-18T02:00:00+00:00'))
    assert r['rth']==10.5
    assert dt(r['baseline_eta'])==dt('2026-11-18T11:30:00+00:00')
@pytest.mark.parametrize('hours,target',[(4,'OTW SPBU'),(4.0001,'BONGKAR SPBU'),(6,'BONGKAR SPBU'),(6.0001,'OTW DEPOT'),(10.5,'SUDAH SAMPAI DEPOT')])
def test_stage_boundaries(hours,target):
    assert calculate(shipment(),{},dt(shipment()['shipment_at'])+timedelta(hours=hours))['target']==target
def test_arrived_always_on_track_and_returned_idle():
    assert calculate(shipment(),{'arrived_depot':shipment()['gate_out']},dt('2026-11-19T01:00:00+00:00'))['status']=='On Track'
    source=shipment();source['returned_at']=source['gate_out']
    assert calculate(source,{},dt(source['gate_out']))['actual']=='IDLE'
def test_freeze_selection_rejects_partial_and_zero_coordinates():
    assert point(0,0)
    assert choose_destination(['1','2'],{'1':DEPOT})[0] is None
    chosen,_=choose_destination(['1','2'],{'1':DEPOT,'2':{'lat':1,'lng':103}})
    assert chosen['code']=='2'
def test_events_replay_idempotent_and_depot_same_clock_out():
    sh=shipment();dest={'lat':-.6,'lng':103};state={'destination':dest};t=dt(sh['gate_out'])
    g={**dest,'gps_time':iso(t)};state=advance(state,sh,g,t)
    assert state['clock_in']==iso(t) and not state.get('clock_out')
    assert advance(state,sh,g,t)==state
    g={**DEPOT,'gps_time':iso(t+timedelta(minutes=1))};state=advance(state,sh,g,dt(g['gps_time']))
    assert state['clock_out']==state['arrived_depot']==g['gps_time']
def test_stale_future_pre_gate_and_watermark():
    t=dt(shipment()['gate_out']);state={'destination':DEPOT}
    for offset in (-601,61):
        g={**DEPOT,'gps_time':iso(t+timedelta(seconds=offset))}
        assert not advance(state,shipment(),g,t).get('clock_in')
    assert fresh({**DEPOT,'gps_time':iso(t)},t+timedelta(seconds=600))
def test_midnight_inference():
    now=dt('2026-11-18T00:01:00+07:00')
    stamp,inferred=gps_stamp('23:59:00',now)
    assert inferred and dt(stamp).astimezone(WIB).day==17
    stamp,inferred=gps_stamp('2026-11-19T00:00:00+07:00',now)
    assert not inferred and dt(stamp).astimezone(WIB).day==19
def test_formula_variants():
    assert plate('bm 12-34 ab')=='BM1234AB'
    assert spbu("'01.234-56")=='0123456'
    assert destinations('01.23;0123\n45')==['0123','45']
    assert travel(240)==9
