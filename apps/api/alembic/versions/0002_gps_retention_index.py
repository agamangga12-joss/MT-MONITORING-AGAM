"""Index the timestamp used by GPS retention cleanup."""
from alembic import op
from sqlalchemy import inspect
revision='0002'
down_revision='0001'

def upgrade():
    # 0001 uses metadata.create_all, so a fresh installation may already have this index.
    if 'ix_gps_time' not in {index['name'] for index in inspect(op.get_bind()).get_indexes('gps_observations')}:
        op.create_index('ix_gps_time','gps_observations',['gps_time'])

def downgrade():
    op.drop_index('ix_gps_time',table_name='gps_observations')
