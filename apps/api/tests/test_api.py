import io
import openpyxl
import pytest
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from mtmonitor.main import app
from mtmonitor.db import Session,Shipment,Batch,Tracking,Observation,Vehicle,Spbu,TrackingEvent,set_kv,get_kv
from mtmonitor.importer import HEADERS,parse_excel,ImportErrorDetail
from mtmonitor.domain import DEPOT
from mtmonitor.services import track,monitoring

client=TestClient(app)
def excel(rows=None,headers=None,epoch=None):
    b=openpyxl.Workbook()
    if epoch: b.epoch=epoch
    s=b.active;s.append(headers or HEADERS)
    for r in rows or [['BM1234AB',datetime(2026,11,18,8),None,32,240,'01.23;04.56','Driver','Kernet',datetime(2026,11,18,7)]]: s.append(r)
    buf=io.BytesIO();b.save(buf);return buf.getvalue()
def validate(content): return client.post('/api/v1/shipment-imports/validate',files={'file':('siod.xlsx',content)})
def test_master_normalization_soft_delete_and_zero():
    assert client.post('/api/v1/vehicles',json={'plate':'bm 1234 ab','capacity':32}).status_code==200
    assert client.post('/api/v1/vehicles',json={'plate':'BM1234AB','capacity':0}).status_code==422
    assert client.post('/api/v1/spbus',json={'code':'01.23','lat':0,'lng':0}).status_code==200
    assert client.get('/api/v1/spbus').json()[0]['code']=='0123'
    client.delete('/api/v1/vehicles/BM1234AB')
    assert client.get('/api/v1/monitoring').json()['rows']==[]
    with Session() as s: assert s.get(Vehicle,'BM1234AB').active is False
def test_atomic_import_idempotence_snapshot_archives():
    p=validate(excel());assert p.status_code==200,p.text
    batch=p.json()['id']
    for _ in range(2): assert client.post(f'/api/v1/shipment-imports/{batch}/commit',headers={'Idempotency-Key':'retry-1'}).status_code==200
    with Session() as s: assert len(list(s.scalars(select(Shipment))))==1
    invalid=excel([['BM9999ZZ',None,None,1,-1,'1','','',datetime(2026,11,18)]])
    assert validate(invalid).status_code==422
    second=validate(excel([['BM9999ZZ',None,None,None,20,'1','','',datetime(2026,11,18)]])).json()['id']
    assert client.post(f'/api/v1/shipment-imports/{second}/commit').status_code==200
    with Session() as s:
        assert len(list(s.scalars(select(Shipment))))==2
        assert len(list(s.scalars(select(Shipment).where(Shipment.active==True))))==1
        assert len(list(s.scalars(select(Batch).where(Batch.status=='committed'))))==2
def test_formula_duplicate_headers_and_duplicate_keys():
    row=['BM1234AB',None,None,1,'=10+2','1','','',datetime(2026,11,18)]
    assert validate(excel([row])).status_code==422
    assert validate(excel(headers=HEADERS+[HEADERS[0]])).status_code==422
    row[4]=20
    assert validate(excel([row,row])).status_code==422
@pytest.mark.parametrize('epoch',[openpyxl.utils.datetime.CALENDAR_WINDOWS_1900,openpyxl.utils.datetime.CALENDAR_MAC_1904])
def test_excel_epoch_and_header_order(epoch):
    b=openpyxl.Workbook();b.epoch=epoch;s=b.active
    s.append(list(reversed(HEADERS)));s.append(list(reversed(['BM1234AB',None,None,None,240,'1','','',datetime(2026,11,18,7)])))
    f=io.BytesIO();b.save(f)
    assert parse_excel(f.getvalue(),'file.xlsx')[0]['shipment_at']=='2026-11-18T00:00:00+00:00'
def test_tracking_persists_and_replay_does_not_duplicate():
    batch=validate(excel()).json()['id'];client.post('/api/v1/shipment-imports/'+batch+'/commit')
    with Session.begin() as s:
        s.add(Vehicle(plate='BM1234AB',capacity=32));s.add(Spbu(code='0123',lat=-.6,lng=103));s.add(Spbu(code='0456',lat=-.61,lng=103))
        for index,(lat,lng) in enumerate([(-.61,103),(DEPOT['lat'],DEPOT['lng'])]):
            s.add(Observation(provider='Elnusa',plate='BM1234AB',lat=lat,lng=lng,gps_time=f'2026-11-18T01:0{index}:00+00:00',fetched_at='2026-11-18T01:02:00+00:00'))
    with Session.begin() as s: track(s)
    with Session.begin() as s: track(s)
    with Session() as s:
        events=list(s.scalars(select(TrackingEvent)));assert len(events)==3
        assert monitoring(s)['rows'][0]['actual']=='SUDAH SAMPAI DEPOT'
        assert len(list(s.scalars(select(Tracking))))==1
def test_security_and_template_report():
    assert client.post('/api/v1/vehicles',json={'plate':'X','capacity':1},headers={'Origin':'https://foreign.example'}).status_code==403
    assert client.get('/api/v1/health',headers={'host':'foreign.example'}).status_code==400
    client.post('/api/v1/vehicles',json={'plate':'BM1AB','capacity':16})
    r=client.get('/api/v1/reports/mt-readiness.xlsx');assert r.status_code==200
    b=openpyxl.load_workbook(io.BytesIO(r.content));assert b.worksheets[0].cell(2,1).value=='BM1AB'
    assert b.worksheets[0].cell(2,2).value=='PARKING_DEPOT'
    assert r.headers['X-ETA-Fallback-Count']=='1'
def test_road_preview_revision_invalidation():
    road={'name':'Jalan uji','width':20,'points':[{'lat':0,'lng':0},{'lat':1,'lng':1}],'forward_waypoints':[{'lat':0,'lng':2}],'reverse_waypoints':[{'lat':0,'lng':2}]}
    p=client.post('/api/v1/restricted-roads/preview',json=road);assert p.status_code==200,p.text
    road['preview_token']=p.json()['token'];r=client.post('/api/v1/restricted-roads',json=road);assert r.status_code==200,r.text
    road['revision']=99
    assert client.patch('/api/v1/restricted-roads/'+r.json()['id'],json=road).status_code==409
    road['width']=25
    assert client.post('/api/v1/restricted-roads',json=road).status_code==409

def test_vehicle_availability_across_master_monitoring_and_positions():
    vehicle = {'plate':'BM1AB','capacity':16}
    for active in (True, False, True):
        assert client.post('/api/v1/vehicles',json={**vehicle,'active':active}).status_code == 200
        assert client.get('/api/v1/vehicles?include_inactive=true').json() == [{**vehicle,'active':active}]
        rows = client.get('/api/v1/monitoring').json()['rows']
        assert [row['plate'] for row in rows] == (['BM1AB'] if active else [])
        start = datetime.now(timezone.utc)
        position, = client.get('/api/v1/monitoring/posisi').json()
        assert start <= datetime.fromisoformat(position['eta_depot']) <= datetime.now(timezone.utc)
        assert position['no_polisi'] == 'BM1AB'
        assert position['posisi_aktual'] == ('PARKING_DEPOT' if active else 'Unavailable')

def test_master_dropdown_and_removal():
    path = '/api/v1/vehicles'
    mt = {'plate':'BM1AB','capacity':16}
    client.post(path,json=mt).raise_for_status()
    client.patch(path+'/BM1AB/availability',json={'active':False}).raise_for_status()
    client.post(path,json={**mt,'capacity':32}).raise_for_status()
    assert client.get('/api/v1/monitoring/posisi').json()[0]['posisi_aktual']=='Unavailable'
    client.patch(path+'/BM1AB/availability',json={'active':True}).raise_for_status()
    assert client.get('/api/v1/monitoring').json()['rows'][0]['plate']=='BM1AB'
    client.delete(path+'/BM1AB?remove_from_master=true').raise_for_status()
    assert client.get(path+'?include_inactive=true').json()==[]
    assert client.get('/api/v1/monitoring/posisi').json()==[]
