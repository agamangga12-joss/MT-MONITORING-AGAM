import hashlib
import json
import math
import time
from datetime import datetime, timezone, timedelta
import httpx
from sqlalchemy import select
from .db import Road, RouteCache, get_kv, set_kv
from .config import settings
from .secrets import integration_key
from .domain import dt, iso

def decode_polyline(value):
    points=[];index=lat=lng=0
    while index<len(value):
        changes=[]
        for _ in range(2):
            shift=result=0
            while True:
                b=ord(value[index])-63;index+=1;result|=(b&31)<<shift;shift+=5
                if b<32: break
            changes.append(~(result>>1) if result&1 else result>>1)
        lat+=changes[0];lng+=changes[1];points.append({'lat':lat/1e5,'lng':lng/1e5})
    return points

def parse_routes(payload):
    if not isinstance(payload,dict) or not isinstance(payload.get('routes',[]),list):
        raise ValueError('Format respons Google Routes tidak valid')
    parsed=[]
    for candidate in payload.get('routes',[]):
        if not isinstance(candidate,dict): continue
        # Proto3 omits scalar fields with their default value, including distance=0.
        distance=candidate.get('distanceMeters',0)
        polyline=candidate.get('polyline',{})
        if isinstance(distance,bool) or not isinstance(distance,(int,float)) or not math.isfinite(distance) or distance<0:
            continue
        encoded=polyline.get('encodedPolyline') if isinstance(polyline,dict) else None
        if not isinstance(encoded,str) or not encoded: continue
        try: geometry=decode_polyline(encoded)
        except (IndexError,ValueError,TypeError): continue
        if not geometry: continue
        parsed.append({'km':distance/1000,'geometry':geometry})
    if payload.get('routes') and not parsed:
        raise ValueError('Respons Google Routes tidak memuat geometri/jarak rute yang valid')
    return parsed

def segment_distance(a,b,c,d):
    # Project locally to meters; segment intersection plus endpoint distance.
    lat=math.radians((a['lat']+b['lat']+c['lat']+d['lat'])/4)
    def xy(p): return (p['lng']*111195*math.cos(lat),p['lat']*111195)
    a,b,c,d=map(xy,(a,b,c,d))
    def cross(p,q,r): return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    def distance(p,q,r):
        dx=r[0]-q[0];dy=r[1]-q[1];den=dx*dx+dy*dy
        t=max(0,min(1,((p[0]-q[0])*dx+(p[1]-q[1])*dy)/den)) if den else 0
        return math.hypot(p[0]-q[0]-t*dx,p[1]-q[1]-t*dy)
    if cross(a,b,c)*cross(a,b,d)<0 and cross(c,d,a)*cross(c,d,b)<0: return 0
    return min(distance(a,c,d),distance(b,c,d),distance(c,a,b),distance(d,a,b))

def blocked(points, roads):
    result=[]
    for road in roads:
        r=road.data; geometry=r['geometry']; hit=False
        for a,b in zip(points,points[1:]):
            for c,d in zip(geometry,geometry[1:]):
                if segment_distance(a,b,c,d)>r['width']: continue
                dot=(b['lat']-a['lat'])*(d['lat']-c['lat'])+(b['lng']-a['lng'])*(d['lng']-c['lng'])*math.cos(math.radians(a['lat']))**2
                if r['direction']=='BOTH' or (r['direction']=='AB' and dot>0) or (r['direction']=='BA' and dot<0): hit=True;break
            if hit: break
        if hit: result.append(road)
    return result

def google(s, origin, destination, via=None, alternatives=True):
    api_key=integration_key('google_routes_api_key')
    if not api_key: raise ValueError('Google Routes API key belum diisi')
    pause=get_kv(s,'routing_pause',{})
    if pause.get('until') and dt(pause['until'])>datetime.now(timezone.utc): raise ValueError('Kuota routing dibatasi; coba setelah '+pause['until'])
    loc=lambda p:{'location':{'latLng':{'latitude':p['lat'],'longitude':p['lng']}}}
    payload={'origin':loc(origin),'destination':loc(destination),'travelMode':'DRIVE','routingPreference':'TRAFFIC_UNAWARE','polylineQuality':'HIGH_QUALITY','languageCode':'id','units':'METRIC','computeAlternativeRoutes':alternatives and not via}
    if via: payload['intermediates']=[loc(p) for p in via]
    for attempt in range(3):
        try:
            resp=httpx.post('https://routes.googleapis.com/directions/v2:computeRoutes',json=payload,headers={'X-Goog-Api-Key':api_key,'X-Goog-FieldMask':'routes.distanceMeters,routes.polyline.encodedPolyline'},timeout=25)
            if resp.status_code==429:
                set_kv(s,'routing_pause',{'until':iso(datetime.now(timezone.utc)+timedelta(hours=1))})
                raise ValueError('Kuota Google Routes dibatasi selama satu jam')
            if resp.status_code in (401,403): raise ValueError('Google Routes menolak autentikasi')
            if resp.status_code>=500: raise httpx.TransportError('Provider sementara gagal')
            if resp.status_code!=200: raise ValueError('Google Routes gagal HTTP '+str(resp.status_code))
            return parse_routes(resp.json())
        except httpx.TransportError:
            if attempt==2: raise ValueError('Google Routes tidak dapat dihubungi')
            time.sleep(2**attempt)
    return []

def route(s,origin,destination):
    roads=[r for r in s.scalars(select(Road)) if r.data.get('active',True)]
    fingerprint=[(r.id,r.revision) for r in sorted(roads,key=lambda r:r.id)]
    key=hashlib.sha256(json.dumps([origin,destination,fingerprint],sort_keys=True).encode()).hexdigest()
    cached=s.get(RouteCache,key);now=datetime.now(timezone.utc)
    if cached and dt(cached.expires_at)>now: return cached.data
    result=None
    try:
        candidates=google(s,origin,destination);bad=[]
        if not candidates: raise ValueError('Google Routes tidak menemukan rute jalan untuk titik ini')
        for candidate in candidates:
            hits=blocked(candidate['geometry'],roads)
            if not hits: result={**candidate,'via':[],'diverted':False};break
            bad.extend(hits)
        if result is None:
            unique=list({r.id:r for r in bad}.values())[:4]
            plans=[[]]
            for road in unique:
                choices=[]
                if road.data['direction'] in ('AB','BOTH'): choices.append(road.data['forward_waypoints'])
                if road.data['direction'] in ('BA','BOTH'): choices.append(road.data['reverse_waypoints'])
                plans=[base+choice for base in plans for choice in choices if len(base+choice)<=20][:7]
            for via in plans:
                if not via: continue
                for candidate in google(s,origin,destination,via,False):
                    if not blocked(candidate['geometry'],roads): result={**candidate,'via':via,'diverted':True};break
                if result: break
        if result is None: raise ValueError('Rute tidak tersedia. Ruas menghalangi: '+', '.join(sorted({r.data['name'] for r in bad})))
        result.update(available=True,source='Google Routes',calculated_at=iso(now))
    except ValueError as e: result={'available':False,'note':str(e),'calculated_at':iso(now)}
    expiry=iso(now+timedelta(seconds=21600 if result['available'] else 60))
    if cached: cached.data=result;cached.expires_at=expiry
    else: s.add(RouteCache(key=key,expires_at=expiry,data=result))
    return result
