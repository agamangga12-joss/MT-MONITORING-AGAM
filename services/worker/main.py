import logging
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, text

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.db import Session, Job, set_kv, get_kv
from mtmonitor.config import settings
from mtmonitor.domain import iso, dt
from mtmonitor.services import enqueue, track, compute_etas
from mtmonitor.gps import sync
from mtmonitor.retention import purge_gps_history
from mtmonitor.eta_jobs import execute_eta_job
from mtmonitor.siod import execute_siod_job

def main():
    ROOT.joinpath('outputs').mkdir(exist_ok=True)
    handler=RotatingFileHandler(ROOT/'outputs/worker.log',maxBytes=2_000_000,backupCount=5,encoding='utf-8')
    logging.basicConfig(level=logging.INFO,handlers=[handler],format='%(asctime)s %(levelname)s %(message)s')
    # One worker owns the process-wide lock for its entire lifetime, including HTTP calls.
    lock=open(ROOT/'outputs/worker.lock','a+b');lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError: raise SystemExit('Worker project ini sudah aktif')
    with Session.begin() as s:
        for job in s.scalars(select(Job).where(Job.status=='running')): job.status='queued'
    eta_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="eta-job")
    siod_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="siod-job")
    while True:
        try:
            with Session.begin() as s:
                now=datetime.now(timezone.utc)
                set_kv(s,'worker',{'heartbeat':iso(now),'pid':os.getpid()})
                daily=get_kv(s,'daily_backup',{})
                if daily.get('day')!=now.date().isoformat():
                    enqueue(s,'backup');set_kv(s,'daily_backup',{'day':now.date().isoformat()})
                periodic=[('gps-retention',60),('gps-sync',settings.gps_interval),('tracking',settings.tracking_interval)]
                if settings.siod_enabled: periodic.insert(0,('siod-sync',settings.siod_interval))
                for kind,interval in periodic:
                    last=get_kv(s,'schedule:'+kind,{})
                    if not last.get('at') or (now-dt(last['at'])).total_seconds()>=max(10,interval):
                        enqueue(s,kind);set_kv(s,'schedule:'+kind,{'at':iso(now),'next_run':iso(now+timedelta(seconds=interval))})
                if get_kv(s,'eta_dirty',{}).get('requested'): enqueue(s,'eta')
                job=s.scalar(select(Job).where(Job.status=='queued').order_by(Job.requested_at).limit(1))
                job_id=job.id if job else None
                job_kind=job.kind if job else None
                if job:
                    job.status='running';job.started_at=iso(now)
                    if job.kind=='eta': set_kv(s,'eta_dirty',{})
            if job_id and job_kind=='siod-sync':
                siod_executor.submit(execute_siod_job,job_id)
                continue
            if job_id and job_kind=='eta':
                eta_executor.submit(execute_eta_job,job_id)
                continue
            if job_id:
                try:
                    with Session.begin() as s:
                        job=s.get(Job,job_id)
                        if job.kind=='gps-sync':
                            result=sync(s)
                            if result.get('ok'): enqueue(s,'tracking')
                        elif job.kind=='gps-retention': result=purge_gps_history(s)
                        elif job.kind=='tracking': result=track(s);enqueue(s,'eta')
                        elif job.kind=='backup':
                            from mtmonitor.backup import create_backup
                            result=create_backup()
                        else: raise ValueError('Jenis job tidak dikenali')
                        job.result=result;job.status='failed' if result.get('ok') is False else 'succeeded';job.error=result.get('message') if job.status=='failed' else None;job.finished_at=iso(datetime.now(timezone.utc))
                    logging.info('job=%s completed',job_id)
                except Exception as e:
                    logging.error('job=%s failed type=%s',job_id,type(e).__name__)
                    with Session.begin() as s:
                        job=s.get(Job,job_id);job.status='failed';job.error='Proses gagal: '+type(e).__name__;job.finished_at=iso(datetime.now(timezone.utc))
            else: time.sleep(2)
        except KeyboardInterrupt: break
        except Exception as e: logging.error('worker failure type=%s',type(e).__name__);time.sleep(5)

if __name__=='__main__': main()
