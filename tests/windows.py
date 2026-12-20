"""Exercise the actual FFmpeg path with late, shifted audio and cached retries."""
import os,sys,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'worker'))
import main,engine
import numpy as np

def check(root):
    os.environ['CUE_ROOTS']=str(root)
    media=[]
    for i,start in enumerate((45,62,34)):
        x=np.random.default_rng(i).normal(0,2000,120*16000)
        x[start*16000:(start+30)*16000]=np.random.default_rng(42).normal(0,2000,30*16000)
        path=root/f'{i}.mkv'
        subprocess.run([os.environ.get('CUE_FFMPEG','ffmpeg'),'-v','error','-f','lavfi','-i',
            'testsrc2=s=320x180:r=24:d=120','-f','s16le','-ar','16000','-ac','1','-i','pipe:0',
            '-c:v','libx264','-preset','ultrafast','-c:a','flac',str(path)],input=x.astype('<i2').tobytes(),check=True)
        media.append(dict(item=str(i),series='Example',number=i+1,path=str(path)))
    def run(profile='fast',ocr=False,n=3):
        return engine.analyse(root,dict(main.DEFAULT,profile=profile,ocr=ocr),media[:n],list(range(n)))
    fast=run()
    assert fast['scan']=='targeted' and fast['windows']==[[(42,78)],[(59,95)],[(31,67)]]
    with patch.object(engine,'decode',side_effect=AssertionError),patch.object(engine,'probe',side_effect=AssertionError):
        assert run()['candidates']==fast['candidates']
    full=run('compare')
    intros=lambda r:[(i['start'],i['end']) for i in r['candidates'] if i['role']=='Intro']
    assert intros(full)==intros(fast)==[(45,75),(46,74)]
    with patch.object(engine,'targeted',side_effect=ValueError):
        assert run()['fallback']=='Window decode failed'
    assert run(n=1)['fallback']=='No usable audio match'
    with patch.object(engine,'ocr') as reader:
        run(ocr=True)
        run(ocr=True)
        assert reader.call_count==1 and reader.call_args.args[-1]==[(42,78)]
    assert engine.offer() is None

with tempfile.TemporaryDirectory() as folder:
    check(Path(folder))
print('Windowed analysis OK')
