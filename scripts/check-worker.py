from datetime import datetime, timezone
from mtmonitor.db import Session, get_kv
from mtmonitor.domain import dt
with Session() as session:
    heartbeat=get_kv(session,'worker',{}).get('heartbeat')
    if not heartbeat or (datetime.now(timezone.utc)-dt(heartbeat)).total_seconds()>300:
        raise SystemExit(1)
