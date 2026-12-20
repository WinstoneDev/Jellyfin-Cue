"""Regression tests for progress telemetry and hardware fallback."""
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'worker'))
import engine

events=[]
cmd=[sys.executable,'-c']
# The decoder must drain raw bytes while reading its independent progress stream.
script="""
import sys,time
print('out_time_us=3000000',file=sys.stderr,flush=True)
sys.stdout.buffer.write(b'x'*131072)
sys.stdout.buffer.flush()
time.sleep(2.4)
"""
actual_popen=subprocess.Popen
with patch.object(engine.subprocess,'Popen',side_effect=lambda args,**kw:actual_popen([args[0],*args[3:]],**kw)):
    raw=engine.decode([*cmd,script],10,lambda fraction,eta=None:events.append(fraction))
assert len(raw)==131072 and events==[.3,1],events

calls=[]
def simulate(cmd,duration,report,destination):
    calls.append(cmd)
    if '-hwaccel' in cmd:
        raise subprocess.CalledProcessError(1,cmd)
    report(1)
    return bytes(2*96*64)

meta=('test.mkv',{'streams':[dict(codec_type='video',pix_fmt='yuv420p10le')]},2)
with patch.object(engine.os,'name','posix'), patch.object(engine,'Path') as path, patch.object(engine,'decode',side_effect=simulate):
    path.return_value.glob.return_value=['/dev/dri/renderD128']
    frames,backend=engine.video_frames(meta,96,64,lambda *args:None)
assert len(calls)==2 and '-hwaccel_output_format' in calls[0]
assert 'p010le' in next(x for x in calls[0] if 'hwdownload' in x)
assert backend=='cpu' and frames.shape==(2,64,96)
print('Progress and hardware fallback OK')
