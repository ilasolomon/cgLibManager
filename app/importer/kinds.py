"""Libraries that hold something other than models: HDRIs, texture sets and materials.
Used by engine.py."""
import collections,json,os,re,shutil,stat,subprocess,time
from .. import programs,system
from .base import ARCH,Problem,ext,free,md5,slug,wipe,writable
base=os.path.basename
HDR={'.exr','.hdr','.hdri','.tex','.tx','.rat'}; MADE={'.tx','.tex','.rat'}              # MADE: usually made from another picture for one renderer
PIC={'.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr','.hdr','.dds','.psd','.tx','.tex','.rat'}; SUB={'.spsm','.sbsar','.sbs','.sbsprs','.spp'}; READ=PIC-{'.rat'}; BRUSH={'.zbp','.abr','.brush','.brushset','.tpl'}
WHAT={'hdri':'HDRI','textures':'texture set','materials':'material'}
JUNK=re.compile(r'(?i)(^|[\\/])(\.[^\\/]*|__macosx|thumbs\.db|desktop\.ini)([\\/]|$)')
class Several(Exception):
    """one download that holds more than one asset; .sets are the names to look at one by one"""
    def __init__(s,sets,left=0): super().__init__(f'{len(sets)} separate items'); s.sets=sets; s.left=left           # left: files that belong to none of them
def files(d):
    return sorted(os.path.join(r,f) for r,_,fs in os.walk(d) for f in fs if not JUNK.search(os.path.relpath(os.path.join(r,f),d)))
def bare(p):
    """file name without any of its endings: a.exr.rat -> a"""
    n=base(p)
    while ext(n) in PIC|{'.zip'}: n=os.path.splitext(n)[0]
    return n
RES=re.compile(r'(?i)(?:^|(?<=[_\-. ]))(\d{1,2})k(?=$|[_\-. ])'); SPACE=[('acescg','aces.?cg|lin_ap1'),('aces2065-1','aces2065.?1|lin_ap0')]
def res_of(p): m=RES.findall(bare(p)); return int(m[-1]) if m else 0
def space_of(p):
    n=bare(p).lower()
    if ext(p)=='.tx' and re.search(r'_[^_]+_acescg$',n): return 'acescg'           # maketx names: from_to
    return next((k for k,r in SPACE if re.search(r'(^|[_\-. ])('+r+r')$',n)),'')
def hkey(p):
    """what stays the same between the sizes and colour versions of one HDRI"""
    n=bare(p)
    while True:
        m=re.sub(r'(?i)[_\-. ]+(\d{1,2}k|aces.?cg|aces2065.?1|srgb|raw|linear|lin|hdri?|latlong(map)?|equirect(angular)?|env|ref|nosun|test|8k)$','',n)
        if m==n or not m: return n.lower()
        n=m
# ---- texture maps by the end of their name
MAPS=[('packed','aorm|orm|arm|rma|mra|occlusionroughnessmetallic|rough_ao|ao_rough'),('colour','base[_ ]?colou?r|albedo|diffuse|diff|colou?r|col|dif|bc'),('roughness','roughness|rough|rgh'),('gloss','glossiness|gloss'),('metallic','metalness|metallic|metal|mtl'),
('normal','normal[_ ]?(?:opengl|directx|gl|dx)?|nor[_ ]?(?:gl|dx)?|nrm|norm|nmap|nm'),('height','height|displacement|disp|high|hgt|parallax'),('bump','bump'),('ao','ambient[_ ]?occlusion|occlusion|occ|ao'),('opacity','opacity|alpha|mask|transparency'),('emission','emissive|emission|emit|glow'),('specular','specular|spec'),('cavity','cavity|curvature')]
MAPS=[(k,re.compile(r'(?i)(?:^|[_\-. ])('+r+r')[_\-. ]?(\d{0,2})$')) for k,r in MAPS]; SEEN=re.compile(r'(?i)(preview|thumb|render|screenshot|_sphere|backplate)')
PACK={'aorm':['ao','roughness','metallic'],'orm':['ao','roughness','metallic'],'arm':['ao','roughness','metallic'],'occlusionroughnessmetallic':['ao','roughness','metallic'],'rma':['roughness','metallic','ao'],'mra':['metallic','roughness','ao'],'rough_ao':[],'ao_rough':[]}
def role(p):
    """(set name, map, which one, word) for a picture that is one map of a surface; map is '' when it says nothing"""
    n=bare(p); n=re.sub(r'(?i)_(raw|srgb_texture|srgb|linear|lin_\w+)(_acescg)?$','',n) if ext(p) in MADE else n; n=re.sub(r'([a-z])([A-Z])',r'\1_\2',n); n=re.sub(r'(?i)[_\-. ](\d{1,2}k|(512|1024|2048|4096|8192)(x(512|1024|2048|4096|8192))?|png|jpe?g|\d{1,2}b(it)?)(?=$|[_\-. ])','',n).rstrip('_-. ')
    n=re.sub(r'(?i)ambient_occlusion','ambientocclusion',n); n=re.sub(r'(?i)normal_(gl|dx)$',r'normal\1',n); n=re.sub(r'(?i)base_colou?r','basecolor',n)
    for k,r in MAPS:
        m=r.search(n)
        if m: return re.sub(r'[_\-. ]+','_',n[:m.start()]).strip('_').lower(),k,int(m[2] or 0),m[1].lower()
    return re.sub(r'[_\-. ]+','_',n).strip('_').lower(),'',0,''
def runs(F,least=8):
    """numbered pictures that follow each other: [[files]]"""
    G=collections.defaultdict(list)
    for f in F:
        if ext(f) in READ:
            for m in list(re.finditer(r'\d+',bare(f)))[-2:]: n=bare(f); G[os.path.dirname(f),n[:m.start()],n[m.end():],ext(f)].append((int(m[0]),f))
    O=[]; used=set()
    for L in sorted(G.values(),key=lambda L:-len(L)):
        L=sorted(x for x in L if x[1] not in used)
        if len(L)>=least and L[-1][0]-L[0][0]<len(L)*1.1: O.append([f for _,f in L]); used|={f for _,f in L}
    return O
def common(L): return os.path.commonpath([os.path.dirname(f) for f in L]) if L else ''
def split(kind,F,top):
    """the separate assets among these files: [(name, main file, [files])]. Files that belong to none are left out"""
    F=[f for f in F if ext(f) not in('.txt',)] if kind!='materials' else list(F); O=[]; left=set(F); below=lambda d:[f for f in F if (f+os.sep).startswith(d.rstrip(os.sep)+os.sep)]
    def take(n,main,L): L=sorted(f for f in set(L) if f in left); left.difference_update(L); O.append((n,main,L))
    if kind=='hdri':
        for f in F:                       # sIBL and RenderMan sets keep their folder together
            if ext(f)=='.ibl' or base(f).lower()=='asset.json':
                L=below(os.path.dirname(f)); H=[x for x in L if ext(x) in HDR]
                if H and f in left: d=os.path.dirname(f); take(os.path.splitext(base(d if d!=top or ext(f)!='.ibl' else f))[0] if d!=top or ext(f)!='.ibl' else base(f)[:-4],best(H),L)
        for L in runs([f for f in left if ext(f) in HDR]): take(re.sub(r'[\d_\-. ]+$','',os.path.commonprefix([bare(f) for f in L])) or base(os.path.dirname(L[0])),L[0],L)
        G=collections.defaultdict(list)
        for f in sorted(left):
            if ext(f) in HDR: d=os.path.dirname(f); k=hkey(f); G[d,k].append(f)
        for d,k in list(G):               # a picture just called HDR belongs to its folder
            if k in('hdr','hdri','env','image'):
                o=[q for e,q in G if e==d and q!=k]; q=o[0] if len(o)==1 else hkey(d) if d!=top else k
                if q!=k: G[d,q].extend(G.pop((d,k)))
        dirs=collections.Counter(d for d,_ in G)
        for (d,k),H in sorted(G.items()):
            L=H+([f for f in below(d) if ext(f) not in HDR] if dirs[d]==1 and (d!=top or len(dirs)==1) else [])
            n=next((bare(f)[:len(k)] for f in H if hkey(f)==k),base(d)); take(n,best(H),L)
        return O
    if kind=='materials':
        X=[f for f in F if ext(f)=='.mtlx' and not re.search(r'(?i)[\\/](stdlib|bxdf|alglib|pbrlib|libraries)[\\/]',f)]; many=collections.Counter(os.path.dirname(f) for f in X)
        for f in X:
            d=os.path.dirname(f); take(os.path.splitext(base(f))[0],f,below(d) if many[d]==1 and not any(os.path.dirname(g)!=d and g.startswith(d+os.sep) for g in X) else [f]+[g for g in below(d) if ext(g) in PIC])
        for f in sorted(left):
            if ext(f) in SUB-{'.sbsprs'}: n=os.path.splitext(base(f))[0]; take(n,f,[f]+[g for g in left if os.path.dirname(g)==os.path.dirname(f) and (ext(g) in PIC and os.path.splitext(base(g))[0].lower()==n.lower() or ext(g)=='.sbsprs' and sum(ext(h)=='.sbsar' and os.path.dirname(h)==os.path.dirname(f) for h in F)==1)])      # presets belong to their substance
        U=[f for f in left if ext(f) in('.uasset','.umap')]
        if U: d=common(U) or top; take(base(d if base(d).lower()!='content' else os.path.dirname(d)),U[0],below(d))
    S=collections.defaultdict(list); W=[f for f in sorted(left) if ext(f) in PIC and not SEEN.search(base(f))]
    for L in runs(W) if kind=='textures' else []:
        d=os.path.dirname(L[0]); n=re.sub(r'[\d_\-. ]+$','',os.path.commonprefix([bare(f) for f in L])); near=next((o for o in O if o[1] and common([o[1]]) and (d.startswith(common([o[1]])) or common([o[1]]).startswith(d))),None)
        if near: near[2].extend(L); left.difference_update(L)                       # colour and normal frames of one effect
        else: take(n if len(n)>4 else base(d),L[0],L)
    for f in W:
        if f in left:
            n,k,_,_=role(f)
            if k: S[n or base(os.path.dirname(f)).lower()].append(f)
    for n,L in sorted(S.items()):
        if len({role(f)[1] for f in L})<2: continue
        d=common(L); alone=sum(common(x).startswith(d) for x in S.values())==1; d=os.path.dirname(d) if base(d).lower()=='textures' and alone and d!=top else d
        L=L+([f for f in below(d) if f in left] if alone and (d!=top or len(S)==1) else []); nm=base(d) if alone and d!=top and base(d).lower()!='textures' else n; take(nm,next(iter(L)),L)
    if kind=='textures':
        D=collections.defaultdict(list)
        for f in sorted(left):
            if ext(f) in READ and not SEEN.search(base(f)): D[os.path.dirname(f)].append(f)
        for d,L in D.items():
            if len(L)>2 and d!=top or len(L)>2 and not O and len(D)==1: take(base(d),L[0],L+[f for f in left if os.path.dirname(f)==d])
            else: [take(bare(f),f,[f]) for f in L]
    return O
def best(H):
    """the file to light with: a readable original, highest resolution, plain linear colour first"""
    return min(H,key=lambda f:(ext(f)=='.rat',ext(f) in MADE,bool(re.search(r'(?i)_(env|nosun|test)$',bare(f))),-res_of(f),space_of(f)!='',ext(f)!='.exr',-os.path.getsize(f) if not res_of(f) else 0,f))
def clean(n):
    """a short name out of a download's name"""
    n=re.sub(r'(?i)^openfootagenet','',re.sub(r'(?i)^(\d+)_hdrmaps_com_free',r'hdrmaps_\1',n)); n=re.sub(r'([a-z])([A-Z])',r'\1_\2',n); n=re.sub(r'(?i)_(\d+k)_(\d+b)(_[A-Za-z0-9_]{7,9})?$','',n); n=re.sub(r'(?i)^GSG_MC\d+_A\d+_','',n); n=re.sub(r'(?i)[_\-. ](sd|png|jpe?g|\d{1,2}k|free sample|\d{10,})(?=$|[_\-. ])','',n); n=re.sub(r'(?i)[_\-. ](sd|png|jpe?g|\d{1,2}k)(?=$|[_\-. ])','',n); n=re.sub(r'^TH_','',n)
    n=re.sub(r'[^A-Za-z0-9]+','_',n).strip('_').lower(); return '_'.join(n.split('_')[:7]) or 'new_asset'
class Kind:
    """mixed into Engine"""
    def surfaces(s): return s.kind!='models'
    def kind_waiting(s):
        try: E=s.arrived()
        except OSError: return []
        ok=PIC|SUB|{'.mtlx','.zip','.rar','.7z','.tar','.gz','.tgz'}; D=[e.path for e in E if e.is_dir() and any(files(e.path))]; F=[e.path for e in E if e.is_file() and ext(e.name) in ok]; L=[f for f in F if ext(f) not in PIC]
        for n,m,fs in split(s.kind,[f for f in F if ext(f) in PIC|SUB|{'.mtlx'}],s.inbox): L=[f for f in L if f not in fs]; s.sets[m]=(n,fs); L.append(m)        # loose files: one line for each item, not for each file
        return sorted(D+L,key=lambda p:base(p).lower())
    def kind_inspect(s,src):
        s.load_library(); from .engine import NUMBERS; key=slug(base(src))[:24]+f'_{next(NUMBERS)}'; s.work=os.path.join(s.stage,key); raw=os.path.join(s.work,'raw')
        if src in s.sets: n,F=s.sets[src]; F=[f for f in F if os.path.exists(f)]; top=common(F); notes=[]
        else:
            arch=os.path.isfile(src) and ext(src) in ARCH or os.path.isdir(src) and any(ext(f) in ARCH for f in files(src)); n=os.path.splitext(base(src))[0] if os.path.isfile(src) else base(src); notes=[]; top=src if os.path.isdir(src) else os.path.dirname(src)
            if arch: 
                os.makedirs(s.work)
                try: notes=s.unpack_all(src,raw)
                except BaseException: wipe(s.work); raise
                top=raw
            F=files(top) if arch or os.path.isdir(src) else [src]; L=split(s.kind,F,top)
            if not L:
                wipe(s.work); raise Problem(f'There is no {WHAT[s.kind]} in this download')
            if len(L)>1:
                if arch:            # the unpacked files stay in the downloads folder, so each item can be looked at
                    to=free(os.path.join(s.inbox,slug(n) or 'download')); shutil.move(raw,to); wipe(s.work); L=split(s.kind,files(to),to)
                for m,a,fs in L: s.sets[a]=(m,fs)
                raise Several([a for _,a,_ in L],len(files(to) if arch else F)-sum(len(fs) for _,_,fs in L))
            m,a,fs=L[0]; n=m if os.path.isfile(src) or arch or len(clean(m))>=len(clean(n)) or s.kind=='hdri' else n
            if not arch: s.sets[src]=(n,fs if os.path.isfile(src) else F); F=s.sets[src][1]
        try:
            if not os.path.isdir(raw):
                if not F: raise Problem('The files of this download are gone')
                if sum(map(os.path.getsize,F))>shutil.disk_usage(s.lib).free*.4: raise Problem('Not enough free space')
                s.log(f'Copying {len(F)} file'+'s'*(len(F)>1))
                for f in F: s.check(); o=os.path.join(raw,os.path.relpath(f,top)); os.makedirs(os.path.dirname(o),exist_ok=True); shutil.copy2(f,o)
            job=dict(source=src,work=s.work,raw=raw,notes=notes,name=clean(n),kind=s.kind,extra_models=False,now=0,size=0,size_why='',note='',preview='',files=list(F) if src in s.sets else [src]); fs=files(raw); old,made=s.brought(raw,fs); fs=[f for f in fs if f not in made]; job['roles'],job['main'],job['type']=s.kind_roles(fs,raw)
            u=[x for x in s.assets if x['name']==job['name']]
            job['groups'],job['sure']=s.suggest_group(n+' '+' '.join(sorted({re.sub(r'\d+',' ',os.path.relpath(os.path.dirname(f),raw)) for f in fs})) if s.kind!='hdri' else n+' '+(base(os.path.dirname(src)) if src in s.sets else ''),[]); job['group']=job['groups'][0]; C=s.credits(fs); job.update({k:C.get(k,'') for k in('author','url','license')}); s.take_over(job,old,made); job['basis']=(job['group'],job['name']); s.measure(job); return job
        except BaseException: wipe(s.work); raise
    def kind_roles(s,F,raw):
        """{file: role}, main file, type"""
        R={}; rel=lambda f:os.path.relpath(f,raw); P=[f for f in F if ext(f) in PIC]; main=''; typ=''
        for f in F: R[rel(f)]='info' if ext(f) in('.txt','.pdf','.html','.url','.md','.htm','.rtf') else 'work' if SEEN.search(base(f)) or ext(f) not in PIC else 'texture'
        if s.kind=='hdri':
            H=[f for f in P if ext(f) in HDR]; q=runs(H); main=(q[0][0] if q else best(H)) if H else ''; typ='sequence' if q else 'hdri'; real=[f for f in H if ext(f) not in MADE]
            for f in F: R[rel(f)]='made' if f in H and ext(f) in MADE and f!=main and real else 'model' if f in H or ext(f)=='.ibl' or base(f).lower()=='asset.json' else 'plate' if ext(f) in('.jpg','.jpeg','.png') and not re.search(r'(?i)(preview|thumb|asset_\d+|swatch)',base(f)) else R[rel(f)] if R[rel(f)]!='texture' else 'work'
            if any(ext(f)=='.ibl' for f in F):
                for f in P: R[rel(f)]='model' if R[rel(f)] in('plate','work') else R[rel(f)]     # the .ibl file names them
        else:
            X=[f for f in F if ext(f)=='.mtlx' and not re.search(r'(?i)[\\/](stdlib|bxdf|alglib|pbrlib|libraries)[\\/]',f)]; B=sorted((f for f in F if ext(f) in SUB),key=lambda f:(['.sbsar','.spsm','.sbs','.spp','.sbsprs'].index(ext(f)),f)); q=runs([f for f in P if R[rel(f)]=='texture'])
            K={role(f)[1] for f in P if R[rel(f)]=='texture'}-{''}
            for f in F: R[rel(f)]='model' if ext(f) in SUB|BRUSH|{'.mtlx','.blend','.gsgm','.usda','.usdc','.usd'} and (f in X or ext(f)!='.mtlx') else R[rel(f)]
            if s.kind=='materials' and X:
                main=X[0]; typ='materialx'
                for f in F: R[rel(f)]='model' if ext(f) in('.mtlx','.glsl','.inline','.osl','.metal') else R[rel(f)]        # definitions the material brings along
            elif s.kind=='materials' and B: main=B[0]; typ='substance'
            elif s.kind=='materials' and any(ext(f)=='.uasset' for f in F):
                main=next(f for f in F if ext(f)=='.uasset'); typ='unreal'
                for f in F: R[rel(f)]='model'
            elif q: main=q[0][0]; typ='sequence'
            elif len(K)>1: main=next((f for f in P if role(f)[1]=='colour' and R[rel(f)]=='texture'),next(f for f in P if R[rel(f)]=='texture')); typ='texture set'
            else: L=[f for f in P if R[rel(f)]=='texture'] or P; main=L[0] if L else ''; typ='image' if len(L)==1 else 'collection'
        return R,main,typ
    def kind_plan(s,job):
        D=s.D; raw=job['raw']; n=job['name']; used=set(); O=[]; R=job['roles']; full=lambda r:os.path.join(raw,r); seen={}; main=os.path.relpath(job['main'],raw) if job['main'] else ''
        def put(p):
            a,b=os.path.splitext(p); k=2
            while p.lower() in used: p=f'{a}_{k}{b}'; k+=1
            used.add(p.lower()); return p
        dirs=[os.path.dirname(r) for r in R]; top=os.path.commonpath([d or '.' for d in dirs]) if all(dirs) else ''; sub=lambda r:os.path.relpath(r,top or '.').replace('\\','/'); keep=job['type'] in('sequence','unreal') or any(ext(r)=='.ibl' or base(r).lower()=='asset.json' for r in R)
        T=[r for r in R if R[r]=='texture']; big=max([res_of(r) or res_of(os.path.dirname(r)) for r in T] or [0]); size=collections.Counter(os.path.getsize(full(r)) for r in R); order={'.png':0,'.tif':1,'.tiff':1,'.tga':2,'.exr':3,'.jpg':5,'.jpeg':5}; stems={}
        for r in sorted(R,key=lambda r:(r!=main,-(res_of(r) or res_of(os.path.dirname(r))),order.get(ext(r),4),r.count(os.sep),r.lower())):
            k=R[r]; b=base(r); why='main file' if r==main else ''
            if k=='skip': continue
            if size[os.path.getsize(full(r))]>1 and job['type']!='sequence':
                h=md5(full(r)),b.lower()
                if h in seen and r!=main: O.append((r,'','identical to '+seen[h])); continue
            else: h=None
            if k in('model','made'):
                d=D['source'] if k=='model' else D['converted']
                if s.kind=='hdri' and not keep: c=bare(b); c=n+c[len(hkey(b)):] if c.lower().startswith(hkey(b)) else c; b=re.sub(r'[ ]+','_',c)+b[len(bare(b)):]
                elif r==main and job['type'] in('materialx','substance'): b=n+ext(b)
                if job['type']=='materialx' and r!=main and ext(r) in('.mtlx','.glsl','.inline','.osl','.metal'): c=os.path.relpath(r,os.path.dirname(main) or '.').replace('\\','/'); b=c if not c.startswith('..') else b
                q=put(d+'/'+(sub(r) if keep else b)); why=why or ('light' if k=='model' and s.kind=='hdri' else 'source' if k=='model' else 'made for one renderer')
            elif k=='plate': q=put(D['backplates']+'/'+b); why='background picture'
            elif k=='texture':
                z=res_of(r) or res_of(os.path.dirname(r)); t=os.path.splitext(b)[0].lower()
                if keep: q=sub(r)
                elif z and z<big: q=f'{z}k/'+b                                     # smaller versions of the same set
                elif t in stems and stems[t]!=ext(b): q=ext(b)[1:]+'/'+b           # the same picture in another format
                else: q=b; stems.setdefault(t,ext(b))
                q=put(D['textures']+'/'+q); why=why or 'texture'
            elif k=='info': q=put(b); why='information'
            else: q=put(D['work']+'/'+sub(r)); why='working file'
            if h: seen[h]=q
            O.append((r,q,why))
        return O
    def choose(s,L):
        """the maps to build a material from: {map: file}, packed order, whether the normal is DirectX. L: files, highest resolution only"""
        B=collections.defaultdict(list)
        for f in L:
            n,k,i,w=role(f)
            if k and (k!='packed' or PACK.get(w)): B[k].append((i,w,f))
        M={}; o=[]; dx=False; rank={'.png':0,'.tif':1,'.tiff':1,'.tga':1,'.exr':1,'.jpg':2,'.jpeg':2}
        for k,v in B.items():
            v.sort(key=lambda x:(bool(re.search('dx|directx',x[1])),x[0],rank.get(ext(x[2]),3) if k!='colour' else {'.exr':4}.get(ext(x[2]),rank.get(ext(x[2]),3)),x[2])); M[k]=v[0][2]
            if k=='packed': o=PACK[v[0][1]]
            if k=='normal': dx=bool(re.search('dx|directx',v[0][1]))
        if 'packed' in M and 'roughness' in M and ('metallic' in M or not o): del M['packed']
        return M,o,dx
    def surface(s,op,A,job,quick=False,**k):
        s.log('Making the picture' if quick else 'Making pictures and USD'); t=os.path.join(s.work,'tmp'); os.makedirs(t,exist_ok=True); j=os.path.join(s.work,'surface.json')
        if os.path.exists(j+'l'): os.remove(j+'l')
        json.dump(dict(op=op,dir=A.replace('\\','/'),name=job['name'],tmp=t.replace('\\','/'),quick=quick,**k),open(j,'w',encoding='utf-8')); s.blender('surface.py',[j]); return json.load(open(j+'l',encoding='utf-8')) if os.path.exists(j+'l') else dict(ok=False,errs=['Blender closed unexpectedly'],warn=[])
    def links(s,job,A,P,warn):
        """.mtlx: picture links to the new places; a name that does not exist becomes the one picture of the same map"""
        T=[q for _,q,_ in P if q.startswith(s.D['textures']+'/')]; by={base(q).lower():q for q in reversed(T)}; K=collections.defaultdict(list); [K[role(q)[1]].append(q) for q in T]; new={os.path.normcase(r):q or w.split('identical to ',1)[1] for r,q,w in P if q or 'identical to ' in w}
        for r,q,_ in P:
            if ext(q)!='.mtlx' or not q.startswith(s.D['source']+'/'): continue
            f=os.path.join(A,q); t=open(f,encoding='utf-8',errors='surrogateescape',newline='').read()
            def fix(m):
                v=m[3]; g=new.get(os.path.normcase(os.path.normpath(os.path.join(os.path.dirname(r),v)))) or by.get(re.split(r'[\\/]',v)[-1].lower()); k=role(v)[1]
                if not g and k and len(K[k])==1: g=K[k][0]; warn.append(f'The material asks for {base(v)}, which is not in the download; {base(g)} is used instead') if not base(g).lower().startswith(os.path.splitext(base(v))[0].lower()) else None
                a=re.sub(r'colorspace="[^"]*"','colorspace="acescg"',m[1]) if g and ext(g) in MADE and space_of(g)=='acescg' else m[1]        # the renderer copy is already converted
                return a+m[2]+(os.path.relpath(g,s.D['source']).replace('\\','/') if g else v)+m[4]
            u=re.sub(r'(<input\b(?=[^>]*type="filename")[^>]*?)(\bvalue=")([^"]+)(")',fix,t)
            if u!=t: open(f,'w',encoding='utf-8',errors='surrogateescape',newline='').write(u)
    def sub_picture(s,job,A):
        """the picture stored inside a .sbsar (a 7z archive), when it has one; .spsm files hold none"""
        z=programs.found(s.set)['seven_zip']['path']; f=next((f for f in files(A) if ext(f)=='.sbsar'),None)
        if not f or not z: return None
        L=[l[7:] for l in subprocess.run([z,'l','-slt','-ba',f],capture_output=True,creationflags=system.NO_WINDOW).stdout.decode('utf-8','replace').splitlines() if l.startswith('Path = ') and re.search(r'(?i)(thumb|icon|preview)[^\\/]*\.(png|jpe?g)$',l)]
        if not L: return None
        b=subprocess.run([z,'e','-so',f,L[0]],capture_output=True,creationflags=system.NO_WINDOW).stdout
        if len(b)<500: return None
        p=os.path.join(A,s.D['work'],job['name']+'_preview'+ext(L[0])); os.makedirs(os.path.dirname(p),exist_ok=True); open(p,'wb').write(b); return p
    def make(s,job,A,P,warn,quick=False):
        """pictures, facts and USD inside the asset folder A. Returns facts for metadata.json"""
        t=job['type']; main=next((q for _,q,w in P if w=='main file'),''); T=[q for _,q,w in P if q.startswith(s.D['textures']+'/') and q.count('/')==1 and ext(q) in READ]; I={}; job['made']=''
        if s.need(): warn.append(s.need()+', so there is no picture and only "Copy only" is possible.'); return I
        if t=='hdri':
            if ext(main)=='.rat': warn.append('No picture: only a Houdini .rat file, which cannot be read here'); return I
            r=s.surface('hdri',A,job,quick,file=main,space=space_of(main) or ('lin_rec709' if re.search(r'(?i)[_\-. ]srgb$',bare(main)) else ''))        # the name wins: some files carry a wrong label inside
        elif t=='sequence': 
            q=runs([q for _,q,_ in P if q]); L=next((x for x in q if main in x),q[0] if q else [main]); r=s.surface('images',A,job,quick,files=L,sequence=True,sizes=[main]); I['frames']=len(L)
        elif t in('image','collection'): r=s.surface('images',A,job,quick,files=[main] if t=='image' else T or [main],sizes=[main]); I.update({'pictures':len(T)} if t=='collection' else {})
        elif t=='materialx': s.links(job,A,P,warn); r=s.surface('mtlx',A,job,quick,file=main,sizes=T)
        elif t=='texture set':
            M,o,dx=s.choose(T); L=[(M[k],k not in('colour','emission')) for k in('colour','normal','roughness','gloss','packed','metallic','height','ao','opacity','emission','specular') if k in M]; I['maps']=sorted({role(q)[1] for q in T}-{''})
            if 'colour' not in M: r=s.surface('images',A,job,quick,files=T,sizes=T)
            else: r=s.surface('maps',A,job,quick,maps={k:v for k,v in M.items() if k in('colour','roughness','gloss','metallic','normal','opacity','emission','packed')},packed_order=o,normal_dx=dx,strip=L[:9] if s.kind=='textures' else [],sizes=T)
        else:
            pic=next((f for f in files(A) if ext(f) in('.png','.jpg','.jpeg') and (SEEN.search(base(f)) or os.path.splitext(base(f))[0].lower()==os.path.splitext(base(job['main']))[0].lower())),None)
            pic=pic or s.sub_picture(job,A)
            if not pic: warn.append('No picture: this kind of material can only be shown in its own program'); return I
            r=s.surface('images',A,job,quick,files=[os.path.relpath(pic,A).replace('\\','/')])
        warn+=[w for w in r.get('warn',[]) if w not in warn]
        if not r['ok']: warn.append('No picture: '+'; '.join(r['errs'])[:300]); return I
        if t=='hdri':
            I.update({k:r[k] for k in('projection','colour_space','peak','stops','warmth')}); I['resolution']=[r['width'],r['height']]
        z=[x for x in (r.get('sizes') or {}).values() if x[0]]
        if z: I['resolution']=max(z)
        if t=='materialx' and T: I['maps']=sorted({role(q)[1] for q in T}-{''})
        if I.get('resolution'): I['resolution_k']=max(1,round(max(I['resolution'])/1024)) if max(I['resolution'])>=700 else 0
        job['hard']=r.get('hard') if t=='hdri' and r.get('projection')=='latlong' else None; return I
    def kind_measure(s,job):
        """preview for the window"""
        s.work=job['work']; job['preview']=''; warn=[]; A=os.path.join(s.work,'look'); wipe(A); P=s.kind_plan(job)
        for r,q,w in P:
            if q and (job['type']!='sequence' or w=='main file') and not q.startswith((s.D['converted']+'/',s.D['work']+'/',s.D['backplates']+'/') if job['type'] not in('substance','unreal') else 'x/'):
                s.check(); o=os.path.join(A,q); os.makedirs(os.path.dirname(o),exist_ok=True); shutil.copy2(os.path.join(job['raw'],r),o)
        I=s.make(job,A,P if job['type']!='sequence' else [p for p in P if p[2]=='main file'],warn,True); p=os.path.join(A,'thumbnail.jpg'); k=os.path.join(s.work,'preview.jpg')
        if os.path.exists(p): os.replace(p,k); job['preview']=k
        wipe(A); job['look']={}; job['fact']=s.fact(job,I); job['notes']=job['notes']+warn
    def fact(s,job,I):
        n=len([1 for k in job['roles'].values() if k!='skip']); q=runs([r for r in job['roles']]) if job['type']=='sequence' else []; I={**I,'frames':len(q[0])} if q else I
        return ', '.join(filter(None,[{'hdri':'HDRI','materialx':'MaterialX material','substance':'Substance material','unreal':'Unreal materials'}.get(job['type'],job['type'].capitalize()),'%d x %d'%tuple(I['resolution']) if I.get('resolution') else '',f"{I['stops']:g} stops" if I.get('stops') and I.get('projection')=='latlong' else '',f"{I['frames']} frames" if I.get('frames') else '',f"{I['pictures']} pictures" if I.get('pictures') else '','maps: '+', '.join(I['maps']) if I.get('maps') else '',f'{n} file'+'s'*(n>1)]))
    def kind_run(s,job,step):
        dst=s.validate(job); s.work=job['work']
        if job.get('usd')!='copy' and s.need(): raise Problem(s.need()+'. Without it, choose Copy only.')
        s.drop=[]; n=job['name']; g=job['group']; warn=[]; N=4; step(0,N,'Arranging the files'); lib=os.path.join(s.work,'lib'); wipe(lib); A=os.path.join(lib,*g.split('/'),n); os.makedirs(A); P=s.kind_plan(job)
        for r,q,_ in P:
            s.check()
            if q: o=os.path.join(A,q); os.makedirs(os.path.dirname(o),exist_ok=True); shutil.copy2(os.path.join(job['raw'],r),o); writable(o)
        step(1,N,'Making pictures and USD'); I=s.make(job,A,P,warn); P=s.finish(job,A,P,warn); s.check(); step(2,N,'Writing the information and checking'); t=set(job['tags'])|{{'hdri':'hdri','textures':'texture','materials':'material'}[s.kind]}|{job['type'].replace(' ','_')}-{'hdri','image'}
        if I.get('resolution_k'): t.add(f"{I['resolution_k']}k")
        if job.get('hard') is not None: t|={'hard_light'} if job['hard']>.3 else {'soft_light'} if job['hard']<.06 else set()
        if s.kind=='hdri' and I.get('projection')=='latlong': t|={'warm'} if I['warmth']>1.35 else {'cool'} if I['warmth']<.75 else set()
        has=lambda f:f if os.path.isfile(os.path.join(A,f)) else ''; e=sorted({ext(q)[1:] for _,q,_ in P if q.startswith(s.D['textures' if s.kind=='textures' else 'source']+'/')} or {ext(q)[1:] for _,q,_ in P if q.startswith(s.D['textures']+'/')})
        m=dict(name=n,group=g,path=g+'/'+n,kind=s.kind,type=job['type'],tags=sorted(t),formats=e,note=job.get('note',''),thumbnail=has('thumbnail.jpg'),**I); [m.update({k:job[k]}) for k in('author','url','license') if job.get(k)]
        main=next((q for _,q,w in P if w=='main file'),''); m['source_file']=main; u={k:v for k,v in(('composed',has(n+'.usda')),('preview_material',has(s.D['material']+f'/{n}_usdps.usda')),('materialx',has(s.D['material']+f'/{n}_mtlx.usda'))) if v}
        if u: m['usd']=[u]
        if job.get('renamed'): m['renamed_textures']=job['renamed']
        if s.kind=='hdri' and ext(main)=='.tex': warn.append('Only a RenderMan .tex file: other renderers may not read it')
        m.update(imported=time.strftime('%Y-%m-%d'),downloaded_as=job.get('origin') or base(job['source']),made_by='cgLib Manager')
        with open(os.path.join(A,'metadata.json'),'w',encoding='utf-8') as f: json.dump(m,f,ensure_ascii=False,indent=2)
        lost=[w for w in warn if 'the download lacks' in w]; bad=[b for b in s.verify(A,m,P,[]) if not (lost and 'points to' in b)]
        for r,q,_ in P:
            if q and ext(q)!='.mtlx' and os.path.getsize(os.path.join(A,q))!=os.path.getsize(os.path.join(job['raw'],r)): bad.append(q+' is not complete')
        if bad: raise Problem('The finished asset did not pass its check, so nothing was added: '+'; '.join(bad[:4]))
        s.check(); step(3,N,'Filing it in the library'); s.file_it(job,A,dst,warn)
        if job.get('recycle') and all(s.is_download(f) for f in job['files']):
            L=[f for f in job['files'] if os.path.exists(f)]
            if L: s.clear([job['source']] if os.path.isdir(job['source']) else L,job,warn)
            for d in {os.path.dirname(f) for f in L}:         # folders this leaves empty
                while s.is_download(d):
                    try: os.rmdir(d)
                    except OSError: break
                    d=os.path.dirname(d)
        s.sets.pop(job['source'],None); step(N,N,'Done'); job['warnings']=warn; return dst
