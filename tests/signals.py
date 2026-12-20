from pathlib import Path
import tempfile,sys,os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'worker'))
from engine import detect,ocr,offer
import numpy as np
x=dict(a=np.zeros((400,40)),v=np.eye(40),duration=40,text=[[1,3]],cards=np.zeros(40,bool))
out,_=detect(x,[('ref',x,[],True)],dict(profile='strict'))
assert [v['role'] for v in out]==['Recap'] and out[0]['end']==3
assert not detect(x,[('ref',x,[],False)],dict(profile='strict'))[0]
if '--ocr' in sys.argv:
    import subprocess
    from PIL import Image,ImageDraw,ImageFont
    with tempfile.TemporaryDirectory() as root:
        os.environ['CUE_ROOTS']=root
        font=ImageFont.truetype(os.getenv('CUE_FONT','arial.ttf'),23)
        for t in range(10):
            im=Image.new('RGB',(384,216))
            if t not in (4,5):ImageDraw.Draw(im).multiline_text((70,40),'Executive Producer\nAlex Example\nCasting by\nSam Example',font=font,fill='white',spacing=8)
            im.save(Path(root)/f'{t}.png')
        path=Path(root)/'sample.mkv'
        subprocess.run([os.environ['CUE_FFMPEG'],'-v','error','-framerate','1','-i',str(Path(root)/'%d.png'),'-c:v','ffv1',str(path)],check=True)
        rows=[dict(start=0,end=10)]
        ocr(dict(path=str(path),series='Example show'),dict(v=np.eye(10),duration=10),rows)
        intervals=[(r['start'],r['end']) for r in rows[1:] if r['role']=='Outro']
        print(intervals)
        assert intervals==[(0,4),(6,10)]
        targeted=[]
        ocr(dict(path=str(path),series='Example show'),dict(v=np.eye(10),duration=10),targeted,spans=[(1,4),(7,10)])
        assert [(r['start'],r['end']) for r in targeted if r['role']=='Outro']==[(1,4),(7,10)]
print('Signals OK')

