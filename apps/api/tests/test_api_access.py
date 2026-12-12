import json
from fastapi.testclient import TestClient
from sqlalchemy import select
from mtmonitor.main import app
from mtmonitor.db import Session, Audit
from mtmonitor import secrets

client=TestClient(app)
POSISI='/api/v1/monitoring/posisi'
OUTSIDE={'Host':'203.0.113.9'}

def isolate(monkeypatch,tmp_path): monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'secrets/integrations.json')

def make_key(name='ERP'):
    response=client.post('/api/v1/system/api-access/keys',json={'name':name})
    assert response.status_code==201,response.text
    return response.json()

def test_default_keeps_trusted_host_behavior(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    state=client.get('/api/v1/system/api-access').json()
    assert state['modes']=={'api_key':False,'trusted_host':True} and state['keys']==[]
    assert client.get(POSISI).status_code==200
    assert client.get(POSISI,headers=OUTSIDE).status_code==401
    assert client.get('/api/v1/health',headers=OUTSIDE).status_code==400

def test_generated_key_shown_once_and_stored_hashed(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    created=make_key()['created']
    key=created['key']
    assert key.startswith('mtm_') and created['prefix']==key[:8]
    assert key not in secrets.SECRET_FILE.read_text()
    assert key not in client.get('/api/v1/system/api-access').text
    with Session() as s: assert key not in json.dumps([a.data for a in s.scalars(select(Audit))])

def test_key_opens_only_posisi_for_outside_host(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    key=make_key()['created']['key']
    client.patch('/api/v1/system/api-access',json={'api_key':True,'trusted_host':True})
    assert client.get(POSISI,headers=OUTSIDE).status_code==401
    assert client.get(POSISI,headers={**OUTSIDE,'X-API-Key':key}).status_code==200
    assert client.get(POSISI,headers={**OUTSIDE,'Authorization':'Bearer '+key}).status_code==200
    assert client.get(POSISI,headers={**OUTSIDE,'X-API-Key':key+'x'}).status_code==401
    # A key never reaches admin endpoints.
    assert client.get('/api/v1/system/api-access',headers={**OUTSIDE,'X-API-Key':key}).status_code==400
    assert client.post('/api/v1/system/api-access/keys',json={'name':'x'},headers={**OUTSIDE,'X-API-Key':key}).status_code==400

def test_key_only_mode_rejects_trusted_host_without_key(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    key=make_key()['created']['key']
    assert client.patch('/api/v1/system/api-access',json={'api_key':True,'trusted_host':False}).status_code==200
    assert client.get(POSISI).status_code==401
    assert client.get(POSISI,headers={'X-API-Key':key}).status_code==200
    assert client.get(POSISI,headers={**OUTSIDE,'X-API-Key':key}).status_code==200

def test_trusted_host_only_ignores_keys_and_both_modes_accept_either(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    key=make_key()['created']['key']
    assert client.get(POSISI,headers={**OUTSIDE,'X-API-Key':key}).status_code==401  # api_key mode is off
    client.patch('/api/v1/system/api-access',json={'api_key':True,'trusted_host':True})
    assert client.get(POSISI).status_code==200
    assert client.get(POSISI,headers={**OUTSIDE,'X-API-Key':key}).status_code==200
    assert client.get(POSISI,headers=OUTSIDE).status_code==401

def test_at_least_one_mode_required(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    response=client.patch('/api/v1/system/api-access',json={'api_key':False,'trusted_host':False})
    assert response.status_code==422
    assert client.get('/api/v1/system/api-access').json()['modes']['trusted_host']

def test_revoked_key_stops_working_and_other_secrets_survive(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    client.patch('/api/v1/system/integrations',json={'api_key_elnusa':'elnusa-test-secret'})
    first=make_key('A')['created'];second=make_key('B')['created']
    client.patch('/api/v1/system/api-access',json={'api_key':True,'trusted_host':False})
    assert client.delete('/api/v1/system/api-access/keys/'+first['id']).status_code==200
    assert client.get(POSISI,headers={'X-API-Key':first['key']}).status_code==401
    assert client.get(POSISI,headers={'X-API-Key':second['key']}).status_code==200
    assert client.delete('/api/v1/system/api-access/keys/'+first['id']).status_code==404
    assert secrets.integration_key('api_key_elnusa')=='elnusa-test-secret'
    client.patch('/api/v1/system/integrations',json={'api_key_petrofin':'p'})
    assert client.get(POSISI,headers={'X-API-Key':second['key']}).status_code==200

def test_key_name_validation_and_limit(monkeypatch,tmp_path):
    isolate(monkeypatch,tmp_path)
    assert client.post('/api/v1/system/api-access/keys',json={'name':'  '}).status_code==422
    assert client.post('/api/v1/system/api-access/keys',json={'name':'x'*61}).status_code==422
    for index in range(20): make_key('k%d'%index)
    assert client.post('/api/v1/system/api-access/keys',json={'name':'extra'}).status_code==422
