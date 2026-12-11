from datetime import datetime,timedelta
from pathlib import Path
import io,pickle
import pytest
from sqlalchemy import select,func
from mtmonitor.db import Session,Shipment,Batch,Tracking,TrackingEvent,Job,get_kv
from mtmonitor.importer import HEADERS,parse_excel,ImportErrorDetail
from mtmonitor.vendor.siod_export import save_xlsx,shipment_date_domain,JAKARTA,decode_response
from mtmonitor.siod import SiodError
import mtmonitor.siod as siod

def native_rows(plate='BM1',distance='120.5'):
    return [[plate,'2026-11-23 08:00:00','', '16.0',distance,'01.23;04.56','Driver','', '2026-11-23 07:00:00']]

def parsed(tmp_path,rows=None):
    path=save_xlsx(tmp_path,HEADERS,rows or native_rows())
    return parse_excel(path.read_bytes(),path.name)

def test_native_siod_workbook_without_dimensions_is_valid(tmp_path):
    rows=parsed(tmp_path)
    assert rows[0]['plate']=='BM1' and rows[0]['distance']==120.5
    assert rows[0]['shipment_at']=='2026-11-23T00:00:00+00:00'
    assert rows[0]['destinations']==['0123','0456']

def test_siod_fractional_timestamp_keeps_valid_second_precision(tmp_path):
    rows=native_rows();rows[0][1]='2026-11-23 10:12:17.064926'
    normalized,count=siod.normalize_siod_timestamps(HEADERS,rows)
    assert count==1 and normalized[0][1]=='2026-11-23 10:12:17'
    assert parsed(tmp_path,normalized)[0]['gate_out']=='2026-11-23T03:12:17+00:00'
    rows[0][1]='2026-11-31 10:12:17.123456'
    normalized,count=siod.normalize_siod_timestamps(HEADERS,rows)
    assert count==0
    with pytest.raises(ImportErrorDetail): parsed(tmp_path,normalized)

def test_reference_protocol_rejects_executable_pickle():
    class Socket:
        def __init__(self):
            data=pickle.dumps([Exception('unsafe'),None],protocol=2)
            self.data=io.BytesIO(('%8d'%len(data)).encode()+b'0'+data)
        def recv(self,n): return self.data.read(min(n,3))
    with pytest.raises(pickle.UnpicklingError): decode_response(Socket())

def test_reference_date_window_is_yesterday_and_today_wib():
    domain,start,end=shipment_date_domain({'date':{'string':'Tanggal Shipment','type':'datetime'}},datetime(2026,11,23,0,1,tzinfo=JAKARTA))
    assert str(start)=='2026-11-22' and str(end)=='2026-11-23'
    assert domain==[('date','>=','2026-11-21 17:00:00'),('date','<','2026-11-23 17:00:00')]

def test_fetch_validates_native_export_and_never_writes_siod(monkeypatch):
    calls=[]
    class Client:
        def __init__(self,password,connection=None): self.password=password
        def login(self): calls.append('login')
        def call(self,model,method,*args):
            calls.append(method)
            if method=='fields_get': return {'date':{'string':'Tanggal Shipment','type':'datetime'}}
            if method=='search': return [123]
            if method=='export_data': return {'datas':native_rows()}
            raise AssertionError(method)
    monkeypatch.setattr(siod,'ScheduledClient',Client)
    monkeypatch.setattr(siod,'siod_connection',lambda:{'host':'localhost','port':6070,'user':'test','database':'test','password':'test-password','revision':'test'})
    monkeypatch.setattr(siod,'discover',lambda *args:({},'shipment',['fields'],HEADERS,{'field':'state','value':'delivery'}))
    rows,metadata=siod.fetch_siod()
    assert len(rows)==1 and metadata['source_records']==1
    assert calls==['login','fields_get','search','export_data']

def test_import_is_atomic_unchanged_pulls_are_not_new_batches(monkeypatch,tmp_path):
    rows=parsed(tmp_path)
    monkeypatch.setattr(siod,'fetch_siod',lambda:(rows,{'source_records':1}))
    first=siod.import_siod_snapshot('job1')
    with Session.begin() as s:
        s.add(Tracking(shipment_id=rows[0]['id'],state={'clock_in':'2026-11-23T02:00:00+00:00'}))
    second=siod.import_siod_snapshot('job2')
    assert second['unchanged'] and first['batch_id']==second['batch_id']
    changed=[{**rows[0],'driver':'Updated driver'}]
    monkeypatch.setattr(siod,'fetch_siod',lambda:(changed,{'source_records':1}))
    third=siod.import_siod_snapshot('job3')
    assert not third['unchanged'] and third['batch_id']!=first['batch_id']
    with Session() as s:
        assert s.scalar(select(func.count()).select_from(Batch))==2
        assert s.get(Tracking,rows[0]['id']).state['clock_in']=='2026-11-23T02:00:00+00:00'
        assert s.get(Shipment,rows[0]['id']).source['driver']=='Updated driver'
    # Retry the committed job without calling SIOD again.
    monkeypatch.setattr(siod,'fetch_siod',lambda:(_ for _ in ()).throw(AssertionError('Must not fetch twice')))
    assert siod.import_siod_snapshot('job3')['recovered']

def test_failed_pull_preserves_snapshot_and_last_success(monkeypatch,tmp_path):
    rows=parsed(tmp_path)
    monkeypatch.setattr(siod,'fetch_siod',lambda:(rows,{}))
    first=siod.import_siod_snapshot('ok')
    with Session.begin() as s: s.add(Job(id='failed',kind='siod-sync',status='running'))
    monkeypatch.setattr(siod,'fetch_siod',lambda:(_ for _ in ()).throw(SiodError('SIOD tidak dapat dihubungi')))
    siod.execute_siod_job('failed')
    with Session() as s:
        assert s.get(Job,'failed').status=='failed'
        assert s.get(Shipment,rows[0]['id']).active
        assert get_kv(s,'active_batch')['id']==first['batch_id']
        assert get_kv(s,'siod_status')['last_success']
        assert get_kv(s,'siod_status')['ok'] is False

def test_invalid_data_never_replaces_snapshot(monkeypatch,tmp_path):
    rows=parsed(tmp_path)
    monkeypatch.setattr(siod,'fetch_siod',lambda:(rows,{}))
    first=siod.import_siod_snapshot('ok')
    with pytest.raises(ImportErrorDetail): parsed(tmp_path,native_rows(distance='-1'))
    with Session() as s: assert get_kv(s,'active_batch')['id']==first['batch_id']

def test_connection_changed_during_fetch_does_not_publish_old_source(monkeypatch,tmp_path):
    rows=parsed(tmp_path)
    monkeypatch.setattr(siod,'fetch_siod',lambda:(rows,{}))
    first=siod.import_siod_snapshot('ok')
    monkeypatch.setattr(siod,'siod_connection',lambda:{'revision':'new-connection'})
    monkeypatch.setattr(siod,'fetch_siod',lambda:(rows,{'connection_revision':'old-connection'}))
    with pytest.raises(SiodError): siod.import_siod_snapshot('changed')
    with Session() as s: assert get_kv(s,'active_batch')['id']==first['batch_id']
