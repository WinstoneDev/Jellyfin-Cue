from pathlib import Path
import tempfile,sys,os,subprocess,json,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'worker'))
from main import run,DEFAULT
from engine import offer
def generate(p,d=32):
    subprocess.run([os.environ.get('CUE_FFMPEG','ffmpeg'),'-v','error','-y','-f','lavfi','-i','testsrc2=size=160x96:rate=5','-f','lavfi','-i','anoisesrc=seed=42:sample_rate=8000','-t',str(d),'-c:v','mpeg4','-c:a','pcm_s16le',str(p)],check=True)
if __name__=='__main__':
 with tempfile.TemporaryDirectory() as t:
    root=Path(t)
    os.environ.update(CUE_ROOTS=t,CUE_SETTLE='0')
    def send(op,**kw):return run(root/'state',dict(op=op,**kw))
    def first():return send('list')['jobs'][0]
    rows=[]
    send('settings',settings=dict(DEFAULT,folders=['Lab']))
    for i in [1,2]:
        path=root/f'Orbit S01E0{i}.mkv'
        generate(path)
        rows.append(dict(folder='Lab',series='Orbit',title='Test',group='g',item=str(i),source=str(i),path=str(path),season=1,number=i))
        send('inventory',rows=rows)
        assert first()['state']=='waiting'
        if i==1:assert send('tick')=='Paused'
        send('launch',ids=[first()['id']])
        assert send('tick')=='Ready',first()
        if i==1:assert 'Singleton' in first()['notes']
    assert send('tick')=='Idle' and send('list')['jobs'][1]['state']=='waiting'
    r=first()
    assert all(v["role"]=="Unknown" for v in r["candidates"])
    assert r['cacheHits'] and r['candidates'] and offer() is None
    q=dict(id=r['id'],revision=r['revision'],action='accept',role='Intro',start=1,end=25,confirmed=True,index=0)
    v=dict(item='1',actor='test',id=r['id'],revision=r['revision'],index=-1,role='Recap',start=1,end=4,rating='missing')
    send('feedback',**v)
    assert not send('study')
    send('feedback',**v,research=True)
    assert len(send('study'))==1 and 'actor' not in send('study')[0]
    assert not send('visible',allowed=[])
    send('review',**q)
    assert not send('marks',item='1')
    send('review',**dict(q,publish=True,revision=first()['revision']))
    assert send('marks',item='1')==[dict(kind='Intro',start=1,end=25)]
    try:send('review',**dict(q,index=-1,publish=True,revision=first()['revision']))
    except ValueError:pass
    else:raise AssertionError()
    send('review',**dict(q,action='undo',revision=first()['revision']))
    assert not send('marks',item='1')
    try:send('review',**q)
    except ValueError:pass
    else:raise AssertionError()
    send('inventory',rows=rows)
    assert first()['state']=='done'
    assert first()['active'][0]['role']=='Intro'
    send('review',**dict(q,action='undo',revision=first()['revision']))
    assert not first()['active']
    extra=dict(q,index=-1,role='Recap',start=1,end=4,feedback=True,revision=first()['revision'])
    send('review',**extra)
    assert first()['curated'][-1]['role']=='Recap'
    from main import connect
    db=connect(root/'state')
    with db:db.execute("update jobs set state='running' where state='waiting'")
    db.close()
    send('pause')
    assert send('tick')=='Paused'
    send('launch',ids=[send('list')['jobs'][1]['id']])
    assert send('tick')=='Ready'
    assert send('tick')=='Idle'
    generate(Path(rows[0]['path']),31)
    send('inventory',rows=rows)
    assert first()['state']=='waiting' and not first()['history'][0]['current']
    send('inventory',rows=[])
    assert first()['state']=='offline' and first()['history']
    print('PASS')
