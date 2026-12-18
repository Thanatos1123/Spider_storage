"""Copy verified files to unpublished Spider_storage drafts. Never publish or overwrite assets."""
import hashlib, json, os, re, subprocess, tempfile
from pathlib import Path
from urllib.parse import urlparse

repo = 'Thanatos1123/Spider_storage'
api = 'repos/' + repo

def github(path, *args):
    return json.loads(subprocess.check_output(['gh','api',api+path,*args]))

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
                subprocess.run(['gh','release','upload',tag,str(file),'--repo',repo],check=True)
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
