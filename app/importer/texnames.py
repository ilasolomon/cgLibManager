"""Neat names for textures. D: names of the folders inside an asset. names() works out new names from the messy ones, apply() renames the files of a finished asset and corrects every link.
A pattern says what a name looks like: <map>_<UDIM>, <asset>_<set>_<map> and so on. The ending of the file is kept.
<map> diffuse, normal, roughness...   <UDIM> tile number   <set> the part or material it belongs to   <asset> name of the asset   <res> 2k, 4k   <name> the old name, tidied
<Map> and <MAP> write it as Diffuse and DIFFUSE. A part that does not apply is left out together with its separator."""
import collections,json,os,re,urllib.parse
PIC={'.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr','.hdr','.dds','.psd','.tx','.tex','.rat','.gif'}
ext=lambda p:os.path.splitext(p)[1].lower()
# what a map can be called -> its neat name. STRONG words are believed anywhere in a name, WEAK ones only when the same set has other maps
STRONG={'baseColor':'basecolor basecolour basecol basecoloropacity basecoloralpha','diffuse':'albedo diffuse diff difuse colormap diffusecolor diffusemap albedotransparency',
'normal':'normal normals nrm nrml nml nmap normalmap normalbump','normal_dx':'normaldx normaldirectx normalsdx','normal_gl':'normalgl normalopengl normalsgl norgl','roughness':'roughness rougness roughnes rghness rgh','gloss':'glossiness gloss gls smoothness',
'metallic':'metallic metalness metalic metallness metalnes','height':'height heightmap hgt parallax','displacement':'displacement disp displace','bump':'bump bumpmap','ao':'ao ambientocclusion occlusion occl mixedao','opacity':'opacity opacityc opascity opascityc transparency alphamap','emission':'emissive emission emit emissioncolor emissivecolor illum selfillum',
'specular':'specular spec specularcolor specularlevel','specular_gloss':'specularglossiness specgloss specularsmoothness','metallic_roughness':'metallicroughness metalrough roughnessmetallic roughmetal','metallic_gloss':'metallicsmoothness metallicgloss metallicglossiness','orm':'orm aorm occlusionroughnessmetallic aoroughnessmetallic aoroughmetal','rma':'rma roughnessmetallicao','mra':'mra','mrao':'mrao',
'subsurface':'subsurface scattering sss translucency','cavity':'cavity','curvature':'curvature','thickness':'thickness','id':'matid colorid idmap materialid','lightmap':'lightmap','anisotropy':'anisotropy anisotropic','clearcoat':'clearcoat','sheen':'sheen'}
WEAK={'baseColor':'bc base','diffuse':'color colour col dif alb basic','normal':'norm nor nm','roughness':'rough','metallic':'metal met mtl','ao':'occ','opacity':'alpha alp opac trans','emission':'glow emis','height':'high','mask':'mask','orm':'arm','id':'id','reflection':'reflection refl'}
SHORT=dict(d='diffuse',c='diffuse',b='diffuse',n='normal',r='roughness',m='metallic',s='specular',g='gloss',e='emission',a='ao',h='height',o='opacity',ba='diffuse',ro='roughness',me='metallic',no='normal',he='height',al='diffuse')
STRONG={w:k for k,v in STRONG.items() for w in v.split()}; WEAK={w:k for k,v in WEAK.items() for w in v.split()}
SPLIT={'metallicroughnessmetal':'metallic','metallicroughnessrough':'roughness','metallicroughnessoccl':'ao','metallicroughnessocclusion':'ao'}; STRONG.update(SPLIT)
TAIL=re.compile(r'^(\d{1,2}k|512|1024|2048|4096|8192|(\d{3,4}x\d{3,4})|png|jpe?g|tga|tiff?|exr|bmp|srgb|raw|linear|lin|utility|texture|tex|map|maps|channels?|chann|rgb|rgba|\d{1,2}bits?|final|new|copy|acescg|aces)$')
NOISE=re.compile(r'^(t|tx|txt|tex|texture|textures|map|maps|mat|mats|material|materials|mtl|sg|low|lp|lowpoly|high|hp|highpoly|poly|default|initial|shading|group|initialshadinggroup|(ai)?(standard)?surface\d*(sg)?|ai|standard|lambert\d*(sg)?|blinn\d*(sg)?|phong\d*(sg)?|bake|baked|final|new|copy|export|uv|uvs|mesh|geo|mixed|sm|img|image|picture|untitled|tmp\w*|internal|from|source|\d{1,2}k|512|1024|2048|4096|8192|\d{3,4}x\d{3,4}|channels?|chann|png|jpe?g|tga)$')
EMPTY=re.compile(r'^(image|img|texture|tex|picture|untitled|material|mat|default|\d+|[0-9a-f]{8,}|tmp\w*)$')
def bare(p):
    n=os.path.basename(p)
    while ext(n) in PIC: n=os.path.splitext(n)[0]
    return n
def tokens(s):
    s=re.sub(r'(?i)base[ _-]?colou?r',' basecolor ',s); s=re.sub(r'([a-z\d])([A-Z][a-z])',r'\1 \2',s); s=re.sub(r'([a-z])([A-Z])',r'\1 \2',s); s=re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1 \2',s)
    return re.findall(r'\0|[^\W_\0]+',s.lower())
def space(p): m=re.search(r'(?i)(?:^|[_\-. ])(acescg|aces2065[_\-.]?1)$',bare(p)); return 'aces2065-1' if m and '2065' in m[1] else 'acescg' if m else ''
def res(T): return next((t for t in reversed(T) if re.fullmatch(r'\d{1,2}k',t)),None) or next(({'1024':'1k','2048':'2k','4096':'4k','8192':'8k','512':'512'}[t.split('x')[0]] for t in reversed(T) if re.fullmatch(r'(512|1024|2048|4096|8192)(x\d+)?',t)),'')
def plain(f):
    """X_Metallic_1001-X_Roughness_1001@channels, two maps in one picture, names its tile once"""
    n=bare(f); return re.sub(r'[_\-. ]?(1[01]\d\d)(-.*[_\-. ]\1(@\w+(=\w+)?)?)$',r'\2',n)
def tiles(F):
    """{file: (name with \\0 where the tile number was, tile)} for pictures that are UDIM tiles"""
    C=collections.defaultdict(dict)
    for f in F:
        n=plain(f)
        for m in re.finditer(r'(?<!\d)1[01]\d\d(?!\d)',n): C[os.path.dirname(f).lower(),n[:m.start()].lower(),n[m.end():].lower()].setdefault(int(m[0]),[]).append((f,m))
    real=any(1001 in d and len(d)>1 for d in C.values()); O={}
    for (_,a,b),d in sorted(C.items(),key=lambda x:-len(x[1])):
        if 1001 in d or len(d)>1 and max(d)-min(d)<40 and min(d)>1000 or real and re.search(r'(^|[._])$',a) and max(d)<1100:
            for t,f,m in((t,f,m) for t,L in d.items() for f,m in L):
                if f not in O: n=plain(f); O[f]=(n[:m.start()]+'\0'+n[m.end():],t)
    return O
def read(s,tail=""):
    """(set tokens, map, how sure: 3 a clear word, 2 a word that can mean something else, 1 a letter, 0 nothing, number behind it, resolution)"""
    s=re.sub(r'@\w+(=\w+)?$','',s); m=re.fullmatch(r'(.+?)-(.+)',s)
    if m:                       # Blender writes X_Metallic-X_Roughness for two maps in one picture
        a,b=read(m[1],tail),read(m[2],tail)
        if a[2]==b[2]==3 and {a[1],b[1]}=={'metallic','roughness'}: return a[0],'metallic_roughness',3,'',a[4]
    T=tokens(s); z=res(T); R=[t for t in T if t!='\0']; n=len(R)
    if n>1 and re.fullmatch(r'(gl|dx|ogl|opengl|directx)',R[-1]): R[-1]={'ogl':'gl','opengl':'gl','directx':'dx'}.get(R[-1],R[-1])
    end=n
    while end>1 and (R[end-1]==tail or TAIL.match(R[end-1]) and R[end-1] not in STRONG): end-=1
    num=''; e=end
    if e>1 and re.fullmatch(r'\d{1,3}',R[e-1]): num=R[e-1]; e-=1
    for hi in range(e,0,-1):                 # the last clear word, however many pieces it is written in
        for k in(4,3,2,1):
            if hi-k<0: continue
            w=''.join(R[hi-k:hi])
            if w in STRONG: at=hi==e; return [t for i,t in enumerate(R) if not hi-k<=i<hi and not(i>=end) and not(num and i==e)]+([num] if num and not at else []),STRONG[w],3,num if at else '',z
    w=R[e-1] if e else ''; m=re.fullmatch(r'([a-z]+?)(\d{1,2})',w); st=[t for i,t in enumerate(R) if i<e-1]
    if w in WEAK: return st,WEAK[w],2 if st or w not in('color','colour','base','rough','metal','norm') else 3,num,z
    if m and (m[1] in WEAK or m[1] in STRONG): return st,WEAK.get(m[1]) or STRONG[m[1]],2,m[2],z
    if R and R[0] in WEAK and n>1: return [t for t in R[1:end] ],WEAK[R[0]],1,'',z
    if e>1 and w in SHORT: return st,SHORT[w],1,num,z
    return R[:end],'',0,'',z
def tidy(T,own=()):
    """set tokens without filler. own: tokens of the asset's name, dropped from the front"""
    T=[t for t in T if t]; o=list(own)
    if o and T[:len(o)]==o and len(T)>len(o): T=T[len(o):]
    R=[t for t in T if not NOISE.match(t)]; return R or []
def fill(pattern,**v):
    def one(m):
        k=m[1]; x=str(v.get(k.lower(),'') or '')
        return x if k.lower()==k or k.lower()=='udim' else x.upper() if k.isupper() else '_'.join(w[:1].upper()+w[1:] for w in x.split('_'))
    s='/'.join(re.sub(r'<(\w+)>',one,p) for p in pattern.split('/')); s=re.sub(r'([_\-. ])[_\-. ]+',r'\1',s); return re.sub(r'\s+','_',s.strip('_-. '))
KNOWN={'map','udim','set','asset','res','name'}
def check(p):
    """a typed pattern, made usable; ValueError says what is wrong"""
    p=re.sub(r'(?i)\.(<ext>|ext|\*|png|jpe?g|exr|tiff?|tga)$','',p.strip()); p=re.sub(r'(?i)<(\w+)>',lambda m:'<UDIM>' if m[1].lower()=='udim' else m[0],p)
    bad=[k for k in re.findall(r'<([^<>]*)>',p) if k.lower() not in KNOWN]
    if bad: raise ValueError(f'<{bad[0]}> is not known. Use <map>, <UDIM>, <set>, <asset>, <res> or <name>')
    lit=re.sub(r'<\w+>','\1',p)
    if re.search(r'[<>:"/\\|?*]',lit): raise ValueError('These characters are not allowed in file names: < > : " / \\ | ? *')
    if not re.search(r'(?i)<(map|name)>',p):       # an example instead of a pattern: diffuse_<UDIM>
        for w in sorted(set(STRONG)|set(WEAK),key=len,reverse=True):
            m=re.search(r'(?i)(?<![a-z<])'+w+r'(?![a-z>])',p)
            if m: p=p[:m.start()]+('<MAP>' if m[0].isupper() and len(w)>2 else '<Map>' if m[0][0].isupper() else '<map>')+p[m.end():]; break
        else: raise ValueError('The pattern needs <map>, for example <map>_<UDIM>')
    return p
def names(F,pattern,asset,uses=None,words=None):
    """{file: new file} for pictures given as paths inside the textures folder. Files with one name (.png and .jpg) keep one name.
    uses: {file: (map, material)} from the finished materials, for names that say nothing. words: own names for the maps, {'diffuse':'basecolor'}"""
    pattern=check(pattern); uses=uses or {}; words=words or {}; F=[f for f in F if ext(f) in PIC]; U={}; TL=tiles(F); own=tokens(asset)
    for f in F:
        n,t=TL.get(f,(bare(f),0)); sp=space(f); n=re.sub(r'(?i)([_\-. ](srgb|raw|lin\w*|utility))?[_\-. ](acescg|aces2065[_\-.]?1)$','',n) if sp else n; u=U.setdefault((n.lower(),sp),dict(n=n,files=[],tile=False,space=sp)); u['files'].append((f,t)); u['tile']|=bool(t)
    E=collections.Counter(next((t for t in reversed(tokens(u['n'])) if t!='\0'),'') for u in U.values()); tail=next((t for t,k in E.items() if len(U)>2 and k==len(U) and not t.isdigit() and t not in STRONG and t not in WEAK and t not in SHORT),'')      # an ending that every picture has says nothing
    for u in U.values():
        u['set'],u['map'],u['sure'],u['num'],u['res']=read(u['n'],tail);
        if u['n'].lower().startswith('internal_ground_ao'): u.update(set=[],map='',sure=9)       # Sketchfab's own shadow under the model
        u['use']=next((uses[f] for f,_ in u['files'] if f in uses),None)
    L=list(U.values()); key=lambda u:' '.join(t for t in u['set'])
    G=collections.defaultdict(set)
    for u in L:
        if u['sure']==3: G[key(u)].add(u['map'])
    for lv in(2,1):          # weaker words count when the same set has other maps, or when the material uses the picture like that
        S=collections.defaultdict(set)
        for u in L:
            if u['sure'] and u['map']: S[key(u)].add(u['map'])
        for u in L:
            if u['sure']==lv and not(u['use'] and u['use'][0]==('diffuse' if u['map']=='baseColor' else u['map'])) and len(S[key(u)]|G[key(u)])<2: u.update(sure=0,map='',set=[t for t in tokens(u['n']) if t!='\0' and not TAIL.match(t)] or tokens(u['n']))
            elif u['sure']==lv: G[key(u)].add(u['map'])
    for u in L:
        if u['map'] or u['sure']==9: continue
        k=key(u)
        if u['use']: u['map']=u['use'][0]
        elif not {'diffuse','baseColor'}&G.get(k,{'diffuse'}): u['map']='diffuse'; G[k].add('diffuse')        # barrel.png beside barrel_normal.png
    for u in L:
        if u['use'] and u['map'] and (not u['set'] or all(EMPTY.match(t) for t in u['set'])): u['set']=[t for t in tokens(u['use'][1]) if t!='\0'] or u['set']
    M=[u for u in L if u['map']]; raw={tuple(u['set']) for u in M}; C={}
    def label(level):
        O={}
        for r in raw: O[r]=tidy(r,own if level==0 else ()) if level<2 else [t for t in r if not re.fullmatch(r'\d{1,2}k',t)]
        if len(O)>1:                # what all of them share says nothing
            V=[v for v in O.values()]; a=0
            while all(len(v)>a+1 for v in V) and len({v[a] for v in V})==1: a+=1
            b=0
            while all(len(v)-a>b+1 for v in V) and len({v[-1-b] for v in V})==1: b+=1
            if a and any(all(t.isdigit() for t in v[a:len(v)-b]) for v in V): a-=1       # 4 and 7 alone say nothing: planks_4, planks_7
            O={r:v[a:len(v)-b] for r,v in O.items()}
        return {r:'_'.join(v) for r,v in O.items()}
    A=[label(i) for i in(0,1,2)]
    for r in raw:                   # as short as possible while still telling the sets apart
        C[r]=next((x[r] for x in A if x[r] and sum(y==x[r] for y in x.values())==1),A[2][r])
    if len(raw)==1: r=next(iter(raw)); C[r]=A[0][r]
    def make(u,pat):
        nm='_'.join(tidy([t for t in tokens(u['n']) if t!='\0']) or [t for t in tokens(u['n']) if t!='\0']); mp=words.get(u['map'],u['map']); st=C.get(tuple(u['set']),'') if u['map'] else ''
        if not u['map']: mp=nm; p2=re.sub(r'(?i)<set>','',pat)
        else: p2=pat
        p2=p2 if not u['tile'] or '<UDIM>' in p2 else p2+'_<UDIM>'
        return fill(p2,map=mp,set=st,asset=asset if not(not u['map'] and nm.startswith(asset)) else '',res=u['res'],name=nm,udim='\0' if u['tile'] else '') or 'texture'
    N={id(u):make(u,pattern) for u in L}; cnt=collections.defaultdict(list); [cnt[N[id(u)].lower(),u['space']].append(u) for u in L]
    if not re.search('(?i)<set>',pattern) and any(len({tuple(u['set']) for u in v if u['map']})>1 for v in cnt.values()):       # several sets need their names to stay apart
        i=re.search(r'(?i)<(map|name)>',pattern).start(); cap=pattern[i+1].isupper(); p2=pattern[:i]+('<Set>' if cap else '<set>')+'_'+pattern[i:]; N={id(u):make(u,p2) for u in L}
    big=collections.defaultdict(list); used=set(); O={}
    for u in L: big[N[id(u)].lower(),u['space']].append(u)
    k_=lambda z:int(z[:-1])*1024 if z.endswith('k') else int(z or 0)
    for (n,sp),v in sorted(big.items()):
        if len(v)>1 and len({u['res'] for u in v})==len(v):         # the same picture in several sizes: the largest keeps the plain name
            for u in sorted(v,key=lambda u:-k_(u['res']))[1:]: N[id(u)]=stick(N[id(u)],u['res'] or 'small')
        elif len(v)>1 and all(u['num'] for u in v) and len({u['num'] for u in v})==len(v):
            for u in v: N[id(u)]=stick(N[id(u)],u['num'])
    for u in sorted(L,key=lambda u:(not u['map'],-u['sure'],u['n'].lower())):
        n=stick(N[id(u)],u['space']) if u['space'] else N[id(u)]; b=n; i=2
        while n.lower() in used: n=stick(b,str(i)); i+=1
        used.add(n.lower())
        for f,t in u['files']: d=os.path.dirname(f); e=ext(f); O[f]=(d+'/' if d else '')+n.replace('\0',str(t) if t else '')+e
    X=collections.Counter(v.lower() for v in O.values())            # a.tga.png beside a.png: both would become one file
    for f in O:
        if X[O[f].lower()]>1: O[f]=os.path.splitext(O[f])[0]+'_'+ext(os.path.splitext(f)[0])[1:]+ext(f) if ext(os.path.splitext(f)[0]) in PIC else O[f]
    seen=set()
    for f in sorted(O):
        q=O[f]; i=2
        while q.lower() in seen: a,e=os.path.splitext(O[f]); q=f'{a}_{i}{e}'; i+=1
        seen.add(q.lower()); O[f]=q
    return O
def stick(n,x):
    """add x to a name, in front of the tile number"""
    m=re.search(r'[_\-. ]?\0.*$',n); return n[:m.start()]+'_'+x+n[m.start():] if m and m.start() else n+'_'+x

# ---- renaming the files of a finished asset
TEXT={'.usda','.mtlx','.gltf','.obj','.mtl','.dae'}; SEALED={'.fbx','.ma','.mb','.max','.c4d','.3ds','.abc','.lxo','.spp','.ztl','.hip','.hipnc','.hiplc','.ase','.lwo','.skp'}
def walk(d): return [os.path.join(r,f) for r,_,fs in os.walk(d) for f in fs]
def textures(A,D):
    """pictures in textures/, without the small copies the importer made"""
    T=os.path.join(A,D['textures']); O=[]
    for r,ds,fs in os.walk(T):
        if r==T: ds[:]=[d for d in ds if d!='preview']
        O+=[os.path.relpath(os.path.join(r,f),T).replace('\\','/') for f in fs if ext(f) in PIC]
    return sorted(O)
SLOT={'base_color':'diffuse','basecolor':'diffuse','color':'diffuse','specular_roughness':'roughness','metalness':'metallic','opacity':'opacity','normal':'normal','emission_color':'emission','emission':'emission'}
def uses(A,D):
    """{picture: (map, material)} as the finished materials really use them; the colour wins when a picture is used twice"""
    O={}; rank=['diffuse','normal','metallic_roughness','emission','opacity','roughness','metallic']
    for f in walk(os.path.join(A,D['material'])):
        if not f.endswith('_mtlx.usda'): continue
        t=open(f,encoding='utf-8').read()
        for m in re.split(r'(?m)^(?=[ \t]*def Material ")',t)[1:]:
            mat=re.search(r'def Material "([^"]+)"',m)[1]; N={}
            for b in re.split(r'(?=def Shader ")',m)[1:]:
                n=re.search(r'def Shader "([^"]+)"',b)[1]; N[n]=(re.findall(r'asset inputs:\w+ = @([^@]+)@',b),re.findall(r'inputs:(\w+)\.connect = <[^>]*/([^/>.]+)\.outputs',b))
            top=next((n for n in N if 'surface' in n and N[n][1]),None)
            if not top: continue
            def down(n,seen):
                if n in seen or n not in N: return set()
                seen.add(n); return set(N[n][0]).union(*[down(x,seen) for _,x in N[n][1]]) if N[n][1] else set(N[n][0])
            for inp,x in N[top][1]:
                s=SLOT.get(inp)
                if s:
                    for p in down(x,set()):
                        q=os.path.relpath(os.path.normpath(os.path.join(os.path.dirname(f),p)),os.path.join(A,D['textures'])).replace('\\','/'); O.setdefault(q,{}).setdefault(s,mat)
    R={}
    for q,d in O.items():
        k='metallic_roughness' if {'roughness','metallic'}<=set(d) else min(d,key=rank.index); R[q]=(k,d.get(k) or next(iter(d.values())))
    for q in list(R):
        if '<UDIM>' in q:
            for i in range(1001,1100): R[q.replace('<UDIM>',str(i))]=R[q]
    return R
def moved(N,A,D):
    """N as full paths, and with <UDIM> for sets of tiles: {old: new}, lower case keys"""
    T=os.path.join(A,D['textures']); k=lambda p:os.path.normcase(os.path.normpath(os.path.join(T,p))); O={k(a):os.path.normpath(os.path.join(T,b)) for a,b in N.items()}; TL=tiles(list(N))
    for f,(n,t) in TL.items():
        a,b=(re.sub(r'%d(?!.*%d)'%(t,t),'<UDIM>',x) for x in(f,N[f])); O.setdefault(k(a),os.path.normpath(os.path.join(T,b)))
    return O
def rewrite(f,M):
    """correct the links in one text file; number changed"""
    d=os.path.dirname(f); e=ext(f); n=[0]
    def new(ref,quoted=False):
        if re.match(r'(?i)data:|https?:',ref): return ref
        x=urllib.parse.unquote(ref) if quoted else ref; q=M.get(os.path.normcase(os.path.normpath(os.path.join(d,x))))
        if not q: return ref
        n[0]+=1; y=os.path.relpath(q,d).replace('\\','/'); y='./'+y if x.startswith('./') and not y.startswith('.') else y
        return urllib.parse.quote(y) if quoted else y
    if e=='.gltf':
        j=json.load(open(f,encoding='utf-8-sig'))
        for x in j.get('images',[]):
            if x.get('uri'): x['uri']=new(x['uri'],True)
        if n[0]: json.dump(j,open(f,'w',encoding='utf-8'),ensure_ascii=False)
        return n[0]
    if e=='.obj': return 0
    t=open(f,encoding='utf-8',errors='surrogateescape',newline='').read()
    if e=='.usda': u=re.sub(r'@([^@\n]+)@',lambda m:'@'+new(m[1])+'@',t)
    elif e=='.mtlx': u=re.sub(r'(<input\b(?=[^>]*type="filename")[^>]*?\bvalue=")([^"]+)(")',lambda m:m[1]+new(m[2])+m[3],t)
    elif e=='.dae': u=re.sub(r'(<init_from>\s*)([^<]+?)(\s*</init_from>)',lambda m:m[1]+(new(m[2]) if new(m[2])!=m[2] else new(m[2],True))+m[3],t)
    else: u=re.sub(r'(?im)^(\s*(?:map_\w+|bump|disp|decal|refl|norm)\s+(?:-\w+\s+(?:[-\d.]+\s+|on\s+|off\s+|\w\s+)*)*)(.+?)(\s*)$',lambda m:m[1]+new(m[2])+m[3],t)
    if u!=t: open(f,'w',encoding='utf-8',errors='surrogateescape',newline='').write(u)
    return n[0]
def apply(A,N,D):
    """rename in the asset folder A. Returns ({old full path: new full path}, [source files that still ask for old names])"""
    T=os.path.join(A,D['textures']); N={a:b for a,b in N.items() if a!=b}
    if not N: return {},[]
    M=moved(N,A,D); P=os.path.join(T,'preview'); V={}
    if os.path.isdir(P):             # the small copies follow: textures/a/b.png has preview/a_b.jpg, perhaps with _png or _alpha behind it
        H={f.lower():f for f in os.listdir(P)}
        for a,b in sorted(N.items(),key=lambda x:-len(x[0])):
            x,y=(os.path.splitext(q)[0].replace('/','_') for q in(a,b))
            for z in('','_alpha','_'+ext(a)[1:],'_'+ext(a)[1:]+'_alpha'):
                h=H.pop((x+z+'.jpg').lower(),None)
                if h: V[h]=y+z+'.jpg'
        seen={h for h in H}
        for h in list(V):
            q=V[h]; i=2
            while q.lower() in seen: q=os.path.splitext(V[h])[0]+f'_{i}.jpg'; i+=1
            seen.add(q.lower()); V[h]=q
        TV=tiles(list(V)); k=lambda p:os.path.normcase(os.path.join(P,p)); M.update({k(a):os.path.join(P,b) for a,b in V.items()})
        for f,(n,t) in TV.items():
            a,b=(re.sub(r'%d(?!.*%d)'%(t,t),'<UDIM>',x) for x in(f,V[f])); M.setdefault(k(a),os.path.join(P,b))
    for Q,X in((T,N),(P,V)):
        L=[(os.path.join(Q,a),os.path.join(Q,b)) for a,b in X.items() if a!=b]
        for a,_ in L: os.rename(a,a+'.renaming')
        for a,b in L:
            if os.path.exists(b): raise OSError(b+' already exists')
            os.rename(a+'.renaming',b)
    for f in walk(A):
        if ext(f) in TEXT: rewrite(f,M)
    old={os.path.basename(a).lower().encode() for a in N}; left=[]
    for f in walk(os.path.join(A,D['source'])):
        if ext(f) in SEALED:
            b=open(f,'rb').read().lower(); w=b.replace(b'\0',b'') if ext(f)=='.max' else b
            if any(o in w for o in old): left.append(os.path.relpath(f,A).replace('\\','/'))
    return M,left
