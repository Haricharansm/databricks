"""Fail-closed checks for the packaged, authenticated Azure reverse-proxy runtime.

The secret header is a boundary between the private container network and the
public authentication proxy, not a replacement for OIDC verification at the proxy.
"""
import hmac
import os
from urllib.parse import urlsplit


def validate_hosting(host, environ=None):
    env=os.environ if environ is None else environ
    mode=env.get('CROSSLAKE_HOSTING_MODE','local')
    if mode not in ('local','azure-appliance'):raise ValueError('Unknown hosting mode.')
    if mode=='local':return
    origin=urlsplit(env.get('CROSSLAKE_PUBLIC_ORIGIN',''))
    if origin.scheme!='https' or not origin.hostname or origin.port not in (None,443) or origin.path or origin.query or origin.fragment or origin.username or origin.password:
        raise ValueError('Azure appliance requires an exact HTTPS public origin.')
    token=env.get('CROSSLAKE_PROXY_TOKEN','')
    if len(token)<64:raise ValueError('Azure appliance requires a strong private proxy token.')
    if not env.get('MIGRATION_DB_PATH','').startswith('/data/'):
        raise ValueError('Azure appliance database must use the persistent /data mount.')


def authorized(headers,environ=None):
    env=os.environ if environ is None else environ
    if env.get('CROSSLAKE_HOSTING_MODE','local')=='local':return True
    expected=env.get('CROSSLAKE_PROXY_TOKEN','')
    origin=urlsplit(env.get('CROSSLAKE_PUBLIC_ORIGIN',''))
    supplied=headers.get('X-Crosslake-Proxy','')
    return (len(expected)>=64 and hmac.compare_digest(supplied.encode("utf-8"),expected.encode("utf-8"))
            and headers.get('Host','').lower()==origin.netloc.lower()
            and headers.get('X-Forwarded-Proto','').lower()=='https')
