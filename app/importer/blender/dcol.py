# hython dcol.py TAG [i/n] : bake the base colour of the usdps materials into the geometry files as primvars:displayColor (linear)
import sys,os,json,time,traceback,shutil,tempfile
sys.argv=['dcol']+sys.argv[sys.argv.index('--')+1:]
import numpy as np
import OpenImageIO as oiio
from pxr import Usd,UsdGeom,UsdShade,Sdf,Vt
TAG=sys.argv[1]; I,N=map(int,(sys.argv[2] if len(sys.argv)>2 else '0/1').split('/')); B=os.environ['IMPORT_ROOT'].replace('\\','/').rstrip('/')+'/'
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
lin=lambda a:np.where(a<=.04045,a/12.92,((a+.055)/1.055)**2.4)
TMP=tempfile.mkdtemp(prefix='dcol_',dir=os.path.dirname(os.path.abspath(sys.argv[-1])))
IM={}
def rgb(f):
    b=oiio.ImageBuf(f); s=b.spec(); a=np.asarray(b.get_pixels(oiio.FLOAT),np.float32).reshape(s.height,s.width,-1)
    if b.has_error: raise RuntimeError(b.geterror())
    return a[:,:,:3] if a.shape[2]>2 else np.repeat(a[:,:,:1],3,2)
def small(o,f,ch,px=512):
    """a preview picture for formats Pillow cannot read, such as EXR"""
    b=oiio.ImageBuf(f); s=b.spec(); a=np.asarray(b.get_pixels(oiio.FLOAT),np.float32).reshape(s.height,s.width,-1)
    a=a[:,:,3:4] if ch=='a' and a.shape[2]>3 else a[:,:,:3] if a.shape[2]>2 else a[:,:,:1]; k=max(1,max(a.shape[:2])//px); h,w=a.shape[0]//k*k,a.shape[1]//k*k; a=a[:h,:w].clip(0,1).reshape(h//k,k,w//k,k,-1).mean((1,3))
    if ch=='rgb' and s.format.basetype in(oiio.HALF,oiio.FLOAT): a=np.where(a<=.0031308,a*12.92,1.055*a**(1/2.4)-.055)
    os.makedirs(os.path.dirname(o),exist_ok=True); w=oiio.ImageOutput.create(o); w.open(o,oiio.ImageSpec(a.shape[1],a.shape[0],a.shape[2],oiio.UINT8)); w.write_image(np.ascontiguousarray((a*255+.5).astype('u1'))); w.close()
def pyramid(f,raw):
    k=(f,raw)
    if k not in IM:
        a=rgb(f)[::-1]; a=(a if raw else lin(a)).astype(np.float32); L=[a]
        while min(a.shape[:2])>=2:
            h,w=a.shape[0]//2*2,a.shape[1]//2*2; a=a[:h,:w]; a=(a[::2,::2]+a[1::2,::2]+a[::2,1::2]+a[1::2,1::2])/4; L.append(a)
        IM[k]=L
    return IM[k]
def sample(a,uv,wrap):
    h,w=a.shape[:2]; o=0
    q=[]
    for j,n in((0,w),(1,h)):
        t=uv[:,j].astype(np.float64)
        t=t-np.floor(t) if wrap[j]=='repeat' else 1-np.abs((t%2)-1) if wrap[j]=='mirror' else t.clip(0,1)
        x=t*n-.5; i=np.floor(x).astype(np.int64); fr=(x-i).astype(np.float32); fix=(lambda v,n=n:v%n) if wrap[j]=='repeat' else (lambda v,n=n:v.clip(0,n-1)); q.append((fix(i),fix(i+1),fr[:,None]))
    (x0,x1,fx),(y0,y1,fy)=q
    return (a[y0,x0]*(1-fx)+a[y0,x1]*fx)*(1-fy)+(a[y1,x0]*(1-fx)+a[y1,x1]*fx)*fy
def look(mat):
    """what drives the base colour of a usdps material"""
    s=UsdShade.Shader(mat.GetPrim().GetChild('preview_surface')); i=s.GetInput('diffuseColor') if s else None
    if not i: return dict(c=(.18,)*3)
    if not i.HasConnectedSource(): v=i.Get(); return dict(c=tuple(v) if v is not None else (.18,)*3)
    t=UsdShade.Shader(i.GetConnectedSources()[0][0].source.GetPrim()); g=lambda s,n,d=None:(lambda x:x.Get() if x and x.Get() is not None else d)(s.GetInput(n))
    if t.GetIdAttr().Get()=='UsdPrimvarReader_float3': return dict(attr=g(t,'varname'))
    f=g(t,'file'); o=dict(img=(f.resolvedPath or f.path),raw=g(t,'sourceColorSpace')=='raw',wrap=(g(t,'wrapS','repeat'),g(t,'wrapT','repeat')),scale=np.array(g(t,'scale',(1,1,1,1)))[:3],bias=np.array(g(t,'bias',(0,0,0,0)))[:3],xf=None,uv='st')
    r=UsdShade.Shader(t.GetInput('st').GetConnectedSources()[0][0].source.GetPrim())
    if r.GetIdAttr().Get()=='UsdTransform2d': o['xf']=(g(r,'scale',(1,1)),g(r,'rotation',0),g(r,'translation',(0,0))); r=UsdShade.Shader(r.GetInput('in').GetConnectedSources()[0][0].source.GetPrim())
    o['uv']=g(r,'varname','st'); return o
def corners(pv,vi,nf):
    """a primvar's values per face corner"""
    if not pv or not pv.HasValue(): return None
    a=np.asarray(pv.ComputeFlattened()); k=pv.GetInterpolation()
    if k in('vertex','varying') and vi.size and len(a)>vi.max(): return a[vi]
    if k=='faceVarying' and len(a)==len(vi): return a
    if k=='uniform' and len(a)==len(nf): return np.repeat(a,nf,0)
    if k=='constant' and len(a): return np.repeat(a[:1],len(vi),0)
def do(asset,n):
    A=B+asset.replace('\\','/')+'/'; fg=A+FN['geometry']+'/'+n+'.usd'; fg=fg if os.path.exists(fg) else fg[:-4]+'_geo.usd'; IM.clear()
    c=Usd.Stage.CreateInMemory(); wk=os.path.join(TMP,'%d.usdc'%time.time_ns()); shutil.copyfile(fg,wk); L=Sdf.Layer.OpenAsAnonymous(wk); s=Usd.Stage.Open(L); T=str(s.GetDefaultPrim().GetPath()); top=c.DefinePrim(T); top.GetReferences().AddReference(L.identifier); top.GetReferences().AddReference(A+FN['material']+'/'+n+'_usdps.usda')
    LK={}; R=dict(meshes=0,tex=0,flat=0,attr=0,fv=0,noimg=0,nouv=0)
    for p in s.Traverse():
        if not p.IsA(UsdGeom.Mesh): continue
        m=UsdGeom.Mesh(p); nf=np.asarray(m.GetFaceVertexCountsAttr().Get() or [],np.int64); vi=np.asarray(m.GetFaceVertexIndicesAttr().Get() or [],np.int64); npt=len(m.GetPointsAttr().Get() or [])
        if not len(vi) or not npt: continue
        def mat(q):
            z=UsdShade.MaterialBindingAPI(q).ComputeBoundMaterial()[0]
            if not z: return None
            k=str(z.GetPath())
            if k not in LK: LK[k]=look(z)
            return k
        q=c.GetPrimAtPath(p.GetPath()); names=[mat(q)]; fm=np.zeros(len(nf),np.int64)
        for g in q.GetChildren():
            if g.GetTypeName()=='GeomSubset':
                ix=np.asarray(UsdGeom.Subset(g).GetIndicesAttr().Get() or [],np.int64); ix=ix[ix<len(nf)]; names.append(mat(g)); fm[ix]=len(names)-1
        cm=np.repeat(fm,nf); use=np.unique(fm); api=UsdGeom.PrimvarsAPI(p); col=np.full((len(vi),3),.18,np.float32); start=np.repeat(np.cumsum(nf)-nf,nf); nx=np.arange(len(vi))+1; last=nx==start+np.repeat(nf,nf); nx[last]=start[last]
        keep=api.GetPrimvar('displayColor'); kv=corners(keep,vi,nf) if keep and keep.GetInterpolation()!='constant' else None; R['meshes']+=1
        for u in use:
            l=LK.get(names[u]) or dict(c=(.18,)*3); w=cm==u
            if 'attr' in l:
                v=kv if l['attr']=='displayColor' else corners(api.GetPrimvar(l['attr'] or 'displayColor'),vi,nf)
                if v is not None: col[w]=np.asarray(v)[w][:,:3]; R['attr']+=1
                else: col[w]=.5
            elif 'img' in l:
                uv=corners(api.GetPrimvar(l['uv']),vi,nf); f=l['img']; ud='<UDIM>' in f
                try:
                    if uv is None or uv.shape[1]<2: P=None if ud else pyramid(f,l['raw']); v=P[-1].mean((0,1)) if P else np.full(3,.18); R['nouv']+=1
                    else:
                        uv=np.nan_to_num(uv[:,:2].astype(np.float64))
                        if l['xf']:
                            S,r,t=l['xf']; r=np.radians(r); x=uv*np.array(S); uv=np.stack([x[:,0]*np.cos(r)-x[:,1]*np.sin(r),x[:,0]*np.sin(r)+x[:,1]*np.cos(r)],1)+np.array(t)
                        e=np.abs(uv[nx]-uv).max(1)[w]; d=float(np.median(e)) if len(e) else 0; uw=uv[w]
                        def pick(P): return P[int(np.clip(np.floor(np.log2(max(d*max(P[0].shape[:2]),1))),0,max(0,len(P)-3)))]
                        if ud:
                            v=np.full((len(uw),3),.18,np.float32); tl=1001+np.floor(uw[:,0]).astype(int)+10*np.floor(uw[:,1]).astype(int)
                            for z in np.unique(tl):
                                g=f.replace('<UDIM>',str(z))
                                if os.path.exists(g): h=tl==z; v[h]=sample(pick(pyramid(g,l['raw'])),uw[h],l['wrap'])
                        else: v=sample(pick(pyramid(f,l['raw'])),uw,l['wrap'])
                    col[w]=v*l['scale']+l['bias']; R['tex']+=1
                except (OSError,ValueError) as x: R['noimg']+=1; R['why']=str(x)[:120]
            else: col[w]=l['c']; R['flat']+=1
        col=np.nan_to_num(col).clip(0,1).astype(np.float32)
        if kv is not None and not os.environ.get('AGAIN') and not any('attr' in (LK.get(names[u]) or {}) for u in use):   # keep the author's own vertex colours under another name
            z=api.CreatePrimvar('vertexColor',Sdf.ValueTypeNames.Color3fArray,keep.GetInterpolation()); z.Set(keep.Get()); 
            if keep.IsIndexed(): z.SetIndices(keep.GetIndices())
        api.RemovePrimvar('displayColor'); dc=api.CreatePrimvar('displayColor',Sdf.ValueTypeNames.Color3fArray)
        if np.ptp(col,0).max()<.002: dc.SetInterpolation('constant'); dc.Set(Vt.Vec3fArray.FromNumpy(col[:1].copy())); continue
        ct=np.bincount(vi,minlength=npt).clip(1); av=np.stack([np.bincount(vi,col[:,j],npt)/ct for j in range(3)],1).astype(np.float32)
        # colours that meet at a material border stay sharp: one colour per face corner
        if len(use)>1 and (np.abs(av[vi]-col).max(1)>.05).any():
            cq=(col*1023).round().astype(np.int64); key=cq[:,0]<<20|cq[:,1]<<10|cq[:,2]; _,i0,inv=np.unique(key,return_index=True,return_inverse=True)
            dc.SetInterpolation('faceVarying'); dc.Set(Vt.Vec3fArray.FromNumpy(col[i0].copy())); dc.SetIndices(Vt.IntArray.FromNumpy(inv.astype(np.int32).ravel())); R['fv']+=1
        else: dc.SetInterpolation('vertex'); dc.Set(Vt.Vec3fArray.FromNumpy(av.copy()))
    t=fg+'.dcol.tmp.usdc'; assert L.Export(t); R['mb']=[round(os.path.getsize(x)/1e6,2) for x in(fg,t)]
    try: os.replace(t,fg)
    except OSError: os.remove(t); raise
    return R
if __name__=='__main__':
    J={}
    for l in open(TAG+'.result.jsonl'):
        r=json.loads(l)
        if r['ok']: J[r['out']]=r
    bad=0
    for r in J.values():
        for o,f,ch in r.get('prev',[]):
            if not os.path.exists(o):
                try: small(o,f,ch)
                except Exception as x: print('DC no preview',f,x)
    with open(f'{TAG}.dcol{I}.jsonl','w') as log:
        for r in list(J.values())[I::N]:
            n=os.path.basename(r['out'])[:-4]; t=time.time()
            for x in os.listdir(TMP):
                try: os.remove(os.path.join(TMP,x))
                except OSError: pass
            try: q=do(r['asset'],n); q['ok']=True
            except Exception as x: q=dict(ok=False,err=traceback.format_exc()[-400:]); bad+=1
            q.update(out=r['out'],sec=round(time.time()-t,1)); log.write(json.dumps(q)+'\n'); log.flush()
            if len(J)<20 or not q['ok']: print('DC',n,{k:v for k,v in q.items() if k!='out'})
    print('DC done',I,'bad',bad)
