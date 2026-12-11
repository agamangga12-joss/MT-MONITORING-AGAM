"""GPS history keeps three calendar dates in WIB, rather than a rolling 72 hours."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, select, update
from .db import Observation, TrackingEvent, Audit, set_kv
from .domain import WIB, iso

def gps_history_cutoff(now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('Waktu retensi wajib memiliki timezone')
    return (now.astimezone(WIB).replace(hour=0,minute=0,second=0,microsecond=0)
            - timedelta(days=2)).astimezone(timezone.utc)

def purge_gps_history(session, now=None):
    now = now or datetime.now(timezone.utc)
    cutoff = iso(gps_history_cutoff(now))
    expired_ids = select(Observation.id).where(Observation.gps_time < cutoff)
    # Events retain their latched time/provider; only the expired observation link is removed.
    detached = session.execute(update(TrackingEvent)
        .where(TrackingEvent.observation_id.in_(expired_ids))
        .values(observation_id=None),execution_options={'synchronize_session':False}).rowcount
    deleted = session.execute(delete(Observation).where(Observation.gps_time < cutoff),
        execution_options={'synchronize_session':False}).rowcount
    result = {'deleted':deleted,'event_links_detached':detached,
              'keep_from_wib':gps_history_cutoff(now).astimezone(WIB).isoformat(),
              'cutoff_utc':cutoff,'calculated_at':iso(now),'calendar_days':3,'timezone':'Asia/Jakarta'}
    set_kv(session,'gps_retention',result)
    if deleted:
        session.add(Audit(action='gps_history_retention',data=result))
    return result
