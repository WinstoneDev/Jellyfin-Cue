import os,json,time,subprocess,re,shutil
from pathlib import Path
import numpy as np
import psutil
from main import VERSION,allowed,hashkey
from kernels import sound,unit,runs,block,segment

def offer(*args):return None
def execute(cmd):
    return subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=2400,check=True).stdout
def read(m,c):
    file=str(allowed(m['path']))
    probe=execute([os.getenv('CUE_PROBE','ffprobe'),'-v','error','-protocol_whitelist','file,pipe',
        '-show_streams','-show_format','-of','json',file])
    info=json.loads(probe)
    duration=float(info['format']['duration'])
    if not 0<duration<=21600:raise ValueError()
    streams=info['streams']
    tracks=[s for s in streams if s['codec_type']=='audio']
    lang=lambda s:s.get('tags',{}).get('language','und')
    track=next((s for s in tracks if lang(s)==c['language']),tracks[0])
    def ff(*args):
        return execute([os.getenv('CUE_FFMPEG','ffmpeg'),'-nostdin','-v','error','-xerror','-threads','1',
            '-filter_threads','1','-protocol_whitelist','file,pipe','-i',file,*args,'pipe:1'])
    audio=ff('-map','0:'+str(track['index']),'-af','aresample=4000:async=1:first_pts=0','-ac','1','-f','f32le')
    x=np.frombuffer(audio,'<f4')
    a=np.vstack([sound(x[i:i+400000]) for i in range(0,len(x),400000)])
    if abs(len(a)/10-duration)>3:raise ValueError()
    del audio,x
    frames=np.frombuffer(ff('-map','0:V:0','-vf','fps=1:start_time=0,scale=96:64','-pix_fmt','gray','-f','rawvideo'),'u1').reshape(-1,64,96)
    if abs(len(frames)-duration)>3:raise ValueError()
    v=frames.reshape(len(frames),8,8,12,8).mean((2,4)).reshape(len(frames),96)
    v=unit(v-v.mean(1,keepdims=True))
    text=[]
    for s in streams:
        if s['codec_name'] not in ('subrip','ass','webvtt','mov_text'):continue
        raw=ff('-map','0:'+str(s['index']),'-f','srt').decode('utf8','replace')
        for part in re.split(r'\r?\n\r?\n',raw):
            if re.search(r'\b(previously on|précédemment|dans les épisodes précédents|anteriormente en|bisher bei|zuvor bei)\b',part,re.I):
                t=re.findall(r'(\d+):(\d+):(\d+),(\d+)',part)
                if len(t)==2:text.append([3600*int(h)+60*int(b)+int(d)+int(ms)/1000 for h,b,d,ms in t])
    # Motion-independent text-like strokes are only a proposal for OCR.
    edges=(np.abs(np.diff(frames.astype('i2'),axis=2))>45).sum(2)
    cards=((edges>=5).sum(1)>=3)&((frames<65).mean((1,2))>.55)
    return dict(a=a,v=v,cards=cards,text=np.array(text),duration=duration,language=lang(track),track=track['index'],
        origin=float(info['format'].get('start_time',0)),timebase=track['time_base'])

def align(x,y):
    if min(len(x),len(y))<200:return []
    seeds=[]
    for score,q,d in block(x,y,B=64):
        if score<.85 or len(seeds)>=48:break
        if all(abs(q-z[1])>=200 for z in seeds):seeds.append([score,q,d])
    return seeds

def detect(x,refs,c):
    out=[];anchors=[];duration=float(x['duration'])
    def add(role,a,b,why,ref=None,K=None,O=None,V=None):
        a,b=float(a),float(b)
        if not 0<=a<b<=duration:return
        out.append(dict(role=role,start=a,end=b,evidence=why,ref=ref,K=K,O=O,V=V,uncertainty='Unverified'))
    for ref,y,seeds,previous in refs:
        anchors.append(dict(ref=ref,seeds=seeds))
        for score,q,d in seeds:
            lo=max(0,-d);hi=min(len(x['a']),len(y['a'])-d)
            z=(x['a'][lo:hi]*y['a'][lo+d:hi+d]).sum(1)
            for mode in (['strict','density'] if c['profile']=='compare' else [c['profile']]):
                pair=segment(z,q-lo,mode)
                if not pair:continue
                a,b=[(lo+t)/10 for t in pair]
                start=max(0,int(np.ceil(a)),-round(d/10))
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
    if not any(r['role']=='Intro' for r in out):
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

def ocr(m,x,out):
    from rapidocr_onnxruntime import RapidOCR
    reader=RapidOCR()
    times=set(range(0,len(x['v']),5))
    for row in out:
        times.update(range(max(0,int(row['start'])-2),min(len(x['v']),int(row['end'])+3)))
    name=re.sub(r'\W','',m['series'].casefold())
    mask=np.zeros((3,len(x['v'])),bool)
    cmd=[os.getenv('CUE_FFMPEG','ffmpeg'),'-nostdin','-v','error','-threads','1','-protocol_whitelist','file,pipe','-i',str(allowed(m['path'])),
        '-map','0:V:0','-vf','fps=1:start_time=0,scale=384:216','-pix_fmt','gray','-f','rawvideo','pipe:1']
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
        try:
            for t in range(len(x['v'])):
                frame=p.stdout.read(384*216)
                if t not in times:continue
                lines=reader(np.frombuffer(frame,'u1').reshape(216,384))[0] or []
                s=' '.join(r[1] for r in lines).casefold()
                mask[0,t]=len(name)>=4 and name in re.sub(r'\W','',s)
                mask[1,t]=len(lines)>=2 and bool(re.search('producer|directed by|casting|copyright|production|réalisation|costume',s))
                mask[2,t]=bool(re.search('previously on|précédemment|anteriormente en|zuvor bei',s))
        finally:
            p.stdout.close()
            if p.wait(timeout=30):raise ValueError()
    for i,role in enumerate(['Unknown','Outro','Recap']):
        for a,b in runs(mask[i]):
            if b>float(x['duration']) or (i==1 and b-a<2):continue
            if i==0:
                for r in out:
                    if r['evidence']=='Short visual repeat' and r['start']<b and a<r['end']:
                        r.update(V=[a,b],evidence='Short visual repeat + title OCR. Role unresolved')
            out.append(dict(role=role,start=a,end=b,K=None,O=None,V=[a,b] if not i else None,
                evidence=['OCR title only','OCR credit terms + lines','OCR recap phrase only'][i],ref=None,uncertainty='Unverified'))

def analyse(root,c,media,stamps):
    cache=root/'features';cache.mkdir(exist_ok=True)
    before=time.monotonic();cpu=time.process_time()
    keys=[hashkey(VERSION,s,c['language']) for s in stamps]
    hits=0;rows=[]
    for k,m in zip(keys,media):
        p=cache/(k+'.npz')
        if p.exists():
            with np.load(p,allow_pickle=False) as z:rows.append(dict(z))
            hits+=1
        else:
            rows.append(read(m,c))
            tmp=p.with_suffix('.tmp.npz')
            np.savez(tmp,**rows[-1]);tmp.replace(p)
    decode=time.monotonic()-before
    x=rows[0];refs=[]
    for j,y in enumerate(rows[1:],1):
        p=cache/(hashkey(keys[0],keys[j])+'.json')
        if p.exists():seeds=json.loads(p.read_text());hits+=1
        else:
            seeds=align(x['a'],y['a'])
            tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(seeds));tmp.replace(p)
        refs.append((media[j]['item'],y,seeds,(media[j]['number'] or 0)<(media[0]['number'] or 0)))
    out,anchors=detect(x,refs,c)
    if c['ocr']:ocr(media[0],x,out)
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
    return dict(duration=float(x['duration']),origin=float(x['origin']),timebase=str(x['timebase']),track=int(x['track']),
        language=str(x['language']),version=VERSION,anchors=anchors,candidates=unique,cacheHits=hits,decode=decode,
        elapsed=time.monotonic()-before,cpu=time.process_time()-cpu,rss=psutil.Process().memory_info().rss,
        notes=([] if refs else ['Singleton'])+([] if c['ocr'] else ['OCR off'])+([] if out else ['No evidence']))

