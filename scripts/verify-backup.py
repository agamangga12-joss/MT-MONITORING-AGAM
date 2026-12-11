"""Restore latest PostgreSQL backup into a separate test database and compare table counts."""
import json
from pathlib import Path
import sys
import tempfile
import uuid
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.backup import create_backup,inspect_backup,pg_command
from mtmonitor.config import settings
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url

def main():
    result=create_backup();archive=ROOT/'outputs/backups'/result['filename'];meta,data=inspect_backup(archive)
    if meta['kind']!='postgresql': raise SystemExit('Verifier ini untuk PostgreSQL')
    name='mtmonitor_test_restore_'+uuid.uuid4().hex[:8]
    url=make_url(settings.database_url).set(database=name)
    pg_command('createdb','--maintenance-db=postgres',name,append_database=False)
    with tempfile.TemporaryDirectory(dir=ROOT/'outputs') as tmp:
        dump=Path(tmp)/'database.dump';dump.write_bytes(data)
        pg_command('pg_restore','--no-owner','--no-acl','--single-transaction','-d',name,str(dump),append_database=False)
    restored=create_engine(url);actual={}
    with restored.connect() as connection:
        for table in meta['counts']: actual[table]=connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()
    restored.dispose()
    report={'archive':archive.name,'test_database':name,'expected':meta['counts'],'actual':actual,'passed':actual==meta['counts']}
    (ROOT/'outputs/restore-verification.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
    if not report['passed']: raise SystemExit(1)
    # Test database deliberately retained for independent inspection.
if __name__=='__main__': main()
