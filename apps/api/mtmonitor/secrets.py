"""Write-only integration settings, shared by API and worker without restart.

Secrets deliberately live outside the database and database backup archives.
On Linux the file is owner-readable only. Docker mounts its parent as a volume.
"""
import json
import os
import tempfile
import uuid
from pathlib import Path
from threading import Lock
from .config import ROOT, settings

SECRET_FILE = ROOT / 'outputs/secrets/integrations.json'
FIELDS = ('api_key_elnusa', 'api_key_petrofin', 'google_routes_api_key', 'siod_password')
WRITE_LOCK = Lock()

def saved_secrets():
    try:
        data = json.loads(SECRET_FILE.read_text(encoding='utf-8'))
        if not isinstance(data, dict): raise ValueError('Secret file invalid')
        return data
    except FileNotFoundError:
        return {}

def integration_key(name):
    if name not in FIELDS: raise ValueError('Unknown integration')
    data = saved_secrets()
    # Explicit empty value disables an environment-provided key.
    return data[name] if name in data else getattr(settings, name)

def configured_integrations():
    return {label: bool(integration_key(name)) for label, name in zip(
        ('Elnusa', 'Petrofin', 'Google Routes', 'SIOD'), FIELDS)}

def update_integrations(updates, clear=()):
    with WRITE_LOCK:
        data = saved_secrets()
        for name, value in updates.items():
            if name not in FIELDS: raise ValueError('Unknown integration')
            if value is not None:
                value = value if name=='siod_password' else value.strip()
                if not value or len(value)>4096 or any(ord(c)<32 for c in value):
                    raise ValueError('API key wajib diisi tanpa karakter kontrol, maksimal 4096 karakter')
                data[name] = value
                if name=='siod_password': data['siod_connection_revision']=uuid.uuid4().hex
        for name in clear:
            if name not in FIELDS: raise ValueError('Unknown integration')
            data[name] = ''
            if name=='siod_password': data['siod_connection_revision']=uuid.uuid4().hex
        _write_secret_data(data)

def _write_secret_data(data):
    SECRET_FILE.parent.mkdir(parents=True,exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.integrations-',dir=SECRET_FILE.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(data,stream)
            stream.flush();os.fsync(stream.fileno())
        os.chmod(temporary,0o600)
        os.replace(temporary,SECRET_FILE)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def siod_connection():
    data=saved_secrets()
    return {'host':data.get('siod_host',settings.siod_host),
            'port':data.get('siod_port',settings.siod_port),
            'user':data.get('siod_user',settings.siod_user),
            'database':data.get('siod_database',settings.siod_database),
            'password':data.get('siod_password',settings.siod_password),
            'revision':data.get('siod_connection_revision','env-default')}

def public_siod_connection():
    connection=siod_connection()
    return {key:connection[key] for key in ('host','port','user','database')}

def update_siod_connection(host,port,user,password=None,database=None):
    import ipaddress,re,uuid
    host=host.strip();user=user.strip()
    try: ipaddress.ip_address(host)
    except ValueError:
        if not host or len(host)>253 or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',label) for label in host.rstrip('.').split('.')):
            raise ValueError('Server harus berupa alamat IP atau hostname, tanpa protokol atau port')
    if type(port) is not int or not 1<=port<=65535: raise ValueError('Port harus 1 sampai 65535')
    if not user or len(user)>100 or any(ord(c)<32 for c in user): raise ValueError('Username SIOD tidak valid')
    if database is not None:
        database=database.strip()
        if not database or len(database)>100 or any(ord(c)<32 for c in database): raise ValueError('Database SIOD tidak valid')
    if password is not None and (len(password)>4096 or any(ord(c)<32 for c in password)):
        raise ValueError('Password SIOD tidak valid')
    with WRITE_LOCK:
        data=saved_secrets()
        changed=(host!=data.get('siod_host',settings.siod_host) or port!=data.get('siod_port',settings.siod_port)
                 or user!=data.get('siod_user',settings.siod_user)
                 or (database is not None and database!=data.get('siod_database',settings.siod_database))
                 or bool(password and password!=data.get('siod_password',settings.siod_password)))
        data.update(siod_host=host,siod_port=port,siod_user=user)
        if database is not None: data['siod_database']=database
        if changed: data['siod_connection_revision']=uuid.uuid4().hex
        if password: data['siod_password']=password
        _write_secret_data(data)
