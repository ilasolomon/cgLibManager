"""Category guesses from the picture. Works offline and on the processor: a fixed picture model (CLIP ViT-B/32, MIT licence, clip_vit_b32_small.onnx in the ai folder of the data folder)
turns a picture into 512 numbers; what is learned from the library is only which numbers go with which category, and that is worked out again whenever the library changes.
If anything in the ai folder is missing, look() and guess() return None and the importer uses words only."""
import collections,os,sys
MODEL='clip_vit_b32_small.onnx'
SURE=.4         # how far the best category must be ahead of the second to be filed without asking; in the test 82% of those were right
WEIGHT=1.5      # the picture compared with the words
class Eye:
    def __init__(s,folder,threads=2): s.dir=folder; s.seen=os.path.join(folder,'seen.npz'); s.threads=threads; s.net=None; s.why=''; s.E={}; s.key=None; s.fit=None
    def load(s):
        if s.net or s.why: return bool(s.net)
        try:
            p=os.path.join(s.dir,'packages')
            if p not in sys.path: sys.path.append(p)
            import onnxruntime as o; c=o.SessionOptions(); c.intra_op_num_threads=s.threads; c.log_severity_level=3; s.net=o.InferenceSession(os.path.join(s.dir,MODEL),c,providers=['CPUExecutionProvider'])
        except Exception as x: s.why=str(x)[:200] or type(x).__name__
        return bool(s.net)
    def look(s,files):
        """pictures -> one row of 512 numbers each (length 1). One at a time: together, the small model lets pictures influence each other"""
        import numpy as np; from PIL import Image
        m=np.array([.48145466,.4578275,.40821073],'f4'); d=np.array([.26862954,.26130258,.27577711],'f4'); B=[]
        for f in files:
            with Image.open(f) as im: im=im.convert('RGB')
            w,h=im.size; k=224/min(w,h); im=im.resize((max(224,round(w*k)),max(224,round(h*k))),Image.BICUBIC); w,h=im.size; l,t=(w-224)//2,(h-224)//2
            B.append(((np.asarray(im.crop((l,t,l+224,t+224)),'f4')/255-m)/d).transpose(2,0,1))
        e=np.concatenate([s.net.run(['image_embeds'],{'pixel_values':b[None]})[0] for b in B]); return e/np.linalg.norm(e,axis=1,keepdims=True)
    def learn(s,assets,check=lambda:None,say=lambda t:None):
        """keep up with the library: look at new or changed thumbnails, then fit the categories"""
        import numpy as np
        A=[a for a in assets if a.get('thumbnail') and a.get('v')]; K=[f"{a['library']}|{a['path']}|{a['v']}" for a in A]; key=hash(tuple((k,a['group']) for k,a in zip(K,A)))
        if key==s.key: return
        if not s.E and os.path.exists(s.seen):
            try:
                with np.load(s.seen) as z: s.E=dict(zip(z['k'].tolist(),z['e'].astype('f4')))
            except Exception: s.E={}
        new=[(k,os.path.join(a['folder'],a['thumbnail'])) for k,a in zip(K,A) if k not in s.E]
        for i in range(0,len(new),8):
            check(); b=[x for x in new[i:i+8] if os.path.exists(x[1])]
            if len(new)>40: say(f'Learning from the pictures in the library: {i} of {len(new)}')
            try: s.E.update(zip([k for k,_ in b],s.look([f for _,f in b]))) if b else None
            except Exception:
                for k,f in b:          # one unreadable picture must not cost the others
                    try: s.E[k]=s.look([f])[0]
                    except Exception: pass
        L=[(s.E[k],a['group']) for k,a in zip(K,A) if k in s.E]
        if new or len(s.E)>len(K)+200:
            s.E={k:s.E[k] for k in K if k in s.E}
            try:
                with open(s.seen+'.part','wb') as f: np.savez(f,k=np.array(list(s.E)),e=np.array(list(s.E.values()),'f2'))
                os.replace(s.seen+'.part',s.seen)
            except OSError: pass
        s.key=key; s.fit=None
        if len(L)<20: return
        E=np.array([x for x,_ in L]); G=sorted({g for _,g in L}); Y=np.array([G.index(g) for _,g in L]); m=E.mean(0); X=np.c_[E-m,np.full(len(E),.1)]; w=1/np.sqrt(np.bincount(Y))[Y]; W=X*w[:,None]
        s.fit=(E,Y,G,m,np.linalg.solve(W.T@X+.03*np.eye(X.shape[1]),W.T@np.eye(len(G))[Y]))
    def guess(s,picture):
        """-> {category: share}, together 1: half from the most similar assets, half from the fitted categories"""
        import numpy as np
        if not s.fit: return None
        E,Y,G,m,M=s.fit; e=s.look([picture])[0]; d=E@e; I=np.argsort(-d)[:40]; a=np.zeros(len(G)); np.add.at(a,Y[I],np.exp((d[I]-d[I[0]])/.02)); b=np.exp(np.r_[e-m,.1]@M*12); p=a/a.sum()/2+b/b.sum()/2; return dict(zip(G,p.tolist()))
FAINT=4.        # word points: far fewer than this means the name says little, so the picture decides
def combine(words,seen):
    """word points {category: points} and picture shares -> (categories best first, likely right?)"""
    t=sum(words.values())+FAINT; F=collections.Counter({g:v/t for g,v in words.items()})
    for g,v in seen.items(): F[g]+=WEIGHT*v
    b=F.most_common(8); return [g for g,_ in b],len(b)<2 or b[0][1]-b[1][1]>=SURE
