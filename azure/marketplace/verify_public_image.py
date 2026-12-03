"""Verify a GHCR release digest is anonymously pullable before packaging it."""
import argparse
import json
import re
import urllib.parse
import urllib.request


def verify(image):
    match=re.fullmatch(r'ghcr\.io/([a-z0-9_.-]+/[a-z0-9/_.-]+)@(sha256:[0-9a-f]{64})',image)
    if not match:raise ValueError('The release workflow supports immutable public GHCR images only.')
    repo,digest=match.groups()
    url='https://ghcr.io/token?'+urllib.parse.urlencode({'service':'ghcr.io','scope':'repository:'+repo+':pull'})
    with urllib.request.urlopen(url,timeout=30) as response:token=json.load(response)['token']
    req=urllib.request.Request('https://ghcr.io/v2/'+repo+'/manifests/'+digest,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'})
    with urllib.request.urlopen(req,timeout=30) as response:
        if response.headers.get('Docker-Content-Digest')!=digest:raise ValueError('Registry returned a different image digest.')
    return image

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('image');a=p.parse_args();verify(a.image);print('Release image is anonymously pullable by digest.')
