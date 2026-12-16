"""Account login: PBKDF2 password hashes and opaque server-side session tokens."""
import hashlib
import hmac
import re
import secrets as token_source
import time
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, delete, func
from .db import Session, User, UserSession, get_kv, set_kv

COOKIE = 'mt_session'
ROLES = {'admin': 'Admin', 'dispatcher': 'Dispatcher', 'rtso': 'RTSO', 'mekanik': 'Mekanik'}
SESSION_HOURS = 12
ITERATIONS = 200_000
DEFAULT_ADMIN = ('admin', 'admin123')
FAIL_LIMIT, FAIL_WINDOW = 5, 300
_failures: dict[str, list[float]] = {}

def hash_password(password: str) -> str:
    salt = token_source.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), ITERATIONS).hex()
    return f'pbkdf2${ITERATIONS}${salt}${digest}'

def verify_password(password: str, stored: str) -> bool:
    try: _, iterations, salt, digest = stored.split('$')
    except ValueError: return False
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), int(iterations)).hex()
    return hmac.compare_digest(candidate, digest)

def normalize_username(value: str) -> str:
    name = (value or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9._-]{3,50}', name):
        raise ValueError('Username 3-50 karakter: huruf, angka, titik, garis bawah atau strip')
    return name

def check_password(value: str) -> str:
    if not value or len(value) < 6 or len(value) > 128:
        raise ValueError('Password minimal 6 karakter, maksimal 128 karakter')
    return value

# Pages the admin can grant or withhold per role. 'accounts' (Kelola Akun) is admin-only and not listed.
PAGES = {'monitor': 'Monitoring', 'vehicles': 'Master MT', 'spbus': 'Master SPBU', 'roads': 'Restricted Road',
         'repairs': 'Daftar MT Rusak', 'system': 'Status Sistem', 'integration': 'Integration Setting',
         'backup': 'Backup & Restore'}
ADMIN_PAGES = [*PAGES, 'accounts']
ACCESS_KEY = 'role_page_access'

def role_access(s) -> dict:
    """Pages per role. Admin always has everything; other roles default to every configurable page."""
    stored = get_kv(s, ACCESS_KEY, None) or {}
    out = {'admin': list(ADMIN_PAGES)}
    for role in ROLES:
        if role != 'admin':
            out[role] = [p for p in PAGES if p in stored.get(role, list(PAGES))]
    return out

def save_role_access(s, roles: dict) -> dict:
    clean = {}
    for role in ROLES:
        if role == 'admin': continue
        pages = roles.get(role, [])
        if any(p not in PAGES for p in pages): raise ValueError('Halaman tidak dikenal')
        clean[role] = [p for p in PAGES if p in pages]
    set_kv(s, ACCESS_KEY, clean)
    return role_access(s)

def public_user(u: User, s=None) -> dict:
    d = {'id': u.id, 'username': u.username, 'name': u.name, 'role': u.role,
         'role_label': ROLES.get(u.role, u.role), 'active': u.active, 'created_at': u.created_at}
    if s is not None: d['pages'] = role_access(s).get(u.role, [])
    return d

def ensure_default_admin(s) -> None:
    """Create admin/admin123 only while no account exists at all."""
    if s.scalar(select(func.count()).select_from(User)): return
    s.add(User(id=uuid.uuid4().hex, username=DEFAULT_ADMIN[0], name='Administrator',
               password_hash=hash_password(DEFAULT_ADMIN[1]), role='admin'))

def _hash_token(token: str) -> str: return hashlib.sha256(token.encode()).hexdigest()
def _now() -> datetime: return datetime.now(timezone.utc)

def throttled(username: str) -> bool:
    recent = [t for t in _failures.get(username, []) if time.monotonic() - t < FAIL_WINDOW]
    _failures[username] = recent
    return len(recent) >= FAIL_LIMIT

def login(username: str, password: str):
    """Return (token, user dict) or None. Raises PermissionError when throttled."""
    try: name = normalize_username(username)
    except ValueError: name = ''
    if throttled(name): raise PermissionError('Terlalu banyak percobaan gagal. Coba lagi dalam beberapa menit.')
    with Session.begin() as s:
        ensure_default_admin(s)
        user = s.scalar(select(User).where(User.username == name))
        ok = bool(user and user.active and verify_password(password, user.password_hash))
        if not user: verify_password(password, 'pbkdf2$1$00$00')  # keep timing similar
        if not ok:
            _failures.setdefault(name, []).append(time.monotonic())
            return None
        _failures.pop(name, None)
        token = token_source.token_urlsafe(32)
        s.execute(delete(UserSession).where(UserSession.expires_at < _now().isoformat()))
        s.add(UserSession(token_hash=_hash_token(token), user_id=user.id,
                          expires_at=(_now() + timedelta(hours=SESSION_HOURS)).isoformat()))
        return token, public_user(user, s)

def user_for_token(token: str | None):
    """Resolve a session cookie to a user dict (sliding expiry), or None."""
    if not token: return None
    with Session.begin() as s:
        row = s.get(UserSession, _hash_token(token))
        if not row: return None
        now = _now()
        if datetime.fromisoformat(row.expires_at) < now:
            s.delete(row); return None
        user = s.get(User, row.user_id)
        if not user or not user.active: return None
        if now - datetime.fromisoformat(row.last_seen) > timedelta(minutes=5):
            row.last_seen = now.isoformat()
            row.expires_at = (now + timedelta(hours=SESSION_HOURS)).isoformat()
        return public_user(user, s)

def logout(token: str | None) -> None:
    if not token: return
    with Session.begin() as s: s.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(token)))

def revoke_user_sessions(s, user_id: str) -> None:
    s.execute(delete(UserSession).where(UserSession.user_id == user_id))
