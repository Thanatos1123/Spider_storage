"""Copy verified files to unpublished Spider_storage drafts. Never publish or overwrite assets."""
import hashlib, json, os, re, subprocess, tempfile, time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from pathlib import Path
from urllib.parse import urlparse

repo = 'Thanatos1123/Spider_storage'
api = 'repos/' + repo

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def github(path, data=None):
    domain='api.github.com' if data is None else 'uploads.github.com'
    headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json'}
    if data is not None:
        headers['Content-Type']='application/octet-stream'
    request=Request('https://'+domain+'/'+api+path,data=data,headers=headers)
    for attempt in range(6):
        try:
            with build_opener(NoRedirect()).open(request,timeout=120) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code in (403,429):
                delay=int(error.headers.get('Retry-After','0'))
                if error.headers.get('X-RateLimit-Remaining')=='0':
                    delay=max(delay,int(error.headers.get('X-RateLimit-Reset','0'))-int(time.time())+10)
                if delay<=0 and 'rate limit' in error.read().decode(errors='replace').lower():
                    delay=60*(2**attempt)
                if not 0<delay<=3700: raise
            elif error.code>=500 and data is None:
                delay=5*(attempt+1)
            else:
                raise
            print('GitHub retry in',delay,'seconds',flush=True)
            time.sleep(delay)
        except (URLError,TimeoutError):
            if data is not None: raise
            time.sleep(10)
    raise RuntimeError('Retry budget exhausted')

def plan():
    rows = json.loads(Path('mapping.json').read_text())
    isolated = json.loads(Path('unlisted.json').read_text())
    assert len(rows)==3307 and len(isolated)==2
    for path, obj in isolated.items():
        name, folder, key = path.split('/')
        assert folder=='tracks' and key.isdecimal()
        rows['unlisted-'+key] = dict(obj, originalURL=f'https://raw.githubusercontent.com/fcensor-data/{name}/refs/heads/main/tracks/{key}')
    batches = [[] for _ in range(4)]
    for key, obj in sorted(rows.items()):
        url=obj['originalURL']
        track=key.removeprefix('unlisted-')
        assert track.isdecimal() and re.fullmatch(r'https://raw\.githubusercontent\.com/fcensor-data/FkCensorData_\d{2}/refs/heads/main/tracks/'+track+r'(\?v=\d+)?',url)
        assert 0<obj['bytes']<100_000_000 and re.fullmatch('[a-f0-9]{40}',obj['gitBlob'])
        batch = (int(urlparse(url).path.split('/')[2][-2:])-1)//6
        batches[batch].append((key,obj))
    assert all(0<len(b)<=1000 for b in batches)
    return batches

def verify(data, obj):
    assert len(data)==obj['bytes']
    assert hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==obj['gitBlob']
    return 'sha256:'+hashlib.sha256(data).hexdigest()

def draft(rid, tag):
    value=github('/releases/'+str(rid))
    assert value['draft'] and value['tag_name']==tag
    return value

def upload(batch, rid, items):
    tag='music-%02d'%batch
    value=draft(rid,tag)
    existing={a['name']:a for a in value['assets']}
    assert existing.keys()<=dict(items).keys()
    report={}
    with tempfile.TemporaryDirectory() as tmp:
        for i,(key,obj) in enumerate(items):
            if i%50==0:
                draft(rid,tag)
                print(tag,i,'/',len(items),flush=True)
            file=Path(tmp)/key
            subprocess.run(['curl','-fsS','--max-time','90','--retry','3','--max-filesize',str(obj['bytes']),'-o',str(file),obj['originalURL']],check=True,env={k:v for k,v in os.environ.items() if k!='GH_TOKEN'})
            digest=verify(file.read_bytes(),obj)
            if key not in existing:
                asset=github(f'/releases/{rid}/assets?name={key}',file.read_bytes())
                assert asset['name']==key and asset['digest']==digest and asset['size']==obj['bytes']
            file.unlink()
            report[key]=digest
    result=draft(rid,tag)
    assert len(result['assets'])==len(items)
    for asset in result['assets']:
        key=asset['name']
        assert asset['state']=='uploaded' and asset['digest']==report[key] and asset['size']==dict(items)[key]['bytes']
    print(tag,'verified',len(items))

if __name__=='__main__':
    batches=plan()
    n=int(os.environ.get('BATCH','0'))
    if n==0:
        print([len(b) for b in batches])
    else:
        assert 1<=n<=4 and os.environ['GITHUB_REPOSITORY']==repo and __debug__
        upload(n,int(os.environ['DRAFT']),batches[n-1])
