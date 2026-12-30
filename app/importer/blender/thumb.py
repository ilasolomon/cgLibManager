import bpy,sys,os,json,re,math,time,traceback
from mathutils import Vector,Euler,Matrix
LIST,OUT=sys.argv[-2:]; SAFE=os.environ.get('TSAFE')=='1'; B=os.environ['IMPORT_ROOT'].rstrip('\\/')+os.sep
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
IMG=('.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr')
nrm=lambda s:re.sub(r'[^a-z0-9]','',s.lower())
KIND=[('n',r'(normal|nrml|nrm|norm|_n$|_nor$)'),('r',r'(rough|_r$|rgh)'),('m',r'(metal|_m$|mtl)'),('x',r'(ao$|ambient|occl|height|disp|bump|spec|gloss|opac|alpha|emis|emit|refl|mask|_h$|_s$|ground_ao|curv|thick|cavity|_id$|orm$)'),('c',r'(base.?col|albedo|diff|color|colour|_col$|_col_|_bc$|_d$|_c$|_a$|_alb|_dif)')]
def kind(f):
    s=os.path.splitext(os.path.basename(f))[0].lower()
    s=re.sub(r'[_\- ]?(1k|2k|4k|8k|\d{4}|u\d_v\d)$','',s)
    for k,p in KIND:
        if re.search(p,s): return k,nrm(re.sub(p,'',s))
    return '?',nrm(s)
def texs(root):
    o=[]
    for r,ds,fs in os.walk(root):
        ds[:]=[d for d in ds if d!=FN['work']]
        for f in fs:
            if f.lower().endswith(IMG) and os.path.getsize(os.path.join(r,f))>0 and r.lower()!=root.lower(): o.append(os.path.join(r,f))
    o.sort(key=lambda p:(len(p.split(os.sep)),p)); return o
def bad(i): return i.source=='FILE' and not i.packed_file and (not i.filepath or not os.path.exists(bpy.path.abspath(i.filepath)))
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'match.py')).read())
OPT=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'opts.json')))
TM=Matrix(json.loads(os.environ.get('IMPORT_TURN') or '[[1,0,0],[0,1,0],[0,0,1]]')); TI=TM.transposed(); TQ=TI.to_quaternion()       # how the model is to stand. It stays, and camera and light go around it
STAGE=os.path.join(B+'_sort_plan','_fixed_staging','')
SRC=''
def fbxlinks():
    """texture file name per material as written in the FBX, for files where Blender leaves the pictures empty"""
    try:
        import io_scene_fbx.parse_fbx as P
        r=P.parse(SRC)[0]; g=lambda n:next(e for e in r.elems if e and e.id==n).elems; O={}; W={}; out={}
        for e in g(b'Objects'):
            if e: O[e.props[0]]=(e.id,e.props[1].split(b'\x00')[0].decode('utf-8','replace'),[c.props[0].decode('utf-8','replace') for c in e.elems if c and c.id in(b'RelativeFilename',b'FileName')])
        for c in g(b'Connections'):
            if c and c.props[1] in O and c.props[2] in O: W.setdefault(c.props[2],[]).append((c.props[1],c.props[3].decode() if len(c.props)>3 else ''))
        for i,(k,n,_) in O.items():
            if k!=b'Material': continue
            for t,p in W.get(i,[]):
                if 'Diffuse' not in p: continue
                for u in [t]+[x for x,_ in W.get(t,[])]:
                    if O[u][0]==b'Texture' and O[u][2]: out.setdefault(n,os.path.basename(O[u][2][0].replace('\\','/')).lower())
        return out
    except Exception: return {}
def packed3(im):
    """True when one picture holds occlusion, roughness and metalness in red, green and blue"""
    n=os.path.splitext(os.path.basename(im.filepath.replace('\\','/')))[0]
    if re.search(r'(?i)(occlusion|ao).*rough.*metal|metallic.?roughness|(^|[_\W])(orm|arm)$',n): return True
    if not re.search(r'(?i)rou?gh?n|rough',n): return False
    import numpy as np
    try: q=np.empty(len(im.pixels),'f'); im.pixels.foreach_get(q); q=q.reshape(-1,4)[::97,:3].mean(0); return bool(q[2]<.02 and abs(q[0]-q[1])>.1)
    except Exception: return False
def fix(root,imported,info):
    T=texs(root); by={}; rel=0
    for p in T: by.setdefault(nrm(os.path.splitext(os.path.basename(p))[0]),p)
    was=[i for i in bpy.data.images if bad(i) and i.users]
    for i in was:
        k=nrm(os.path.splitext(os.path.basename(i.filepath.replace('\\','/')) or i.name)[0])
        if k in by: i.filepath=by[k]; i.reload(); rel+=1
    info['relinked']=rel; info['how']={}
    if not imported and root[len(B):] in OPT['keepblend']: return 0
    C,Q=sets(T); objs=[o for o in bpy.data.objects if o.type=='MESH' and not o.library]
    ov=OPT.get('map',{}).get(root[len(B):],{}); use={}
    if ov.get('*',0) is None: return 0
    if imported and not ov and SRC.lower().endswith('.fbx') and any(i.source=='FILE' and not i.filepath and not i.packed_file and i.users for i in bpy.data.images):
        F_=fbxlinks(); K_={os.path.basename(v[0]).lower():'_'.join(k) for D in(Q,C) for k,s in D.items() for v in s.get('c',{}).values()}; ov={m:K_[p] for m,p in F_.items() if p in K_}
    for o in objs:
        for m in o.data.materials:
            if m and not m.library: use.setdefault(m,[]).append(o)
    def nodes(m): return m.node_tree.nodes if m.node_tree else []
    el={}
    for m,os_ in use.items():
        if not m.node_tree:
            if not imported: continue
            m.use_nodes=True
        bs=next((x for x in nodes(m) if x.type=='BSDF_PRINCIPLED'),None)
        N=list(nodes(m))+[y for x in nodes(m) if x.type=='GROUP' and x.node_tree for y in x.node_tree.nodes]
        man=(m.name in ov or '*' in ov) and any(o.data.uv_layers for o in os_)
        if not bs and (man or (imported and not any(x.type=='TEX_IMAGE' for x in N))):
            q=next((x for x in nodes(m) if x.type=='OUTPUT_MATERIAL'),None) or m.node_tree.nodes.new('ShaderNodeOutputMaterial')
            bs=m.node_tree.nodes.new('ShaderNodeBsdfPrincipled'); m.node_tree.links.new(bs.outputs[0],q.inputs[0])
        if man and bs: el[m]=(bs,False,[]); continue
        if not bs or not any(o.data.uv_layers for o in os_): continue
        if any(x.type=='TEX_IMAGE' and x.image and not bad(x.image) for x in N): continue
        dead=[x for x in N if x.type=='TEX_IMAGE']
        if not imported and not dead and (bs.inputs['Base Color'].is_linked or any(x.type.startswith('TEX_') for x in N)): continue
        c=bs.inputs['Base Color'].default_value; el[m]=(bs,max(c[:3])-min(c[:3])>.03,[x for x in nodes(m) if x.type=='TEX_IMAGE'])
    bare=[o for o in objs if not any(z.material for z in o.material_slots) and o.data.uv_layers and len(o.data.polygons)]
    M={m.name:dict(objs=[o.name for o in use[m]],col=el[m][1]) for m in el}
    A=assign(M,C,Q,not imported) if M and (C or Q) else {}
    own={os.path.normcase(os.path.normpath(bpy.path.abspath(x.image.filepath))) for m in bpy.data.materials if m not in el for x in nodes(m) if x.type=='TEX_IMAGE' and x.image and x.image.filepath and not bad(x.image)}
    A={n:v for n,v in A.items() if v[1]=='name' or not any(os.path.normcase(os.path.normpath(c[0])) in own for c in v[0]['c'].values())}       # the picture already belongs to another material of this model: leave the plain ones plain
    S={'_'.join(k):v for D in(Q,C) for k,v in D.items()}
    for m in el:
        if m.name in ov or '*' in ov:
            w=ov.get(m.name,ov.get('*'))
            if w is None: A.pop(m.name,None)
            elif w in S: A[m.name]=(S[w],'manual',w)
    if root[len(B):] in OPT.get('oldpick',[]):
        K={}
        for p in T: k,s=kind(p); K.setdefault(k,[]).append((s,p))
        nm_=[m for m in bpy.data.materials if m.users]
        for m in el:
            if m.name in A: continue
            mn=nrm(re.sub(r'\.\d{3}$','',m.name))
            def pick(k):
                L=K.get(k,[]) or (K.get('?',[]) if k=='c' and len(K.get('?',[]))<=max(1,len(nm_)) else [])
                h=[p for s,p in L if mn and s and (s.endswith(mn) or mn.endswith(s) or (len(mn)>3 and mn in s) or (len(s)>3 and s in mn))]
                return h[0] if h else L[0][1] if L and (len({s for s,_ in L})==1 or len(nm_)==1) else None
            d={k:{None:(pick(k),False)} for k in 'crmn' if pick(k)}
            if 'c' in d: A[m.name]=(d,'first-method',os.path.basename(d['c'][None][0]))
    def img(d,data):
        if len(d)>1 and all(d): 
            u=min(d); p=d[u][0]; q=re.sub(r'%d(?!.*%d)'%(u,u),'<UDIM>',os.path.basename(p)); im=bpy.data.images.load(p,check_existing=False); im.source='TILED'; im.filepath=os.path.join(os.path.dirname(p),q)
            for v in d:
                if v!=u:
                    try: im.tiles.new(v)
                    except Exception: pass
        else: im=bpy.data.images.load(d[min(d,key=lambda x:x or 0)][0],check_existing=True)
        if data: im.colorspace_settings.name='Non-Color'
        return im
    def wire(m,bs,s,dead):
        nt=m.node_tree
        for x in dead: nt.nodes.remove(x)
        def add(k,data,y):
            t=nt.nodes.new('ShaderNodeTexImage'); t.image=img(s[k],data); t.location=(bs.location.x-620,bs.location.y+y); return t
        nt.links.new(add('c',0,200).outputs[0],bs.inputs['Base Color'])
        if s['c'] is not s.get('e') and 'e' in s:
            nt.links.new(add('e',0,-800).outputs[0],bs.inputs['Emission Color']); bs.inputs['Emission Strength'].default_value=1
        if 'r' in s: nt.links.new(add('r',1,-300).outputs[0],bs.inputs['Roughness'])
        if 'm' in s: nt.links.new(add('m',1,-50).outputs[0],bs.inputs['Metallic'])
        for k in 'rm':
            t=next((l.from_node for l in bs.inputs['Roughness' if k=='r' else 'Metallic'].links),None)
            if t and t.type=='TEX_IMAGE' and packed3(t.image):
                z=nt.nodes.new('ShaderNodeSeparateColor'); z.location=(bs.location.x-300,bs.location.y-180); nt.links.new(t.outputs[0],z.inputs[0]); nt.links.new(z.outputs[1],bs.inputs['Roughness']); nt.links.new(z.outputs[2],bs.inputs['Metallic']); break
        if 'o' in s and root[len(B):] not in OPT.get('noalpha',[]): nt.links.new(add('o',1,-1050).outputs[0],bs.inputs['Alpha'])
        elif bs.inputs['Alpha'].default_value<.05: bs.inputs['Alpha'].default_value=1
        if 'n' in s:
            x=add('n',1,-550); q=nt.nodes.new('ShaderNodeNormalMap'); q.location=(bs.location.x-220,bs.location.y-550); o=x.outputs[0]
            if next(iter(s['n'].values()))[1]:
                c=nt.nodes.new('ShaderNodeRGBCurve'); g=c.mapping.curves[1].points; g[0].location=(0,1); g[1].location=(1,0); c.mapping.update(); nt.links.new(o,c.inputs['Color']); o=c.outputs[0]; c.location=(bs.location.x-480,bs.location.y-700)
            nt.links.new(o,q.inputs['Color']); nt.links.new(q.outputs[0],bs.inputs['Normal'])
    n=0
    for m,(bs,_,dead) in el.items():
        if m.name in A:
            s,h,k=A[m.name]
            try: wire(m,bs,s,dead); n+=1; info['how'][m.name]=[h,k if isinstance(k,str) else '_'.join(k)]
            except Exception as x: info['how'][m.name]=['ERR',str(x)[:120]]
    if bare and (C or Q):
        D={o.name:dict(objs=[],col=False) for o in bare}; A2=assign(D,C,Q,not imported and len(bare)>1); P=C or Q
        if len(P)==1:
            K,v=next(iter(P.items()))
            for o in bare: A2.setdefault(o.name,(v,'only',K))
        if '*' in ov and ov['*'] in S: A2={o.name:(S[ov['*']],'manual',ov['*']) for o in bare}
        mk={}
        for o in bare:
            if o.name not in A2: continue
            s,h,k=A2[o.name]; k=k if isinstance(k,str) else '_'.join(k)
            if k not in mk:
                m=bpy.data.materials.new(k or os.path.basename(root)); m.use_nodes=True; mk[k]=m
                wire(m,next(x for x in m.node_tree.nodes if x.type=='BSDF_PRINCIPLED'),s,[]); n+=1; info['how']['+'+(k or 'material')]=[h,k]
            if len(o.data.materials): o.data.materials[0]=mk[k]
            else: o.data.materials.append(mk[k])
    return n
def plainbump():
    """a grey height picture wired in as a normal map gives a torn surface: use it as bump (for the picture only)"""
    import numpy as np
    for m in bpy.data.materials:
        for x in list(m.node_tree.nodes) if m.node_tree else []:
            if x.type!='NORMAL_MAP' or not x.inputs['Color'].is_linked: continue
            t=x.inputs['Color'].links[0].from_node; im=getattr(t,'image',None)
            if t.type!='TEX_IMAGE' or not im or im.source!='FILE': continue
            try: q=np.empty(len(im.pixels),'f'); im.pixels.foreach_get(q); q=q.reshape(-1,4)[::97,:3]
            except Exception: continue
            if len(q) and float((q.max(1)-q.min(1)).mean())<.02:
                b=m.node_tree.nodes.new('ShaderNodeBump'); b.inputs['Strength'].default_value=.3; m.node_tree.links.new(t.outputs[0],b.inputs['Height'])
                for l in list(x.outputs[0].links): m.node_tree.links.new(b.outputs[0],l.to_socket)
def stage(a,f,imported,info):
    src=os.path.dirname(f); st=os.path.splitext(os.path.basename(f))[0]
    dst=os.path.join(src,st+'.blend') if imported else f
    if imported and os.path.exists(dst): dst=os.path.join(src,st+'_textured.blend')
    out=STAGE+dst[len(B):]; os.makedirs(os.path.dirname(out),exist_ok=True)
    old=[]
    for i in bpy.data.images:
        if i.source in('FILE','TILED') and i.filepath and not i.packed_file and not i.library:
            q=bpy.path.abspath(i.filepath)
            if q.lower().startswith(a.lower()): old.append((i,i.filepath)); i.filepath='//'+os.path.relpath(q,src)
    for c in('materials','images','meshes','objects','node_groups','actions','textures','worlds','texts','collections','armatures','curves','lights','cameras','brushes','linestyles'):
        for d in getattr(bpy.data,c,[]):
            if d.users==0 and not d.library:
                try: d.use_fake_user=True
                except Exception: pass
    bpy.context.preferences.filepaths.save_version=0
    cp=True if imported else open(f,'rb').read(7)!=b'BLENDER'
    bpy.ops.wm.save_as_mainfile(filepath=out,copy=True,compress=cp,relative_remap=False)
    for i,p in old: i.filepath=p
    info['staged']=out[len(STAGE):]
def clay():
    for t in [m.node_tree for m in bpy.data.materials if m.node_tree]+list(bpy.data.node_groups):
        for x in [x for x in t.nodes if x.type=='TEX_IMAGE' and (x.image is None or (x.image.source=='FILE' and bad(x.image)) or (x.image.source=='FILE' and x.image.size[0]==0))]:
            for l in list(x.outputs[0].links)+list(x.outputs[1].links):
                k=l.to_socket
                t.links.remove(l)
                if k.type=='RGBA' and k.node.type!='NORMAL_MAP':
                    try: k.default_value=(.42,.42,.43,1)
                    except Exception: pass
        for b in t.nodes:
            if b.type=='BSDF_PRINCIPLED' and not b.inputs['Transmission Weight'].is_linked and b.inputs['Transmission Weight'].default_value>.05 and not b.inputs['Alpha'].is_linked and b.inputs['Alpha'].default_value>.99 and re.search(r'glass|window|lens|water|crystal|liquid|bottle',t.name if t.name in bpy.data.node_groups else next((m.name for m in bpy.data.materials if m.node_tree==t),''),re.I):
                b.inputs['Alpha'].default_value=max(.2,1-.8*b.inputs['Transmission Weight'].default_value); b.inputs['Transmission Weight'].default_value=0      # glass would come out black here: show it see-through, as the USD does
            if b.type=='BSDF_PRINCIPLED' and not b.inputs['Alpha'].is_linked and b.inputs['Alpha'].default_value<.05: b.inputs['Alpha'].default_value=1
            if b.type=='BSDF_PRINCIPLED' and not b.inputs['Base Color'].is_linked:
                c=b.inputs['Base Color'].default_value
                if min(c[:3])>.7 and max(c[:3])-min(c[:3])<.03: b.inputs['Base Color'].default_value=(.42,.42,.43,1)
    g=bpy.data.materials.new('clay'); g.use_nodes=True
    b=next(x for x in g.node_tree.nodes if x.type=='BSDF_PRINCIPLED'); b.inputs['Base Color'].default_value=(.42,.42,.43,1); b.inputs['Roughness'].default_value=.6
    for o in bpy.data.objects:
        if o.type=='MESH' and not o.library and not any(z.material for z in o.material_slots):
            try:
                if len(o.data.materials): o.data.materials[0]=g
                else: o.data.materials.append(g)
            except Exception: pass
def load(f):
    e=os.path.splitext(f)[1].lower()
    if e=='.blend':
        try: bpy.ops.wm.open_mainfile(filepath=f,load_ui=False)
        except RuntimeError:
            if os.path.normcase(bpy.data.filepath)!=os.path.normcase(f) or not bpy.data.objects: raise
        return False
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if e in('.gltf','.glb'): bpy.ops.import_scene.gltf(filepath=f)
    elif e=='.fbx':
        try: bpy.ops.wm.fbx_import(filepath=f)
        except RuntimeError: pass
        if not any(o.type=='MESH' for o in bpy.data.objects): bpy.ops.import_scene.fbx(filepath=f)
        exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'panes.py')).read(),globals()); panes()
    elif e=='.obj': bpy.ops.wm.obj_import(filepath=f)
    elif e=='.dae':
        try: bpy.ops.wm.collada_import(filepath=f,custom_normals=not SAFE)
        except RuntimeError:
            if not bpy.data.meshes: raise
    elif e.startswith('.usd'):
        bpy.ops.wm.usd_import(filepath=f); exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'panes.py')).read(),globals()); cutouts()
    elif e=='.abc': bpy.ops.wm.alembic_import(filepath=f)
    elif e=='.stl': bpy.ops.wm.stl_import(filepath=f)
    elif e=='.ply': bpy.ops.wm.ply_import(filepath=f)
    return True
def uses():
    """{picture file name: [map, material]}: what the materials use each picture for, so that a name like image_3.png can be understood"""
    I=(('Base Color','diffuse'),('Normal','normal'),('Roughness','roughness'),('Metallic','metallic'),('Emission Color','emission'),('Alpha','opacity')); H={}
    def up(n,seen):
        if n in seen: return
        seen.add(n)
        if n.type=='TEX_IMAGE' and n.image: yield n.image,''
        for s in n.inputs:
            for l in s.links:
                for i,w in up(l.from_node,seen): yield i,w or ('bump' if n.type=='BUMP' and s.name=='Height' else '')
    for m in bpy.data.materials:
        if not m.node_tree or not m.users: continue
        for b in [x for x in m.node_tree.nodes if x.type=='BSDF_PRINCIPLED'][:1]:
            for k,w in I:
                for l in b.inputs[k].links if k in b.inputs else []:
                    for i,z in up(l.from_node,set()): H.setdefault(os.path.basename(i.filepath.replace('\\','/')).lower() or i.name.lower(),{}).setdefault(z or w,m.name)
    return {f:['metallic_roughness' if {'roughness','metallic'}<=set(d) and 'diffuse' not in d else next(iter(d)),next(iter(d.values()))] for f,d in H.items()}
def nameless(f):
    """does the file leave open which way is up"""
    e=os.path.splitext(f)[1].lower()
    if e in('.obj','.stl','.ply'): return True
    if not e.startswith('.usd'): return False
    from pxr import Usd
    try: return not Usd.Stage.Open(f,Usd.Stage.LoadNone).HasAuthoredMetadata('upAxis')
    except Exception: return False
def shot(a,f):
    t=time.time(); info={}; o_=OPT.get('a',{}).get(a,{}); imp=load(f); root=B+a; globals()['SRC']=f
    if os.path.splitext(f)[1].lower() in('.blend','.usd','.usda','.usdc','.usdz'):
        try: sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import shading; info['shading']=shading.look(f)
        except Exception as x: print('SHADING',x)
    info['unsure']=nameless(f); fx=fix(root,imp,info)
    if (fx or info['relinked']) and a not in OPT.get('nosave',[]) and not os.environ.get('IMPORT_NOSAVE'): stage(root,f,imp,info)
    plainbump()
    if o_.get('norender'): return dict(asset=a,ok=True,cover=1,auto=fx,norender=1,file=os.path.basename(f),src=f[len(B)+len(a)+1:],**info)
    for o in bpy.data.objects:       # studio floors, light domes, rig shapes: names given by the importer, * allowed
        if any(__import__('fnmatch').fnmatchcase(o.name,p) for p in json.loads(os.environ.get('IMPORT_DROP','[]'))): o.hide_render=True
    used={m for o in bpy.data.objects if o.type=='MESH' and not o.hide_render for m in o.data.materials if m}
    def has(m):
        if not m.node_tree: return 0
        N=list(m.node_tree.nodes)+[y for x in m.node_tree.nodes if x.type=='GROUP' and x.node_tree for y in x.node_tree.nodes]
        if any(x.type=='TEX_IMAGE' and x.image and (x.image.packed_file or not bad(x.image)) and x.image.source!='VIEWER' for x in N): return 2
        return 1 if any(x.type.startswith('TEX_') and x.type not in('TEX_IMAGE','TEX_ENVIRONMENT') or x.type in('VALTORGB','VERTEX_COLOR','ATTRIBUTE') for x in N) else 0
    ms=[(m.name,has(m)) for m in used]; gone=sorted({os.path.basename(i.filepath.replace('\\','/')) for i in bpy.data.images if bad(i) and i.users})[:60]
    col=[m.name for m in used if has(m)==0 and m.node_tree and any(x.type=='BSDF_PRINCIPLED' and (max(x.inputs['Base Color'].default_value[:3])-min(x.inputs['Base Color'].default_value[:3])>.03) for x in m.node_tree.nodes)]
    noslot=sum(1 for o in bpy.data.objects if o.type=='MESH' and not o.hide_render and not any(o.data.materials)); uv=sum(1 for o in bpy.data.objects if o.type=='MESH' and o.data.uv_layers)
    info['uses']=uses(); N0=texs(root); disk=len(N0); sc=bpy.context.scene; clay(); room='/Interiors/' in a.replace('\\','/')
    if room:
        for m in bpy.data.materials: m.use_backface_culling=True
    for o in list(bpy.data.objects):
        if o.type in('LIGHT','CAMERA','LIGHT_PROBE','SPEAKER'): bpy.data.objects.remove(o)
    vl=bpy.context.view_layer
    if SAFE:
        for o in bpy.data.objects:
            for m in getattr(o,'modifiers',[]):
                if m.type!='ARMATURE': m.show_render=m.show_viewport=False
            for p in getattr(o,'particle_systems',[]): p.settings.show_instancer_for_render=True if hasattr(p.settings,'show_instancer_for_render') else True
            o.show_instancer_for_render=True; o.instance_type='NONE'
            if o.type=='MESH': o.hide_render=False
        for m in bpy.data.materials:
            if m.node_tree:
                for b in m.node_tree.nodes:
                    if b.type=='BSDF_PRINCIPLED':
                        for l in list(b.inputs['Alpha'].links): m.node_tree.links.remove(l)
                        b.inputs['Alpha'].default_value=1
        vl.update(); z=max([max(abs(x) for r in o.matrix_world for x in r)*max([abs(y) for c in o.bound_box for y in c]+[1e-9]) for o in bpy.data.objects if o.type=='MESH']+[1])
        if z>1e6:
            for o in bpy.data.objects:
                if o.type=='MESH':
                    M=o.matrix_world.copy(); o.parent=None; o.matrix_world=M
            for o in bpy.data.objects:
                if o.type=='MESH': o.matrix_world=Matrix.Scale(10/z,4)@o.matrix_world
    vl.update(); dg=bpy.context.evaluated_depsgraph_get(); G=[]; tri=0
    on=set()       # objects in a collection that renders
    def coll(l):
        if l.exclude or l.collection.hide_render: return
        on.update(o.name for o in l.collection.objects)
        for x in l.children: coll(x)
    coll(vl.layer_collection); made={q.parent.name for q in dg.object_instances if q.is_instance and q.parent and q.object.type=='MESH'}
    import numpy as np; elo=np.full(3,np.inf); ehi=-elo; left=5e7
    for q in dg.object_instances:
        o=q.object
        if o.type not in('MESH','CURVE','SURFACE','FONT','META') or o.hide_render: continue
        if q.parent and q.parent.hide_render: continue
        if on and (q.parent or o).name not in on and (q.parent or o).name in sc.objects: continue
        if o.type!='MESH' and not q.is_instance and o.name in made: continue       # its mesh is listed by itself; the box of the curve means nothing
        M=TM.to_4x4()@q.matrix_world
        if o.type=='MESH':
            v=o.data.vertices; c=len(v); tri+=len(o.data.polygons)
            if not c: continue
            st=max(1,c//400); p=[M@v[i].co for i in range(0,c,st)]
        else: p=[M@Vector(c) for c in o.bound_box]
        p=[x for x in p if all(map(math.isfinite,x)) and x.length<1e9]
        if not p: continue
        G.append(p); ex=[p]           # every point, not only the sample: exact size and lowest point for the ground option
        if o.type=='MESH' and left>0:
            left-=c; w=np.empty(c*3,np.float32); v.foreach_get('co',w); m_=np.array(M); w=w.reshape(-1,3)@m_[:3,:3].T+m_[:3,3]; w=w[np.isfinite(w).all(1)&(np.abs(w).max(1)<1e9)]; ex=w if len(w) else ex
        elo=np.minimum(elo,np.min(ex,0)); ehi=np.maximum(ehi,np.max(ex,0))
    if o_.get('drop'):
        E=lambda p:max(max(x[i] for x in p)-min(x[i] for x in p) for i in range(3)); rx=re.compile(r'(?i)back.?drop|background|floor|ground|plane|cyclo|sky|dome|hdri|\\bbg\\b|base|stage|podium|wall|screen')
        W=[]
        for o in bpy.data.objects:
            if o.type in('MESH','CURVE','SURFACE','FONT') and not o.hide_render:
                W.append((max(o.dimensions),len(o.data.polygons) if o.type=='MESH' else 0,o))
        W.sort(key=lambda w:-w[0])
        while len(W)>1 and ((W[0][1]<4000 and W[0][0]>1.6*W[1][0]) or (rx.search(W[0][2].name) and W[0][1]<4000)): W[0][2].hide_render=True; info.setdefault('hidden',[]).append(W[0][2].name); W.pop(0)
        vl.update(); G=[]
        for w in W:
            o=w[2]; v=o.data.vertices if o.type=='MESH' else []
            p=[o.matrix_world@v[i].co for i in range(0,len(v),max(1,len(v)//400))] or [o.matrix_world@Vector(c) for c in o.bound_box]
            G.append(p)
    ext=lambda p:max(max(x[i] for x in p)-min(x[i] for x in p) for i in range(3))
    if len(G)>2:
        z=sorted(ext(p) for p in G); md=z[len(z)*3//4] or z[-1]; H=[p for p in G if ext(p)<=md*60]
        if H: G=H
    P=[x for p in G for x in p]
    if not P: raise RuntimeError('no visible geometry')
    lo=Vector([min(p[i] for p in P) for i in range(3)]); hi=Vector([max(p[i] for p in P) for i in range(3)]); d=hi-lo; R=max(d.length/2,1e-9); cen=(lo+hi)/2
    az,el=math.radians(35),math.radians(20)
    s=sorted(d)
    if s[0]<.12*s[1]:
        if d.z==s[0]: el=math.radians(48)
        elif d.x==s[0]: az=math.radians(75); el=math.radians(8)
        elif d.y==s[0]: az=math.radians(18); el=math.radians(8)
    if room: el=max(el,math.radians(38))
    dr=lambda az:Vector((math.sin(az)*math.cos(el),-math.cos(az)*math.cos(el),math.sin(el)))
    D=dr(az)
    cd=bpy.data.cameras.new('tc'); cam=bpy.data.objects.new('tc',cd); sc.collection.objects.link(cam); cd.lens=70
    r=sc.render; r.resolution_percentage=100; r.pixel_aspect_x=r.pixel_aspect_y=1; r.use_border=False; sc.camera=cam; cam.rotation_mode='QUATERNION'
    st=max(1,len(P)//20000); co=[c for p in P[::st] for c in TI@p]
    def aim(D,px):
        r.resolution_x=r.resolution_y=px; cam.rotation_quaternion=TQ@(-D).to_track_quat('-Z','Y'); cam.location=TI@(cen+D*R*6); cd.clip_start=R*.001; cd.clip_end=R*20; vl.update()
        loc,_=cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(),co)
        loc=TM@loc; loc+=D*(loc-cen).length*.07; cam.location=TI@loc; dist=(loc-cen).length; cd.clip_start=max(dist-R*1.5,dist*.001); cd.clip_end=dist+R*3
    w=bpy.data.worlds.new('tw'); w.use_nodes=True; sc.world=w; nt=w.node_tree; bg=next(x for x in nt.nodes if x.type=='BACKGROUND')
    h=os.path.join(bpy.utils.system_resource('DATAFILES'),'studiolights','world','studio.exr')
    if os.path.exists(h): e=nt.nodes.new('ShaderNodeTexEnvironment'); e.image=bpy.data.images.load(h); nt.links.new(e.outputs[0],bg.inputs[0])
    if os.path.exists(h) and TM!=Matrix.Identity(3): tc=nt.nodes.new('ShaderNodeTexCoord'); mp=nt.nodes.new('ShaderNodeMapping'); mp.inputs['Rotation'].default_value=TM.to_euler('XYZ'); nt.links.new(tc.outputs['Generated'],mp.inputs['Vector']); nt.links.new(mp.outputs[0],e.inputs['Vector'])
    bg.inputs[1].default_value=.8
    for ang,en in(((50,0,75),1.9),((60,0,-40),.9)):
        l=bpy.data.lights.new('l','SUN'); l.energy=en; l.angle=.3; o=bpy.data.objects.new('l',l); o.rotation_mode='QUATERNION'; o.rotation_quaternion=TQ@Euler(map(math.radians,ang)).to_quaternion(); sc.collection.objects.link(o)
    r.engine=[e.identifier for e in r.bl_rna.properties['engine'].enum_items if 'EEVEE' in e.identifier][0]
    r.film_transparent=True; sc.eevee.taa_render_samples=16; r.use_compositing=False; r.use_sequencer=False
    sc.view_settings.view_transform='Standard'; sc.view_settings.look='None'; sc.view_settings.exposure=0; sc.view_settings.gamma=1
    im=r.image_settings
    try: im.media_type='IMAGE'
    except Exception: pass
    im.file_format='PNG'; im.color_mode='RGBA'; im.color_depth='8'; sc.frame_step=1
    import numpy as np
    sc0=[]
    for D2 in(D,dr(az+math.pi)):
        aim(D2,128); r.filepath=os.path.join(bpy.app.tempdir,'_probe_%d.png'%os.getpid()); sc.eevee.taa_render_samples=1; bpy.ops.render.render(write_still=True)
        i=bpy.data.images.load(r.filepath); q=np.array(i.pixels[:]).reshape(128,128,4); bpy.data.images.remove(i); os.remove(r.filepath)
        g=(q[:,:,:3].mean(2)+q[:,:,:3]@np.array([.3,-.1,-.2]))*q[:,:,3]; k=q[:,:,3]>.9
        gx=np.abs(np.diff(g,axis=1))[:-1]; gy=np.abs(np.diff(g,axis=0))[:,:-1]; k=k[:-1,:-1]&k[1:,:-1]&k[:-1,1:]; sc0.append(float((gx+gy)[k].mean()) if k.sum()>50 else 0)
    back=sc0[1]>sc0[0]*1.35 and not os.environ.get('IMPORT_TURN'); aim(dr(az+math.pi) if back else D,512); sc.eevee.taa_render_samples=16
    r.filepath=os.path.join(OUT,re.sub(r'[\\/]','__',a)+'.png'); bpy.ops.render.render(write_still=True)
    def rdp():
        i=bpy.data.images.load(r.filepath,check_existing=False); q=np.array(i.pixels[:]).reshape(512,512,4); bpy.data.images.remove(i); return q
    q=rdp(); k=q[:,:,3]>.1; cover=round(float(k.mean()),4)
    if k.any():
        ys=np.where(k.any(1))[0]; xs=np.where(k.any(0))[0]; w_=max(ys[-1]-ys[0],xs[-1]-xs[0])+1
        if w_<330:
            s_=max(w_*1.12,24)/512; cx=(xs[0]+xs[-1]+1)/1024; cy=(ys[0]+ys[-1]+1)/1024; info['zoom']=round(1/s_,2)
            r.resolution_x=r.resolution_y=int(round(512/s_)); r.use_border=r.use_crop_to_border=True; r.border_min_x=max(0,cx-s_/2); r.border_max_x=min(1,cx+s_/2); r.border_min_y=max(0,cy-s_/2); r.border_max_y=min(1,cy+s_/2)
            bpy.ops.render.render(write_still=True); i=bpy.data.images.load(r.filepath,check_existing=False); i.scale(512,512); i.filepath_raw=r.filepath; i.file_format='PNG'; i.save(); bpy.data.images.remove(i); q=rdp()
    lum=lambda q:float(q[q[:,:,3]>.5][:,:3].mean()) if (q[:,:,3]>.5).any() else 1
    if lum(q)<.05:
        for m in bpy.data.materials:
            if not m.node_tree: continue
            for b in m.node_tree.nodes:
                if b.type=='BSDF_PRINCIPLED':
                    for z in('Metallic','Normal'):
                        for l in list(b.inputs[z].links): m.node_tree.links.remove(l)
                    b.inputs['Metallic'].default_value=0
        for o in bpy.data.objects:
            if o.type=='MESH' and 'custom_normal' in o.data.attributes: o.data.attributes.remove(o.data.attributes['custom_normal'])
        bpy.ops.render.render(write_still=True); q=rdp() if not r.use_border else q; info['rescue']=1
        if lum(q)<.05:
            vl.material_override=bpy.data.materials['clay']; bpy.ops.render.render(write_still=True); info['rescue']=2
    tx=sum(1 for i in bpy.data.images if i.source in('FILE','TILED') and i.users and i.size[0]>0 and 'studio.exr' not in i.name)
    return dict(asset=a,src=f[len(B)+len(a)+1:],mats=len(ms),tex=sum(h==2 for _,h in ms),proc=sum(h==1 for _,h in ms),bare=[n for n,h in ms if h==0][:60],col=len(col),noslot=noslot,uv=uv,disk=disk,gone=gone,cover=cover,back=back,file=os.path.basename(f),ok=os.path.exists(r.filepath),polys=tri,size=[round(x,4) for x in d],low=float(elo[2]),real=float((ehi-elo).max()),images=tx,auto=fx,missing=sum(map(bad,bpy.data.images)),sec=round(time.time()-t,1),**info)
log=os.path.splitext(LIST)[0]+'.jsonl'
for a,C in json.load(open(LIST)):
    errs=[]; best=None
    for f in C[:3]:
        open(LIST+'.cur','w').write(a+'|'+f)
        try:
            r=shot(a,f)
            if r['cover']>.01: best=r; break
            errs.append(os.path.basename(f)+': blank')
        except Exception as x: errs.append(os.path.basename(f)+': '+(str(x)[:160] or repr(x)))
    r=best or dict(asset=a,ok=False)
    if errs: r['errs']=errs
    open(log,'a').write(json.dumps(r)+'\n')
