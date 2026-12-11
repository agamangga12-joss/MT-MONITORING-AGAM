import math
import re
from datetime import datetime, timedelta, timezone

WIB = timezone(timedelta(hours=7))
DEPOT = {'lat': -0.5004863899207542, 'lng': 102.94380102975123}
STAGES = ['IDLE', 'FILLING SHED', 'OTW SPBU', 'BONGKAR SPBU', 'OTW DEPOT', 'SUDAH SAMPAI DEPOT']

def plate(v): return re.sub('[^A-Z0-9]', '', str(v).upper())
def spbu(v): return re.sub(r'[.\s-]', '', str(v).strip().lstrip("'"))
def destinations(v): return list(dict.fromkeys(filter(None, (spbu(x) for x in re.split('[;,\n]', str(v))))))
def dt(v):
    if not v: return None
    d = v if isinstance(v, datetime) else datetime.fromisoformat(v)
    return d.replace(tzinfo=WIB) if d.tzinfo is None else d
def iso(v): return dt(v).astimezone(timezone.utc).isoformat() if v else None
def point(lat, lng):
    try:
        if lat is None or lng is None or lat == '' or lng == '': return False
        return math.isfinite(float(lat)) and math.isfinite(float(lng)) and abs(float(lat)) <= 90 and abs(float(lng)) <= 180
    except (ValueError, TypeError): return False
def meters(a,b):
    a1,b1 = math.radians(a['lat']), math.radians(b['lat'])
    h = math.sin((b1-a1)/2)**2 + math.cos(a1)*math.cos(b1)*math.sin(math.radians(b['lng']-a['lng'])/2)**2
    return 6371000*2*math.asin(min(1,math.sqrt(h)))
def gps_stamp(value, fetched):
    m = re.fullmatch(r'(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?', str(value).strip())
    if m:
        d = fetched.astimezone(WIB).replace(hour=int(m[1]), minute=int(m[2]), second=int(m[3] or 0), microsecond=0)
        if d > fetched+timedelta(seconds=60): d -= timedelta(days=1)
        return iso(d), True
    return iso(value), False
def fresh(g, now):
    return bool(g and point(g.get('lat'),g.get('lng')) and -60 <= (now-dt(g['gps_time'])).total_seconds() <= 600)
def travel(km): return km/30 + math.floor((km/30)/4)*.5
def choose_destination(ids, master):
    points=[]
    for code in ids:
        p = master.get(code)
        if not p or not point(p['lat'],p['lng']): return None, f'SPBU {code} belum memiliki koordinat valid'
        points.append({'code':code, **p})
    return (max(points,key=lambda p: meters(DEPOT,p)), '') if points else (None, 'SPBU tujuan kosong')
DEFAULT_RADII = {'spbu': 150, 'depot': 100}

def advance(state, shipment, g, now, radii=DEFAULT_RADII):
    state = dict(state)
    if not fresh(g,now): state['note']='GPS tidak valid, stale, atau future'; return state
    t=dt(g['gps_time']); gate=dt(shipment.get('gate_out'))
    if not gate or t<gate: state['note']='Menunggu Gate Out / GPS sebelum Gate Out'; return state
    if state.get('watermark') and t<=dt(state['watermark']): return state
    if not state.get('destination'): state['note']='Tujuan belum tersedia'; return state
    inside=meters(g,state['destination'])<=radii['spbu']
    if not state.get('clock_in') and inside: state['clock_in']=iso(t)
    elif state.get('clock_in') and not state.get('clock_out') and not inside and t>dt(state['clock_in']): state['clock_out']=iso(t)
    if state.get('clock_in') and state.get('clock_out') and not state.get('arrived_depot') and meters(g,DEPOT)<=radii['depot']: state['arrived_depot']=iso(t)
    state['watermark']=iso(t);state['note']=''
    return state
def calculate(source, state, now):
    actual=target='IDLE';rth=baseline=None
    if source and not source.get('returned_at'):
        if not source.get('gate_out'): actual=target='FILLING SHED'
        else:
            d=source['distance'];n=len(source['destinations']);o=d/60;u=o+o/4*.5+n*.75
            rth=d/30+o/4*.5*2+n*.75
            baseline=dt(source['gate_out'])+timedelta(hours=rth)
            h=(now-dt(source['shipment_at'])).total_seconds()/3600
            target=STAGES[5] if h>=rth else STAGES[2] if h<=o else STAGES[3] if h<=u else STAGES[4]
            actual=STAGES[5] if state.get('arrived_depot') else STAGES[4] if state.get('clock_out') else STAGES[3] if state.get('clock_in') else STAGES[2]
    status='IDLE' if actual=='IDLE' else 'On Track' if actual==STAGES[5] else 'Over RTH' if baseline and now>baseline else 'Delay' if STAGES.index(target)>STAGES.index(actual) else 'On Track'
    return dict(actual=actual,target=target,status=status,rth=rth,baseline_eta=iso(baseline),rule_version='legacy-v1')
