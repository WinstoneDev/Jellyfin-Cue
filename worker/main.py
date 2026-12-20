"""One JSON line on stdin. The library inventory is supplied only by the host."""
import os,sys,json,sqlite3,time,hashlib,uuid,contextlib
from pathlib import Path
for name in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
    os.environ[name]='1'
VERSION='0.15.0+'+hashlib.sha256(b''.join(Path(__file__).with_name(k+'.py').read_bytes() for k in ('engine','kernels'))).hexdigest()[:10]
DEFAULT=dict(folders=[],exclude=[],start=0,end=24,refs=2,language='eng',profile='fast',ocr=False,days=30,mb=1024,ram=1536)
def hashkey(*a):
    return hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()
def allowed(path):
    p=Path(path).resolve(strict=True)
    roots=os.environ.get('CUE_ROOTS','').split(os.pathsep)
    if not any(r and Path(r).is_absolute() and p.is_relative_to(Path(r).resolve()) for r in roots):
        raise PermissionError()
    if not p.is_file() or p.suffix.lower() not in {'.mp4','.mkv','.avi','.mov','.ts','.m4v','.webm'}:
        raise ValueError()
    return p
def stamp(row):
    p=allowed(row['path'])
    s=p.stat()
    if not s.st_size or time.time()-s.st_mtime<float(os.environ.get('CUE_SETTLE','120')):
        raise BlockingIOError()
    return hashkey(str(p),s.st_size,s.st_mtime_ns,row['source'])
def connect(root):
    root.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(root/'queue.sqlite',timeout=10)
    db.row_factory=sqlite3.Row
    if db.execute('pragma user_version').fetchone()[0] not in (0,1,2):
        raise RuntimeError('Unknown schema')
    if db.execute('pragma user_version').fetchone()[0]==1 and not (root/'before-v2.sqlite').exists():
        with contextlib.closing(sqlite3.connect(root/'before-v2.sqlite')) as backup:db.backup(backup)
    db.executescript("""
    create table if not exists config(id integer primary key,settings text,paused integer);
    create table if not exists jobs(id text primary key,media text,stamp text,key text,state text,
        attempts integer default 0,deadline real default 0,error text default '',result text default '{}',
        revision integer default 0,lease text default '',refs text default '[]');
    create table if not exists reviews(id text,stamp text,revision integer,decision text,created real);
    create table if not exists feedback(id text,stamp text,actor text,slot text,entry text,created real,primary key(id,stamp,actor,slot));
    create table if not exists scope(id text primary key);
    pragma user_version=2;""")
    with db:
        db.execute('insert or ignore into config values(1,?,0)',(json.dumps(DEFAULT),))
    return db
def inventory(db,c,rows):
    ready={}
    for m in rows:
        i=hashkey(m['item'],m['source'],m['path'])
        if m['folder'] not in c['folders'] or any(str(m[k]) in c['exclude'] for k in ('series','item','folder')) or f"{m['series']}:{m['season']}" in c['exclude']:
            continue
        try:s=stamp(m)
        except (ValueError,OSError) as exc:
            db.execute("insert or ignore into jobs(id,media,state) values(?,?,'ignored')",(i,json.dumps(m)))
            db.execute("update jobs set state='ignored',error=?,lease='' where id=?",(type(exc).__name__,i))
            continue
        ready[i]=(m,s)
    for i,(m,s) in ready.items():
        others=[j for j,(r,_) in ready.items() if m['group'] and m['group']!='0'*32 and m['season'] is not None
            and all(m[x]==r[x] for x in ('folder','group','season')) and m['item']!=r['item']
            and r['path']!=m['path'] and r['number']!=m['number']]
        refs=[]
        for j in sorted(others,key=lambda j:(abs((ready[j][0]['number'] or 0)-(m['number'] or 0)),j)):
            if len(refs)<c['refs'] and all(ready[k][0]['item']!=ready[j][0]['item'] for k in refs):refs.append(j)
        inputs=(s,m,[(j,ready[j][1]) for j in refs],c['language'],c['profile'],c['ocr'])
        key=hashkey(VERSION,*inputs)
        old=db.execute('select key from jobs where id=?',(i,)).fetchone()
        # The 0.13 release used the same detection rules. Keep its reviews and
        # cached results attached to the original input signature.
        if old and old['key']==hashkey('0.13.0+e0e5fc9b4b',*inputs):
            key=old['key']
        db.execute("""insert into jobs(id,media,stamp,key,state,refs) values(?,?,?,?,'waiting',?)
          on conflict(id) do update set media=excluded.media,stamp=excluded.stamp,key=excluded.key,
          state='waiting',attempts=0,deadline=0,error='',result='{}',revision=revision+1,lease='',refs=excluded.refs
          where jobs.key is not excluded.key or jobs.state in ('ignored','offline','excluded')""",
          (i,json.dumps(m),s,key,json.dumps(refs)))
    seen={hashkey(m['item'],m['source'],m['path']) for m in rows}
    for r in db.execute('select id,media from jobs').fetchall():
        if r['id'] not in seen:
            db.execute("update jobs set state='offline',lease='' where id=?",(r['id'],))
        elif r['id'] not in ready and db.execute('select state from jobs where id=?',(r['id'],)).fetchone()[0]!='ignored':
            db.execute("update jobs set state='excluded',lease='' where id=?",(r['id'],))
def active_reviews(db,r):
    current={}
    for raw,rev in db.execute('select decision,revision from reviews where id=? and stamp=? order by revision',(r['id'],r['stamp'])):
        x=json.loads(raw)
        if x['analysis']!=r['key']:continue
        stack=current.setdefault(x['slot'],[])
        if x['action']=='undo':
            if stack:stack.pop()
        else:stack.append(dict(x,revision=rev))
    return [s[-1] for s in current.values() if s]
def review(db,q):
    r=db.execute("select * from jobs where id=? and state='done'",(q['id'],)).fetchone()
    if not r or q['revision']!=r['revision'] or stamp(json.loads(r['media']))!=r['stamp']:raise ValueError()
    action=q['action']
    if action not in ('accept','reject','undo'):raise ValueError()
    a,b=q['start'],q['end']
    if not all(type(v) in (float,int) for v in (a,b)) or not 0<=a<b<=json.loads(r['result'])['duration'] or q['role'] not in ('Intro','Outro','Recap','Unknown'):raise ValueError()
    if action=='accept' and (q['role']=='Unknown' or q.get('confirmed') is not True):raise ValueError()
    entry={k:q[k] for k in ('action','role','start','end','index')}
    index=q['index']
    candidates=json.loads(r['result'])['candidates']
    if type(index)!=int or not -1<=index<len(candidates):raise ValueError()
    entry['before']=candidates[index] if index>=0 else None
    entry['slot']=str(index) if index>=0 else 'new:'+q['role']
    entry['slot']=q.get('slot',entry['slot']) if action=='undo' else entry['slot']
    entry['source']='feedback' if q.get('feedback') is True else 'manual'
    if action=='undo':
        prev=next((x for x in active_reviews(db,r) if x['slot']==entry['slot']),None)
        if not prev:raise ValueError()
        entry['reverts']=prev['revision']
    if action=='accept' and q.get('publish') is True:
        if any(v.get('publish') and v['slot']!=entry['slot'] and a<v['end'] and v['start']<b for v in active_reviews(db,r)):raise ValueError()
        entry['publish']=True
    entry['analysis']=r['key']
    db.execute('insert into reviews values(?,?,?,?,?)',(r['id'],r['stamp'],r['revision']+1,json.dumps(entry),time.time()))
    db.execute('update jobs set revision=revision+1 where id=?',(r['id'],))
def curated(db,r,result):
    live={str(i):dict(v,index=i) for i,v in enumerate(result.get('candidates',[]))}
    if r['state']!='done':return []
    for v in active_reviews(db,r):
        if v['action']=='reject':live.pop(v['slot'],None)
        else:live[v['slot']]={k:v[k] for k in ('index','role','start','end')}
    return list(live.values())
def tick(db,root):
    # Exclusive OS lock released on process death, even after an abrupt host stop.
    with open(root/'run.lock','a+b') as f:
        if os.name=='nt':
            import msvcrt
            f.seek(0)
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:return 'Busy'
        else:
            import fcntl
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return 'Busy'
        with db:
            db.execute('begin immediate')
            cfg,paused=db.execute('select settings,paused from config').fetchone()
            c=json.loads(cfg)
            db.execute("update jobs set state='waiting',lease='' where state='running'")
            if paused or not c['start']<=time.localtime().tm_hour<c['end']:return 'Paused'
            r=db.execute("select * from jobs where state in ('waiting','backoff') and deadline<=? and (not exists(select 1 from scope) or id in (select id from scope)) order by attempts,rowid limit 1",(time.time(),)).fetchone()
            if not r:return 'Idle'
            lease=uuid.uuid4().hex
            db.execute("update jobs set state='running',lease=?,attempts=attempts+1 where id=?",(lease,r['id']))
            rows=[r]+[db.execute('select * from jobs where id=?',(j,)).fetchone() for j in json.loads(r['refs'])]
        try:
            import threading,psutil
            def watch():
                proc=psutil.Process()
                while not stop.wait(.25):
                    try:
                        children=proc.children(recursive=True)
                        rss=sum(t.memory_info().rss for t in [proc]+children)
                        if rss>c['ram']*1048576:
                            for child in children:child.kill()
                            with sqlite3.connect(root/'queue.sqlite') as emergency:
                                emergency.execute("update jobs set state='failed',error='MemoryLimit',lease='' where lease=?",(lease,))
                            os._exit(2)
                    except psutil.Error:pass
            stop=threading.Event()
            threading.Thread(target=watch,daemon=True).start()
            from engine import analyse
            media=[json.loads(t['media']) for t in rows]
            def check():
                if any(stamp(m)!=t['stamp'] for m,t in zip(media,rows)):raise ValueError()
            check()
            temp_progress=root/'progress.tmp'
            current_progress=root/'progress.json'
            last_stage=None
            last_update=0
            def report(stage,step,stages,index,fraction,eta,backend):
                nonlocal last_stage,last_update
                now=time.monotonic()
                phase=(step,backend)
                if phase==last_stage and fraction!=1 and now-last_update<1:
                    return
                last_stage,last_update=phase,now
                data=dict(lease=lease,stage=stage,step=step,stages=stages,
                    index=index,fraction=fraction,eta=eta,backend=backend)
                try:
                    temp_progress.write_text(json.dumps(data,allow_nan=False),encoding='utf8')
                    temp_progress.replace(current_progress)
                except OSError:
                    # Telemetry must not cancel an analysis.
                    pass
            result=analyse(root,c,media,[t['stamp'] for t in rows],report)
            check()
            with db:db.execute("update jobs set state='done',error='',result=?,revision=revision+1,lease='' where lease=?",
                (json.dumps(result,allow_nan=False),lease))
            return 'Ready'
        except Exception as e:
            with db:db.execute("update jobs set state=?,error=?,deadline=?,lease='' where lease=?",
                ('failed' if r['attempts']>=2 else 'backoff',type(e).__name__,time.time()+60*2**r['attempts'],lease))
            return 'Error'
        finally:stop.set()
def run(root,q):
    with contextlib.closing(connect(root)) as db:
        op=q['op']
        if op=='tick':return tick(db,root)
        with db:
            db.execute('begin immediate')
            c,paused=db.execute('select settings,paused from config').fetchone()
            c=json.loads(c)
            if op=='marks':
                found=[]
                for row in db.execute("select * from jobs where state='done'"):
                    m=json.loads(row['media'])
                    if m['item']==q['item']:found.append((row,m))
                if len(found)!=1:return []
                row,m=found[0]
                if stamp(m)!=row['stamp']:return []
                return [dict(kind=v['role'],start=v['start'],end=v['end']) for v in active_reviews(db,row)
                        if v['action']=='accept' and v.get('publish') is True]
            if op=='launch':
                ids=q['ids']
                if not isinstance(ids,list) or not ids:raise ValueError()
                db.execute('delete from scope')
                for i in set(ids):
                    if not db.execute("select 1 from jobs where id=? and state in ('waiting','done','failed','backoff','cancelled')",(i,)).fetchone():raise ValueError()
                    db.execute('insert into scope values(?)',(i,))
                db.execute("update jobs set state='waiting',attempts=0,error='',deadline=0,lease='' where id in (select id from scope) and (state!='done' or ?)",(int(q.get('redo') is True),))
                db.execute('update config set paused=0')
                paused=0
            if op=='feedback':
                r=db.execute("select * from jobs where id=? and state='done'",(q['id'],)).fetchone()
                if not r or json.loads(r['media'])['item']!=q['item'] or r['revision']!=q['revision']:raise ValueError()
                if stamp(json.loads(r['media']))!=r['stamp']:raise ValueError()
                result=json.loads(r['result'])
                i=q['index']
                if type(i)!=int or not -1<=i<len(result['candidates']):raise ValueError()
                a,b=q['start'],q['end']
                if not all(type(v) in (float,int) for v in (a,b)) or not 0<=a<b<=result['duration']:raise ValueError()
                if q['role'] not in ('Recap','Intro','Outro','Unknown') or q['rating'] not in ('correct','wrong','adjust','missing'):raise ValueError()
                if (i<0)!=(q['rating']=='missing'):raise ValueError()
                if i>=0 and q['rating'] in ('correct','wrong'):
                    original=result['candidates'][i]
                    if (a,b,q['role'])!=(original['start'],original['end'],original['role']):raise ValueError()
                slot=hashkey(r['key'],i,q['role'] if i<0 else '')
                data={k:q[k] for k in ('rating','index','role','start','end')}
                data['analysis']=r['key']
                data['revision']=r['revision']
                data['engine']=result['version']
                data['research']=q.get('research') is True
                data['before']=result['candidates'][i] if i>=0 else None
                db.execute("insert or replace into feedback values(?,?,?,?,?,?)",(r['id'],r['stamp'],hashkey(q['actor']),slot,json.dumps(data),time.time()))
                return {'saved':True}
            if op=='inventory':
                inventory(db,c,q['rows'])
                return True
            if op=='settings':
                c={k:q['settings'][k] for k in DEFAULT}
                if not (all(type(v)==type(DEFAULT[k]) for k,v in c.items()) and 0<=c['start']<c['end']<=24 and 1<=c['refs']<=4 and c['profile'] in ('fast','strict','compare','density')
                    and 1<=c['days']<=365 and 64<=c['mb']<=65536 and 256<=c['ram']<=32768 and
                    all(isinstance(c[k],type(v)) for k,v in DEFAULT.items())):raise ValueError()
                db.execute('update config set paused=1')
                paused=1
                db.execute('update config set settings=?',(json.dumps(c),))
                db.execute("update jobs set state='excluded',lease='',key=NULL where state in ('running','waiting','backoff')")
            if op in ('pause','resume','cancel'):
                paused=int(op!='resume')
                db.execute('update config set paused=?',(paused,))
                if paused:db.execute("update jobs set state=?,lease='' where state='running'",('cancelled' if op=='cancel' else 'waiting',))
            if op=='review':review(db,q)
            if op=='retry':db.execute("update jobs set state='waiting',attempts=0,deadline=0 where id=? and state in ('done','cancelled','failed','backoff')",(q['id'],))
            out=[];salt=uuid.uuid4().hex
            progress={}
            if op=='list':
                try:
                    progress=json.loads((root/'progress.json').read_text(encoding='utf8'))
                except (OSError,ValueError):
                    pass
            for r in db.execute('select * from jobs order by rowid'):
                m=json.loads(r['media'])
                if op=='study':
                    for raw,stamp0 in db.execute('select entry,stamp from feedback where id=?',(r['id'],)):
                        vote=json.loads(raw)
                        if not vote.get('research'):continue
                        before=vote['before']
                        out.append(dict(sample=hashkey(salt,stamp0),group=hashkey(salt,m['group']),rating=vote['rating'],role=vote['role'],
                            start=vote['start'],end=vote['end'],original=None if not before else [before[k] for k in ('role','start','end')],
                            current=stamp0==r['stamp'] and vote['analysis']==r['key'] and r['state']=='done',engine=vote.get('engine','unknown')))
                    continue
                if op=='visible':
                    if r['state']=='done' and m['item'] in q['allowed']:
                        obj=json.loads(r['result'])
                        out.append(dict(id=r['id'],revision=r['revision'],item=m['item'],series=m['series'],season=m['season'],number=m['number'],title=m['title'],duration=obj['duration'],
                            candidates=[{k:t[k] for k in ('start','end','role')} for t in obj['candidates']]))
                    continue
                votes=[dict(json.loads(t[0]),current=t[1]==r['stamp'] and json.loads(t[0])['analysis']==r['key'] and r['state']=='done') for t in db.execute('select entry,stamp from feedback where id=?',(r['id'],))]
                hist=[dict(json.loads(t[0]),revision=t[1],date=t[2],current=t[3]==r['stamp'] and json.loads(t[0])['analysis']==r['key'] and r['state']=='done')
                    for t in db.execute('select decision,revision,created,stamp from reviews where id=? order by revision',(r['id'],))]
                out.append({**{k:r[k] for k in ('id','state','attempts','error','revision')},
                    **{k:m[k] for k in ('item','folder','series','season','number','title','group','source')},'history':hist,'curated':curated(db,r,json.loads(r['result'])),'active':active_reviews(db,r) if r['state']=='done' else [],'feedback':votes,**json.loads(r['result']),
                    'progress':{k:v for k,v in progress.items() if k!='lease'} if r['state']=='running' and progress.get('lease')==r['lease'] else None})
            if op in ("visible","study"):return out
            return dict(scope=[t[0] for t in db.execute('select id from scope')],version=VERSION,jobs=out,settings=c,paused=bool(paused))
if __name__=='__main__':
    try:print(json.dumps(run(Path(sys.argv[1]),json.load(sys.stdin)),allow_nan=False))
    except (ValueError,TypeError,KeyError,OSError,IndexError):print('{"error":"Conflict or invalid input. Refresh and retry."}')
