"""Pictures, facts and USD for libraries that hold no models: HDRIs, texture sets, single images, sequences and materials.
    blender -b -P surface.py -- job.json        writes job.json + 'l' with the result
job: op hdri | maps | mtlx | images, dir (asset folder), name, and what that op needs. All paths inside `dir` use /.
The material is always read back from the finished MaterialX USD file, so the picture shows what that file really holds."""
import bpy,sys,os,json,math,re,traceback
import numpy as np
import OpenImageIO as oiio
J=json.load(open(sys.argv[sys.argv.index('--')+1],encoding='utf-8')); DIR=J['dir']; NAME=J['name']; BG=(92,94,98); R=dict(ok=False,errs=[],warn=[])
P=lambda *a:os.path.join(DIR,*a)
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
# ---- pictures
def size(f):
    i=oiio.ImageInput.open(f)
    if not i: oiio.geterror(); return None
    s=i.spec(); r=(s.width,s.height,s.nchannels,str(s.format),{a.name.lower():a.value for a in s.extra_attribs}); i.close(); return r
def load(f,w=0,h=0):
    """linear RGB(A) float array, made smaller to w x h; also the biggest value before that"""
    b=oiio.ImageBuf(f)
    if not b.read(0,0,True,oiio.FLOAT): raise ValueError('cannot read '+os.path.basename(f)+': '+b.geterror())
    a=b.get_pixels(oiio.FLOAT)
    if a is None: raise ValueError('cannot read '+os.path.basename(f))
    top=float(np.nanmax(np.where(np.isfinite(a),a,0))); H,W=a.shape[:2]
    if w:
        a=np.nan_to_num(a,nan=0,posinf=6e4,neginf=0)
        if W>w or H>h:
            b=oiio.ImageBufAlgo.resize(oiio.ImageBuf(np.ascontiguousarray(a)),filtername='box',roi=oiio.ROI(0,w,0,h,0,1,0,a.shape[2])); a=b.get_pixels(oiio.FLOAT)
    if a.ndim==2: a=a[:,:,None]
    if a.shape[2]<3: a=np.concatenate([a[:,:,:1]]*3+([a[:,:,1:2]] if a.shape[2]==2 else []),2)
    return a,top
def srgb(x): x=np.clip(x,0,1); return np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055)
def film(x): return srgb(np.clip(x*(2.51*x+.03)/(x*(2.43*x+.59)+.14),0,1))
def to8(x): return (np.clip(x,0,1)*255+.5).astype('u1')
def jpg(f,a,q=88):
    s=oiio.ImageSpec(a.shape[1],a.shape[0],3,oiio.UINT8); s.attribute('Compression','jpeg:%d'%q); o=oiio.ImageOutput.create(f); o.open(f,s); o.write_image(np.ascontiguousarray(a[:,:,:3])); o.close()
def fit(a,n):
    """8 bit picture inside an n x n tile, never enlarged past 4 times"""
    h,w=a.shape[:2]; k=min(n/w,n/h,4); W,H=max(1,round(w*k)),max(1,round(h*k))
    b=oiio.ImageBufAlgo.resize(oiio.ImageBuf(np.ascontiguousarray(a.astype('f4'))),filtername='box' if k>=1 else 'lanczos3',roi=oiio.ROI(0,W,0,H,0,1,0,a.shape[2])).get_pixels(oiio.FLOAT); b=b.reshape(H,W,-1); t=np.full((n,n,3),BG,'f4')
    y,x=(n-H)//2,(n-W)//2; al=b[:,:,3:4]/255 if b.shape[2]>3 else 1; t[y:y+H,x:x+W]=b[:,:,:3]*al+t[y:y+H,x:x+W]*(1-al); return np.clip(t+.5,0,255).astype('u1')
def shown(f,n,data=False):
    """any picture file as an n x n tile"""
    z=size(f)
    if not z: raise ValueError('cannot read '+os.path.basename(f))
    w,h=z[0],z[1]; k=min(1,2*n/max(w,h)); a,top=load(f,max(1,round(w*k)),max(1,round(h*k))); hdr='float' in z[3] or 'half' in z[3]
    if hdr:
        c=a[:,:,:3]
        if data: lo,hi=float(c.min()),float(c.max()); c=(c-lo)/(hi-lo) if hi>1.001 or lo<-.001 else c
        else: c=srgb(c)
        a=np.concatenate([c,a[:,:,3:4]],2) if a.shape[2]>3 else c
    if a.shape[2]>3 and a[:,:,3].max()<=.004: a=a[:,:,:3]          # an empty alpha channel says nothing
    return fit(to8(a),n)
# ---- HDRI
TO709={'acescg':[[1.70505,-.62179,-.08326],[-.13026,1.14080,-.01055],[-.02400,-.12897,1.15297]],'aces2065-1':[[2.52169,-1.13413,-.38756],[-.27648,1.37272,-.09624],[-.01538,-.15298,1.16835]]}
def sample(E,d):
    """environment colour for directions (y up, -z is the middle of the picture)"""
    H,W=E.shape[:2]; u=(.5+np.arctan2(d[...,0],-d[...,2])/(2*np.pi))*W-.5; v=np.arccos(np.clip(d[...,1],-1,1))/np.pi*H-.5; x=np.floor(u).astype(int); y=np.floor(v).astype(int); fx=(u-x)[...,None]; fy=(v-y)[...,None]; y0,y1=np.clip(y,0,H-1),np.clip(y+1,0,H-1)
    return (E[y0,x%W]*(1-fx)+E[y0,(x+1)%W]*fx)*(1-fy)+(E[y1,x%W]*(1-fx)+E[y1,(x+1)%W]*fx)*fy
def ball(n,E,small,ex):
    """a chrome and a grey ball lit by the environment, n px each"""
    S=2; c=(np.arange(n*S)+.5)/(n*S)*2.06-1.03; X,Y=np.meshgrid(c,-c); r2=X*X+Y*Y; m=r2<1; Z=np.sqrt(np.clip(1-r2,0,1)); N=np.stack([X,Y,Z],-1); V=np.array([0,0,1.]); D=2*N[...,2:3]*N-V; O=[]
    h,w=small.shape[:2]; th=(np.arange(h)+.5)/h*np.pi; ph=((np.arange(w)+.5)/w-.5)*2*np.pi; T,F=np.meshgrid(th,ph,indexing='ij'); L=np.stack([np.sin(T)*np.sin(F),np.cos(T),-np.sin(T)*np.cos(F)],-1).reshape(-1,3); wt=(np.sin(T)*(np.pi/h)*(2*np.pi/w)).reshape(-1,1)*small.reshape(-1,3)
    k=24; g=np.linspace(-1,1,2*k+1); gx,gy=np.meshgrid(g,g); gz=np.sqrt(np.clip(1-gx*gx-gy*gy,0,1)); G=np.stack([gx,gy,gz],-1); G/=np.linalg.norm(G,axis=-1,keepdims=True); I=(np.clip(G.reshape(-1,3)@L.T,0,None)@wt).reshape(2*k+1,2*k+1,3)/np.pi
    px=(X+1)*k; py=(Y+1)*k; x=np.clip(np.floor(px).astype(int),0,2*k-1); y=np.clip(np.floor(py).astype(int),0,2*k-1); fx=np.clip(px-x,0,1)[...,None]; fy=np.clip(py-y,0,1)[...,None]; Q=(I[y,x]*(1-fx)+I[y,x+1]*fx)*(1-fy)+(I[y+1,x]*(1-fx)+I[y+1,x+1]*fx)*fy
    for c in(sample(E,D)*.9,Q*.5):
        a=np.where(m[...,None],film(c*ex),np.array(BG)/255); O.append(a.reshape(n,S,n,S,3).mean((1,3)))
    return O
def hdri():
    f=P(J['file']); z=size(f)
    if not z: raise ValueError(os.path.basename(f)+' cannot be read here')
    w,h=z[0],z[1]; pr=J.get('projection') or ('latlong' if abs(w/h-2)<.02 else 'angular' if abs(w/h-1)<.02 else 'flat'); k=min(1,4096/w); E,top=load(f,max(1,round(w*k)),max(1,round(h*k))); E=np.maximum(E[:,:,:3],0); cs=J.get('space') or ''; ch=z[4].get('chromaticities')
    if not cs and ch and abs(ch[0]-.7347)<.01: cs='aces2065-1'
    elif not cs and ch and abs(ch[0]-.71)<.006: cs='acescg'
    if cs in TO709: E=np.maximum(E@np.array(TO709[cs],'f4').T,0)
    lum=E@np.array([.2126,.7152,.0722],'f4'); sa=np.sin((np.arange(E.shape[0])+.5)/E.shape[0]*np.pi)[:,None]*np.ones_like(lum) if pr=='latlong' else np.ones_like(lum); pos=lum[lum>0]
    lit=sa*(lum>1e-4); key=math.exp(float((np.log(np.maximum(lum,1e-5))*lit).sum()/max(lit.sum(),1e-6))); mid=float((np.minimum(lum,key*20)*lit).sum()/max(lit.sum(),1e-6)); ex=.32/max(mid,1e-6)
    lo=float(np.percentile(pos,1)) if pos.size else 1e-5; o=np.argsort(lum.ravel())[::-1]; q=np.cumsum(sa.ravel()[o])/sa.sum(); e=np.cumsum((lum*sa).ravel()[o])/max((lum*sa).sum(),1e-9); hard=float(e[min(np.searchsorted(q,.001),len(e)-1)])
    m=(E*sa[...,None]).sum((0,1))/sa.sum(); R.update(width=w,height=h,projection=pr,colour_space=cs or 'lin_rec709',peak=round(top,1),stops=round(math.log2(max(top,1e-6)/max(lo,1e-6)),1),hard=round(hard,3),warmth=round(float(m[0]/max(m[2],1e-6)),2),bits=z[3])
    if pr!='latlong':
        t=fit(to8(film(E*ex)),512); jpg(P('thumbnail.jpg'),t)
    else:
        T=np.full((512,512,3),BG,'u1'); b=oiio.ImageBufAlgo.resize(oiio.ImageBuf(np.ascontiguousarray(film(E*ex).astype('f4'))),filtername='box',roi=oiio.ROI(0,512,0,256,0,1,0,3)).get_pixels(oiio.FLOAT); T[:256]=to8(b)
        s=oiio.ImageBufAlgo.resize(oiio.ImageBuf(np.ascontiguousarray(E.astype('f4'))),filtername='box',roi=oiio.ROI(0,64,0,32,0,1,0,3)).get_pixels(oiio.FLOAT)
        for i,x in enumerate(ball(236,E,s,ex)): T[266:502,14+i*248:250+i*248]=to8(x)
        jpg(P('thumbnail.jpg'),T,90); n=384; F=[]         # hovering looks around: 8 views, 45 degrees apart, starting at the middle of the picture
        c=(np.arange(n*2)+.5)/(n*2)*2-1; X,Y=np.meshgrid(c,-c); D=np.stack([X,Y,-np.ones_like(X)],-1); D/=np.linalg.norm(D,axis=-1,keepdims=True)
        for i in range(8):
            a=(i-3.5)*math.pi/4; ca,sa_=math.cos(a),math.sin(a); d=np.stack([D[...,0]*ca-D[...,2]*sa_,D[...,1],D[...,0]*sa_+D[...,2]*ca],-1); F.append(film(sample(E,d)*ex).reshape(n,2,n,2,3).mean((1,3)))
        jpg(P('turntable.jpg'),to8(np.concatenate(F,1)),80)
    if pr!='latlong': return            # a photographed ball or a chart is not a finished environment
    # the light, ready to reference
    space={'acescg':'lin_ap1','aces2065-1':'lin_ap0'}.get(cs,'lin_rec709')
    open(P(NAME+'.usda'),'w',encoding='utf-8',newline='\n').write(f'''#usda 1.0
(
    "Dome light with the HDRI {NAME}"
    defaultPrim = "{ID}"
    metersPerUnit = 1
    upAxis = "Y"
)

def Xform "{ID}" (
    assetInfo = {{
        asset identifier = @./{NAME}.usda@
        string name = "{NAME}"
    }}
    kind = "component"
)
{{
    def DomeLight "light"
    {{
        float inputs:intensity = 1
        asset inputs:texture:file = @./{J['file']}@ (
            colorSpace = "{space}"
        )
        token inputs:texture:format = "latlong"
    }}
}}
''')
# ---- materials: writing
def ident(s): s=re.sub(r'\W','_',s); return '_'+s if s[:1].isdigit() else s
ID=ident(NAME)
def head(what): return f'#usda 1.0\n(\n    "{what}"\n    defaultPrim = "{ID}"\n    metersPerUnit = 1\n    upAxis = "Y"\n)\n\n'
def write_maps():
    """standard surface from a texture set. maps: colour roughness gloss metallic normal height ao opacity emission packed(+order)"""
    M=J['maps']; b=f'/{ID}/mtl/mtlx/{ID}'; S=[]; I=[]; dx=J.get('normal_dx')
    def tex(n,f,t,cs=''): S.append((n,f'ND_image_{t}',[f'asset inputs:file = @../{f}@'+(f' (\n                        colorSpace = "{cs}"\n                    )' if cs else ''),f'float2 inputs:texcoord.connect = <{b}/uv.outputs:out>','string inputs:uaddressmode = "periodic"','string inputs:vaddressmode = "periodic"'],t)); return f'<{b}/{n}.outputs:out>'
    def node(n,i,L,t): S.append((n,i,L,t)); return f'<{b}/{n}.outputs:out>'
    typ={'color3':'color3f','vector3':'float3','float':'float','vector2':'float2'}
    if 'colour' in M: hdr=os.path.splitext(M['colour'])[1].lower() in('.exr','.hdr'); I.append('color3f inputs:base_color.connect = '+tex('color_texture',M['colour'],'color3','lin_rec709' if hdr else 'srgb_texture'))
    pk=None
    if 'packed' in M: pk=tex('packed_texture',M['packed'],'vector3','raw'); O=J['packed_order']
    ch=lambda k:node(k+'_channel','ND_extract_vector3',[f'float3 inputs:in.connect = {pk}',f'int inputs:index = {O.index(k)}'],'float') if pk and k in O else ''
    r=tex('roughness_texture',M['roughness'],'float','raw') if 'roughness' in M else node('roughness_from_gloss','ND_invert_float',['float inputs:in.connect = '+tex('gloss_texture',M['gloss'],'float','raw')],'float') if 'gloss' in M else ch('roughness')
    I.append('float inputs:specular_roughness'+(f'.connect = {r}' if r else ' = 0.5')); m=tex('metallic_texture',M['metallic'],'float','raw') if 'metallic' in M else ch('metallic'); I.append('float inputs:metalness'+(f'.connect = {m}' if m else ' = 0'))
    if 'normal' in M:
        t=tex('normal_texture',M['normal'],'vector3','raw')
        if dx: t=node('normal_flip_scaled','ND_multiply_vector3',[f'float3 inputs:in1.connect = {t}','float3 inputs:in2 = (1, -1, 1)'],'vector3'); t=node('normal_flip','ND_add_vector3',[f'float3 inputs:in1.connect = {t}','float3 inputs:in2 = (0, 1, 0)'],'vector3')     # DirectX green points the other way
        I.append('float3 inputs:normal.connect = '+node('normal_map','ND_normalmap',[f'float3 inputs:in.connect = {t}'],'vector3'))
    if 'opacity' in M: I.append('color3f inputs:opacity.connect = '+tex('opacity_texture',M['opacity'],'color3','raw'))
    if 'emission' in M: I+=['float inputs:emission = 1','color3f inputs:emission_color.connect = '+tex('emission_texture',M['emission'],'color3','srgb_texture')]
    t=head(f'Full material for {NAME} (MaterialX standard surface, full size textures)')+f'def Scope "{ID}"\n{{\n    def Scope "mtl"\n    {{\n        def Scope "mtlx"\n        {{\n            def Material "{ID}"\n            {{\n                token outputs:mtlx:surface.connect = <{b}/standard_surface.outputs:out>\n'
    def sh(n,i,L,o): return f'\n                def Shader "{n}"\n                {{\n                    uniform token info:id = "{i}"\n'+''.join(f'                    {x}\n' for x in L)+f'                    {o} outputs:out\n                }}\n'
    t+=sh('standard_surface','ND_standard_surface_surfaceshader',['float inputs:base = 1']+I+['float inputs:specular_IOR = 1.5'],'token')+sh('uv','ND_geompropvalue_vector2',['string inputs:geomprop = "st"'],'float2')
    for n,i,L,o in S: t+=sh(n,i,L,typ[o])
    os.makedirs(P(FN['material']),exist_ok=True); open(P(FN['material'],NAME+'_mtlx.usda'),'w',encoding='utf-8',newline='\n').write(t+'            }\n        }\n    }\n}\n')
def unwrap(f):
    """materials wrapped in a node of their own: a copy with that node opened up, because USD does not read those"""
    t=open(f,encoding='utf-8',errors='replace').read()
    if '<nodedef' not in t: return f
    import MaterialX as mx
    d=mx.createDocument(); o=mx.XmlReadOptions(); own=os.path.dirname(f); o.readXIncludeFunction=None; mx.readFromXmlString(d,re.sub(r'<xi:include[^>]*/>','',t),mx.FileSearchPath(own),o); mine={x.getName() for x in d.getChildren()}; local={x.getName() for x in d.getNodeDefs()}; lib=mx.createDocument(); mx.loadLibraries(mx.getDefaultDataLibraryFolders(),mx.getDefaultDataSearchPath(),lib); d.importLibrary(lib)
    def ours(n): q=n.getNodeDef(); return bool(q) and q.getName() in local
    for g in d.getNodeGraphs():
        if g.getName() in mine and not g.getNodeDefString(): g.flattenSubgraphs('',ours)
    d.flattenSubgraphs('',ours)
    for x in list(d.getChildren()):
        if x.getName() not in mine and x.getCategory() in('nodedef','implementation','typedef','unitdef','unittypedef','targetdef','geompropdef','nodegraph') or x.getName() in local or x.getCategory()=='nodegraph' and x.getAttribute('nodedef'): d.removeChild(x.getName())
    q=os.path.join(own,'_opened.mtlx'); mx.writeToXmlFile(d,q); return q
def write_mtlx():
    """a .mtlx file as USD, with our names and links that start from the material folder"""
    from pxr import Usd,UsdShade,Sdf
    f0=P(J['file'])
    try: f=unwrap(f0)
    except Exception as x: f=f0; R['warn'].append('This material uses a node of its own that could not be opened: '+str(x)[:100])
    s=Usd.Stage.Open(f)
    if f!=f0: os.remove(f)
    if not s: raise ValueError('cannot read '+J['file'])
    ms=[p for p in s.Traverse() if p.IsA(UsdShade.Material)]
    if not ms: raise ValueError('no material in '+J['file'])
    F=s.Flatten(); o=Sdf.Layer.CreateAnonymous('.usda'); names=set(); os.makedirs(P(FN['material']),exist_ok=True)
    for p in('/'+ID,f'/{ID}/mtl',f'/{ID}/mtl/mtlx'): q=Sdf.CreatePrimInLayer(o,p); q.specifier=Sdf.SpecifierDef; q.typeName='Scope'
    o.defaultPrim=ID; o.pseudoRoot.SetInfo('metersPerUnit',1.0); o.pseudoRoot.SetInfo('upAxis','Y'); o.pseudoRoot.SetInfo('comment',f'Full material for {NAME} (from {os.path.basename(f0)}, full size textures)'); out=[]
    for m in ms:
        n=ID if len(ms)==1 else ident(m.GetName()); a=m.GetPath(); b=Sdf.Path(f'/{ID}/mtl/mtlx/{n}'); Sdf.CopySpec(F,a,o,b); out.append(n); own=os.path.dirname(f); lost=[]; long=[]
        def fix(path):
            x=o.GetObjectAtPath(path)
            if isinstance(x,Sdf.AttributeSpec):
                L=x.connectionPathList
                for k in('explicitItems','prependedItems','appendedItems'):
                    v=[c.ReplacePrefix(a,b) for c in getattr(L,k)]
                    if v: setattr(L,k,v)
                if isinstance(x.default,Sdf.AssetPath) and x.default.path:
                    r=x.default.path; g=r if os.path.isabs(r) else os.path.join(own,r); g=os.path.normpath(g)
                    if not os.path.exists(g) and '<' not in g: (long if len(g)>=260 else lost).append(os.path.basename(g))
                    x.default=Sdf.AssetPath(os.path.relpath(g,P(FN['material'])).replace('\\','/'))
        o.Traverse(b,fix)
        for q in long: R['warn'].append('Not readable because its full path is longer than 260 characters: '+q)
        for q in lost: R['warn'].append('Picture the material asks for but the download lacks: '+q)
    o.Export(P(FN['material'],NAME+'_mtlx.usda')); return out
# ---- materials: reading back into Blender nodes
class Graph:
    """a UsdShade network as Blender nodes; every value is a socket, a number or a tuple"""
    def __init__(s,mat,nt): s.m=mat; s.t=nt; s.done={}; s.odd=set(); s.rep=[]
    def new(s,k,**o):
        n=s.t.nodes.new(k)
        for a,v in o.items(): setattr(n,a,v)
        return n
    def put(s,sock,v):
        if v is None: return
        if isinstance(v,bpy.types.NodeSocket): s.t.links.new(v,sock); return
        w=sock.default_value
        if hasattr(w,'__len__'):
            n=len(w); v=tuple(v) if isinstance(v,(tuple,list)) else (v,)*3; v=(v+(0,)*n)[:min(n,3)]+((1,) if n==4 else ()); sock.default_value=v
        else: sock.default_value=float(sum(v[:3])/3 if isinstance(v,(tuple,list)) else v)
    def src(s,inp):
        """value of a UsdShade input"""
        from pxr import UsdShade
        if not inp: return None
        A=UsdShade.Utils.GetValueProducingAttributes(inp)
        if not A: return None
        a=A[0]
        if UsdShade.Output.IsOutput(a): return s.node(UsdShade.Shader(a.GetPrim()),a.GetName().split(':')[-1])
        v=a.Get()
        if isinstance(v,(bool,int,float,str)) or v is None: return float(v) if isinstance(v,(bool,int)) else v
        try: return tuple(float(x) for x in v)
        except TypeError: return v
    def arg(s,n,k,d=None): v=s.src(n.GetInput(k)); return d if v is None else v
    def math(s,op,*v,clamp=False):
        vec=any(isinstance(x,(tuple,list)) or isinstance(x,bpy.types.NodeSocket) and x.type in('RGBA','VECTOR') for x in v)
        if not any(isinstance(x,bpy.types.NodeSocket) for x in v) and op in('ADD','SUBTRACT','MULTIPLY','DIVIDE','MINIMUM','MAXIMUM','POWER'):
            f={'ADD':lambda a,b:a+b,'SUBTRACT':lambda a,b:a-b,'MULTIPLY':lambda a,b:a*b,'DIVIDE':lambda a,b:a/b if b else 0,'MINIMUM':min,'MAXIMUM':max,'POWER':lambda a,b:max(a,0)**b}[op]
            if not vec: return f(*v)
            n=max(len(x) for x in v if isinstance(x,(tuple,list))); u=[x if isinstance(x,(tuple,list)) else (x,)*n for x in v]; return tuple(f(a,b) for a,b in zip(*u))
        if vec and op in('ADD','SUBTRACT','MULTIPLY','DIVIDE','MINIMUM','MAXIMUM','POWER','SINE','COSINE','NORMALIZE','DOT_PRODUCT','ABSOLUTE','FRACTION','FLOOR'):
            n=s.new('ShaderNodeVectorMath',operation=op); [s.put(n.inputs[i],x) for i,x in enumerate(v)]; return n.outputs['Value' if op=='DOT_PRODUCT' else 'Vector']
        n=s.new('ShaderNodeMath',operation=op,use_clamp=clamp); [s.put(n.inputs[i],x) for i,x in enumerate(v)]; return n.outputs[0]
    def mix(s,bg,fg,t):
        n=s.new('ShaderNodeMix',data_type='VECTOR',clamp_factor=True); s.put(n.inputs[0],t); s.put(n.inputs[4],bg); s.put(n.inputs[5],fg); return n.outputs[1]
    def part(s,v,i):
        if isinstance(v,(tuple,list)): return v[int(i)] if int(i)<len(v) else 1.
        if not isinstance(v,bpy.types.NodeSocket) or v.type=='VALUE': return v
        if int(i)==3: return v.node.outputs['Alpha'] if v.node.type=='TEX_IMAGE' else 1.
        n=s.new('ShaderNodeSeparateXYZ'); s.put(n.inputs[0],v); return n.outputs[int(i)]
    def join(s,*v):
        if not any(isinstance(x,bpy.types.NodeSocket) for x in v): return tuple(v)
        n=s.new('ShaderNodeCombineXYZ'); [s.put(n.inputs[i],x) for i,x in enumerate(v[:3])]; return n.outputs[0]
    def uv(s): return s.new('ShaderNodeUVMap').outputs[0]
    def scale(s,inp,k=1.):
        """how often the picture repeats over one unit of UV, following plain multiplications only"""
        from pxr import UsdShade
        A=UsdShade.Utils.GetValueProducingAttributes(inp) if inp else []
        if not A or not UsdShade.Output.IsOutput(A[0]): return k
        n=UsdShade.Shader(A[0].GetPrim()); i=n.GetIdAttr().Get() or ''
        if 'multiply' in i or 'divide' in i:
            for a,b in(('in1','in2'),('in2','in1')):
                c=s.const(n.GetInput(b))
                if c: return s.scale(n.GetInput(a),k*c if 'multiply' in i else k/c)
        return k
    def const(s,inp):
        """a plain number behind an input, or None"""
        from pxr import UsdShade
        A=UsdShade.Utils.GetValueProducingAttributes(inp) if inp else []
        if not A: return None
        a=A[0]
        if UsdShade.Output.IsOutput(a):
            n=UsdShade.Shader(a.GetPrim()); return s.const(n.GetInput('value')) if '_constant_' in (n.GetIdAttr().Get() or '') else None
        v=a.Get(); v=v if isinstance(v,(int,float)) else v[0] if v is not None and hasattr(v,'__len__') and not isinstance(v,str) else None; return abs(float(v)) if v else None
    def image(s,n,tiled):
        from pxr import Sdf
        i=n.GetInput('file'); a=i.GetAttr() if i else None; A=__import__('pxr').UsdShade.Utils.GetValueProducingAttributes(i) if i else []; a=A[0] if A else a; v=a.Get() if a else None
        f=(v.resolvedPath or os.path.normpath(os.path.join(P(FN['material']),v.path))) if v else ''; f=re.sub('<UDIM>','1001',f)
        if not os.path.exists(f):
            d=s.arg(n,'default'); return d if d is not None and any(d if isinstance(d,tuple) else (d,)) else .5
        im=bpy.data.images.load(f,check_existing=False); cs=a.GetColorSpace() or (i.GetAttr().GetColorSpace() if i else '') or ''; fl=os.path.splitext(f)[1].lower() in('.exr','.hdr'); id=n.GetIdAttr().Get()
        im.colorspace_settings.name='sRGB' if 'srgb' in cs.lower() else 'ACEScg' if 'acescg' in cs.lower() or 'ap1' in cs.lower() else 'Non-Color' if not fl or 'color' not in id else 'Linear Rec.709'
        t=s.new('ShaderNodeTexImage',image=im); t.extension={'clamp':'EXTEND','constant':'CLIP','mirror':'MIRROR'}.get(s.arg(n,'uaddressmode','periodic'),'REPEAT'); u=s.src(n.GetInput('texcoord')); u=s.uv() if u is None else u; k=s.scale(n.GetInput('texcoord'))
        if tiled: w=s.arg(n,'uvtiling',(1.,1.)); u=s.math('MULTIPLY',u,(w[0],w[1],1.)) if isinstance(w,tuple) else u; k*=abs(w[0]) if isinstance(w,tuple) else 1
        s.rep.append(k or 1); s.put(t.inputs[0],u); return s.part(t.outputs[0],0) if id.endswith('_float') else t.outputs[0]
    def node(s,n,out):
        k=(str(n.GetPath()),out)
        if k not in s.done: s.done[k]=s.make(n,out)
        return s.done[k]
    def make(s,n,out):
        d=n.GetIdAttr().Get() or ''; t=re.sub('^ND_','',d); a=lambda k,v=None:s.arg(n,k,v); one=lambda k,v:s.arg(n,k,v)
        if t.startswith(('image_','tiledimage_','UsdUVTexture')): return s.image(n,t.startswith('tiled'))
        if t.startswith('constant_'): return a('value',0.)
        if t.startswith(('texcoord_','geompropvalue_vector2')): return s.uv()
        for p,op,v2 in(('multiply_','MULTIPLY',1.),('add_','ADD',0.),('subtract_','SUBTRACT',0.),('divide_','DIVIDE',1.),('power_','POWER',1.),('min_','MINIMUM',0.),('max_','MAXIMUM',0.)):
            if t.startswith(p): return s.math(op,a('in1',0.),a('in2',v2))
        if t.startswith('dotproduct_'): return s.math('DOT_PRODUCT',a('in1',(0.,0.,0.)),a('in2',(0.,0.,0.)))
        if t.startswith('mix_'):
            m=a('mix',0.); return s.mix(a('bg',0.),a('fg',0.),m) if t!='mix_float' else s.part(s.mix(a('bg',0.),a('fg',0.),m),0)
        if t.startswith('normalmap'):
            m=s.new('ShaderNodeNormalMap'); s.put(m.inputs[1],a('in',(.5,.5,1.))); q=a('scale',1.); s.put(m.inputs[0],q[0] if isinstance(q,tuple) else q); return m.outputs[0]
        if t.startswith(('normal_','tangent_','bitangent_','position_','viewdirection_','geompropvalue_')): return None
        if t.startswith('extract_'): return s.part(a('in',0.),s.const(n.GetInput('index')) or 0)
        if t.startswith('separate'): return s.part(a('in',0.),{'outx':0,'outy':1,'outz':2,'outw':3,'outr':0,'outg':1,'outb':2,'outa':3}.get(out,0))
        if t.startswith('combine'): return s.join(*[a('in%d'%i,0.) for i in(1,2,3)])
        if t.startswith(('convert_','dot_','saturate_')): return a('in',0.)
        if t.startswith('invert_'): return s.math('SUBTRACT',a('amount',1.),a('in',0.))
        if t.startswith('clamp_'): return s.math('MAXIMUM',s.math('MINIMUM',a('in',0.),a('high',1.)),a('low',0.))
        if t.startswith('normalize_'): return s.math('NORMALIZE',a('in',(0.,0.,1.)))
        if t.startswith(('sin_','cos_')): return s.math('SINE' if t[0]=='s' else 'COSINE',a('in',0.))
        if t.startswith('absval_'): return s.math('ABSOLUTE',a('in',0.))
        if t.startswith('luminance_'): m=s.new('ShaderNodeRGBToBW'); s.put(m.inputs[0],a('in',0.)); return m.outputs[0]
        if t.startswith('contrast_'): p=a('pivot',.5); return s.math('ADD',s.math('MULTIPLY',s.math('SUBTRACT',a('in',0.),p),a('amount',1.)),p)
        if t.startswith('hsvadjust_'):
            q=a('amount',(0.,1.,1.)); m=s.new('ShaderNodeHueSaturation')
            if isinstance(q,tuple): m.inputs['Hue'].default_value=(q[0]+.5)%1; m.inputs['Saturation'].default_value=q[1]; m.inputs['Value'].default_value=q[2]
            else: [s.put(m.inputs[k],s.math('ADD',s.part(q,i),.5) if not i else s.part(q,i)) for i,k in enumerate(('Hue','Saturation','Value'))]
            s.put(m.inputs['Color'],a('in',0.)); return m.outputs[0]
        if t.startswith(('ifgreater_','ifgreatereq_','ifequal_')):
            x,y=a('value1',0.),a('value2',0.); return s.mix(a('in2',0.),a('in1',0.),s.math('GREATER_THAN',x,y) if 'greater' in t else s.math('COMPARE',x,y,1e-5))
        if t.startswith('heighttonormal'):
            m=s.new('ShaderNodeBump'); s.put(m.inputs['Height'],a('in',0.)); s.put(m.inputs['Strength'],a('scale',1.)); return m.outputs[0]
        if t.startswith('place2d'):
            u=a('texcoord'); u=s.uv() if u is None else u; w=a('scale',(1.,1.)); w=w if isinstance(w,tuple) else (1.,1.); return s.math('DIVIDE',u,(w[0] or 1.,w[1] or 1.,1.))
        if t.startswith(('noise2d','noise3d','fractal3d')): m=s.new('ShaderNodeTexNoise'); return m.outputs[0]
        s.odd.add(d or n.GetPrim().GetName()); return a('in',a('in1',0.))
def read(back):
    """the finished MaterialX file as a Blender material. Returns (material, channels, repeats)"""
    from pxr import Usd,UsdShade
    st=Usd.Stage.Open(P(FN['material'],NAME+'_mtlx.usda')); M=UsdShade.Material(next(p for p in st.Traverse() if p.IsA(UsdShade.Material)))
    o=M.GetOutput('mtlx:surface'); s=UsdShade.Shader(UsdShade.Utils.GetValueProducingAttributes(o)[0].GetPrim()); kind=s.GetIdAttr().Get() or ''
    m=bpy.data.materials.new(NAME); m.use_nodes=True; nt=m.node_tree; nt.nodes.clear(); g=Graph(M,nt); b=nt.nodes.new('ShaderNodeBsdfPrincipled'); e=nt.nodes.new('ShaderNodeOutputMaterial'); nt.links.new(b.outputs[0],e.inputs[0]); a=lambda *k:next((v for v in(g.src(s.GetInput(x)) for x in k) if v is not None),None)
    if 'standard_surface' not in kind and 'open_pbr' not in kind and 'gltf_pbr' not in kind and 'UsdPreviewSurface' not in kind: R['warn'].append('The picture may differ: unusual surface type '+kind)
    w=a('base','base_weight'); w=1. if w is None else w; c=a('base_color','diffuseColor'); c=(.8,)*3 if c is None else c; C=dict(colour=g.math('MULTIPLY',c,w) if w!=1. else c)
    C['roughness']=a('specular_roughness','roughness'); C['metallic']=a('metalness','base_metalness','metallic'); C['opacity']=a('opacity','geometry_opacity'); C['emission']=None; ew=a('emission','emission_luminance'); ec=a('emission_color','emissive','emissiveColor')
    if ec is not None and ew!=0.: C['emission']=g.math('MULTIPLY',ec,ew if ew is not None else 1.) if ew not in(None,1.) else ec
    for k,d in(('roughness',.2),('metallic',0.),('opacity',1.)):
        if C[k] is None: C[k]=d
    if isinstance(C['opacity'],(tuple,list)): C['opacity']=sum(C['opacity'][:3])/3
    q=b.inputs; g.put(q['Base Color'],C['colour']); g.put(q['Roughness'],C['roughness']); g.put(q['Metallic'],C['metallic']); g.put(q['Alpha'],C['opacity']); g.put(q['Normal'],a('normal','geometry_normal')) if isinstance(a('normal','geometry_normal'),bpy.types.NodeSocket) else None
    i=a('specular_IOR','specular_ior','ior'); g.put(q['IOR'],i if i is not None else 1.5); sp=a('specular'); g.put(q['Specular IOR Level'],g.math('MULTIPLY',sp,.5) if sp is not None else .5); g.put(q['Specular Tint'],a('specular_color'))
    for to,k in(('Coat Weight',('coat','coat_weight','clearcoat')),('Coat Roughness',('coat_roughness','clearcoat_roughness')),('Coat Tint',('coat_color',)),('Sheen Weight',('sheen','fuzz_weight')),('Sheen Tint',('sheen_color','fuzz_color')),('Sheen Roughness',('sheen_roughness','fuzz_roughness')),('Transmission Weight',('transmission','transmission_weight')),('Subsurface Weight',('subsurface','subsurface_weight')),('Anisotropic',('specular_anisotropy','specular_roughness_anisotropy'))): g.put(q[to],a(*k))
    if C['emission'] is not None: g.put(q['Emission Color'],C['emission']); q['Emission Strength'].default_value=1
    if g.odd: R['warn'].append('The picture leaves out: '+', '.join(sorted(g.odd))[:200])
    rep=max(set(g.rep),key=g.rep.count) if g.rep else 1; return m,C,rep,b
def scene(m,rep):
    sc=bpy.context.scene; [bpy.data.objects.remove(o) for o in list(bpy.data.objects)]; bpy.ops.mesh.primitive_uv_sphere_add(segments=128,ring_count=64,radius=1,rotation=(0,0,math.radians(-90))); o=bpy.context.object; bpy.ops.object.shade_smooth(); o.data.materials.append(m); u=o.data.uv_layers.active.data; n=len(u); a=np.empty(n*2,'f4'); u.foreach_get('uv',a); a=a.reshape(-1,2)*np.array([3.,1.5],'f4')/rep; u.foreach_set('uv',a.ravel())
    d=bpy.data.cameras.new('c'); c=bpy.data.objects.new('c',d); sc.collection.objects.link(c); sc.camera=c; c.location=(0,-6.2,.9); c.rotation_euler=(math.radians(90)-math.atan2(.9,6.2),0,0); d.lens=95
    w=bpy.data.worlds.new('w'); sc.world=w; w.use_nodes=True; nt=w.node_tree; bg=next(x for x in nt.nodes if x.type=='BACKGROUND'); e=nt.nodes.new('ShaderNodeTexEnvironment'); e.image=bpy.data.images.load(os.path.join(bpy.utils.resource_path('LOCAL'),'datafiles','studiolights','world','interior.exr')); mp=nt.nodes.new('ShaderNodeMapping'); tc=nt.nodes.new('ShaderNodeTexCoord'); nt.links.new(tc.outputs['Generated'],mp.inputs[0]); nt.links.new(mp.outputs[0],e.inputs[0]); nt.links.new(e.outputs[0],bg.inputs[0]); bg.inputs[1].default_value=.85
    s=bpy.data.lights.new('s','AREA'); s.energy=190; s.size=1.6; so=bpy.data.objects.new('s',s); piv=bpy.data.objects.new('p',None); sc.collection.objects.link(so); sc.collection.objects.link(piv); so.parent=piv; so.location=(-3.2,-3.6,3.4)
    from mathutils import Vector
    so.rotation_euler=(-Vector(so.location)).to_track_quat('-Z','Y').to_euler(); r=sc.render; r.engine=[x.identifier for x in r.bl_rna.properties['engine'].enum_items if 'EEVEE' in x.identifier][0]; r.film_transparent=True; r.image_settings.file_format='PNG'; r.image_settings.color_mode='RGBA'; r.use_compositing=r.use_sequencer=False
    v=sc.view_settings; v.view_transform='AgX' if J.get('agx') else 'Standard'; v.look='None'; sc.eevee.taa_render_samples=32
    if hasattr(sc.eevee,'use_raytracing'): sc.eevee.use_raytracing=False
    return sc,mp,piv,o
def shoot(sc,n):
    f=J['tmp']+'/shot.png'; sc.render.resolution_x=sc.render.resolution_y=n; sc.render.resolution_percentage=100; sc.render.filepath=f; bpy.ops.render.render(write_still=True); a,_=load(f); a=a.reshape(n,n,-1); al=a[:,:,3:4]; os.remove(f); return to8(a[:,:,:3]+np.array(BG)/255*(1-al)*1.)      # OpenImageIO gives colour already multiplied by alpha
def bake(m,C,rep):
    """small pictures of one repeat, for the preview material"""
    nt=m.node_tree; out=next(n for n in nt.nodes if n.type=='OUTPUT_MATERIAL'); was=out.inputs[0].links[0].from_socket; bpy.ops.mesh.primitive_plane_add(size=2); o=bpy.context.object; o.data.materials.append(m); u=o.data.uv_layers.active.data; T=o.data.uv_layers.new(name='bake');
    for l in u: l.uv=(l.uv[0]/rep,l.uv[1]/rep)
    u=o.data.uv_layers[0]; u.active_render=True; o.data.uv_layers.active=o.data.uv_layers['bake']; sc=bpy.context.scene; sc.render.engine='CYCLES'; sc.cycles.samples=4; sc.cycles.device='CPU'; e=nt.nodes.new('ShaderNodeEmission'); t=nt.nodes.new('ShaderNodeTexImage'); O={}; os.makedirs(P(FN['textures'],'preview'),exist_ok=True)
    for n in nt.nodes:
        if n.type=='UVMAP': n.uv_map=u.name
    for x in bpy.data.objects: x.select_set(x==o)
    bpy.context.view_layer.objects.active=o; sc.render.bake.margin=0
    for k in('colour','roughness','metallic','opacity','emission'):
        v=C[k]
        if not isinstance(v,bpy.types.NodeSocket): O[k]=v; continue
        im=bpy.data.images.new('b',512,512,float_buffer=True); im.colorspace_settings.name='Linear Rec.709' if k in('colour','emission') else 'Non-Color'; t.image=im; nt.nodes.active=t; nt.links.new(v,e.inputs[0]); nt.links.new(e.outputs[0],out.inputs[0]); bpy.ops.object.bake(type='EMIT'); a=np.empty(512*512*4,'f4'); im.pixels.foreach_get(a); a=a.reshape(512,512,4)[::-1,:,:3]; a=srgb(a) if k in('colour','emission') else np.clip(a,0,1)
        if a.reshape(-1,3).std(0).max()<.004: O[k]=tuple(float(x) for x in (np.where(a>.04045,((a+.055)/1.055)**2.4,a/12.92) if k in('colour','emission') else a).mean((0,1))); O[k]=O[k] if k in('colour','emission') else O[k][0]      # one value everywhere needs no picture
        else: f=FN['textures']+f'/preview/{NAME}_{k}.jpg'; jpg(P(f),to8(a)); O[k]=f
    nt.links.new(was,out.inputs[0]); bpy.data.objects.remove(o); return O
def write_preview(O,rep):
    b=f'/{ID}/mtl/usdps/{ID}'; I=[]; S=''; col=lambda v:'('+', '.join(f'{max(0,x):.4g}' for x in(v if isinstance(v,(tuple,list)) else (v,)*3)[:3])+')'
    ind='                    '
    def tex(n,f,out,cs): return f'\n                def Shader "{n}"\n                {{\n{ind}uniform token info:id = "UsdUVTexture"\n{ind}asset inputs:file = @../{f}@\n{ind}token inputs:sourceColorSpace = "{cs}"\n{ind}float2 inputs:st.connect = <{b}/{"preview_repeat" if rep!=1 else "preview_uv"}.outputs:result>\n{ind}token inputs:wrapS = "repeat"\n{ind}token inputs:wrapT = "repeat"\n{ind}float{"3" if out=="rgb" else ""} outputs:{out}\n                }}\n'
    for k,to,t,d in(('colour','diffuseColor','color3f',None),('emission','emissiveColor','color3f',None),('metallic','metallic','float',0),('opacity','opacity','float',1),('roughness','roughness','float',None)):
        v=O[k]
        if v is None: continue
        if isinstance(v,str): c=t=='color3f'; I.append(f'{t} inputs:{to}.connect = <{b}/preview_{k}.outputs:{"rgb" if c else "r"}>'); S+=tex('preview_'+k,v,'rgb' if c else 'r','sRGB' if c else 'raw')
        else: I.append(f'{t} inputs:{to} = '+(col(v) if t=='color3f' else f'{float(v if not isinstance(v,(tuple,list)) else sum(v[:3])/3):.4g}'))
    if isinstance(O['opacity'],str): I.append('float inputs:opacityThreshold = 0.5')
    t=head(f'Preview material for {NAME} (UsdPreviewSurface, 512 px textures)')+f'def Scope "{ID}"\n{{\n    def Scope "mtl"\n    {{\n        def Scope "usdps"\n        {{\n            def Material "{ID}"\n            {{\n                token outputs:surface.connect = <{b}/preview_surface.outputs:surface>\n\n                def Shader "preview_surface"\n                {{\n{ind}uniform token info:id = "UsdPreviewSurface"\n'+''.join(ind+x+'\n' for x in I+['float inputs:ior = 1.5'])+f'{ind}token outputs:surface\n                }}\n'+S
    if S:
        t+=f'\n                def Shader "preview_uv"\n                {{\n{ind}uniform token info:id = "UsdPrimvarReader_float2"\n{ind}string inputs:varname = "st"\n{ind}float2 outputs:result\n                }}\n'
        if rep!=1: t+=f'\n                def Shader "preview_repeat"\n                {{\n{ind}uniform token info:id = "UsdTransform2d"\n{ind}float2 inputs:in.connect = <{b}/preview_uv.outputs:result>\n{ind}float2 inputs:scale = ({rep:.6g}, {rep:.6g})\n{ind}float2 outputs:result\n                }}\n'
    open(P(FN['material'],NAME+'_usdps.usda'),'w',encoding='utf-8',newline='\n').write(t+'            }\n        }\n    }\n}\n')
    open(P(NAME+'.usda'),'w',encoding='utf-8',newline='\n').write(head('Material '+NAME)[:-1]+f'''
def Scope "{ID}" (
    prepend apiSchemas = ["AssetPreviewsAPI"]
    assetInfo = {{
        asset identifier = @./{NAME}.usda@
        string name = "{NAME}"
        dictionary previews = {{
            dictionary thumbnails = {{
                dictionary default = {{
                    asset defaultImage = @./thumbnail.jpg@
                }}
            }}
        }}
    }}
    references = [
        @./{FN['material']}/{NAME}_mtlx.usda@,
        @./{FN['material']}/{NAME}_usdps.usda@
    ]
)
{{
}}
''')
def material():
    if J['op']=='mtlx': R['materials']=write_mtlx()
    else: write_maps()
    m,C,rep,b=read(0); sc,mp,piv,o=scene(m,rep); jpg(P('thumbnail.jpg'),shoot(sc,512),90)
    if J.get('quick'): return
    F=[]
    if J.get('strip'):            # a texture set: the ball, then its maps
        F.append(shoot(sc,384))
        for f,data in J['strip']:
            try: F.append(shown(P(f),384,data))
            except ValueError as x: R['warn'].append(str(x))
    else:                         # a material: the light goes round
        for i in range(8): piv.rotation_euler=(0,0,math.radians((i-1)*45)); mp.inputs['Rotation'].default_value=(0,0,math.radians((i-1)*-45)); F.append(shoot(sc,384))
    if len(F)>1: jpg(P('turntable.jpg'),np.concatenate(F,1),80)
    R['repeats']=rep; write_preview(bake(m,C,rep),rep)
def images():
    """single pictures, a sequence or a collection"""
    F=J['files']; n=len(F); T=[]
    if n==1: T=[shown(P(F[0]),512)]; jpg(P('thumbnail.jpg'),T[0],90); return
    pick=[F[round(i*(n-1)/(min(n,8)-1))] for i in range(min(n,8))]
    if J.get('sequence'): jpg(P('thumbnail.jpg'),shown(P(F[n//2]),512),90)
    else:
        k=2 if n<=4 else 3; S=np.full((512,512,3),BG,'u1'); q=512//k
        for i,f in enumerate(F[:k*k]):
            try: S[i//k*q+2:i//k*q+q-2,i%k*q+2:i%k*q+q-2]=shown(P(f),q-4)
            except ValueError as x: R['warn'].append(str(x))
        jpg(P('thumbnail.jpg'),S,90)
    for f in pick:
        try: T.append(shown(P(f),384))
        except ValueError as x: R['warn'].append(str(x))
    if len(T)>1: jpg(P('turntable.jpg'),np.concatenate(T,1),80)
try:
    if J.get('sizes'): R['sizes']={f:(size(P(f)) or [0,0])[:2] for f in J['sizes']}
    {'hdri':hdri,'maps':material,'mtlx':material,'images':images}[J['op']](); R['ok']=True
except Exception as x: R['errs'].append(str(x)[:300] or type(x).__name__); R['trace']=traceback.format_exc()[-1500:]
json.dump(R,open(sys.argv[sys.argv.index('--')+1]+'l','w',encoding='utf-8'),default=float)
