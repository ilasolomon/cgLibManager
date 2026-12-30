"""bake all transforms of a USD asset into its points: real-world size, standing on y=0, every xform identity"""
import numpy as np
from pxr import Usd,UsdGeom,Gf,Sdf,Vt
def pts(a): return np.asarray(a if a is not None else [],np.float64).reshape(-1,3)
def v3(a): return Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(a,dtype=np.float32))
def n3(a):
    l=np.linalg.norm(a,axis=1,keepdims=True); return a/np.where(l>0,l,1)
def broken(c,f):
    """faces that use a point twice, have fewer than three points, or repeat another face; programs drop them on import and lose the texture coordinates with them"""
    n=len(c); s=np.cumsum(c)-c; bad=c<3
    for k in np.unique(c[c>=3]):
        w=np.where(c==k)[0]; q=np.sort(f[s[w][:,None]+np.arange(k)],1); d=(q[:,1:]==q[:,:-1]).any(1); bad[w[d]]=True
        g=w[~d]; q=q[~d]
        if len(g):
            o=np.lexsort(q.T[::-1]); q=q[o]; same=np.zeros(len(g),bool); same[1:]=(q[1:]==q[:-1]).all(1); bad[g[o[same]]]=True
    return bad
def clean(m):
    """remove broken faces with everything stored per face and per corner; returns how many"""
    c=np.asarray(m.GetFaceVertexCountsAttr().Get() or [],np.int64); f=np.asarray(m.GetFaceVertexIndicesAttr().Get() or [],np.int64)
    if not len(c) or c.sum()!=len(f): return 0
    bad=broken(c,f)
    if not bad.any() or bad.all(): return 0
    keep=~bad; kc=np.repeat(keep,c); n,nf=len(c),len(f); api=UsdGeom.PrimvarsAPI(m.GetPrim()); N=m.GetNormalsAttr()
    def cut(a,k): return type(a).FromNumpy(np.ascontiguousarray(np.asarray(a)[k]))
    if N.HasAuthoredValue() and N.Get() is not None: 
        k={'faceVarying':kc,'uniform':keep}.get(m.GetNormalsInterpolation())
        if k is not None and len(N.Get())==len(k): N.Set(cut(N.Get(),k))
    for v in api.GetPrimvarsWithAuthoredValues():
        k={'faceVarying':kc,'uniform':keep}.get(v.GetInterpolation())
        if k is None: continue
        if v.IsIndexed(): assert len(v.GetIndices())==len(k); v.SetIndices(cut(v.GetIndices(),k))
        else: assert len(v.Get())==len(k)*v.GetElementSize(); v.Set(cut(v.Get(),np.repeat(k,v.GetElementSize())))
    new=np.cumsum(keep)-1
    for x in UsdGeom.Subset.GetAllGeomSubsets(m):
        i=np.asarray(x.GetIndicesAttr().Get() or [],np.int64); i=i[keep[i]]; x.GetIndicesAttr().Set(Vt.IntArray.FromNumpy(new[i].astype(np.int32)))
    e=m.GetHoleIndicesAttr().Get()
    if e: i=np.asarray(e,np.int64); m.GetHoleIndicesAttr().Set(Vt.IntArray.FromNumpy(new[i[keep[i]]].astype(np.int32)))
    m.GetFaceVertexCountsAttr().Set(Vt.IntArray.FromNumpy(c[keep].astype(np.int32))); m.GetFaceVertexIndicesAttr().Set(Vt.IntArray.FromNumpy(f[kc].astype(np.int32))); return int(bad.sum())
def bake(st,rp,target,ground=True,turn=None):
    """turn: three rows, how to turn the model, with Z as height (turns.py). target(size)->scale factor, size = largest dimension now. ground: lowest point to height 0; otherwise height 0 of the file stays. returns dict(now,scale,dy,lo,hi,flipped)"""
    for p in st.TraverseAll():
        if p.IsA(UsdGeom.Mesh): clean(UsdGeom.Mesh(p))
    T=np.eye(4); C=np.array([[1,0,0],[0,0,1],[0,-1,0]],float)            # the files have Y as height
    if turn: T[:3,:3]=(C@np.array(turn,float)@C.T).T
    xc=UsdGeom.XformCache(); L=[]; lo=np.full(3,np.inf); hi=-lo; other=[]
    for p in st.TraverseAll():
        if p.IsA(UsdGeom.Mesh):
            m=UsdGeom.Mesh(p); M=np.array(xc.GetLocalToWorldTransform(p),np.float64)@T; a=pts(m.GetPointsAttr().Get()); w=a@M[:3,:3]+M[3,:3]; L.append((m,M,w))
            f=np.asarray(m.GetFaceVertexIndicesAttr().Get() or [],np.int64)
            if len(a) and len(f) and UsdGeom.Imageable(p).ComputeVisibility()!='invisible':
                u=np.zeros(len(a),bool); u[f]=True; q=w[u]; q=q[np.isfinite(q).all(1)]
                if len(q): lo=np.minimum(lo,q.min(0)); hi=np.maximum(hi,q.max(0))
        elif p.IsA(UsdGeom.Boundable) : other.append(str(p.GetPath()))
    if other: raise RuntimeError('cannot bake '+', '.join(other[:3]))
    if not np.isfinite(lo).all(): raise RuntimeError('no geometry in the usd')
    now=float((hi-lo).max()); k=float(target(now)); dy=-float(lo[1])*k if ground else 0.; nf=0
    for m,M,w in L:
        p=m.GetPrim(); R=M[:3,:3]; det=np.linalg.det(R)
        if len(w): w=w*k; w[:,1]+=dy; m.GetPointsAttr().Set(v3(w)); g=w[np.isfinite(w).all(1)]; m.GetExtentAttr().Set(v3(np.array([g.min(0),g.max(0)])))
        cof=np.stack([np.cross(R[1],R[2]),np.cross(R[2],R[0]),np.cross(R[0],R[1])])*(1 if det>=0 else -1)   # normals: inverse transpose, safe for flat scales
        api=UsdGeom.PrimvarsAPI(p); N=m.GetNormalsAttr()
        if N.HasAuthoredValue(): N.Set(v3(n3(pts(N.Get())@cof)))
        for v in api.GetPrimvarsWithAuthoredValues():
            t=v.GetTypeName()
            if t in(Sdf.ValueTypeNames.Normal3fArray,Sdf.ValueTypeNames.Vector3fArray): a=pts(v.Get()); v.Set(v3(n3(a@cof) if t==Sdf.ValueTypeNames.Normal3fArray else a@R))
        # a mirrored part turns inside out when baked: reverse its faces and everything stored per face corner
        left=m.GetOrientationAttr().Get()=='leftHanded'
        if (det<0)!=left:
            c=np.asarray(m.GetFaceVertexCountsAttr().Get() or [],np.int64); f=np.asarray(m.GetFaceVertexIndicesAttr().Get() or [],np.int64); s=np.repeat(np.cumsum(c)-c,c); e=np.repeat(np.cumsum(c)-1,c); o=s+e-np.arange(len(f)); n=len(f); nf+=1
            m.GetFaceVertexIndicesAttr().Set(Vt.IntArray.FromNumpy(f[o].astype(np.int32)))
            if N.HasAuthoredValue() and m.GetNormalsInterpolation()=='faceVarying' and len(N.Get())==n: N.Set(v3(np.asarray(N.Get())[o]))
            for v in api.GetPrimvarsWithAuthoredValues():
                if v.GetInterpolation()!='faceVarying': continue
                if v.IsIndexed(): i=np.asarray(v.GetIndices(),np.int32); assert len(i)==n; v.SetIndices(Vt.IntArray.FromNumpy(i[o]))
                else: a=v.Get(); assert len(a)==n; v.Set(type(a).FromNumpy(np.ascontiguousarray(np.asarray(a)[o])))
        if left: m.GetOrientationAttr().Set('rightHanded')
        for x in('velocities','accelerations'): p.RemoveProperty(x)
    for p in st.TraverseAll():
        for a in list(p.GetAuthoredProperties()):
            if a.GetName().startswith('xformOp'): p.RemoveProperty(a.GetName())
    lo=lo*k; hi=hi*k; lo[1]+=dy; hi[1]+=dy
    return dict(now=now,scale=k,dy=dy,lo=lo.tolist(),hi=hi.tolist(),flipped=nf)
