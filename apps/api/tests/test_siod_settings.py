import json
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from mtmonitor.main import app
from mtmonitor import secrets
from mtmonitor.db import Session,Audit
from mtmonitor.siod import ScheduledClient

client=TestClient(app)

def test_connection_settings_persist_without_exposing_password(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    response=client.patch('/api/v1/system/siod',json={'host':'siod.internal','port':6071,'user':'operator','password':'private-test-value'})
    assert response.status_code==200,response.text
    assert response.json()['connection']=={'host':'siod.internal','port':6071,'user':'operator','database':secrets.settings.siod_database}
    assert 'private-test-value' not in response.text
    settings=client.get('/api/v1/system/status').json()['siod']
    assert settings['host']=='siod.internal' and settings['port']==6071 and settings['user']=='operator'
    assert settings['configured'] and 'private-test-value' not in json.dumps(settings)
    connection=secrets.siod_connection()
    adapter=ScheduledClient(connection['password'],connection)
    assert (adapter.host,adapter.port,adapter.username,adapter.password)==('siod.internal',6071,'operator','private-test-value')
    with Session() as s:
        assert 'private-test-value' not in json.dumps([a.data for a in s.scalars(select(Audit))])

def test_blank_password_preserves_existing_and_api_keys_are_untouched(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    secrets.update_integrations({'api_key_elnusa':'elnusa-test-key','siod_password':'existing-password'})
    response=client.patch('/api/v1/system/siod',json={'host':'10.0.0.2','port':6070,'user':'new-user','password':''})
    assert response.status_code==200
    assert secrets.siod_connection()['password']=='existing-password'
    assert secrets.integration_key('api_key_elnusa')=='elnusa-test-key'
    secrets.update_integrations({'api_key_petrofin':'petrofin-test-key'})
    assert secrets.siod_connection()['host']=='10.0.0.2'
    assert secrets.siod_connection()['user']=='new-user'

@pytest.mark.parametrize('changes',[
    {'host':'http://10.0.0.1'},{'host':'10.0.0.1:6070'}, {'host':'bad host'},
    {'host':'..'},{'port':0},{'port':65536},{'port':True},{'user':' '},
    {'password':'secret\ncontrol'},
])
def test_invalid_settings_are_not_written_and_do_not_echo_secret(monkeypatch,tmp_path,changes):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    payload={'host':'10.0.0.1','port':6070,'user':'operator',**changes}
    response=client.patch('/api/v1/system/siod',json=payload)
    assert response.status_code==422
    assert 'secret\\ncontrol' not in response.text
    assert not secrets.SECRET_FILE.exists()

def test_settings_mutation_checks_origin(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    response=client.patch('/api/v1/system/siod',json={'host':'localhost','port':6070,'user':'test'},headers={'Origin':'https://foreign.example'})
    assert response.status_code==403 and not secrets.SECRET_FILE.exists()

def test_saving_unchanged_connection_does_not_invalidate_running_pull(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    secrets.update_siod_connection('10.0.0.1',6070,'operator','test-password')
    revision=secrets.siod_connection()['revision']
    secrets.update_siod_connection('10.0.0.1',6070,'operator')
    assert secrets.siod_connection()['revision']==revision
    secrets.update_integrations({'siod_password':'changed-password'})
    assert secrets.siod_connection()['revision']!=revision

def test_database_is_a_saved_setting_and_used_by_the_client(monkeypatch,tmp_path):
    monkeypatch.setattr(secrets,'SECRET_FILE',tmp_path/'settings.json')
    assert secrets.public_siod_connection()['database']==secrets.settings.siod_database  # env default until set
    old=secrets.siod_connection()['revision']
    response=client.patch('/api/v1/system/siod',json={'host':'10.0.0.1','port':6070,'user':'operator','database':'belitung','password':'pw-test'})
    assert response.status_code==200,response.text
    assert response.json()['connection']['database']=='belitung'
    assert client.get('/api/v1/system/status').json()['siod']['database']=='belitung'
    connection=secrets.siod_connection()
    assert connection['revision']!=old  # new database invalidates the previous snapshot
    assert ScheduledClient(connection['password'],connection).database=='belitung'
    # omitting the field keeps the saved database; blank or control characters are rejected
    assert client.patch('/api/v1/system/siod',json={'host':'10.0.0.1','port':6070,'user':'operator'}).status_code==200
    assert secrets.siod_connection()['database']=='belitung'
    for bad in (' ','a\nb'): assert client.patch('/api/v1/system/siod',json={'host':'10.0.0.1','port':6070,'user':'operator','database':bad}).status_code==422
    assert secrets.siod_connection()['database']=='belitung'
