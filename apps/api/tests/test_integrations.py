import json
from fastapi.testclient import TestClient
from sqlalchemy import select
from mtmonitor.main import app
from mtmonitor.db import Session, Audit, RouteCache, set_kv, get_kv
from mtmonitor import secrets
from mtmonitor.gps import sync

client=TestClient(app)

def test_keys_write_only_persist_and_preserve(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'secrets/integrations.json')
    response=client.patch('/api/v1/system/integrations',json={'api_key_elnusa':'elnusa-test-secret','api_key_petrofin':'petrofin-test-secret'})
    assert response.status_code==200,response.text
    assert response.json()['configured']['Elnusa']
    assert 'test-secret' not in response.text
    assert secrets.integration_key('api_key_elnusa')=='elnusa-test-secret'
    response=client.patch('/api/v1/system/integrations',json={'google_routes_api_key':'routes-test-secret'})
    assert response.status_code==200
    assert secrets.integration_key('api_key_petrofin')=='petrofin-test-secret'
    status=client.get('/api/v1/system/status')
    assert 'test-secret' not in status.text
    with Session() as s:
        assert 'test-secret' not in json.dumps([a.data for a in s.scalars(select(Audit))])

def test_empty_keys_rejected_without_echo_and_no_partial_write(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'keys.json')
    for payload in [{'api_key_elnusa':' '},{'api_key_elnusa':'secret\ninvalid'},{'api_key_elnusa':{'secret':'hidden-input'}}]:
        response=client.patch('/api/v1/system/integrations',json=payload)
        assert response.status_code==422
        assert 'hidden-input' not in response.text and 'secret\\ninvalid' not in response.text
    assert not secrets.SECRET_FILE.exists()
    response=client.patch('/api/v1/system/integrations',headers={'Origin':'https://foreign.example'},json={'api_key_elnusa':'hidden-input'})
    assert response.status_code==403 and not secrets.SECRET_FILE.exists()

def test_new_key_invalidates_routing_errors_and_dynamic_reads(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'keys.json')
    with Session.begin() as s:
        s.add(RouteCache(key='x',expires_at='2099-01-01T00:00:00+00:00',data={'available':False}))
        set_kv(s,'routing_pause',{'until':'2099-01-01T00:00:00+00:00'})
    response=client.patch('/api/v1/system/integrations',json={'api_key_elnusa':'first'})
    assert response.status_code==200
    assert secrets.integration_key('api_key_elnusa')=='first'
    response=client.patch('/api/v1/system/integrations',json={'api_key_elnusa':'second'})
    assert response.status_code==200
    assert secrets.integration_key('api_key_elnusa')=='second'
    with Session() as s:
        assert s.get(RouteCache,'x') is None
        assert get_kv(s,'routing_pause')=={}

def test_clear_overrides_environment(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'keys.json')
    monkeypatch.setattr(secrets.settings,'api_key_elnusa','environment-test-secret')
    assert secrets.integration_key('api_key_elnusa')=='environment-test-secret'
    response=client.patch('/api/v1/system/integrations',json={'clear':['api_key_elnusa']})
    assert response.status_code==200 and not response.json()['configured']['Elnusa']
    assert secrets.integration_key('api_key_elnusa')==''
