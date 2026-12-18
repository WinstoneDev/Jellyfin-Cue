from pathlib import Path
import pymupdf
from PIL import Image
root=Path('assets/branding')
root.mkdir(parents=True,exist_ok=True)
symbol='<rect x="4" y="4" rx="29" width="120" height="120" fill="#191939"/><path d="M32 27L88 64L32 101Z" fill="#a68bff"/><path d="M95 31V97" stroke="#5bf2db" stroke-width="10" stroke-linecap="round"/><circle cx="95" cy="64" r="10" fill="#5bf2db"/>'
def save(name,w,h,body):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{body}</svg>'
    (root/(name+'.svg')).write_text(svg,encoding='utf8')
    page=pymupdf.open(stream=svg.encode(),filetype='svg')
    page[0].get_pixmap(matrix=pymupdf.Matrix(4,4) if w==128 else pymupdf.Matrix(1,1),alpha=True).save(root/(name+'.png'))
save('logo',128,128,symbol)
logo=Image.open(root/'logo.png')
logo.save(root/'favicon.ico',sizes=[(16,16),(32,32),(48,48)])
logo.resize((32,32),Image.Resampling.LANCZOS).save(root/'favicon.png')
for name,bg,fg in [('banner','#12122c','#fcfbff'),('light','#f5f4ff','#191939')]:
    waves=''.join(f'<rect x="{i*16+8}" y="{155-j}" width="5" height="{j*2}" rx="2" fill="{color}" opacity=".72"/>' for i in range(75) if i<22 or i>52 for j in [12+int(74*abs(__import__('math').sin(i*.33)*__import__('math').cos(i*.87)))] for color in ['#8666eb' if i<22 else '#22b8ac'])
    save(name,1200,320,f'<rect width="1200" height="320" rx="26" fill="{bg}"/>'+waves+'<g transform="translate(446 64)">'+symbol+'</g>'+f'<text x="588" y="165" font-family="Helvetica" font-size="102" font-weight="bold" fill="{fg}">Cue</text><text x="389" y="235" font-size="23" font-family="Helvetica" fill="{fg}">Episode segment review for Jellyfin</text>')

