from datetime import datetime, timezone
from sqlalchemy import create_engine, JSON, String, UniqueConstraint, Index, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .config import settings

def now():
    return datetime.now(timezone.utc).isoformat()

engine = create_engine(settings.database_url, pool_pre_ping=True,
    connect_args={'check_same_thread': False, 'timeout': 30} if settings.database_url.startswith('sqlite') else {})
if settings.database_url.startswith('sqlite'):
    @event.listens_for(engine, 'connect')
    def sqlite_config(dbapi, _):
        dbapi.execute('PRAGMA journal_mode=WAL')
        dbapi.execute('PRAGMA foreign_keys=ON')
Session = sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase): pass

class Vehicle(Base):
    __tablename__ = 'vehicles'
    plate: Mapped[str] = mapped_column(primary_key=True)
    capacity: Mapped[float]
    active: Mapped[bool] = mapped_column(default=True)

class Spbu(Base):
    __tablename__ = 'spbus'
    code: Mapped[str] = mapped_column(primary_key=True)
    lat: Mapped[float]
    lng: Mapped[float]
    active: Mapped[bool] = mapped_column(default=True)

class Batch(Base):
    __tablename__ = 'import_batches'
    id: Mapped[str] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str | None] = mapped_column(unique=True)
    file_hash: Mapped[str]
    filename: Mapped[str]
    status: Mapped[str] = mapped_column(default='validated')
    rows: Mapped[list] = mapped_column(JSON)
    summary: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)

class Shipment(Base):
    __tablename__ = 'shipments'
    id: Mapped[str] = mapped_column(primary_key=True)
    plate: Mapped[str] = mapped_column(index=True)
    shipment_at: Mapped[str] = mapped_column(index=True)
    source: Mapped[dict] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (UniqueConstraint('plate', 'shipment_at'),)

class Tracking(Base):
    __tablename__ = 'tracking_states'
    shipment_id: Mapped[str] = mapped_column(primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)

class TrackingEvent(Base):
    __tablename__ = 'tracking_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    shipment_id: Mapped[str]
    event_type: Mapped[str]
    observed_at: Mapped[str]
    observation_id: Mapped[int | None]
    provider: Mapped[str]
    rule_version: Mapped[str] = mapped_column(default='legacy-v1')
    __table_args__ = (UniqueConstraint('shipment_id','event_type'),)

class Observation(Base):
    __tablename__ = 'gps_observations'
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str]
    plate: Mapped[str]
    gps_time: Mapped[str]
    fetched_at: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    inferred: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (UniqueConstraint('provider','plate','gps_time'), Index('ix_gps_plate_time','plate','gps_time'), Index('ix_gps_time','gps_time'))

class KV(Base):
    __tablename__ = 'app_settings'
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)

class Road(Base):
    __tablename__ = 'restricted_roads'
    id: Mapped[str] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(default=1)
    data: Mapped[dict] = mapped_column(JSON)

class RouteCache(Base):
    __tablename__ = 'route_cache'
    key: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)

class DepotEta(Base):
    __tablename__ = 'depot_etas'
    shipment_id: Mapped[str] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)

class Job(Base):
    __tablename__ = 'job_runs'
    id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(default='queued', index=True)
    requested_at: Mapped[str] = mapped_column(default=now)
    started_at: Mapped[str | None]
    finished_at: Mapped[str | None]
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None]

class Audit(Base):
    __tablename__ = 'audit_logs'
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(default=now)
    action: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)

class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(100), default='')
    password_hash: Mapped[str]
    role: Mapped[str]  # admin | dispatcher | rtso | mekanik
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str] = mapped_column(default=now)

class UserSession(Base):
    __tablename__ = 'user_sessions'
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(index=True)
    expires_at: Mapped[str]
    last_seen: Mapped[str] = mapped_column(default=now)

class Repair(Base):
    __tablename__ = 'repair_records'
    id: Mapped[str] = mapped_column(primary_key=True)
    plate: Mapped[str] = mapped_column(index=True)
    description: Mapped[str]
    est_return: Mapped[str]
    started_at: Mapped[str] = mapped_column(default=now)
    created_by: Mapped[str] = mapped_column(default='')
    finished_at: Mapped[str | None]
    finished_by: Mapped[str | None]
    # At most one open repair per plate (finished_at IS NULL).
    __table_args__ = (Index('uq_repair_open_plate', 'plate', unique=True,
                            sqlite_where=text('finished_at IS NULL'), postgresql_where=text('finished_at IS NULL')),)

def get_kv(s, key, default=None):
    row = s.get(KV, key)
    return row.value if row else default

def set_kv(s, key, value):
    row = s.get(KV, key)
    if row: row.value = value
    else: s.add(KV(key=key, value=value))
