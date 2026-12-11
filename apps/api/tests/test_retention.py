from datetime import timedelta
from sqlalchemy import select, func
import pytest
from mtmonitor.db import Session, Observation, TrackingEvent, Tracking, get_kv
from mtmonitor.domain import dt, iso
from mtmonitor.retention import gps_history_cutoff, purge_gps_history

@pytest.mark.parametrize('now,expected',[
    ('2026-11-18T00:00:00+07:00','2026-11-15T17:00:00+00:00'),
    ('2026-11-18T23:59:59+07:00','2026-11-15T17:00:00+00:00'),
    ('2026-11-19T00:00:00+07:00','2026-11-16T17:00:00+00:00'),
    ('2027-01-01T01:00:00+07:00','2026-12-29T17:00:00+00:00'),
])
def test_calendar_date_boundary(now,expected):
    assert iso(gps_history_cutoff(dt(now)))==expected

def test_cleanup_inclusive_boundary_preserves_events_and_state():
    now=dt('2026-11-18T12:00:00+07:00');cutoff=gps_history_cutoff(now)
    with Session.begin() as s:
        old=Observation(provider='Elnusa',plate='BM1',gps_time=iso(cutoff-timedelta(seconds=1)),fetched_at=iso(now),lat=0,lng=0)
        kept=Observation(provider='Elnusa',plate='BM1',gps_time=iso(cutoff),fetched_at=iso(now),lat=0,lng=1)
        s.add_all([old,kept]);s.flush()
        s.add(TrackingEvent(shipment_id='test',event_type='clock_in',observed_at=old.gps_time,observation_id=old.id,provider=old.provider))
        s.add(Tracking(shipment_id='test',state={'clock_in':old.gps_time,'watermark':kept.gps_time}))
    with Session.begin() as s:
        result=purge_gps_history(s,now)
        assert result['deleted']==1 and result['event_links_detached']==1
    with Session.begin() as s:
        assert s.scalar(select(func.count()).select_from(Observation))==1
        event=s.scalar(select(TrackingEvent))
        assert event.observation_id is None
        assert event.observed_at==iso(cutoff-timedelta(seconds=1))
        assert s.get(Tracking,'test').state['clock_in']==event.observed_at
        assert get_kv(s,'gps_retention')['calendar_days']==3
        assert purge_gps_history(s,now)['deleted']==0
