"""Restore a downloaded Crosslake backup while its app container is stopped.

Run as root through the customer-controlled VM administration channel.
"""
import argparse
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile


def restore(source,destination=Path('/var/lib/crosslake/data/migration.sqlite3')):
    source=Path(source).resolve()
    if not source.is_file():raise ValueError('Select a downloaded backup file.')
    with sqlite3.connect('file:'+str(source)+'?mode=ro',uri=True) as db:
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Backup failed integrity validation.')
        if not {'runs','sources','events'} <= {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:raise ValueError('This is not a Crosslake database.')
    subprocess.run(['systemctl','stop','crosslake-app.service'],check=True)
    try:
        # Keep a pre-restore snapshot for rollback. Never delete the only copy.
        with tempfile.NamedTemporaryFile(dir=destination.parent,prefix='restore-',delete=False) as temp:staged=Path(temp.name)
        try:
            shutil.copyfile(source,staged);os.chown(staged,10001,10001);staged.chmod(0o600)
            if destination.exists():
                rollback=destination.with_suffix('.before-restore.sqlite3')
                with sqlite3.connect(destination) as old,sqlite3.connect(rollback) as snapshot:old.backup(snapshot)
                rollback.chmod(0o600)
            for suffix in ('-wal','-shm'):Path(str(destination)+suffix).unlink(missing_ok=True)
            os.replace(staged,destination)
        finally:staged.unlink(missing_ok=True)
    finally:subprocess.run(['systemctl','start','crosslake-app.service'],check=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('backup_file');a=p.parse_args();restore(a.backup_file)
