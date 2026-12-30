import os,re
IMG=('.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr')
KW=dict(c='basecolor albedo diffuse diff dif color colour col bc d c alb basecol clr base bas basetex transferred',n='normal normals nrm norm nor nm n nml nrml',r='roughness rough rgh r rou rughness rg',m='metallic metalness metalic metal met mt mtl m',o='opacity alpha transparency opac',e='emissive emission emit emesive e illum emis',
 x='ao occlusion ambient height h disp displacement bump specular spec s sss scattering mask curvature curve id thickness cavity gloss glossiness reflection rm orm metallicroughness occlusionroughnessmetallic arm spc hdri env thumbnail')
KW={w:k for k,v in KW.items() for w in v.split()}; LASTKW=dict(ba='c',ro='r',me='m',no='n',he='x'); FIRSTKW=dict(am='c',nm='n',rm='r')
NOISE=set('1k 2k 4k 8k 16k srgb raw opengl directx dx gl ogl acescg texture textures tex map maps from mesh mixed baked bake txd u1 v1 png tga jpg jpeg final low high lp hp lod0 t'.split())
MN=set('material mat mi m sg mtl lambert blinn phong aistandard standard surface initial shading group default wire obj none low lp hp high mesh geo sm the'.split())
def toks(s):
    s=re.sub(r'([a-z])([A-Z])',r'\1 \2',s); s=re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1 \2',s); o=[]
    for t in re.findall(r'[^\W_]+',s.lower()): o+=[x for x in re.split(r'(\d+)',t) if x] if not re.fullmatch(r'\d+k|u\d|v\d',t) else [t]
    return o
def parse(p):
    s=os.path.basename(p)
    while os.path.splitext(s)[1].lower() in IMG: s=os.path.splitext(s)[0]
    s=re.sub(r'\(\d+\)$','',s); T=toks(s); T2=[]; ud=None; i=0
    dx=any(t in('directx','dx') for t in T)
    for t in T:
        if re.fullmatch(r'10\d\d',t) and ud is None: ud=int(t)
        elif t in NOISE and not(t=='t' and len(T)<2): pass
        else: T2.append(t)
    T=T2; k=None; J=[]
    while i<len(T):
        if i+1<len(T) and T[i]+T[i+1] in('basecolor','basecolour','basecol','metallicroughness','ambientocclusion'): J.append({'basecolour':'basecolor','ambientocclusion':'occlusion'}.get(T[i]+T[i+1],T[i]+T[i+1])); i+=2
        else: J.append(T[i]); i+=1
    T=J; last=[i for i,t in enumerate(T) if not t.isdigit()]; idx=None
    L=[i for i,t in enumerate(T) if t in KW and (len(t)>2 or t=='ao' or i==(last[-1] if last else -1))]
    if not L and len(T)>1 and T[-1] in LASTKW: idx=len(T)-1; k=LASTKW[T[-1]]
    if len(T)>1 and T[0] in FIRSTKW and not[i for i in L if i]: idx=0; k=FIRSTKW[T[0]]; L=[]
    if L:
        idx=L[-1]; k=KW[T[idx]]
        if k=='c':
            q=[i for i in L[:-1] if KW[T[i]] in 'xeo' and len(T[i])>2]
            if q: idx=q[-1]; k=KW[T[idx]]
    rest=[t for i,t in enumerate(T) if i!=idx and not(k=='c' and t in('base','color')) and not(k=='x' and t in('ambient','occlusion'))]
    if idx is not None and idx+1<len(T) and T[idx+1].isdigit() and idx>0 and idx+2==len(T) and len(T[idx+1])<2: 
        r2=[t for i,t in enumerate(T[:idx])]
        if r2 and not any(t.isdigit() for t in r2): pass
    return k or '?',tuple(str(int(t)) if t.isdigit() else t for t in rest),ud,dx
def texs(root):
    o=[]
    for r,ds,fs in os.walk(root):
        ds[:]=[d for d in ds if d not in('_work','work')]
        if r.lower()==root.lower(): continue
        for f in fs:
            if f.lower().endswith(IMG) and 'ground_ao_texture' not in f.lower() and 'thumbnail' not in f.lower() and os.path.getsize(os.path.join(r,f))>0: o.append(os.path.join(r,f))
    o.sort(key=lambda p:('from_source' in p.lower(),len(p.split(os.sep)),p)); return o
def sets(T):
    S={}
    for p in T:
        k,key,ud,dx=parse(p); d=S.setdefault(key,{}).setdefault(k,{})
        if ud not in d or (k=='c' and re.search(r'(?i)_d\.\w+$',p) and re.search(r'(?i)_c\.\w+$',d[ud][0])): d[ud]=(p,dx)
    # lone maps with names that differ only by nothing/extra: attach n/r/m-only sets to the single colour set
    C={k:v for k,v in S.items() if 'c' in v}
    if not C:
        for k,v in S.items():
            if 'e' in v: v['c']=v['e']; C[k]=v
    Q={k:v for k,v in S.items() if 'c' not in v and '?' in v}
    for k,v in Q.items(): v['c']=v['?']
    if len(C)==1:
        v=next(iter(C.values()))
        for k2,v2 in S.items():
            if v2 is not v and k2 not in Q:
                for kk in 'nrmoe':
                    if kk in v2 and kk not in v and (len(set(k2)-set(next(iter(C))))==0 or not k2 or len(S)<=4): v[kk]=v2[kk]
    return C,Q
def eq(a,b):
    if a==b: return 1
    if a.isdigit() or b.isdigit(): return 0
    if min(len(a),len(b))>=3 and (a.startswith(b) or b.startswith(a)): return .9
    return 0
def score(M,K):
    if not M or not K: return 0
    if ''.join(M)==''.join(K): return 2
    w=lambda t:2 if t.isdigit() else len(t)
    a,b=(M,K) if sum(map(w,M))<=sum(map(w,K)) else (K,M)
    h=sum(w(t)*max(eq(t,u) for u in b) for t in a); al=any(not t.isdigit() and len(t)>1 and any(eq(t,u) for u in b) for t in a)
    if not al: 
        return 0
    s=h/sum(map(w,a)); da={t for t in M if t.isdigit()}; db={t for t in K if t.isdigit()}
    if da and db and not da&db: s-=.45
    la=[t for t in M if t.isdigit()]; lb=[t for t in K if t.isdigit()]
    if la and lb and la[-1]!=lb[-1]: s-=.2
    ja,jb=''.join(M),''.join(K)
    if min(len(ja),len(jb))>4 and (ja in jb or jb in ja): s=max(s,.95 if not(la and lb and la[-1]!=lb[-1]) else s)
    return s+.05*h/max(1,sum(map(w,b)))
def common(L):
    if len(L)<2: return set()
    c=set(L[0])
    for x in L[1:]: c&=set(x)
    return c
def assign(mats,C,Q,blend=False):
    """mats: {name:{'objs':[..],'col':bool}} -> {name:(set,'name'|'only'|'order'|'last')}"""
    out={}; glass=lambda n:bool(re.search(r'glass|window|lens|transp|glas\b|steklo|screen_?glass',n.lower()))
    mt={n:[('%d'%int(t) if t.isdigit() else t) for t in toks(re.sub(r'\.\d{3}$','',n)) if t not in MN and t not in NOISE] for n in mats}
    cm=common([v for v in mt.values()]) if len(mt)>1 else set(); 
    for P,lim in((C,.6),(Q,.8)):
        if not P: continue
        cs=common(list(P)); 
        for n in mats:
            if n in out: continue
            best=[]
            for K in P:
                k=[t for t in K if t not in cs] or list(K); m=[t for t in mt[n] if t not in cm] or mt[n]
                s=max(score(mt[n],list(K)) if not(cs or cm) else 0,score(m,k),score(mt[n],k),score(m,list(K)))
                best.append((s,-len(K),K))
            best.sort(reverse=True)
            if best[0][0]>=lim: out[n]=(P[best[0][2]],'name',best[0][2]); continue
            if P is C:
                ob=[]
                for K in P:
                    k=[t for t in K if t not in cs] or list(K)
                    for o in mats[n]['objs'][:30]:
                        ot=['%d'%int(t) if t.isdigit() else t for t in toks(re.sub(r'\.\d{3}$','',o)) if t not in MN and t not in NOISE]
                        ob.append((score(ot,k),-len(K),K))
                ob.sort(reverse=True)
                if ob and ob[0][0]>=.75 and len(P)>1: out[n]=(P[ob[0][2]],'object',ob[0][2])
    ob=[n for n in out if out[n][1]=='object']
    if len(ob)>1 and len({out[n][2] for n in ob})==1 and len(C)>1:
        for n in ob: del out[n]
    pd=[n for n in out if out[n][1]=='name' and all(t.isdigit() for t in mt[n]) and re.match(r'(?i)[a-z]',n)]
    if pd and len([n for n in mats if all(t.isdigit() for t in mt[n])])!=len(pd):
        for n in pd: del out[n]
    P=C or (Q if len(Q)==1 else {})
    if any(t in('shadow','env','background') for K in P for t in K): P={K:v for K,v in P.items() if not set(K)&{'shadow','env','background'}}
    un=[n for n in mats if n not in out and not mats[n]['col'] and not glass(n)]
    if len(P)==1:
        K,v=next(iter(P.items())); ud=sorted(u for u in v['c'] if u)
        if len(ud)>1 and len(un)==len(ud):
            for n,u in zip(sorted(un,key=lambda n:[int(t) if t.isdigit() else t for t in re.split(r'(\d+)',n.lower())]),ud): out[n]=({k:{u:d[u]} for k,d in v.items() if u in d},'order',K+(str(u),))
        elif (len(mats)==1 if blend else (len(mats)<=3 if P is Q else (not out or len(mats)<=3))):
            for n in un: out[n]=(v,'only',K)
    elif P and un:
        left=[K for K in P if K not in {o[2] for o in out.values()}]
        if len(un)==1 and len(left)==1: out[un[0]]=(P[left[0]],'last',left[0])
        elif len(un)==len(left)>1:
            cs=common(left); num=lambda L:[int(t) for t in L if t.isdigit()]
            ks=[num([t for t in K if t not in cs]) for K in left]; ms=[num(re.findall(r'\d+',re.sub(r'\.\d{3}$','',n))) for n in un]
            if all(ks) and all(ms) and len({str(m) for m in ms})==len(un) and all(all(t.isdigit() for t in K if t not in cs) for K in left):
                for (_,n),(_,K) in zip(sorted(zip(ms,un)),sorted(zip(ks,left))): out[n]=(P[K],'order',K)
    return out
