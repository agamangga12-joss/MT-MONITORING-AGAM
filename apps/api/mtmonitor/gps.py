import math
from datetime import datetime, timezone, timedelta
import time
import httpx
from sqlalchemy import select
from .config import settings
from .secrets import integration_key
from .db import Vehicle, Observation, Audit, get_kv, set_kv
from .domain import plate, point, gps_stamp, dt, iso, meters
from .importer import norm
from .retention import gps_history_cutoff

def update_course(current, previous):
    """Keep a movement anchor so small GPS fluctuations do not rotate the arrow."""
    if not previous or current['gps_time'] < previous['gps_time']:
        return
    anchor = previous.get('course_anchor') or {k: previous[k] for k in ('lat','lng')}
    heading = previous.get('heading')
    if current['gps_time'] > previous['gps_time'] and meters(anchor, current) >= 15:
        lat1, lat2 = map(math.radians, (anchor['lat'], current['lat']))
        delta = math.radians(current['lng'] - anchor['lng'])
        east = math.sin(delta) * math.cos(lat2)
        north = math.cos(lat1)*math.sin(lat2) - math.sin(lat1)*math.cos(lat2)*math.cos(delta)
        heading = math.degrees(math.atan2(east, north)) % 360
        anchor = {k: current[k] for k in ('lat','lng')}
    current['course_anchor'] = anchor
    current['heading'] = heading

def sync(s):
    combined=[];health={};now=datetime.now(timezone.utc)
    for provider,key in [('Elnusa',integration_key('api_key_elnusa')),('Petrofin',integration_key('api_key_petrofin'))]:
        start=time.monotonic()
        try:
            if not key: raise ValueError('API key belum diisi')
            response=None
            for attempt in range(3):
                try:
                    response=httpx.get(f'https://be-notif.{provider.lower()}gps.com/api/getVehicleStatus',headers={'X-API-Key':key,'Accept':'application/json'},timeout=20)
                    if response.status_code in (401,403): raise ValueError('Autentikasi ditolak')
                    if response.status_code>=500: raise httpx.TransportError('Provider sementara gagal')
                    response.raise_for_status();break
                except httpx.TransportError:
                    if attempt==2: raise ValueError('Provider tidak dapat dihubungi')
                    time.sleep(2**attempt)
            data=response.json();data=data if isinstance(data,list) else data.get('data')
            if isinstance(data,dict): data=data.get('vehicles')
            if not isinstance(data,list): raise ValueError('Struktur respons tidak dikenali')
            for v in data:
                if not isinstance(v,dict): raise ValueError('Record kendaraan tidak sesuai')
                v={norm(k):value for k,value in v.items()}
                if not all(k in v for k in ['nopolisi','longitude','latitude','status','lastupdate']): raise ValueError('Field wajib GPS tidak lengkap')
                if not point(v['latitude'],v['longitude']): continue
                try: stamp,inferred=gps_stamp(v['lastupdate'],now)
                except (ValueError,TypeError,OverflowError): continue
                if not stamp: continue
                combined.append(dict(vehicle_status=str(v["status"]).strip() if v["status"] is not None else "",provider=provider,plate=plate(v['nopolisi']),lat=float(v['latitude']),lng=float(v['longitude']),gps_time=stamp,fetched_at=iso(now),inferred=inferred))
            health[provider]={'ok':True,'records':len(data),'last_success':iso(now),'last_attempt':iso(now),'duration':round(time.monotonic()-start,2)}
        except Exception as e:
            # Do not propagate HTTP errors containing request headers, URLs or credentials.
            message=str(e) if isinstance(e,ValueError) else 'Respons provider gagal atau tidak valid'
            previous=get_kv(s,'provider_health',{}).get(provider,{})
            health[provider]={**previous,'ok':False,'last_attempt':iso(now),'error':message,'duration':round(time.monotonic()-start,2)}
    set_kv(s,'provider_health',health)
    if len(health)!=2 or not all(h['ok'] for h in health.values()): return {'ok':False,'message':'Snapshot dipertahankan: salah satu provider gagal','providers':health}
    if not combined: return {'ok':False,'message':'Snapshot dipertahankan: respons gabungan kosong','providers':health}
    wanted=set(s.scalars(select(Vehicle.plate).where(Vehicle.active==True)));added=0;seen=set()
    cutoff=gps_history_cutoff(now)
    for g in combined:
        if g['plate'] not in wanted or not cutoff <= dt(g['gps_time']) <= now+timedelta(seconds=60): continue
        key=(g['provider'],g['plate'],g['gps_time'])
        if key in seen: continue
        seen.add(key)
        old=s.scalar(select(Observation).where(Observation.provider==key[0],Observation.plate==key[1],Observation.gps_time==key[2]))
        if old:
            if old.lat!=g['lat'] or old.lng!=g['lng']: s.add(Audit(action='gps_coordinate_conflict',data={'provider':key[0],'plate':key[1],'gps_time':key[2]}))
        else: s.add(Observation(**{key:value for key,value in g.items() if key != "vehicle_status"}));added+=1
    previous = {(g['provider'], g['plate']): g for g in get_kv(s, 'gps_snapshot', {'rows': []})['rows']}
    for g in combined:
        update_course(g, previous.get((g['provider'], g['plate'])))
    s.flush();set_kv(s,'gps_snapshot',{'rows':combined,'fetched_at':iso(now)})
    return {'ok':True,'records':len(combined),'history_added':added}
