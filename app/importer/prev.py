"""Small preview textures. Needs Pillow and numpy."""
import os
PX=512
def go(x):
    from PIL import Image; import numpy as np
    Image.MAX_IMAGE_PIXELS=None; o,f,ch=x
    try:
        if os.path.exists(o) and os.path.getmtime(o)>=os.path.getmtime(f) and open(o,'rb').read()[-2:]==b'\xff\xd9': return None
        i=Image.open(f)
        if i.format=='JPEG': i.draft('RGB',(PX*2,PX*2))
        if i.mode in('I;16','I;16B','I','F'):
            a=np.asarray(i).astype('f8'); a=a/65535 if a.max()>255 else a/255 if a.max()>1 else a; i=Image.fromarray((a.clip(0,1)*255).astype('u1'))
        if ch=='a': i=i.convert('RGBA').getchannel('A')
        elif i.mode=='P' or i.mode not in('RGB','L'): i=i.convert('RGBA').convert('RGB') if i.mode in('P','PA','LA','RGBA') else i.convert('RGB')
        i.thumbnail((PX,PX),Image.LANCZOS,reducing_gap=3.0); os.makedirs(os.path.dirname(o),exist_ok=True); i.save(o+'.tmp','JPEG',quality=88); os.replace(o+'.tmp',o); return None
    except Exception as e: return [o,f,ch,str(e)[:120]]
