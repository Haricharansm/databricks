"""Online SQLite snapshot to private Blob Storage using the VM identity."""
import datetime
import json
from pathlib import Path
import sqlite3
import tempfile
import urllib.request
import urllib.parse


def token(resource):
    req=urllib.request.Request('http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource='+urllib.parse.quote(resource,safe=''),headers={'Metadata':'true'})
    with urllib.request.urlopen(req,timeout=15) as response:return json.load(response)['access_token']


def backup(config,source=Path('/var/lib/crosslake/data/migration.sqlite3')):
    if not source.is_file():raise RuntimeError('No migration database is available to back up.')
    with tempfile.TemporaryDirectory(prefix='crosslake-backup-') as directory:
        target=Path(directory)/'migration.sqlite3'
        with sqlite3.connect('file:'+str(source)+'?mode=ro',uri=True) as db,sqlite3.connect(target) as snapshot:db.backup(snapshot)
        with sqlite3.connect(target) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Backup integrity check failed.')
        stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        request=urllib.request.Request('https://'+config['storageAccount']+'.blob.core.windows.net/backups/'+stamp+'.sqlite3',data=target.read_bytes(),method='PUT',headers={
            'Authorization':'Bearer '+token('https://storage.azure.com/'),'x-ms-version':'2023-11-03','x-ms-blob-type':'BlockBlob','Content-Type':'application/octet-stream'})
        with urllib.request.urlopen(request,timeout=120) as response:
            if response.status!=201:raise RuntimeError('Blob backup upload failed.')
    print('Crosslake database backup completed.')

if __name__=='__main__':backup(json.loads(Path('/etc/crosslake/config.json').read_text()))
