import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.engine import make_url
from .config import settings, ROOT

def pg_tool(name):
    if os.name!='nt':
        binary=shutil.which(name)
        if not binary: raise ValueError('PostgreSQL client tool belum tersedia')
        return binary
    from dotenv import dotenv_values
    configured=dotenv_values(ROOT/'.env').get('PG_BIN') or os.environ.get('PG_BIN','')
    tool=Path(configured)/f'{name}.exe'
    if not tool.is_file(): raise ValueError('PG_BIN belum menunjuk direktori PostgreSQL bin')
    return str(tool)

def pg_command(name, *extra, database_url=None, append_database=True):
    url=make_url(database_url or settings.database_url)
    env=dict(os.environ)
    if url.password: env['PGPASSWORD']=url.password
    return subprocess.run([pg_tool(name),'-h',url.host or '127.0.0.1','-p',str(url.port or 5434),'-U',url.username or 'mtmonitor',*extra,*([url.database] if append_database else [])],env=env,capture_output=True,check=True)

def create_backup():
    folder=ROOT/'outputs/backups';folder.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    name='mtmonitor-'+stamp+'.zip';target=folder/name
    with tempfile.TemporaryDirectory(dir=ROOT/'outputs') as tmp:
        datafile=Path(tmp)/'database.dump'
        if settings.database_url.startswith('sqlite'):
            url=make_url(settings.database_url)
            with sqlite3.connect(url.database) as src,sqlite3.connect(datafile) as dst: src.backup(dst)
            kind='sqlite'
        else:
            pg_command('pg_dump','-Fc','--no-owner','--no-acl','-f',str(datafile));kind='postgresql'
        data=datafile.read_bytes()
    counts={}
    from .db import Base, engine
    with engine.connect() as connection:
        revision=connection.execute(text('SELECT version_num FROM alembic_version')).scalar() if inspect(connection).has_table('alembic_version') else '0001'
        for table in Base.metadata.sorted_tables:
            if table.name not in ('route_cache',): counts[table.name]=connection.execute(text(f'SELECT count(*) FROM "{table.name}"')).scalar()
    meta={'version':1,'app_version':'0.1.0','schema_revision':revision,'kind':kind,'created_at':stamp,'sha256':hashlib.sha256(data).hexdigest(),'counts':counts,'config':{'gps_interval':settings.gps_interval,'tracking_interval':settings.tracking_interval}}
    with zipfile.ZipFile(target.with_suffix('.partial'),'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('metadata.json',json.dumps(meta,indent=2));z.writestr('database.dump',data)
    target.with_suffix('.partial').replace(target)
    return {'filename':name,'bytes':target.stat().st_size,'counts':counts}

def inspect_backup(path):
    with zipfile.ZipFile(path) as z:
        if set(z.namelist())!={'metadata.json','database.dump'}: raise ValueError('Isi arsip tidak valid')
        meta=json.loads(z.read('metadata.json'));data=z.read('database.dump')
    if meta.get('version')!=1 or meta.get('schema_revision') not in ('0001','0002','0003'): raise ValueError('Versi backup tidak kompatibel')
    if hashlib.sha256(data).hexdigest()!=meta.get('sha256'): raise ValueError('Checksum backup tidak cocok')
    return meta,data
