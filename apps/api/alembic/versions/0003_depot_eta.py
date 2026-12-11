"""Independent atomic ETA result per shipment, seeded from the legacy snapshot."""
from alembic import op
from sqlalchemy import select
from mtmonitor.db import DepotEta, KV
revision='0003'
down_revision='0002'

def upgrade():
    connection=op.get_bind()
    DepotEta.__table__.create(connection,checkfirst=True)
    legacy=connection.execute(select(KV.value).where(KV.key=='position_etas')).scalar() or {}
    existing=set(connection.execute(select(DepotEta.shipment_id)).scalars())
    for shipment_id,data in legacy.items():
        if shipment_id not in existing:
            connection.execute(DepotEta.__table__.insert().values(shipment_id=shipment_id,data=data))

def downgrade():
    DepotEta.__table__.drop(op.get_bind(),checkfirst=True)
