import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from .db import Vehicle, Spbu, Shipment, Tracking, TrackingEvent, Observation, Job, DepotEta, Road, Repair, get_kv, set_kv
from .domain import DEFAULT_RADII, calculate, choose_destination, dt, iso, advance, fresh, travel, DEPOT
from .routing import route

def enqueue(s,kind):
    existing=s.scalar(select(Job).where(Job.kind==kind,Job.status.in_(['queued','running'])))
    if existing:
        if kind=='eta' and existing.status=='running': set_kv(s,'eta_dirty',{'requested':True})
        return existing
    job=Job(id=uuid.uuid4().hex,kind=kind);s.add(job);s.flush();return job

def selected_gps(s):
    raw=get_kv(s,'gps_snapshot',{'rows':[]})['rows'];result={}
    for g in sorted(raw,key=lambda g:(g['gps_time'],g['provider']=='Elnusa')):
        if dt(g['gps_time'])>datetime.now(timezone.utc)+timedelta(seconds=60): continue
        result[g['plate']]=g
    return result

def eta_input_signature(actual,gps,destination):
    # A newer timestamp at the same position does not change the route inputs.
    # Discharging ETA depends on the frozen destination, not the GPS observation.
    origin={'lat':gps['lat'],'lng':gps['lng']} if gps and actual in ('OTW SPBU','OTW DEPOT') else None
    return [actual,origin,destination]

def eta_snapshots(s):
    result=dict(get_kv(s,'position_etas',{}))
    result.update({record.shipment_id:record.data for record in s.scalars(select(DepotEta))})
    return result

def restriction_revision(s):
    return sorted([[road.id,road.revision] for road in s.scalars(select(Road)) if road.data.get('active',True)])

def repair_dict(r,now):
    est=dt(r.est_return)
    return {'id':r.id,'plate':r.plate,'description':r.description,'est_return':iso(est),'started_at':r.started_at,
            'created_by':r.created_by,'finished_at':r.finished_at,'finished_by':r.finished_by,
            'overdue':bool(not r.finished_at and est and est<now)}

def open_repairs(s):
    now=datetime.now(timezone.utc)
    return {r.plate:repair_dict(r,now) for r in s.scalars(select(Repair).where(Repair.finished_at.is_(None)))}

def monitoring(s):
    now=datetime.now(timezone.utc);gps=selected_gps(s)
    latest={}
    for sh in s.scalars(select(Shipment).where(Shipment.active==True).order_by(Shipment.shipment_at)):
        latest[sh.plate]=sh
    states={t.shipment_id:t.state for t in s.scalars(select(Tracking))}
    etas=eta_snapshots(s);revision=restriction_revision(s)
    rows=[];repairs=open_repairs(s)
    for v in s.scalars(select(Vehicle).where(Vehicle.active==True).order_by(Vehicle.plate)):
        sh=latest.get(v.plate);source=sh.source if sh else None;state=states.get(sh.id,{}) if sh else {};g=gps.get(v.plate)
        calc=calculate(source,state,now);eta=etas.get(sh.id,{}) if sh else {}
        signature=eta_input_signature(calc['actual'],g,state.get('destination'))
        valid=bool(eta.get('eta') and eta.get('signature')==signature and eta.get('calculated_at')
                   and eta.get('restrictions_revision',revision)==revision)
        if calc['actual'] in ('OTW SPBU','OTW DEPOT') and not fresh(g,now): valid=False
        depot_eta=eta.get('eta')
        distance=eta.get('remaining_distance_km') if depot_eta else None
        calculated_at=eta.get('calculated_at') if depot_eta else None
        error=eta.get('last_error',eta.get('note',''))
        eta_state='fresh' if valid else 'updating' if depot_eta else 'waiting'
        note='' if valid else 'Sedang diperbarui; menampilkan hasil terakhir' if depot_eta else 'Menunggu kalkulasi ETA Depot'
        if error:
            eta_state='error'
            note=('Menampilkan hasil terakhir. ' if depot_eta else '')+'Perhitungan terbaru belum berhasil: '+error
        if calc['actual']=='SUDAH SAMPAI DEPOT':
            depot_eta=iso(now);distance=0;calculated_at=iso(now);eta_state='fresh';note='MT sudah sampai depot'
        if calc['actual'] in ('IDLE','FILLING SHED'):
            depot_eta=None;distance=None;calculated_at=None;eta_state='not_applicable'
            note='Tidak ada perjalanan aktif' if calc['actual']=='IDLE' else 'Menunggu Gate Out'
        repair=repairs.get(v.plate)
        if repair: calc['status']='Maintenance'
        rows.append(dict(plate=v.plate,capacity=v.capacity,maintenance=repair,**calc,shipment=source,shipment_id=sh.id if sh else None,tracking=state,gps=g,gps_fresh=fresh(g,now),
            position_eta=depot_eta,depot_eta=depot_eta,remaining_distance_km=distance,
            eta_state=eta_state,eta_note=note,eta_calculated_at=calculated_at,
            eta_last_attempt_at=eta.get('last_attempt_at'),eta_source_actual=eta.get('source_actual')))
    return {'rows':rows,'summary':{status:sum(r['status']==status for r in rows) for status in ('On Track','Delay','Over RTH','Maintenance','IDLE')},'calculated_at':iso(now)}

def track(s):
    radii = get_kv(s, 'location_radii', DEFAULT_RADII)
    master={p.code:{'lat':p.lat,'lng':p.lng} for p in s.scalars(select(Spbu).where(Spbu.active==True))}
    shipments=list(s.scalars(select(Shipment).where(Shipment.active==True).order_by(Shipment.plate,Shipment.shipment_at)))
    byplate={}
    for sh in shipments: byplate.setdefault(sh.plate,[]).append(sh)
    gps=selected_gps(s);count=0
    for p,group in byplate.items():
        for index,sh in enumerate(group):
            source=sh.source
            if not source.get('gate_out'): continue
            record=s.get(Tracking,sh.id)
            if not record: record=Tracking(shipment_id=sh.id,state={});s.add(record)
            state=dict(record.state)
            if not state.get('destination'):
                destination,note=choose_destination(source['destinations'],master)
                state['note']=note
                if destination: state['destination']=destination
            if not state.get('destination'): record.state=state;continue
            gate=source['gate_out'];end=source.get('returned_at');next_start=None
            if index+1<len(group):
                nxt=group[index+1].source;next_start=nxt.get('gate_out') or nxt['shipment_at']
            query=select(Observation).where(Observation.plate==p,Observation.gps_time>=gate).order_by(Observation.gps_time,Observation.provider.desc())
            if state.get('watermark'): query=query.where(Observation.gps_time>state['watermark'])
            if end: query=query.where(Observation.gps_time<=end)
            if next_start: query=query.where(Observation.gps_time<next_start)
            observations=[{'id':g.id,'provider':g.provider,'lat':g.lat,'lng':g.lng,'gps_time':g.gps_time} for g in s.scalars(query)]
            # Equal-time observations use configured baseline provider priority.
            bytime={}
            for g in observations:
                old=bytime.get(g['gps_time'])
                if old is None or g['provider']=='Elnusa': bytime[g['gps_time']]=g
            for g in bytime.values():
                if dt(g['gps_time'])>datetime.now(timezone.utc)+timedelta(seconds=60): continue
                state=persist_advance(s,sh,state,g,dt(g['gps_time']),radii)
            if index==len(group)-1 and not end and gps.get(p): state=persist_advance(s,sh,state,gps[p],datetime.now(timezone.utc),radii)
            record.state=state;count+=1
    return {'shipments_processed':count}

def persist_advance(s,sh,state,g,now,radii=DEFAULT_RADII):
    new=advance(state,sh.source,g,now,radii)
    for kind in ('clock_in','clock_out','arrived_depot'):
        if new.get(kind) and not state.get(kind): s.add(TrackingEvent(shipment_id=sh.id,event_type=kind,observed_at=new[kind],observation_id=g.get('id'),provider=g['provider']))
    return new

def calculate_eta_result(row,previous,router,revision):
    now=datetime.now(timezone.utc);actual=row['actual'];g=row['gps'];dest=row['tracking'].get('destination')
    signature=eta_input_signature(actual,g,dest)
    eta=None;note='';distance=None;legs_km=[];reused=False
    try:
        if actual=='SUDAH SAMPAI DEPOT': eta=iso(now);distance=0
        elif actual in ('OTW SPBU','BONGKAR SPBU','OTW DEPOT'):
            if not dest: note='Koordinat tujuan beku belum tersedia'
            elif actual!='BONGKAR SPBU' and not fresh(g,now): note='GPS tidak fresh'
            else:
                if (previous.get('eta') and previous.get('signature')==signature
                        and previous.get('restrictions_revision')==revision and previous.get('legs_km')):
                    legs_km=list(previous['legs_km']);reused=True
                else:
                    legs=[(g,dest),(dest,DEPOT)] if actual=='OTW SPBU' else [(dest,DEPOT)] if actual=='BONGKAR SPBU' else [(g,DEPOT)]
                    for a,b in legs:
                        result=router({'lat':a['lat'],'lng':a['lng']},{'lat':b['lat'],'lng':b['lng']})
                        if not result['available']: note=result['note'];break
                        legs_km.append(result['km'])
                if not note:
                    duration=(1 if actual in ('OTW SPBU','BONGKAR SPBU') else 0)+sum(travel(km) for km in legs_km)
                    eta=iso(now+timedelta(hours=duration));distance=sum(legs_km)
    except (KeyError,ValueError,TypeError,IndexError):
        note='Data rute/ETA tidak lengkap atau tidak valid';eta=None
    attempt={'last_attempt_at':iso(now),'last_error':note,'last_attempt_signature':signature}
    if eta:
        result={**attempt,'eta':eta,'remaining_distance_km':distance,'legs_km':legs_km,
                'restrictions_revision':revision,'note':'','calculated_at':iso(now),'signature':signature,'source_actual':actual}
    else:
        result={**previous,**attempt}
        if not previous.get('eta'): result.update(eta=None,note=note)
    return result,{'success':bool(eta),'reused':reused,'reason':note,'active':actual in ('OTW SPBU','BONGKAR SPBU','OTW DEPOT')}

def compute_etas(s):
    # Transactional compatibility helper. The worker uses the parallel per-MT runner.
    snapshot=monitoring(s);etas=eta_snapshots(s);revision=restriction_revision(s)
    count=available=0;unavailable=[]
    for row in snapshot['rows']:
        if not row['shipment_id']: continue
        result,stats=calculate_eta_result(row,etas.get(row['shipment_id'],{}),lambda a,b:route(s,a,b),revision)
        etas[row['shipment_id']]=result;count+=1
        if stats['success']: available+=1
        elif stats['active']: unavailable.append({'plate':row['plate'],'reason':stats['reason']})
    set_kv(s,'position_etas',etas)
    return {'calculated':count,'eta_available':available,'eta_unavailable':len(unavailable),'unavailable':unavailable}
