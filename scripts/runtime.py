import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'outputs/runtime';RUNTIME.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.config import settings

def commandline(pid):
    result=subprocess.run(['powershell.exe','-NoProfile','-Command',f'Get-CimInstance Win32_Process -Filter "ProcessId = {int(pid)}" | Select-Object -ExpandProperty CommandLine'],capture_output=True,text=True)
    return result.stdout.strip()
def live_processes():
    record=RUNTIME/'processes.json'
    if not record.exists(): return []
    result=[]
    for item in json.loads(record.read_text()):
        cmd=commandline(item['pid'])
        if cmd and item['identity'].lower() in cmd.lower(): result.append(item)
    return result
def free_port(port):
    with socket.socket() as sock:
        try: sock.bind(('127.0.0.1',port))
        except OSError: raise SystemExit(f'Port {port} sedang dipakai; proses lain tidak dihentikan.')
def spawn(args,name,identity,cwd=ROOT):
    out=open(RUNTIME/(name+'.log'),'ab');err=open(RUNTIME/(name+'-error.log'),'ab')
    proc=subprocess.Popen(args,cwd=cwd,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
    return {'pid':proc.pid,'identity':identity,'name':name}
def main():
    action=sys.argv[1] if len(sys.argv)>1 else 'start'
    if action=='stop':
        for item in live_processes():
            subprocess.run(['taskkill.exe','/PID',str(item['pid']),'/T','/F'],capture_output=True)
        (RUNTIME/'processes.json').write_text('[]');print('Layanan MT Monitoring dihentikan. Database tetap hidup.');return
    if live_processes(): raise SystemExit('Layanan sudah berjalan. Buka http://127.0.0.1:'+str(settings.web_port))
    free_port(settings.api_port);free_port(settings.web_port)
    subprocess.run([sys.executable,'-m','alembic','-c',str(ROOT/'apps/api/alembic.ini'),'upgrade','head'],check=True,cwd=ROOT)
    records=[]
    try:
        api_runner=str(ROOT/'scripts/run_api.py')
        records.append(spawn([sys.executable,api_runner],'api',api_runner))
        worker=str(ROOT/'services/worker/main.py');records.append(spawn([sys.executable,worker],'worker',worker))
        node=subprocess.run(['where.exe','node.exe'],capture_output=True,text=True,check=True).stdout.splitlines()[0]
        vite=str(ROOT/'apps/web/node_modules/vite/bin/vite.js')
        records.append(spawn([node,vite,'--port',str(settings.web_port),'--strictPort'],'web',vite,ROOT/'apps/web'))
        (RUNTIME/'processes.json').write_text(json.dumps(records,indent=2))
        ready=False
        for _ in range(30):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{settings.api_port}/api/v1/ready',timeout=1) as r: ready=r.status==200
                with urllib.request.urlopen(f'http://127.0.0.1:{settings.web_port}',timeout=1) as r: ready=ready and r.status==200
                if ready: break
            except Exception: time.sleep(1)
        if not ready: raise RuntimeError('Layanan belum siap. Periksa outputs/runtime/*-error.log')
        print(f'Aplikasi: http://127.0.0.1:{settings.web_port}')
    except Exception:
        for item in records:
            subprocess.run(['taskkill.exe','/PID',str(item['pid']),'/T','/F'],capture_output=True)
        raise
if __name__=='__main__': main()
