"""Create local Docker credentials once without displaying passwords."""
from pathlib import Path
import os
import secrets
ROOT=Path(__file__).resolve().parents[1]
target=ROOT/'.env.docker'
if target.exists():
    print('.env.docker sudah ada; kredensial dipertahankan.')
else:
    values={'POSTGRES_PASSWORD':secrets.token_hex(24),'PGADMIN_EMAIL':'admin@example.com','PGADMIN_PASSWORD':secrets.token_urlsafe(24),'DOCKER_WEB_PORT':'3001','DOCKER_DB_PORT':'5435','PGADMIN_PORT':'5052'}
    with target.open('x',encoding='utf-8') as stream:
        stream.write('\n'.join(f'{k}={v}' for k,v in values.items())+'\n')
    os.chmod(target,0o600)
    print('.env.docker dibuat. Password hanya ada di file lokal tersebut.')
