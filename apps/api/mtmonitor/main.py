import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException, Request, Response as FastResponse
from fastapi.responses import JSONResponse, Response
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict, SecretStr
from fastapi.exceptions import RequestValidationError
from sqlalchemy import select, text, delete
from sqlalchemy.exc import IntegrityError
from .config import settings, ROOT
from .db import Session, User, Repair, Vehicle, Spbu, Shipment, Batch, Road, Job, Tracking, Audit, RouteCache, get_kv, set_kv
from .domain import plate, spbu, iso, dt, point, DEPOT, fresh, DEFAULT_RADII
from .importer import parse_excel, ImportErrorDetail
from .services import monitoring, enqueue, repair_dict
from .routing import route, google
from .reports import READINESS, readiness
from .secrets import configured_integrations, update_integrations, FIELDS
from .shipment_batches import commit_snapshot, SnapshotConflict
from .secrets import public_siod_connection, update_siod_connection
from . import api_access, auth

class SiodConnectionInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    host:str=Field(min_length=1,max_length=253)
    port:int=Field(ge=1,le=65535,strict=True)
    user:str=Field(min_length=1,max_length=100)
    database:str|None=Field(default=None,max_length=100)
    password:SecretStr|None=None

app=FastAPI(title='MT & RTH Monitoring Local',version='0.1.0')
web_hosts=['127.0.0.1','localhost']
if settings.lan_host:
    web_hosts.append(settings.lan_host)
public_hosts=[h.strip().lower().split(':')[0] for h in settings.allowed_hosts.split(',') if h.strip()]
trusted_hosts={*web_hosts,'testserver'}
trusted_api_domains={'system-agam.my.id'}
app_hosts={*trusted_hosts,*public_hosts}
EXTERNAL_PATH='/api/v1/monitoring/posisi'

@app.middleware('http')
async def host_and_key_access(request:Request,call_next):
    # Same Host check as before for every endpoint. Only the external Posisi MT endpoint
    # may also be opened by a valid API key, so a key never reaches admin endpoints.
    host=request.headers.get('host','').split(':')[0].lower()
    trusted=host in trusted_hosts or (request.url.path==EXTERNAL_PATH and any(
        host==domain or host.endswith('.'+domain) for domain in trusted_api_domains))
    if request.url.path==EXTERNAL_PATH:
        if not api_access.authorize(request.headers,trusted):
            return JSONResponse({'code':'UNAUTHORIZED','message':'Akses ditolak. Sertakan API key yang valid pada header X-API-Key.','retryable':False},status_code=401)
    elif host not in app_hosts: return PlainTextResponse('Invalid host header',status_code=400)
    return await call_next(request)

# Endpoints that belong to exactly one page; the page permission is enforced here, not only in the UI.
def _page_for(method,path):
    if path.startswith(('/api/v1/system/siod','/api/v1/system/integrations','/api/v1/system/api-access')): return 'integration'
    if path.startswith('/api/v1/backups'): return 'backup'
    if method!='GET' and path.startswith('/api/v1/system/radii'): return 'system'
    return None

OPEN_PATHS={'/api/v1/health','/api/v1/ready','/api/v1/auth/login',EXTERNAL_PATH}
@app.middleware('http')
async def require_login(request:Request,call_next):
    # Every API route needs a logged-in session except health checks, login and the
    # external Posisi MT endpoint (which keeps its own host / API-key rules).
    path=request.url.path
    if request.method!='OPTIONS' and path.startswith('/api/') and path not in OPEN_PATHS:
        user=auth.user_for_token(request.cookies.get(auth.COOKIE))
        if not user: return JSONResponse({'code':'LOGIN_REQUIRED','message':'Silakan login terlebih dahulu.','retryable':False},status_code=401)
        request.state.user=user
        needed=_page_for(request.method,path)
        if needed and user['role']!='admin' and needed not in user['pages']:
            return JSONResponse({'code':'FORBIDDEN','message':'Peran Anda tidak memiliki akses ke halaman ini.','retryable':False},status_code=403)
    return await call_next(request)
origins=[f'http://{host}:{port}' for host in web_hosts for port in [settings.web_port,settings.api_port]]
origins+=[f'{scheme}://{host}{port}' for host in public_hosts for scheme in ('http','https') for port in ('',f':{settings.web_port}')]
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','PATCH','DELETE'],allow_headers=['Content-Type','Idempotency-Key'],allow_credentials=True)

@app.patch('/api/v1/system/siod')
def save_siod_connection(data:SiodConnectionInput):
    try: update_siod_connection(data.host,data.port,data.user,data.password.get_secret_value() if data.password else None,data.database)
    except ValueError as error: raise HTTPException(422,str(error))
    with Session.begin() as session:
        audit(session,'siod_connection_updated',{'host':data.host,'port':data.port,'user':data.user,'database':data.database,'password_changed':bool(data.password and data.password.get_secret_value())})
    return {'saved':True,'connection':public_siod_connection(),'configured':configured_integrations()['SIOD']}

@app.exception_handler(RequestValidationError)
async def validation_error(request,exc):
    return JSONResponse({'code':'VALIDATION_ERROR','message':'Data tidak valid','field_errors':[{'field':'.'.join(map(str,e['loc'])),'message':e['msg']} for e in exc.errors()]},status_code=422)

class IntegrationInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    api_key_elnusa:SecretStr|None=None
    api_key_petrofin:SecretStr|None=None
    google_routes_api_key:SecretStr|None=None
    siod_password:SecretStr|None=None
    clear:list[str]=Field(default_factory=list,max_length=4)

@app.patch('/api/v1/system/integrations')
def save_integrations(data:IntegrationInput):
    if any(name not in FIELDS for name in data.clear): raise HTTPException(422,'Nama integrasi tidak valid')
    updates={name:getattr(data,name).get_secret_value() for name in FIELDS if getattr(data,name) is not None}
    try: update_integrations(updates,data.clear)
    except ValueError: raise HTTPException(422,'API key tidak valid: isi tanpa karakter kontrol, maksimal 4096 karakter')
    with Session.begin() as s:
        audit(s,'integration_keys_updated',{'fields':sorted(set(updates)|set(data.clear))})
        s.execute(delete(RouteCache));set_kv(s,'position_etas',{});set_kv(s,'routing_pause',{})
    return {'saved':True,'configured':configured_integrations(),'message':'API key tersimpan. Berlaku untuk proses berikutnya tanpa restart.'}

@app.middleware('http')
async def local_mutations(request:Request,call_next):
    correlation=uuid.uuid4().hex[:12]
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        if origin and origin not in origins: return JSONResponse({'code':'ORIGIN_REJECTED','message':'Origin tidak diizinkan'},status_code=403)
        if request.headers.get('sec-fetch-site')=='cross-site': return JSONResponse({'code':'ORIGIN_REJECTED','message':'Permintaan lintas situs ditolak'},status_code=403)
    response=await call_next(request);response.headers['X-Correlation-ID']=correlation;return response

@app.exception_handler(HTTPException)
async def http_error(request,exc):
    detail=exc.detail if isinstance(exc.detail,dict) else {'code':'REQUEST_ERROR','message':str(exc.detail),'retryable':False}
    return JSONResponse(detail,status_code=exc.status_code)

@app.exception_handler(IntegrityError)
async def conflict(request,exc): return JSONResponse({'code':'CONFLICT','message':'Data berubah atau identitas sudah digunakan. Muat ulang dan coba kembali.','retryable':True},status_code=409)

def audit(s,action,data): s.add(Audit(action=action,data=data))
def require(row):
    if row is None: raise HTTPException(404,'Data tidak ditemukan')
    return row
def job_dict(j): return {k:getattr(j,k) for k in ['id','kind','status','requested_at','started_at','finished_at','result','error']}

@app.get('/api/v1/health')
def health(): return {'alive':True,'version':'0.1.0'}

@app.get('/api/v1/ready')
def ready():
    try:
        with Session() as s: s.execute(text('SELECT 1'));s.execute(select(Vehicle).limit(1))
        return {'ready':True}
    except Exception: raise HTTPException(503,'Database belum siap; jalankan migrasi')


def need_role(request:Request,*roles):
    user=request.state.user
    if user['role'] not in roles: raise HTTPException(403,'Peran Anda tidak memiliki akses untuk tindakan ini')
    return user

class LoginInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    username:str=Field(max_length=100)
    password:str=Field(max_length=200)

@app.post('/api/v1/auth/login')
def login(data:LoginInput,response:FastResponse):
    try: result=auth.login(data.username,data.password)
    except PermissionError as error: raise HTTPException(429,str(error))
    if not result: raise HTTPException(401,'Username atau password salah')
    token,user=result
    response.set_cookie(auth.COOKIE,token,max_age=auth.SESSION_HOURS*3600,httponly=True,samesite='lax',path='/')
    return {'user':user,'default_password':user['username']==auth.DEFAULT_ADMIN[0] and _has_default_password(user['id'])}

def _has_default_password(user_id):
    with Session() as s:
        u=s.get(User,user_id)
        return bool(u and auth.verify_password(auth.DEFAULT_ADMIN[1],u.password_hash))

@app.post('/api/v1/auth/logout')
def logout(request:Request,response:FastResponse):
    auth.logout(request.cookies.get(auth.COOKIE));response.delete_cookie(auth.COOKIE,path='/')
    return {'saved':True}

@app.get('/api/v1/auth/me')
def me(request:Request): return {'user':request.state.user}

ROLE_PATTERN='^(admin|dispatcher|rtso|mekanik)$'
class UserInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    username:str|None=Field(default=None,max_length=50)
    name:str=Field(default='',max_length=100)
    password:str|None=Field(default=None,max_length=128)
    role:str=Field(pattern=ROLE_PATTERN)
    active:bool=True

@app.get('/api/v1/users')
def list_users(request:Request):
    need_role(request,'admin')
    with Session() as s: return [auth.public_user(u) for u in s.scalars(select(User).order_by(User.username))]

def _admin_count(s): return len(list(s.scalars(select(User.id).where(User.role=='admin',User.active==True))))

@app.post('/api/v1/users',status_code=201)
def create_user(request:Request,data:UserInput):
    need_role(request,'admin')
    try: name=auth.normalize_username(data.username or '');password=auth.check_password(data.password or '')
    except ValueError as error: raise HTTPException(422,str(error))
    with Session.begin() as s:
        if s.scalar(select(User).where(User.username==name)): raise HTTPException(409,'Username sudah digunakan')
        user=User(id=uuid.uuid4().hex,username=name,name=data.name.strip(),password_hash=auth.hash_password(password),role=data.role,active=data.active)
        s.add(user);audit(s,'user_created',{'username':name,'role':data.role,'by':request.state.user['username']})
        return auth.public_user(user)

@app.patch('/api/v1/users/{user_id}')
def update_user(request:Request,user_id:str,data:UserInput):
    actor=need_role(request,'admin')
    with Session.begin() as s:
        user=require(s.get(User,user_id))
        if user.id==actor['id'] and (data.role!='admin' or not data.active): raise HTTPException(422,'Anda tidak dapat menurunkan peran atau menonaktifkan akun Anda sendiri')
        if user.role=='admin' and user.active and (data.role!='admin' or not data.active) and _admin_count(s)<=1: raise HTTPException(422,'Minimal harus ada satu akun admin aktif')
        revoke=data.role!=user.role or not data.active
        user.name=data.name.strip();user.role=data.role;user.active=data.active
        if data.password:
            try: user.password_hash=auth.hash_password(auth.check_password(data.password))
            except ValueError as error: raise HTTPException(422,str(error))
            revoke=True
        if revoke and user.id!=actor['id']: auth.revoke_user_sessions(s,user.id)
        audit(s,'user_updated',{'username':user.username,'role':user.role,'active':user.active,'password_changed':bool(data.password),'by':actor['username']})
        return auth.public_user(user)

@app.delete('/api/v1/users/{user_id}')
def delete_user(request:Request,user_id:str):
    actor=need_role(request,'admin')
    with Session.begin() as s:
        user=require(s.get(User,user_id))
        if user.id==actor['id']: raise HTTPException(422,'Anda tidak dapat menghapus akun Anda sendiri')
        if user.role=='admin' and user.active and _admin_count(s)<=1: raise HTTPException(422,'Minimal harus ada satu akun admin aktif')
        auth.revoke_user_sessions(s,user.id);s.delete(user)
        audit(s,'user_deleted',{'username':user.username,'by':actor['username']})
    return {'saved':True}

class RoleAccessInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    roles:dict[str,list[str]]

@app.get('/api/v1/role-access')
def get_role_access(request:Request):
    need_role(request,'admin')
    with Session() as s: return {'pages':[{'id':k,'label':v} for k,v in auth.PAGES.items()],'roles':auth.role_access(s)}

@app.patch('/api/v1/role-access')
def update_role_access(request:Request,data:RoleAccessInput):
    actor=need_role(request,'admin')
    if any(r not in auth.ROLES or r=='admin' for r in data.roles): raise HTTPException(422,'Peran tidak valid')
    with Session.begin() as s:
        try: roles=auth.save_role_access(s,{**auth.role_access(s),**data.roles})
        except ValueError as error: raise HTTPException(422,str(error))
        audit(s,'role_access_updated',{'roles':{r:roles[r] for r in data.roles},'by':actor['username']})
    return {'pages':[{'id':k,'label':v} for k,v in auth.PAGES.items()],'roles':roles}

REPAIR_ROLES=('admin','mekanik')
class RepairInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    plate:str=Field(min_length=1,max_length=30)
    description:str=Field(min_length=1,max_length=500)
    est_return:str=Field(min_length=1,max_length=40)

@app.get('/api/v1/repairs')
def list_repairs():
    now=datetime.now(timezone.utc)
    with Session() as s: return [repair_dict(r,now) for r in s.scalars(select(Repair).where(Repair.finished_at.is_(None)).order_by(Repair.est_return))]

@app.get('/api/v1/repairs/history')
def repair_history(limit:int=500):
    now=datetime.now(timezone.utc)
    with Session() as s: return [repair_dict(r,now) for r in s.scalars(select(Repair).where(Repair.finished_at.is_not(None)).order_by(Repair.finished_at.desc()).limit(max(1,min(limit,2000))))]

@app.post('/api/v1/repairs',status_code=201)
def add_repair(request:Request,data:RepairInput):
    user=need_role(request,*REPAIR_ROLES)
    p=plate(data.plate)
    try: est=iso(dt(data.est_return))
    except ValueError: raise HTTPException(422,'Est. Kembali Operasi tidak valid')
    description=data.description.strip()
    if not description: raise HTTPException(422,'Deskripsi kerusakan wajib diisi')
    with Session.begin() as s:
        vehicle=s.get(Vehicle,p)
        if not vehicle or not vehicle.active: raise HTTPException(422,'No. Polisi harus MT aktif yang terdaftar di Master MT')
        if s.scalar(select(Repair).where(Repair.plate==p,Repair.finished_at.is_(None))): raise HTTPException(409,'MT ini sudah ada di Daftar MT Rusak')
        repair=Repair(id=uuid.uuid4().hex,plate=p,description=description,est_return=est,created_by=user['username'])
        s.add(repair);audit(s,'repair_started',{'plate':p,'by':user['username']})
        return repair_dict(repair,datetime.now(timezone.utc))

@app.post('/api/v1/repairs/{repair_id}/finish')
def finish_repair(request:Request,repair_id:str):
    user=need_role(request,*REPAIR_ROLES)
    with Session.begin() as s:
        repair=require(s.get(Repair,repair_id))
        if repair.finished_at: raise HTTPException(409,'Perbaikan ini sudah ditandai selesai')
        repair.finished_at=datetime.now(timezone.utc).isoformat();repair.finished_by=user['username']
        audit(s,'repair_finished',{'plate':repair.plate,'by':user['username']})
        return repair_dict(repair,datetime.now(timezone.utc))

@app.get('/api/v1/monitoring')
def monitor():
    with Session() as s: return monitoring(s)

class PosisiMT(BaseModel):
    no_polisi: str
    eta_depot: datetime
    posisi_aktual: str

@app.get('/api/v1/monitoring/posisi', response_model=list[PosisiMT])
def posisi_mt():
    requested_at = datetime.now(timezone.utc)
    with Session() as session:
        rows = monitoring(session)['rows']
        positions = {
            row['plate']: (PosisiMT(no_polisi=row['plate'], eta_depot=requested_at, posisi_aktual='Unavailable') if row.get('maintenance')
                           else PosisiMT(no_polisi=row['plate'], eta_depot=row['depot_eta'] or requested_at, posisi_aktual=READINESS[row['actual']]))
            for row in rows
        }
        for plate_id in session.scalars(select(Vehicle.plate).where(Vehicle.active.is_(False))):
            positions[plate_id] = PosisiMT(no_polisi=plate_id, eta_depot=requested_at, posisi_aktual='Unavailable')
        return [positions[key] for key in sorted(positions)]

@app.get('/api/v1/vehicles/{police}/detail')
def detail(police:str):
    with Session() as s: return require(next((r for r in monitoring(s)['rows'] if r['plate']==plate(police)),None))

class VehicleInput(BaseModel):
    active:bool=True
    plate:str=Field(min_length=1,max_length=30)
    capacity:float=Field(gt=0,allow_inf_nan=False)

@app.get('/api/v1/vehicles')
def vehicles(include_inactive: bool=False):
    query = select(Vehicle).order_by(Vehicle.plate)
    if not include_inactive:
        query = query.where(Vehicle.active.is_(True))
    with Session() as s:
        return [{'plate':v.plate,'capacity':v.capacity,'active':v.active} for v in s.scalars(query)]

@app.post('/api/v1/vehicles')
def save_vehicle(data:VehicleInput):
    p=plate(data.plate)
    if not p: raise HTTPException(422,'Nomor polisi wajib')
    with Session.begin() as s:
        v=s.get(Vehicle,p)
        if v:
            v.capacity=data.capacity
            if 'active' in data.model_fields_set: v.active=data.active
        else: s.add(Vehicle(plate=p,capacity=data.capacity,active=data.active))
        audit(s,'vehicle_saved',{'plate':p})
    return {'saved':True}

class VehicleAvailability(BaseModel):
    active: bool

@app.patch('/api/v1/vehicles/{police}/availability')
def set_vehicle_availability(police:str, data:VehicleAvailability):
    with Session.begin() as s:
        vehicle = require(s.get(Vehicle,plate(police)))
        vehicle.active = data.active
        audit(s,'vehicle_availability_updated',{'plate':vehicle.plate,'active':data.active})
    return {'saved':True}

@app.delete('/api/v1/vehicles/{police}')
def remove_vehicle(police:str, remove_from_master:bool=False):
    with Session.begin() as s:
        vehicle = require(s.get(Vehicle,plate(police)))
        if remove_from_master:
            s.delete(vehicle)
            audit(s,'vehicle_removed',{'plate':vehicle.plate})
        else:
            vehicle.active=False
            audit(s,'vehicle_deactivated',{'plate':vehicle.plate})
    return {'saved':True}

class SpbuInput(BaseModel):
    code:str=Field(min_length=1,max_length=50)
    lat:float=Field(ge=-90,le=90,allow_inf_nan=False)
    lng:float=Field(ge=-180,le=180,allow_inf_nan=False)

@app.get('/api/v1/spbus')
def spbus():
    with Session() as s: return [{'code':v.code,'lat':v.lat,'lng':v.lng} for v in s.scalars(select(Spbu).where(Spbu.active==True).order_by(Spbu.code))]

@app.post('/api/v1/spbus')
def save_spbu(data:SpbuInput):
    code=spbu(data.code)
    if not code: raise HTTPException(422,'Nomor SPBU wajib')
    with Session.begin() as s:
        v=s.get(Spbu,code)
        if v: v.lat=data.lat;v.lng=data.lng;v.active=True
        else: s.add(Spbu(code=code,lat=data.lat,lng=data.lng))
        audit(s,'spbu_saved',{'code':code});enqueue(s,'tracking')
    return {'saved':True}

@app.delete('/api/v1/spbus/{code}')
def remove_spbu(code:str):
    with Session.begin() as s: require(s.get(Spbu,spbu(code))).active=False;audit(s,'spbu_deactivated',{'code':spbu(code)})
    return {'saved':True}

@app.post('/api/v1/shipment-imports/validate')
async def validate_import(file:UploadFile=File(...)):
    content=await file.read(10_000_001)
    try: rows=parse_excel(content,file.filename or '')
    except ImportErrorDetail as e: raise HTTPException(422,{'code':'SIOD_INVALID','message':str(e),'field_errors':e.errors[:200],'retryable':False})
    with Session.begin() as s:
        master=set(s.scalars(select(Vehicle.plate).where(Vehicle.active==True)));spbus=set(s.scalars(select(Spbu.code).where(Spbu.active==True)))
        old=set(s.scalars(select(Shipment.id).where(Shipment.active==True)));new={r['id'] for r in rows}
        summary={'rows':len(rows),'added':len(new-old),'updated':len(new&old),'removed':len(old-new),'unknown_vehicles':sorted({r['plate'] for r in rows}-master),'unknown_spbus':sorted({c for r in rows for c in r['destinations']}-spbus)}
        digest=hashlib.sha256(content).hexdigest()
        summary['identical_file_seen']=bool(s.scalar(select(Batch.id).where(Batch.file_hash==digest,Batch.status=='committed').limit(1)))
        batch=Batch(id=uuid.uuid4().hex,file_hash=digest,filename=(file.filename or 'SIOD')[:200],rows=rows,summary=summary)
        s.add(batch);s.flush()
        return {'id':batch.id,'summary':summary,'preview':rows[:8]}

@app.post('/api/v1/shipment-imports/{batch_id}/commit')
def commit_import(batch_id:str,request:Request):
    key=request.headers.get('idempotency-key') or batch_id
    if len(key)>200: raise HTTPException(422,'Idempotency key terlalu panjang')
    with Session.begin() as s:
        batch=require(s.get(Batch,batch_id))
        try: return commit_snapshot(s,batch,key)
        except SnapshotConflict as error: raise HTTPException(409,str(error))

@app.get('/api/v1/shipment-imports/{batch_id}')
def import_status(batch_id:str):
    with Session() as s:
        b=require(s.get(Batch,batch_id));return {'id':b.id,'status':b.status,'summary':b.summary,'created_at':b.created_at}

@app.post('/api/v1/jobs/{kind}',status_code=202)
def queue_job(kind:str):
    if kind not in ['gps-sync','tracking','eta','backup','siod-sync']: raise HTTPException(404,'Jenis job tidak dikenali')
    with Session.begin() as s: return job_dict(enqueue(s,kind))

@app.get('/api/v1/jobs/{job_id}')
def job_status(job_id:str):
    with Session() as s: return job_dict(require(s.get(Job,job_id)))

class LocationRadii(BaseModel):
    model_config = ConfigDict(extra='forbid')
    spbu: int = Field(gt=0, strict=True, le=20015087)
    depot: int = Field(gt=0, strict=True, le=20015087)

@app.patch('/api/v1/system/radii')
def save_location_radii(data: LocationRadii):
    radii = data.model_dump()
    with Session.begin() as session:
        set_kv(session, 'location_radii', radii)
        audit(session, 'location_radii_updated', radii)
    return radii

class ApiAccessModes(BaseModel):
    model_config=ConfigDict(extra='forbid')
    api_key:bool
    trusted_host:bool

class ApiKeyInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=60)

def api_access_state(): return {'modes':api_access.access_modes(),'keys':api_access.list_keys(),'trusted_hosts':sorted(set(web_hosts)|trusted_api_domains|{f'*.{domain}' for domain in trusted_api_domains}),'endpoint':EXTERNAL_PATH}

@app.get('/api/v1/system/api-access')
def get_api_access(): return api_access_state()

@app.patch('/api/v1/system/api-access')
def save_api_access(data:ApiAccessModes):
    try: api_access.set_modes(data.api_key,data.trusted_host)
    except ValueError as error: raise HTTPException(422,str(error))
    with Session.begin() as session: audit(session,'api_access_modes_updated',data.model_dump())
    return api_access_state()

@app.post('/api/v1/system/api-access/keys',status_code=201)
def create_api_key(data:ApiKeyInput):
    try: created=api_access.create_key(data.name)
    except ValueError as error: raise HTTPException(422,str(error))
    with Session.begin() as session: audit(session,'api_key_created',{'id':created['id'],'name':created['name']})
    return {**api_access_state(),'created':created}

@app.delete('/api/v1/system/api-access/keys/{key_id}')
def delete_api_key(key_id:str):
    if not api_access.delete_key(key_id): raise HTTPException(404,'API key tidak ditemukan')
    with Session.begin() as session: audit(session,'api_key_deleted',{'id':key_id})
    return api_access_state()

@app.get('/api/v1/system/status')
def system_status():
    with Session() as s:
        return {'radii':get_kv(s,'location_radii',DEFAULT_RADII),'siod':{'enabled':settings.siod_enabled,'configured':configured_integrations()['SIOD'],'interval':settings.siod_interval,**public_siod_connection(),'preset':settings.siod_preset,'status':get_kv(s,'siod_status',{}),'schedule':get_kv(s,'schedule:siod-sync',{})},'database':s.bind.dialect.name,'time':iso(datetime.now(timezone.utc)),'depot':DEPOT,'worker':get_kv(s,'worker',{}),'providers':get_kv(s,'provider_health',{}),'configured':configured_integrations(),'intervals':{'gps':settings.gps_interval,'tracking':settings.tracking_interval},'schedules':{k:get_kv(s,'schedule:'+k,{}) for k in ['gps-sync','tracking']},'jobs':[job_dict(j) for j in s.scalars(select(Job).order_by(Job.requested_at.desc()).limit(30))]}

@app.get('/api/v1/reports/mt-readiness.xlsx')
def report():
    with Session() as s: snapshot=monitoring(s)
    count=sum(not r['depot_eta'] for r in snapshot['rows'])
    return Response(readiness(snapshot),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="MT_Readiness.xlsx"','X-ETA-Fallback-Count':str(count)})

class Coordinate(BaseModel):
    lat:float=Field(ge=-90,le=90,allow_inf_nan=False)
    lng:float=Field(ge=-180,le=180,allow_inf_nan=False)
class RoadInput(BaseModel):
    name:str=Field(min_length=1,max_length=150)
    reason:str=''
    points:list[Coordinate]=Field(min_length=2,max_length=22)
    mode:str='manual'
    width:float=Field(ge=1,le=500,allow_inf_nan=False)
    direction:str='BOTH'
    forward_waypoints:list[Coordinate]=Field(default_factory=list,max_length=20)
    reverse_waypoints:list[Coordinate]=Field(default_factory=list,max_length=20)
    active:bool=True
    revision:int=0
    preview_token:str=''

def road_payload(data):
    r=data.model_dump(exclude={'revision','preview_token'})
    if r['mode'] not in ('manual','road') or r['direction'] not in ('BOTH','AB','BA'): raise HTTPException(422,'Mode atau arah ruas tidak valid')
    if r['direction'] in ('BOTH','AB') and not r['forward_waypoints']: raise HTTPException(422,'Waypoint pengalihan AB wajib')
    if r['direction'] in ('BOTH','BA') and not r['reverse_waypoints']: raise HTTPException(422,'Waypoint pengalihan BA wajib')
    return r
def road_hash(r): return hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()

@app.get('/api/v1/restricted-roads')
def roads():
    with Session() as s: return [{'id':r.id,'revision':r.revision,**r.data} for r in s.scalars(select(Road))]

@app.post('/api/v1/restricted-roads/preview')
def preview_road(data:RoadInput):
    r=road_payload(data)
    with Session.begin() as s:
        geometry=r['points']
        if r['mode']=='road':
            candidates=google(s,geometry[0],geometry[-1],geometry[1:-1],False)
            if not candidates: raise HTTPException(422,'Geometri jalan tidak tersedia')
            geometry=candidates[0]['geometry']
        token=uuid.uuid4().hex
        set_kv(s,'road-preview:'+token,{'hash':road_hash(r),'geometry':geometry,'at':iso(datetime.now(timezone.utc))})
        return {'token':token,'geometry':geometry}

@app.post('/api/v1/restricted-roads')
@app.patch('/api/v1/restricted-roads/{road_id}')
def save_road(data:RoadInput,road_id:str|None=None):
    r=road_payload(data)
    with Session.begin() as s:
        if s.bind.dialect.name=='postgresql': s.execute(text('SELECT pg_advisory_xact_lock(734822)'))
        preview=get_kv(s,'road-preview:'+data.preview_token,{})
        if preview.get('hash')!=road_hash(r): raise HTTPException(409,'Preview berubah; lakukan preview ulang')
        road=s.get(Road,road_id) if road_id else None
        if road_id and not road: raise HTTPException(404,'Ruas tidak ditemukan')
        if road and road.revision!=data.revision: raise HTTPException(409,'Revision berubah; muat ulang ruas')
        if not road_id:
            # Stable identity for retrying the same preview token.
            road_id=hashlib.sha256(data.preview_token.encode()).hexdigest()[:32]
            existing=s.get(Road,road_id)
            if existing: return {'id':existing.id,'revision':existing.revision}
        r['geometry']=preview['geometry'];r['updated_at']=iso(datetime.now(timezone.utc))
        if road: road.revision+=1;road.data=r
        else: road=Road(id=road_id,data=r);s.add(road)
        s.execute(delete(RouteCache));set_kv(s,'position_etas',{});audit(s,'road_saved',{'id':road_id});enqueue(s,'eta');s.flush()
        return {'id':road.id,'revision':road.revision}

@app.delete('/api/v1/restricted-roads/{road_id}')
def remove_road(road_id:str,revision:int):
    with Session.begin() as s:
        road=require(s.get(Road,road_id))
        if road.revision!=revision: raise HTTPException(409,'Revision berubah; muat ulang')
        s.delete(road);s.execute(delete(RouteCache));set_kv(s,'position_etas',{});audit(s,'road_deleted',{'id':road_id})
    return {'saved':True}

@app.post('/api/v1/vehicles/{police}/route-jobs')
def vehicle_route(police:str):
    # Cached routes are served directly; missing routes are calculated by the ETA job.
    with Session.begin() as s:
        row=require(next((r for r in monitoring(s)['rows'] if r['plate']==plate(police)),None))
        if row['actual'] not in ('OTW SPBU','OTW DEPOT') or not row['gps_fresh']: return {'available':False,'note':'Rute aktif membutuhkan MT OTW dan GPS fresh'}
        dest=DEPOT if row['actual']=='OTW DEPOT' else row['tracking'].get('destination')
        if not dest: return {'available':False,'note':'Tujuan belum tersedia'}
        g=row['gps'];a={'lat':g['lat'],'lng':g['lng']};b={'lat':dest['lat'],'lng':dest['lng']}
        # No vendor HTTP call from the dashboard request path.
        from .routing import route as calculate_route
        import mtmonitor.routing as routing
        roads=[r for r in s.scalars(select(Road)) if r.data.get('active',True)]
        fingerprint=[(r.id,r.revision) for r in sorted(roads,key=lambda r:r.id)]
        key=hashlib.sha256(json.dumps([a,b,fingerprint],sort_keys=True).encode()).hexdigest()
        cached=s.get(RouteCache,key)
        if cached and (cached.data.get('available') or dt(cached.expires_at)>datetime.now(timezone.utc)): return cached.data
        job=enqueue(s,'eta');return {'available':False,'note':'Rute masuk antrean kalkulasi','job_id':job.id}

@app.get('/api/v1/backups')
def backups():
    folder=ROOT/'outputs/backups'
    return [{'name':p.name,'bytes':p.stat().st_size} for p in sorted(folder.glob('*.zip'),reverse=True)] if folder.exists() else []

@app.post('/api/v1/backups',status_code=202)
def backup_job():
    with Session.begin() as s: return job_dict(enqueue(s,'backup'))
