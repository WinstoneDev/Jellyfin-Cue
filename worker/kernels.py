import numpy as np
def unit(x):
 return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8)
def sound(x):
 x=x[:len(x)//400*400].reshape(-1,400)
 z=np.log1p(1e4*(abs(np.fft.rfft(x*np.hanning(400)))[:,1:]**2).reshape(-1,40,5).mean(2))
 return unit(z-z.mean(1,keepdims=True))
def runs(mask):
 return np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2).tolist()
def block(x,y,w=200,B=256,progress=None):
 # skewed cumulative sums. Column c denotes local lag c-H.
 m=len(y); out=[]
 for i in range(0,len(x)-w+1,B):
  u=x[i:i+B+w-1];h=len(u)
  p=np.zeros((h+1,m+h))
  a,b=p.strides
  view=np.lib.stride_tricks.as_strided(p[1:,h:],(h,m),(a-b,b))
  view[:]=u@y.T
  np.cumsum(p,0,out=p)
  v=np.lib.stride_tricks.as_strided(p[h*0+w:,h:],(h-w+1,m-w+1),(a-b,b),writeable=False)
  z=np.lib.stride_tricks.as_strided(p[:,h:],v.shape,(a-b,b),writeable=False)
  scores=v-z
  j=scores.argmax(1)
  out.extend((float(scores[t,r]/w),i+t,int(r)-i-t) for t,r in enumerate(j))
  if progress is not None:progress(min(i+B,len(x)-w+1)/(len(x)-w+1))
 return sorted(out,key=lambda a:(-a[0],a[1],a[2]))
def fill(x,g):
 y=x.copy()
 for a,b in runs(~x):
  if a and b<len(x) and b-a<=g:y[a:b]=True
 return y
def mask(z,m):
 x=z>=.82
 if m=='strict':return x
 if m=='density':return np.convolve(x.astype(int),np.ones(11),'same')>=9
 if m=='gap':return fill(x,2)
 if m=='closing':return fill(x,5)
 if m=='hysteresis':
  y=z>=.72
  for a,b in runs(y):
   if not x[a:b].any():y[a:b]=False
  return y
 # maximum sum (+1,-3) minus 8 per run; ties favor off
 hist=[];a=0;b=-1000000
 for good in x:
  hist.append((b>a,b>a-8))
  a,b=max(a,b),max(b,a-8)+(1 if good else -3)
 # initial b must be impossible, see initialization
 y=x.copy();s=b>a
 for j in reversed(range(len(x))):
  y[j]=s;s=hist[j][s]
 return y
def segment(z,q,m):
 opts=[(-(min(q+200,b)-max(q,a)),a,b) for a,b in runs(mask(z,m)) if b>q and a<q+200]
 if opts:
  _,a,b=min(opts)
  if b-a>=100:return a,b
