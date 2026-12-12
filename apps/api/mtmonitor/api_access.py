"""Access control for the external Posisi MT endpoint: API keys and/or trusted host.

Keys are stored only as SHA-256 hashes in the secret file (outside the database and
backups). The full key is returned once, when it is generated.
"""
import hashlib
import hmac
import re
import secrets as token_source
import uuid
from datetime import datetime, timezone
from .secrets import saved_secrets, _write_secret_data, WRITE_LOCK

SECTION = 'api_access'
MAX_KEYS = 20
KEY_PREFIX = 'mtm_'
DEFAULT_MODES = {'api_key': False, 'trusted_host': True}

def _section(data):
    section = data.get(SECTION)
    if not isinstance(section, dict): section = {}
    modes = section.get('modes') if isinstance(section.get('modes'), dict) else {}
    keys = section.get('keys') if isinstance(section.get('keys'), list) else []
    return {'modes': {name: bool(modes.get(name, default)) for name, default in DEFAULT_MODES.items()},
            'keys': [k for k in keys if isinstance(k, dict) and k.get('id') and k.get('hash')]}

def _hash(key): return hashlib.sha256(key.encode('utf-8')).hexdigest()

def access_modes(): return _section(saved_secrets())['modes']

def list_keys():
    return [{'id': k['id'], 'name': k.get('name', ''), 'prefix': k.get('prefix', ''), 'created_at': k.get('created_at')}
            for k in _section(saved_secrets())['keys']]

def set_modes(api_key, trusted_host):
    if not (api_key or trusted_host):
        raise ValueError('Aktifkan minimal satu mode keamanan: API key atau Trusted host')
    with WRITE_LOCK:
        data = saved_secrets()
        section = _section(data)
        section['modes'] = {'api_key': bool(api_key), 'trusted_host': bool(trusted_host)}
        data[SECTION] = section
        _write_secret_data(data)
    return section['modes']

def create_key(name):
    name = (name or '').strip()
    if not name or len(name) > 60 or any(ord(c) < 32 for c in name):
        raise ValueError('Nama API wajib diisi, maksimal 60 karakter tanpa karakter kontrol')
    with WRITE_LOCK:
        data = saved_secrets()
        section = _section(data)
        if len(section['keys']) >= MAX_KEYS: raise ValueError(f'Batas {MAX_KEYS} API key tercapai; hapus key yang tidak dipakai')
        key = KEY_PREFIX + token_source.token_urlsafe(32)
        record = {'id': uuid.uuid4().hex[:12], 'name': name, 'prefix': key[:len(KEY_PREFIX) + 4],
                  'hash': _hash(key), 'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        section['keys'].append(record)
        data[SECTION] = section
        _write_secret_data(data)
    return {k: record[k] for k in ('id', 'name', 'prefix', 'created_at')} | {'key': key}

def delete_key(key_id):
    with WRITE_LOCK:
        data = saved_secrets()
        section = _section(data)
        remaining = [k for k in section['keys'] if k['id'] != key_id]
        if len(remaining) == len(section['keys']): return False
        section['keys'] = remaining
        data[SECTION] = section
        _write_secret_data(data)
    return True

def presented_key(headers):
    value = headers.get('x-api-key')
    if not value:
        match = re.fullmatch(r'Bearer\s+(\S+)', headers.get('authorization', ''), re.I)
        value = match.group(1) if match else ''
    return value if 0 < len(value) <= 200 else ''

def key_is_valid(presented):
    if not presented: return False
    digest = _hash(presented)
    return any([hmac.compare_digest(k['hash'], digest) for k in _section(saved_secrets())['keys']])

def authorize(headers, host_trusted):
    """True when an enabled mode accepts the request (trusted host OR valid key)."""
    modes = access_modes()
    if modes['trusted_host'] and host_trusted: return True
    return modes['api_key'] and key_is_valid(presented_key(headers))
