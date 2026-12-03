"""Idempotent single-node Azure appliance bootstrap; no embedded credentials."""
import base64
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from uuid import UUID

ROOT=Path('/etc/crosslake')
DATA=Path('/var/lib/crosslake')


def command(*args):return subprocess.run(args,check=True,stdout=subprocess.DEVNULL).returncode


def write(path,content,mode=0o600):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(content);path.chmod(mode)


def identity_token(resource):
    req=urllib.request.Request('http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource='+urllib.parse.quote(resource,safe=''),headers={'Metadata':'true'})
    with urllib.request.urlopen(req,timeout=15) as response:return json.load(response)['access_token']


def vault_secret(vault,name):
    # Role propagation is asynchronous. Never print tokens or response bodies.
    for attempt in range(60):
        try:
            req=urllib.request.Request('https://'+vault+'.vault.azure.net/secrets/'+name+'?api-version=7.4',headers={'Authorization':'Bearer '+identity_token('https://vault.azure.net')})
            with urllib.request.urlopen(req,timeout=15) as response:return json.load(response)['value']
        except (urllib.error.URLError,KeyError):
            if attempt==59:raise RuntimeError('Key Vault secret is unavailable; check identity role propagation and vault networking.') from None
            time.sleep(10)


def validate(config):
    for name in ('tenantId','clientId','operatorGroupId'):
        try:config[name]=str(UUID(config.get(name,'')))
        except ValueError:raise ValueError('Invalid identity configuration.') from None
    if not re.fullmatch(r'[a-z0-9-]+\.[a-z0-9]+\.cloudapp\.azure\.com',config.get('hostname','')):raise ValueError('Invalid public hostname.')
    if not re.fullmatch(r'[a-z0-9-]{3,24}',config.get('vaultName','')):raise ValueError('Invalid vault name.')
    for name in ('appImage','proxyImage','caddyImage'):
        if not re.fullmatch(r'[a-z0-9./_-]+@sha256:[0-9a-f]{64}',config.get(name,'')):raise ValueError('All images require immutable registry digests.')
    if not re.fullmatch(r'[a-z0-9]{3,24}',config.get('storageAccount','')):raise ValueError('Invalid backup account.')


def mount_data():
    device=Path('/dev/disk/azure/scsi1/lun0')
    for _ in range(60):
        if device.exists():break
        time.sleep(2)
    if not device.exists():raise RuntimeError('The dedicated LUN 0 data disk was not found.')
    DATA.mkdir(parents=True,exist_ok=True)
    result=subprocess.run(['blkid','-o','value','-s','TYPE',str(device)],capture_output=True,text=True)
    if result.returncode:
        signatures=subprocess.run(['wipefs','--no-act','--noheadings','--output','TYPE',str(device)],capture_output=True,text=True,check=True).stdout.strip()
        if signatures:raise RuntimeError('Refusing to format a disk containing unrecognized signatures.')
        command('mkfs.ext4','-L','crosslake-data',str(device))
    elif result.stdout.strip()!='ext4':raise RuntimeError('Expected an ext4 Crosslake data disk.')
    uuid=subprocess.run(['blkid','-o','value','-s','UUID',str(device)],capture_output=True,text=True,check=True).stdout.strip()
    fstab=Path('/etc/fstab');line='UUID='+uuid+' /var/lib/crosslake ext4 defaults,nofail 0 2\n'
    if line not in fstab.read_text():
        with fstab.open('a') as stream:stream.write(line)
    if subprocess.run(['mountpoint','-q',str(DATA)]).returncode:command('mount',str(DATA))
    for directory in ('data','caddy-data','caddy-config'):(DATA/directory).mkdir(exist_ok=True)
    os.chown(DATA/'data',10001,10001);(DATA/'data').chmod(0o700)


def unit(name,args,after='docker.service'):
    docker='/usr/bin/docker'
    text='''[Unit]
Description=Crosslake {name}
After={after}
Requires=docker.service
RequiresMountsFor=/var/lib/crosslake
[Service]
Restart=always
RestartSec=10
TimeoutStartSec=600
TimeoutStopSec=90
ExecStartPre=-{docker} rm -f crosslake-{name}
ExecStart={docker} run --rm --name crosslake-{name} {args}
ExecStop={docker} stop -t 60 crosslake-{name}
[Install]
WantedBy=multi-user.target
'''.format(name=name,after=after,docker=docker,args=args)
    write('/etc/systemd/system/crosslake-'+name+'.service',text,0o644)


def bootstrap(config):
    validate(config);mount_data()
    command('docker','network','inspect','crosslake') if subprocess.run(['docker','network','inspect','crosslake'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0 else command('docker','network','create','crosslake')
    for field in ('appImage','proxyImage','caddyImage'):command('docker','pull',config[field])
    # Persist cookie/signing boundary across application/container restarts.
    token_file=ROOT/'proxy-token'
    if not token_file.exists():write(token_file,secrets.token_hex(48))
    cookie_file=ROOT/'cookie-secret'
    if not cookie_file.exists():write(cookie_file,base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    proxy_token=token_file.read_text().strip();client_secret=vault_secret(config['vaultName'],'entra-client-secret')
    if '\n' in client_secret or '\r' in client_secret:raise ValueError('Unexpected client-secret format.')
    write(ROOT/'app.env','\n'.join(['CROSSLAKE_HOSTING_MODE=azure-appliance','CROSSLAKE_PUBLIC_ORIGIN=https://'+config['hostname'],'CROSSLAKE_PROXY_TOKEN='+proxy_token,'MIGRATION_DB_PATH=/data/migration.sqlite3','HOME=/tmp'])+'\n')
    write(ROOT/'proxy.env','\n'.join([
        'OAUTH2_PROXY_PROVIDER=entra-id','OAUTH2_PROXY_OIDC_ISSUER_URL=https://login.microsoftonline.com/'+config['tenantId']+'/v2.0',
        'OAUTH2_PROXY_CLIENT_ID='+config['clientId'],'OAUTH2_PROXY_CLIENT_SECRET='+client_secret,
        'OAUTH2_PROXY_COOKIE_SECRET='+cookie_file.read_text().strip(),'OAUTH2_PROXY_REDIRECT_URL=https://'+config['hostname']+'/oauth2/callback',
        'OAUTH2_PROXY_UPSTREAMS=http://crosslake-app:8765/','OAUTH2_PROXY_HTTP_ADDRESS=0.0.0.0:4180',
        'OAUTH2_PROXY_EMAIL_DOMAINS=*','OAUTH2_PROXY_ALLOWED_GROUPS='+config['operatorGroupId'],
        'OAUTH2_PROXY_SCOPE=openid profile email','OAUTH2_PROXY_REVERSE_PROXY=true','OAUTH2_PROXY_COOKIE_SECURE=true',
        'OAUTH2_PROXY_COOKIE_HTTPONLY=true','OAUTH2_PROXY_COOKIE_SAMESITE=lax','OAUTH2_PROXY_COOKIE_EXPIRE=8h',
        'OAUTH2_PROXY_COOKIE_REFRESH=30m','OAUTH2_PROXY_SKIP_PROVIDER_BUTTON=true','OAUTH2_PROXY_PASS_HOST_HEADER=true',
        'OAUTH2_PROXY_REQUEST_LOGGING=false','OAUTH2_PROXY_STANDARD_LOGGING=true','OAUTH2_PROXY_AUTH_LOGGING=false'])+'\n')
    # Caddy supplies the boundary header after removing anything from the client.
    write(ROOT/'Caddyfile',config['hostname']+' {\n header Strict-Transport-Security "max-age=31536000"\n request_body {\n  max_size 26MB\n }\n reverse_proxy crosslake-proxy:4180 {\n  header_up X-Crosslake-Proxy '+proxy_token+'\n  header_up X-Forwarded-Proto https\n }\n}\n')
    common='--network crosslake --cap-drop ALL --security-opt no-new-privileges --pids-limit 256 --read-only --log-opt max-size=10m --log-opt max-file=3 '
    unit('app',common+'--memory 3g --cpus 2 --tmpfs /tmp:rw,exec,nosuid,nodev,size=536870912 --env-file /etc/crosslake/app.env -v /var/lib/crosslake/data:/data '+config['appImage'])
    unit('proxy',common+'--memory 256m --tmpfs /tmp:rw,nosuid,nodev,size=16777216 --env-file /etc/crosslake/proxy.env '+config['proxyImage'],after='docker.service crosslake-app.service')
    unit('https',common+'--memory 256m --cap-add NET_BIND_SERVICE -p 80:80 -p 443:443 -v /etc/crosslake/Caddyfile:/etc/caddy/Caddyfile:ro -v /var/lib/crosslake/caddy-data:/data -v /var/lib/crosslake/caddy-config:/config '+config['caddyImage'],after='docker.service crosslake-proxy.service')
    write('/etc/systemd/system/crosslake-backup.service','''[Unit]
Description=Crosslake online database backup to private Azure Blob
After=crosslake-app.service
RequiresMountsFor=/var/lib/crosslake
[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 /etc/crosslake/backup.py
''',0o644)
    write('/etc/systemd/system/crosslake-backup.timer','''[Unit]
Description=Daily Crosslake database backup
[Timer]
OnCalendar=*-*-* 03:00:00 UTC
Persistent=true
RandomizedDelaySec=600
[Install]
WantedBy=timers.target
''',0o644)
    command('systemctl','daemon-reload')
    for name in ('app','proxy','https'):
        command('systemctl','enable','crosslake-'+name+'.service')
        command('systemctl','restart','crosslake-'+name+'.service')
    command('systemctl','enable','--now','crosslake-backup.timer')
    # Only inspect the private container network, never bypass public OIDC.
    for attempt in range(60):
        check=subprocess.run(['docker','exec','crosslake-app','python3','-c',
            'import os,urllib.request; r=urllib.request.Request("http://127.0.0.1:8765/api/health",headers={"Host":os.environ["CROSSLAKE_PUBLIC_ORIGIN"].split("//")[1],"X-Forwarded-Proto":"https","X-Crosslake-Proxy":os.environ["CROSSLAKE_PROXY_TOKEN"]}); urllib.request.urlopen(r,timeout=10).close()'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if check.returncode==0:break
        if attempt==59:raise RuntimeError('Private application readiness failed.')
        time.sleep(5)
    print('Crosslake private runtime started. Public HTTPS, Entra sign-in and backup restore must pass acceptance tests.')

if __name__=='__main__':
    try:bootstrap(json.loads((ROOT/'config.json').read_text()))
    except Exception as exc:
        # Provisioning logs must not receive cloud responses or secret values.
        print('Crosslake bootstrap failed ('+type(exc).__name__+'). Check service status and the deployment runbook.')
        raise SystemExit(1)
