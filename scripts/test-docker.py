"""Read-only smoke checks for the Docker deployment (never prints passwords)."""
import json
import time
import urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
values={}
for line in (ROOT/'.env.docker').read_text().splitlines():
    if line and not line.startswith('#') and '=' in line:
        k,v=line.split('=',1);values[k]=v
base='http://127.0.0.1:'+values.get('DOCKER_WEB_PORT','3001')
results={}
# Protected endpoints now need a login: use the admin account given in .env.docker (SMOKE_USER / SMOKE_PASSWORD).
import http.cookiejar
jar=http.cookiejar.CookieJar();opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
login=urllib.request.Request(base+'/api/v1/auth/login',json.dumps({'username':values.get('SMOKE_USER','admin'),'password':values.get('SMOKE_PASSWORD','admin123')}).encode(),{'Content-Type':'application/json'})
opener.open(login,timeout=10).read()
for path in ['/','/api/v1/health','/api/v1/ready','/api/v1/system/status','/api/v1/monitoring']:
    with opener.open(base+path,timeout=10) as r:
        body=r.read();results[path]=r.status
        if path.endswith('/system/status'):
            data=json.loads(body)
            assert data['database']=='postgresql'
            assert data['worker'].get('heartbeat'), 'Worker heartbeat belum tersedia'
            assert all(secret.encode() not in body for key,secret in values.items() if key.endswith('PASSWORD'))
with urllib.request.urlopen('http://127.0.0.1:'+values.get('PGADMIN_PORT','5052')+'/misc/ping',timeout=20) as r:
    results['pgadmin']=r.status
print(json.dumps({'passed':True,'checks':results},indent=2))
