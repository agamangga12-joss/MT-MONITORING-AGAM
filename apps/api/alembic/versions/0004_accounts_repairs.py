"""Accounts, login sessions and MT repair records (with the default admin account)."""
from alembic import op
from sqlalchemy.orm import Session as OrmSession
from mtmonitor.db import User, UserSession, Repair
from mtmonitor.auth import ensure_default_admin
revision='0004'
down_revision='0003'

def upgrade():
    connection=op.get_bind()
    for model in (User,UserSession,Repair): model.__table__.create(connection,checkfirst=True)
    session=OrmSession(bind=connection)
    ensure_default_admin(session);session.flush()

def downgrade():
    connection=op.get_bind()
    for model in (Repair,UserSession,User): model.__table__.drop(connection,checkfirst=True)
