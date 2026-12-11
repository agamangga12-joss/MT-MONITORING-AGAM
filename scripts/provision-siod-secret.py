"""One-time internal provisioning; does not display the password or alter other keys."""
import json
import os
from pathlib import Path
import tempfile

source=Path('/tmp/siod-credential.json')
target=Path('/app/outputs/secrets/integrations.json')
incoming=json.loads(source.read_text(encoding='utf-8-sig'))
password=incoming.get('siod_password')
if not isinstance(password,str) or not password: raise SystemExit('Kredensial SIOD tidak valid')
target.parent.mkdir(parents=True,exist_ok=True)
values=json.loads(target.read_text()) if target.exists() else {}
values['siod_password']=password
fd,temporary=tempfile.mkstemp(dir=target.parent,prefix='.siod-')
try:
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(values,stream);stream.flush();os.fsync(stream.fileno())
    os.chmod(temporary,0o600);os.replace(temporary,target)
    try: source.unlink()
    except PermissionError: pass  # Docker cp may create a root-owned file in sticky /tmp.
finally:
    if os.path.exists(temporary): os.unlink(temporary)
print('Password SIOD tersimpan di volume lokal. Nilainya tidak ditampilkan.')
