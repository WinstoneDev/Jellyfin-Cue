import os,json,time,subprocess,re,tempfile
from pathlib import Path
import numpy as np
import psutil
from main import VERSION,allowed,hashkey
from kernels import sound,unit,runs,block,segment

def offer(*args):return None
def execute(cmd):
    return subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=2400,check=True).stdout
def probe(m):
    file = str(allowed(m['path']))
    raw = execute([os.getenv('CUE_PROBE','ffprobe'),'-v','error',
        '-protocol_whitelist','file,pipe','-show_streams','-show_format','-of','json',file])
    info = json.loads(raw)
    duration = float(info['format']['duration'])
    if not 0 < duration <= 21600:
        raise ValueError('Invalid duration')
    return file, info, duration

def ffmpeg(file, *args, acceleration=()):
    return [os.getenv('CUE_FFMPEG','ffmpeg'),'-nostdin','-v','error','-xerror',
        '-threads','1','-filter_threads','1','-protocol_whitelist','file,pipe',
        *acceleration,'-i',file,*args,'pipe:1']

def decode(cmd, duration, report, destination=None):
    # FFmpeg writes progress independently from the binary payload on stdout.
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/'progress'
        with path.open('wb') as stderr, path.open('rb') as reader:
            args = [cmd[0], '-progress', 'pipe:2', *cmd[1:]]
            with subprocess.Popen(args,stdout=destination or subprocess.PIPE,stderr=stderr) as proc:
                started = time.monotonic()
                tail = b''
                try:
                    while True:
                        try:
                            data, _ = proc.communicate(timeout=2)
                            break
                        except subprocess.TimeoutExpired:
                            elapsed = time.monotonic() - started
                            if elapsed >= 2400:
                                raise
                            tail = (tail + reader.read())[-8192:]
                            times = re.findall(rb'(?m)^out_time_us=(\d+)\r?$',tail)
                            if times:
                                position = min(duration,int(times[-1])/1_000_000)
                                eta = elapsed*(duration-position)/position if elapsed>=8 and position>=1 else None
                                report(min(.99,position/duration),eta)
                    if proc.returncode:
                        raise subprocess.CalledProcessError(proc.returncode,cmd)
                    report(1)
                    return data
                except BaseException:
                    proc.kill()
                    proc.communicate()
                    raise

def video_command(file, width, height, surface=None, device=None):
    acceleration = ()
    filters = f'fps=1:start_time=0,scale={width}:{height}'
    if device:
        acceleration = ('-hwaccel','vaapi','-hwaccel_device',str(device),'-hwaccel_output_format','vaapi')
        filters = f'fps=1:start_time=0,hwdownload,format={surface},scale={width}:{height}'
    return ffmpeg(file,'-map','0:V:0','-vf',filters,'-pix_fmt','gray','-f','rawvideo',
                  acceleration=acceleration)

def video_frames(meta, width, height, report, destination=None, span=None):
    file,info,duration = meta
    if span:
        duration=span[1]-span[0]
    stream = next(s for s in info['streams'] if s['codec_type']=='video'
                  and not s.get('disposition',{}).get('attached_pic'))
    surface = {'yuv420p':'nv12','yuvj420p':'nv12','yuv420p10le':'p010le'}.get(stream.get('pix_fmt'))
    devices = sorted(Path('/dev/dri').glob('renderD*')) if surface and os.name=='posix' else []
    for device in [*devices,None]:
        backend = 'vaapi' if device else 'cpu'
        report(0,None,backend)
        try:
            if destination is not None:
                destination.seek(0)
                destination.truncate()
            cmd = video_command(file,width,height,surface,device)
            if span:
                pos=cmd.index('-i')
                cmd[pos:pos]=['-ss',str(span[0])]
                cmd[-1:-1]=['-frames:v',str(duration)]
            raw = decode(cmd,duration,
                         lambda fraction,eta=None:report(fraction,eta,backend),destination)
            if destination is not None:
                count,remainder=divmod(destination.seek(0,os.SEEK_END),width*height)
                if remainder or abs(count-duration)>3:
                    raise ValueError('Incomplete video')
                return count,backend
            frames = np.frombuffer(raw,'u1').reshape(-1,height,width)
            if abs(len(frames)-duration)>(0 if span else 3):
                raise ValueError('Incomplete video')
            return frames,backend
        except (subprocess.SubprocessError,ValueError):
            if device is None:
                raise

def read_audio(meta,c,report):
    file,info,duration = meta
    tracks=[s for s in info['streams'] if s['codec_type']=='audio']
    lang=lambda s:s.get('tags',{}).get('language','und')
    track=next((s for s in tracks if lang(s)==c['language']),tracks[0])
    audio=decode(ffmpeg(file,'-map','0:'+str(track['index']),'-af',
        'aresample=4000:async=1:first_pts=0','-ac','1','-f','f32le'),duration,report)
    x=np.frombuffer(audio,'<f4')
    a=np.vstack([sound(x[i:i+400000]) for i in range(0,len(x),400000)])
    if abs(len(a)/10-duration)>3:
        raise ValueError('Incomplete audio')
    return dict(a=a,duration=duration,language=lang(track),track=track['index'],
        origin=float(info['format'].get('start_time',0)),timebase=track['time_base'])

def read_visual(meta,report):
    file,info,_ = meta
    frames,backend = video_frames(meta,96,64,report)
    v=descriptors(frames)
    text=[]
    tracks=[s['index'] for s in info['streams'] if s.get('codec_name') in ('subrip','ass','webvtt','mov_text')]
    # Demux all embedded text tracks in one pass, without external sidecars.
    with tempfile.TemporaryDirectory() as directory:
        outputs=[Path(directory)/f'{i}.srt' for i in tracks]
        if tracks:
            cmd=ffmpeg(file)[:-1]
            for i,path in zip(tracks,outputs):
                cmd.extend(['-map',f'0:{i}','-f','srt',str(path)])
            execute(cmd)
        texts=[path.read_text('utf8','replace') for path in outputs]
    for raw in texts:
        for part in re.split(r'\r?\n\r?\n',raw):
            if re.search(r'\b(previously on|précédemment|dans les épisodes précédents|anteriormente en|bisher bei|zuvor bei)\b',part,re.I):
                t=re.findall(r'(\d+):(\d+):(\d+),(\d+)',part)
                if len(t)==2:text.append([3600*int(h)+60*int(b)+int(d)+int(ms)/1000 for h,b,d,ms in t])
    # Motion-independent text-like strokes are only a proposal for OCR.
    edges=(np.abs(np.diff(frames.astype('i2'),axis=2))>45).sum(2)
    cards=((edges>=5).sum(1)>=3)&((frames<65).mean((1,2))>.55)
    return dict(v=v,cards=cards,text=np.array(text),decoder=backend)

def align(x,y,report=lambda *args:None):
    if min(len(x),len(y))<200:return []
    seeds=[]
    started=time.monotonic()
    def update(fraction):
        elapsed=time.monotonic()-started
        report(fraction,elapsed*(1-fraction)/fraction if elapsed>=8 else None)
    for score,q,d in block(x,y,B=64,progress=update):
        if score<.85 or len(seeds)>=48:break
        if all(abs(q-z[1])>=200 for z in seeds):seeds.append([score,q,d])
    return seeds

def descriptors(frames):
    v=frames.reshape(len(frames),8,8,12,8).mean((2,4)).reshape(len(frames),96)
    v=unit(v-v.mean(1,keepdims=True))
    return v

def components(x,y,seeds,c):
    for score,q,d in seeds:
        lo=max(0,-d);hi=min(len(x['a']),len(y['a'])-d)
        z=(x['a'][lo:hi]*y['a'][lo+d:hi+d]).sum(1)
        for mode in (['strict','density'] if c['profile'] in ('compare','fast') else [c['profile']]):
            pair=segment(z,q-lo,mode)
            if not pair:continue
            a,b=[(lo+t)/10 for t in pair]
            start=max(0,int(np.ceil(a)),-round(d/10))
            yield mode,a,b,start,d

def windows(rows,refs,c):
    plans=[[] for row in rows]
    for i,(_,y,seeds,_) in enumerate(refs,1):
        for _,_,b,start,d in components(rows[0],y,seeds,c):
            for j,offset in ((0,0),(i,round(d/10))):
                lo=max(0,start+offset-3)
                hi=min(int(rows[j]['duration']),int(b)+offset+3)
                if hi>lo:
                    plans[j].append((lo,hi))
    for i,spans in enumerate(plans):
        merged=[]
        for a,b in sorted(spans):
            if merged and a<=merged[-1][1]+2:
                merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
            else:
                merged.append((a,b))
        plans[i]=merged
    return plans

def targeted(meta,spans,report,features,key):
    n=int(meta[2])
    matrix=np.zeros((n,96))
    decoders=set()
    total=sum(b-a for a,b in spans)
    done=0
    for a,b in spans:
        def update(f,eta=None,backend=None):
            report((done+f*(b-a))/total,eta if done+b-a==total else None,backend)
        def extract():
            frames,backend=video_frames(meta,96,64,update,span=(a,b))
            return dict(v=descriptors(frames),decoder=backend)
        data=features(key,f'window-{a}-{b}',extract)
        matrix[a:b]=data['v']
        decoders.add(str(data['decoder']))
        done+=b-a
    report(1)
    return dict(partial=True,v=matrix,cards=np.zeros(n,bool),text=[],decoder='+'.join(sorted(decoders)) or 'unused')

def detect(x,refs,c):
    out=[];anchors=[];duration=float(x['duration'])
    def add(role,a,b,why,ref=None,K=None,O=None,V=None):
        a,b=float(a),float(b)
        if not 0<=a<b<=duration:return
        out.append(dict(role=role,start=a,end=b,evidence=why,ref=ref,K=K,O=O,V=V,uncertainty='Unverified'))
    for ref,y,seeds,previous in refs:
        anchors.append(dict(ref=ref,seeds=seeds))
        for mode,a,b,start,d in components(x,y,seeds,c):
            end=min(int(b),len(x['v']),len(y['v'])-round(d/10))
            t=np.arange(start,end)
            if not len(t):continue
            v=(x['v'][t]*y['v'][t+round(d/10)]).sum(1)
            # Independent connected components. Never bridge a missing second.
            for l,h in runs(v>=.70):
                if h-l<3:continue
                p,u=start+l,start+h
                intro=u-p>=10 and u-p<.9*duration
                add('Intro' if intro else 'Unknown',p,u,mode+' · recurring audio + visual component',ref,[a,b],[p,u] if intro else None)
        if previous:
            for a,b in x['text']:
                t=x['v'][int(b):int(b)+30]
                if len(t) and len(y['v']) and ((t@y['v'].T).max(1)>.96).sum()>=3:
                    add('Recap',a,b,'Embedded cue + reused frames nearby. Phrase only, end unknown',ref)
    for a,b in runs(x['cards']):
        if b-a>=3:add('Unknown',a,b,'Dark text structure only')
    if not x.get('partial') and not any(r['role']=='Intro' for r in out):
        # A visual repeat is a search lead for OCR, not an opening label.
        for ref,y,_,_ in refs:
            for i in range(0,len(x['v']),128):
                scores=x['v'][i:i+128]@y['v'].T
                if not scores.size:continue
                idx=scores.argmax(1)
                good=scores.max(1)>=.985
                for l,h in runs(good):
                    if 2<=h-l<=9 and np.all(np.diff(idx[l:h])==1):
                        add('Unknown',i+l,i+h,'Short visual repeat',ref)
    return out,anchors

def ocr(m,x,out,meta=None,report=lambda *args:None,spans=None):
    from rapidocr_onnxruntime import RapidOCR
    reader=RapidOCR()
    times=set(range(0,len(x['v']),5))
    for row in out:
        times.update(range(max(0,int(row['start'])-2),min(len(x['v']),int(row['end'])+3)))
    name=re.sub(r'\W','',m['series'].casefold())
    mask=np.zeros((3,len(x['v'])),bool)
    with tempfile.TemporaryFile() as frames:
        if spans:
            meta=meta or probe(m)
            count=len(x['v'])
            times=set()
            for i,(a,b) in enumerate(spans):
                def update(f,eta=None,backend=None):
                    report((i+f)/len(spans),None,backend)
                pixels,_=video_frames(meta,384,216,update,span=(a,b))
                frames.seek(a*384*216)
                frames.write(pixels.tobytes())
                times.update(range(a,b))
        else:
            count,_ = video_frames(meta or probe(m),384,216,report,frames)
        started = time.monotonic()
        positions = sorted(t for t in times if t<count)
        report(0,None,'text')
        for index,t in enumerate(positions,1):
            frames.seek(t*384*216)
            frame=np.frombuffer(frames.read(384*216),'u1').reshape(216,384)
            lines=reader(frame)[0] or []
            s=' '.join(r[1] for r in lines).casefold()
            mask[0,t]=len(name)>=4 and name in re.sub(r'\W','',s)
            mask[1,t]=len(lines)>=2 and bool(re.search('producer|directed by|casting|copyright|production|réalisation|costume',s))
            mask[2,t]=bool(re.search('previously on|précédemment|anteriormente en|zuvor bei',s))
            if index%5==0 or index==len(positions):
                fraction=index/len(positions)
                elapsed=time.monotonic()-started
                report(fraction,elapsed*(1-fraction)/fraction if elapsed>=8 else None,'text')
    for i,role in enumerate(['Unknown','Outro','Recap']):
        for a,b in runs(mask[i]):
            if b>float(x['duration']) or (i==1 and b-a<2):continue
            if i==0:
                for r in out:
                    if r['evidence']=='Short visual repeat' and r['start']<b and a<r['end']:
                        r.update(V=[a,b],evidence='Short visual repeat + title OCR. Role unresolved')
            out.append(dict(role=role,start=a,end=b,K=None,O=None,V=[a,b] if not i else None,
                evidence=['OCR title only','OCR credit terms + lines','OCR recap phrase only'][i],ref=None,uncertainty='Unverified'))

def analyse(root,c,media,stamps,progress=lambda *args:None):
    cache=root/'features'
    cache.mkdir(exist_ok=True)
    before=time.monotonic()
    cpu=time.process_time()
    keys=[hashkey(VERSION,s,c['language']) for s in stamps]
    count=len(media)
    stages=3*count+int(bool(c['ocr']))
    step=0
    hits=0

    def phase(stage,index=None):
        nonlocal step
        step+=1
        def report(fraction=None,eta=None,backend=None):
            progress(stage,step,stages,index,fraction,eta,backend)
        report()
        return report

    def features(key,kind,generate):
        nonlocal hits
        path=cache/f'{key}.{kind}.npz'
        if path.exists():
            hits+=1
            with np.load(path,allow_pickle=False) as data:
                return dict(data)
        result=generate()
        tmp=path.with_suffix('.tmp.npz')
        np.savez(tmp,**result)
        tmp.replace(path)
        return result

    decode_elapsed=0
    metadata=[]
    rows=[]
    for i,(key,m) in enumerate(zip(keys,media)):
        started=time.monotonic()
        report=phase('audio',i)
        # Cache only stream fields we use, never arbitrary container tags.
        path=cache/f'{key}.probe.json'
        file=str(allowed(m['path']))
        if path.exists():
            info,duration=json.loads(path.read_text())
            hits+=1
        else:
            _,raw,duration=probe(m)
            info=dict(format={'start_time':raw['format'].get('start_time',0)},streams=[])
            for stream in raw['streams']:
                keep={k:stream[k] for k in ('index','codec_type','codec_name','time_base','pix_fmt') if k in stream}
                keep['tags']={'language':stream.get('tags',{}).get('language','und')}
                keep['disposition']={'attached_pic':stream.get('disposition',{}).get('attached_pic',0)}
                info['streams'].append(keep)
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps([info,duration]))
            tmp.replace(path)
        meta=file,info,duration
        metadata.append(meta)
        rows.append(features(key,'audio',lambda:read_audio(meta,c,report)))
        decode_elapsed+=time.monotonic()-started

    x=rows[0]
    refs=[]
    for j,y in enumerate(rows[1:],1):
        report=phase('align',j)
        p=cache/(hashkey(keys[0],keys[j])+'.json')
        if p.exists():
            seeds=json.loads(p.read_text())
            hits+=1
        else:
            seeds=align(x['a'],y['a'],report)
            tmp=p.with_suffix('.tmp')
            tmp.write_text(json.dumps(seeds))
            tmp.replace(p)
        refs.append((media[j]['item'],y,seeds,(media[j]['number'] or 0)<(media[0]['number'] or 0)))

    plans=windows(rows,refs,c) if c['profile']=='fast' else []
    mode='full'
    reason=None
    if plans:
        reason='No usable audio match'
        if plans[0] and all(len(w)<=12 and sum(b-a for a,b in w)<=min(180,.6*r['duration'])
                            for w,r in zip(plans,rows)):
            started=time.monotonic()
            try:
                for i,row in enumerate(rows):
                    row.update(targeted(metadata[i],plans[i],phase('windows',i),features,keys[i]))
                phase('detect')
                out,anchors=detect(x,refs,c)
                if any(r['role']=='Intro' for r in out):
                    mode='targeted'
                    reason=None
                else:
                    reason='No visual confirmation'
            except (subprocess.SubprocessError,ValueError):
                reason='Window decode failed'
            decode_elapsed+=time.monotonic()-started
        elif plans[0]:
            reason='Window budget exceeded'
    if mode=='full':
        stages=step+count+1+int(bool(c['ocr']))
        for i,(key,meta,row) in enumerate(zip(keys,metadata,rows)):
            started=time.monotonic()
            report=phase('fallback' if plans else 'video',i)
            row.pop('partial',None)
            row.update(features(key,'video',lambda:read_visual(meta,report)))
            decode_elapsed+=time.monotonic()-started
        phase('detect')
        out,anchors=detect(x,refs,c)
    if c['ocr']:
        report=phase('ocr',0)
        spans=plans[0] if mode=='targeted' else None
        path=cache/(hashkey(keys[0],media[0]['series'],spans,out)+'.ocr.json')
        if path.exists():
            out=json.loads(path.read_text())
            hits+=1
        else:
            ocr(media[0],x,out,metadata[0],report,spans)
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps(out))
            tmp.replace(path)
        report(1)
    unique=[]
    for r in out:
        if any((r['role'],r['start'],r['end'],r['evidence'])==(s['role'],s['start'],s['end'],s['evidence']) for s in unique):continue
        unique.append(r)
    for r in unique:
        r['conflict']=any(s['role']!=r['role'] and s['start']<r['end'] and s['end']>r['start'] for s in unique)
    total=0
    for p in sorted(cache.iterdir(),key=lambda p:-p.stat().st_mtime):
        total+=p.stat().st_size
        if total>c['mb']*1048576 or time.time()-p.stat().st_mtime>86400*c['days']:p.unlink()
    return dict(scan=mode,windows=plans,fallback=reason,duration=float(x['duration']),origin=float(x['origin']),timebase=str(x['timebase']),track=int(x['track']),
        language=str(x['language']),version=VERSION,anchors=anchors,candidates=unique,cacheHits=hits,decode=decode_elapsed,decoders=[str(row["decoder"]) for row in rows],
        elapsed=time.monotonic()-before,cpu=time.process_time()-cpu,rss=psutil.Process().memory_info().rss,
        notes=([] if refs else ['Singleton'])+([] if c['ocr'] else ['OCR off'])+([] if out else ['No evidence']))

