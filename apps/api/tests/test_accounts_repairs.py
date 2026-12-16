from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import select
from mtmonitor.main import app
from mtmonitor.db import Session, Vehicle, Repair, User
from mtmonitor.domain import WIB

def anonymous():
    c=TestClient(app);c.cookies.clear();return c
def login_as(username,password):
    c=anonymous();r=c.post('/api/v1/auth/login',json={'username':username,'password':password});assert r.status_code==200,r.text;return c
def make_user(admin,username,role,password='secret1'):
    r=admin.post('/api/v1/users',json={'username':username,'password':password,'role':role,'name':username});assert r.status_code==201,r.text;return r.json()
def add_vehicle(plate='BM1234AB'):
    with Session.begin() as s: s.add(Vehicle(plate=plate,capacity=32,active=True))
def future(hours): return (datetime.now(WIB)+timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%M')

def test_login_required_except_open_paths():
    c=anonymous()
    assert c.get('/api/v1/monitoring').status_code==401
    assert c.get('/api/v1/users').status_code==401
    assert c.get('/api/v1/health').status_code==200
    assert c.get('/api/v1/monitoring/posisi').status_code==200  # external API stays open
def test_default_admin_login_logout_and_wrong_password():
    c=anonymous()
    assert c.post('/api/v1/auth/login',json={'username':'admin','password':'salah'}).status_code==401
    r=c.post('/api/v1/auth/login',json={'username':'ADMIN','password':'admin123'})
    assert r.status_code==200 and r.json()['user']['role']=='admin' and r.json()['default_password'] is True
    assert 'httponly' in r.headers['set-cookie'].lower()
    assert c.get('/api/v1/auth/me').json()['user']['username']=='admin'
    c.post('/api/v1/auth/logout')
    assert c.get('/api/v1/auth/me').status_code==401
def test_login_throttle():
    c=anonymous()
    for _ in range(5): assert c.post('/api/v1/auth/login',json={'username':'admin','password':'x'}).status_code==401
    assert c.post('/api/v1/auth/login',json={'username':'admin','password':'admin123'}).status_code==429
def test_only_admin_manages_accounts_and_guards():
    admin=login_as('admin','admin123')
    make_user(admin,'budi','mekanik');make_user(admin,'sari','dispatcher')
    assert admin.post('/api/v1/users',json={'username':'budi','password':'secret1','role':'rtso'}).status_code==409
    assert admin.post('/api/v1/users',json={'username':'x','password':'secret1','role':'rtso'}).status_code==422
    budi=login_as('budi','secret1')
    assert budi.get('/api/v1/users').status_code==403
    assert budi.post('/api/v1/users',json={'username':'evil','password':'secret1','role':'admin'}).status_code==403
    users={u['username']:u for u in admin.get('/api/v1/users').json()}
    assert admin.delete('/api/v1/users/'+users['admin']['id']).status_code==422
    assert admin.patch('/api/v1/users/'+users['admin']['id'],json={'role':'rtso'}).status_code==422
    # role change / deactivation / password reset ends that user's sessions
    assert admin.patch('/api/v1/users/'+users['budi']['id'],json={'role':'mekanik','active':False}).status_code==200
    assert budi.get('/api/v1/auth/me').status_code==401
    assert anonymous().post('/api/v1/auth/login',json={'username':'budi','password':'secret1'}).status_code==401
    assert admin.delete('/api/v1/users/'+users['sari']['id']).status_code==200
def test_repair_flow_permissions_and_history():
    admin=login_as('admin','admin123');add_vehicle()
    make_user(admin,'budi','mekanik');make_user(admin,'sari','dispatcher')
    body={'plate':'bm 1234 ab','description':'Rem blong','est_return':future(5)}
    assert login_as('sari','secret1').post('/api/v1/repairs',json=body).status_code==403
    budi=login_as('budi','secret1')
    assert budi.post('/api/v1/repairs',json={**body,'plate':'ZZ9999'}).status_code==422   # not in master
    r=budi.post('/api/v1/repairs',json=body);assert r.status_code==201,r.text
    assert budi.post('/api/v1/repairs',json=body).status_code==409                         # no duplicates
    assert login_as('sari','secret1').get('/api/v1/repairs').json()[0]['plate']=='BM1234AB'
    rid=r.json()['id']
    assert login_as('sari','secret1').post(f'/api/v1/repairs/{rid}/finish').status_code==403
    assert budi.post(f'/api/v1/repairs/{rid}/finish').status_code==200
    assert budi.post(f'/api/v1/repairs/{rid}/finish').status_code==409
    assert budi.get('/api/v1/repairs').json()==[]
    h=budi.get('/api/v1/repairs/history').json();assert h[0]['finished_by']=='budi' and h[0]['finished_at']
    assert admin.post('/api/v1/repairs',json=body).status_code==201                         # admin allowed too
def test_overdue_flag():
    admin=login_as('admin','admin123');add_vehicle()
    admin.post('/api/v1/repairs',json={'plate':'BM1234AB','description':'x','est_return':future(-2)})
    assert admin.get('/api/v1/repairs').json()[0]['overdue'] is True
def test_maintenance_in_monitoring_api_and_report():
    import io, openpyxl
    admin=login_as('admin','admin123');add_vehicle()
    admin.post('/api/v1/repairs',json={'plate':'BM1234AB','description':'x','est_return':future(3)})
    data=admin.get('/api/v1/monitoring').json()
    assert data['rows'][0]['status']=='Maintenance' and data['summary']['Maintenance']==1
    assert data['rows'][0]['maintenance']['overdue'] is False
    pos=anonymous().get('/api/v1/monitoring/posisi').json()
    assert pos[0]['no_polisi']=='BM1234AB' and pos[0]['posisi_aktual']=='Unavailable'
    sheet=openpyxl.load_workbook(io.BytesIO(admin.get('/api/v1/reports/mt-readiness.xlsx').content)).active
    assert sheet['B2'].value=='UNAVAILABLE'
    admin.post(f"/api/v1/repairs/{admin.get('/api/v1/repairs').json()[0]['id']}/finish")
    assert admin.get('/api/v1/monitoring').json()['rows'][0]['status']=='IDLE'
    assert anonymous().get('/api/v1/monitoring/posisi').json()[0]['posisi_aktual']=='PARKING_DEPOT'

def test_allowed_public_host(monkeypatch):
    from mtmonitor import main
    monkeypatch.setattr(main,'app_hosts',{*main.app_hosts,'mt.example.test'})
    monkeypatch.setattr(main,'origins',[*main.origins,'https://mt.example.test'])
    c=anonymous()
    assert c.get('/api/v1/health',headers={'host':'mt.example.test'}).status_code==200
    assert c.get('/api/v1/health',headers={'host':'MT.Example.Test:443'}).status_code==200
    assert c.get('/api/v1/health',headers={'host':'evil.example.test'}).status_code==400
    # not a trusted host for the Posisi endpoint: its own rules (trusted host / API key) still apply
    assert c.get('/api/v1/monitoring/posisi',headers={'host':'mt.example.test'}).status_code==401
    r=c.post('/api/v1/auth/login',headers={'host':'mt.example.test','origin':'https://mt.example.test'},json={'username':'admin','password':'admin123'})
    assert r.status_code==200
    assert c.post('/api/v1/auth/login',headers={'host':'mt.example.test','origin':'https://evil.example.test'},json={'username':'admin','password':'admin123'}).status_code==403

def test_admin_manages_role_page_access():
    admin=login_as('admin','admin123')
    make_user(admin,'sari','dispatcher')
    sari=login_as('sari','secret1')
    assert 'integration' in sari.get('/api/v1/auth/me').json()['user']['pages']  # default: all but accounts
    assert 'accounts' not in sari.get('/api/v1/auth/me').json()['user']['pages']
    assert sari.get('/api/v1/role-access').status_code==403
    assert sari.patch('/api/v1/role-access',json={'roles':{'dispatcher':[]}}).status_code==403
    r=admin.patch('/api/v1/role-access',json={'roles':{'dispatcher':['monitor','repairs']}})
    assert r.status_code==200 and r.json()['roles']['dispatcher']==['monitor','repairs'] and 'backup' in r.json()['roles']['rtso']
    assert sari.get('/api/v1/auth/me').json()['user']['pages']==['monitor','repairs']
    assert sari.get('/api/v1/backups').status_code==403      # enforced server-side
    assert sari.get('/api/v1/system/api-access').status_code==403
    assert admin.get('/api/v1/backups').status_code==200
    assert admin.patch('/api/v1/role-access',json={'roles':{'admin':[]}}).status_code==422
    assert admin.patch('/api/v1/role-access',json={'roles':{'rtso':['accounts']}}).status_code==422
