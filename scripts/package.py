import hashlib,json,sys,zipfile,os
from pathlib import Path
out=Path('dist');out.mkdir(exist_ok=True)
def pack(name,files):
    path=out/name
    with zipfile.ZipFile(path,'w') as z:
        for f,p in sorted(files):
            i=zipfile.ZipInfo(f,(2026,1,1,0,0,0))
            z.writestr(i,p.read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
    return path
dll=Path('src/Cue.Plugin/bin/Release/net10.0/CuePreview.dll')
pkg=pack('CuePreview_0.12.0.0.zip',[('CuePreview.dll',dll),('logo.png',Path('assets/branding/logo.png'))])
worker=pack('CueWorker_0.12.0.zip',[(p.as_posix(),p) for p in Path('worker').glob('*') if p.is_file() and p.suffix in ('.py','.txt')])
base=os.getenv('CUE_CATALOG_BASE','').rstrip('/')
if base and not base.startswith('https://'):raise ValueError('Use HTTPS')
manifest=[dict(guid='159afcb2-4564-4a21-98e9-9de7a299bea2',name='Cue Preview',owner='WinstoneDev',category='General',
    overview='Private segment review. Separate worker required.',description='Observation only',imageUrl=base+'/logo.png',
    versions=[dict(version='0.12.0.0',targetAbi='12.4.0.0',changelog='Observation preview',sourceUrl=base+'/'+pkg.name,
        checksum=hashlib.md5(pkg.read_bytes()).hexdigest(),timestamp='2026-12-18T00:00:00Z')])]
(out/('manifest.json' if base else 'manifest.template.json')).write_text(json.dumps(manifest,indent=2))
(out/'logo.png').write_bytes(Path('assets/branding/logo.png').read_bytes())
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in (pkg,worker)))
