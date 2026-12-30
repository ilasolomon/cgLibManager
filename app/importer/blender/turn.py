import bpy,sys,os,json,re,math,time,traceback
from mathutils import Vector,Euler,Matrix
APP=os.environ['APP']; LIST,OUT=sys.argv[-2:]; SAFE=os.environ.get('TSAFE')=='1'; B=os.environ['IMPORT_ROOT'].rstrip('\\/')+os.sep
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
IMG=('.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr')
nrm=lambda s:re.sub(r'[^a-z0-9]','',s.lower())
KIND=[('n',r'(normal|nrml|nrm|norm|_n$|_nor$)'),('r',r'(rough|_r$|rgh)'),('m',r'(metal|_m$|mtl)'),('x',r'(ao$|ambient|occl|height|disp|bump|spec|gloss|opac|alpha|emis|emit|refl|mask|_h$|_s$|ground_ao|curv|thick|cavity|_id$|orm$)'),('c',r'(base.?col|albedo|diff|color|colour|_col$|_col_|_bc$|_d$|_c$|_a$|_alb|_dif)')]
USD=None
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
exec(open(os.path.join(APP,'match.py')).read())
OPT=json.load(open(os.path.join(APP,'opts.json')))
STAGE=os.path.join(B+'_sort_plan','_fixed_staging','')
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
    for c in('materials','images','meshes','objects','node_groups','actions','textures','worlds','collections','armatures','curves','lights','cameras','brushes','linestyles'):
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
            if USD is None and b.type=='BSDF_PRINCIPLED' and not b.inputs['Alpha'].is_linked and b.inputs['Alpha'].default_value<.05: b.inputs['Alpha'].default_value=1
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
    elif e=='.obj': bpy.ops.wm.obj_import(filepath=f)
    elif e=='.dae':
        try: bpy.ops.wm.collada_import(filepath=f,custom_normals=not SAFE)
        except RuntimeError:
            if not bpy.data.meshes: raise
    elif e.startswith('.usd'):
        globals()['USD']=1
        bpy.ops.wm.usd_import(filepath=f,import_textures_mode='IMPORT_NONE',mtl_purpose='MTL_PREVIEW')
        for m in bpy.data.materials:       # Blender reads a USD opacity map as glass; use it as see-through, as the source does
            m.surface_render_method='DITHERED'
            for b in (m.node_tree.nodes if m.node_tree else []):
                if b.type=='BSDF_PRINCIPLED' and not b.inputs['Transmission Weight'].is_linked and b.inputs['Transmission Weight'].default_value>0: b.inputs['Alpha'].default_value=1-b.inputs['Transmission Weight'].default_value; b.inputs['Transmission Weight'].default_value=0
                if b.type=='BSDF_PRINCIPLED' and b.inputs['Transmission Weight'].is_linked:
                    q=b.inputs['Transmission Weight'].links[0].from_node
                    if q.type=='MATH':
                        l=next((i.links[0] for i in q.inputs if i.is_linked),None)
                        if l: m.node_tree.links.new(l.from_socket,b.inputs['Alpha']); m.node_tree.links.remove(b.inputs['Transmission Weight'].links[0]); b.inputs['Transmission Weight'].default_value=0
        for o in bpy.data.objects:
            if not o.parent: o.matrix_world=Matrix.Rotation(math.pi/2,4,'X')@o.matrix_world
    elif e=='.abc': bpy.ops.wm.alembic_import(filepath=f)
    elif e=='.stl': bpy.ops.wm.stl_import(filepath=f)
    elif e=='.ply': bpy.ops.wm.ply_import(filepath=f)
    return True
def shot(a,f):
    t=time.time(); info={}; o_=OPT.get('a',{}).get(a,{}); imp=load(f); root=B+a; fx=0; info['relinked']=0
    if o_.get('norender'): return dict(asset=a,ok=True,cover=1,auto=fx,norender=1,file=os.path.basename(f),src=f[len(B)+len(a)+1:],**info)
    used={m for o in bpy.data.objects if o.type=='MESH' and not o.hide_render for m in o.data.materials if m}
    def has(m):
        if not m.node_tree: return 0
        N=list(m.node_tree.nodes)+[y for x in m.node_tree.nodes if x.type=='GROUP' and x.node_tree for y in x.node_tree.nodes]
        if any(x.type=='TEX_IMAGE' and x.image and (x.image.packed_file or not bad(x.image)) and x.image.source!='VIEWER' for x in N): return 2
        return 1 if any(x.type.startswith('TEX_') and x.type not in('TEX_IMAGE','TEX_ENVIRONMENT') or x.type in('VALTORGB','VERTEX_COLOR','ATTRIBUTE') for x in N) else 0
    ms=[(m.name,has(m)) for m in used]; gone=sorted({os.path.basename(i.filepath.replace('\\','/')) for i in bpy.data.images if bad(i) and i.users})[:60]
    col=[m.name for m in used if has(m)==0 and m.node_tree and any(x.type=='BSDF_PRINCIPLED' and (max(x.inputs['Base Color'].default_value[:3])-min(x.inputs['Base Color'].default_value[:3])>.03) for x in m.node_tree.nodes)]
    noslot=sum(1 for o in bpy.data.objects if o.type=='MESH' and not o.hide_render and not any(o.data.materials)); uv=sum(1 for o in bpy.data.objects if o.type=='MESH' and o.data.uv_layers)
    N0=texs(root); disk=len(N0); sc=bpy.context.scene; clay(); room='/Interiors/' in a.replace('\\','/')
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
    for q in dg.object_instances:
        o=q.object
        if o.type not in('MESH','CURVE','SURFACE','FONT','META') or o.hide_render: continue
        if q.parent and q.parent.hide_render: continue
        if on and (q.parent or o).name not in on and (q.parent or o).name in sc.objects: continue
        if o.type!='MESH' and not q.is_instance and o.name in made: continue       # its mesh is listed by itself; the box of the curve means nothing
        M=q.matrix_world.copy()
        if o.type=='MESH':
            v=o.data.vertices; c=len(v); tri+=len(o.data.polygons)
            if not c: continue
            st=max(1,c//400); p=[M@v[i].co for i in range(0,c,st)]
        else: p=[M@Vector(c) for c in o.bound_box]
        p=[x for x in p if all(map(math.isfinite,x)) and x.length<1e9]
        if p: G.append(p)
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
    st=max(1,len(P)//20000); co=[c for p in P[::st] for c in p]
    def aim(D,px):
        r.resolution_x=r.resolution_y=px; cam.rotation_quaternion=(-D).to_track_quat('-Z','Y'); cam.location=cen+D*R*6; cd.clip_start=R*.001; cd.clip_end=R*20; vl.update()
        loc,_=cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(),co)
        cam.location=loc+D*(loc-cen).length*.07; dist=(cam.location-cen).length; cd.clip_start=max(dist-R*1.5,dist*.001); cd.clip_end=dist+R*3
    w=bpy.data.worlds.new('tw'); w.use_nodes=True; sc.world=w; nt=w.node_tree; bg=next(x for x in nt.nodes if x.type=='BACKGROUND')
    h=os.path.join(bpy.utils.system_resource('DATAFILES'),'studiolights','world','studio.exr')
    if os.path.exists(h): e=nt.nodes.new('ShaderNodeTexEnvironment'); e.image=bpy.data.images.load(h); nt.links.new(e.outputs[0],bg.inputs[0])
    bg.inputs[1].default_value=.8
    for ang,en in(((50,0,75),1.9),((60,0,-40),.9)):
        l=bpy.data.lights.new('l','SUN'); l.energy=en; l.angle=.3; o=bpy.data.objects.new('l',l); o.rotation_euler=Euler(map(math.radians,ang)); sc.collection.objects.link(o)
    r.engine=[e.identifier for e in r.bl_rna.properties['engine'].enum_items if 'EEVEE' in e.identifier][0]
    r.film_transparent=True; sc.eevee.taa_render_samples=16; r.use_compositing=False; r.use_sequencer=False
    sc.view_settings.view_transform='Standard'; sc.view_settings.look='None'; sc.view_settings.exposure=0; sc.view_settings.gamma=1
    im=r.image_settings
    try: im.media_type='IMAGE'
    except Exception: pass
    im.file_format='PNG'; im.color_mode='RGBA'; im.color_depth='8'; sc.frame_step=1
    import numpy as np, OpenImageIO as oiio
    if os.environ.get('SIDES'):       # every way it can stand, to choose from: one row for each side that can be up, one column for each front
        W=[]; PX=176; bgc=np.array([92,94,98])/255; mp=nt.nodes.new('ShaderNodeMapping') if os.path.exists(h) else None; sc.eevee.taa_render_samples=3; S=[(o,o.rotation_euler.to_quaternion()) for o in sc.objects if o.type=='LIGHT']
        if mp: tc=nt.nodes.new('ShaderNodeTexCoord'); nt.links.new(tc.outputs['Generated'],mp.inputs['Vector']); nt.links.new(mp.outputs[0],e.inputs['Vector'])
        for o,_ in S: o.rotation_mode='QUATERNION'
        el=math.radians(18); D=dr(math.radians(32)); r.resolution_x=r.resolution_y=PX; r.filepath=os.path.join(bpy.app.tempdir,'_s%d.png'%os.getpid())
        for row in json.loads(os.environ['SIDES']):
            C=[]
            for m in row:
                T=Matrix(m); I=T.transposed(); Q=I.to_quaternion(); d=I@D; cam.rotation_quaternion=Q@(-D).to_track_quat('-Z','Y'); cam.location=cen+d*R*6; cd.clip_start=R*.001; cd.clip_end=R*20
                for o,z in S: o.rotation_quaternion=Q@z
                if mp: mp.inputs['Rotation'].default_value=T.to_euler('XYZ')
                vl.update(); loc,_=cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(),co); cam.location=loc+d*(loc-cen).length*.07; dist=(cam.location-cen).length; cd.clip_start=max(dist-R*1.5,dist*.001); cd.clip_end=dist+R*3
                bpy.ops.render.render(write_still=True); b=oiio.ImageBuf(r.filepath); q=np.clip(np.asarray(b.get_pixels(oiio.FLOAT)).reshape(PX,PX,-1),0,1); del b; os.remove(r.filepath); C.append(q[:,:,:3]+bgc*(1-q[:,:,3:]))
            W.append(np.concatenate(C,1))
        w=np.concatenate(W,0).astype('float32'); o=oiio.ImageBuf(oiio.ImageSpec(w.shape[1],w.shape[0],3,'uint8')); o.set_pixels(oiio.ROI(0,w.shape[1],0,w.shape[0]),np.ascontiguousarray(w)); p=os.path.join(OUT,'sides.png'); assert o.write(p)
        return dict(asset=a,ok=True,png=p)
    # turntable: the model turns, camera and lights stay. PX = frame size, N = frames; saved side by side in one PNG
    PX,N=384,8; bgc=np.array([92,94,98])/255; mp=nt.nodes.new('ShaderNodeMapping') if os.path.exists(h) else None
    if mp: tc=nt.nodes.new('ShaderNodeTexCoord'); nt.links.new(tc.outputs['Generated'],mp.inputs['Vector']); nt.links.new(mp.outputs[0],e.inputs['Vector'])
    suns=[(o,o.rotation_euler.z) for o in sc.objects if o.type=='LIGHT']
    def shoot(px):
        r.resolution_x=r.resolution_y=px; r.filepath=os.path.join(bpy.app.tempdir,'_t%d.png'%os.getpid()); bpy.ops.render.render(write_still=True); b=oiio.ImageBuf(r.filepath); q=np.clip(np.asarray(b.get_pixels(oiio.FLOAT)).reshape(px,px,-1),0,1); del b; os.remove(r.filepath); return q[:,:,:3]+bgc*(1-q[:,:,3:]),float((q[:,:,3]>.1).mean())
    def turn(ang):
        for o,z in suns: o.rotation_euler.z=z+ang
        if mp: mp.inputs['Rotation'].default_value=(0,0,-ang)
    # start from the side the thumbnail shows
    first=0.
    try:
        T=oiio.ImageBuf(os.path.join(B+a,'thumbnail.jpg')); T=oiio.ImageBufAlgo.resize(T,roi=oiio.ROI(0,128,0,128,0,1,0,3)); T=np.asarray(T.get_pixels(oiio.FLOAT)).reshape(128,128,3); sc.eevee.taa_render_samples=2; m=[]
        for q in(0.,math.pi): aim(dr(az+q),128); m.append(float(np.abs(shoot(128)[0]-T).mean()))
        if m[1]<m[0]*.97: first=math.pi
    except Exception: pass
    A=np.array(co,'f').reshape(-1,3)[::max(1,len(co)//3//6000)]-np.array(cen); full=[]
    for f_ in range(N):
        c_,s_=math.cos(2*math.pi*f_/N),math.sin(2*math.pi*f_/N); full.append(np.stack([A[:,0]*c_-A[:,1]*s_,A[:,0]*s_+A[:,1]*c_,A[:,2]],1))
    co=(np.concatenate(full)+np.array(cen)).ravel().tolist(); aim(dr(az+first),PX); base=cam.location-cen; dist=base.length; sc.eevee.taa_render_samples=12; W=[]; cover=[]
    for f_ in range(N):
        ang=-2*math.pi*f_/N; M=Matrix.Rotation(ang,3,'Z'); cam.location=cen+M@base; cam.rotation_quaternion=(-(M@dr(az+first))).to_track_quat('-Z','Y'); turn(ang); q,v=shoot(PX); W.append(q); cover.append(v)
    w=np.concatenate(W,1).astype('float32'); o=oiio.ImageBuf(oiio.ImageSpec(PX*N,PX,3,'uint8')); o.set_pixels(oiio.ROI(0,PX*N,0,PX),np.ascontiguousarray(w)); p=os.path.join(OUT,re.sub(r'[\\/]','__',a)+'.png'); assert o.write(p)
    return dict(asset=a,ok=max(cover)>.001,png=p,cover=round(max(cover),4),errs=[] if max(cover)>.001 else ['nothing visible'])
log=os.path.splitext(LIST)[0]+'.jsonl'
for a,C in json.load(open(LIST)):
    errs=[]; best=None
    for f in C[:3]:
        open(LIST+'.cur','w').write(a+'|'+f)
        try:
            r=shot(a,f)
            best=r; break
        except Exception as x: errs.append(os.path.basename(f)+': '+(str(x)[:160] or repr(x)))
    r=best or dict(asset=a,ok=False)
    if errs: r['errs']=errs
    open(log,'a').write(json.dumps(r)+'\n')
