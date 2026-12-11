"""Offline controlled restore. Only safe backup filenames from outputs/backups are accepted."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.backup import create_backup,inspect_backup,pg_command
from mtmonitor.config import settings
from sqlalchemy.engine import make_url

def main():
    if len(sys.argv)!=2: raise SystemExit('Penggunaan: python scripts/restore.py NAMA_BACKUP.zip')
    name=sys.argv[1]
    if Path(name).name!=name or not name.endswith('.zip'): raise SystemExit('Gunakan nama arsip di outputs/backups, tanpa path')
    path=ROOT/'outputs/backups'/name
    meta,data=inspect_backup(path)
    if (meta['kind']=='sqlite') != settings.database_url.startswith('sqlite'): raise SystemExit('Jenis database backup berbeda')
    # Refuse restore while any launcher-owned service is still running.
    from runtime import live_processes
    if live_processes(): raise SystemExit('Hentikan layanan dengan stop-local.ps1 sebelum restore')
    print('Backup pra-restore:',create_backup()['filename'])
    with tempfile.TemporaryDirectory(dir=ROOT/'outputs') as tmp:
        dump=Path(tmp)/'database.dump';dump.write_bytes(data)
        if meta['kind']=='sqlite':
            with sqlite3.connect(dump) as src:
                if src.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise SystemExit('Database backup rusak')
                with sqlite3.connect(make_url(settings.database_url).database) as dst: src.backup(dst)
        else: pg_command('pg_restore','--clean','--if-exists','--no-owner','--no-acl','--single-transaction','-d',make_url(settings.database_url).database,str(dump),append_database=False)
    print('Restore selesai. Jalankan start-local.ps1.')
if __name__=='__main__': main()
