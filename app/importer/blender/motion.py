# blender -b --factory-startup -P motion.py -- LIST   : LIST = lines "file"; writes LIST.out, one json per line
# Says for each file whether something that belongs to the model really changes over time.
#   kinds: skeleton, parts, shapes, materials, physics, cache   clips: [[name, seconds], ...]   rig: a skeleton is bound to a mesh
import sys,os,json,re,struct,base64
import numpy as np
from urllib.parse import unquote
EPS=1e-4
def moving(v,ref=1.):
    v=np.asarray(v,float); return v.size>1 and np.isfinite(v).all() and float((v.max(0)-v.min(0)).max())>EPS*max(1.,ref*.1)
class Res(dict):
    def __init__(s): super().__init__(kinds={},clips={},rig=False)
    def add(s,kind,clip,sec):
        s['kinds'][kind]=s['kinds'].get(kind,0)+1
        if clip is not None: s['clips'][clip]=max(s['clips'].get(clip,0),float(sec))
    def show(s,spins):
        """a showcase spin, the whole model turning as one piece, is not an animated model.  spins: for each moving part, does it turn everything and do nothing else"""
        if set(s['kinds'])=={'parts'} and spins and all(spins): s.update(kinds={},clips={},turntable=True)
        return s
# ---- glTF
def gltf(f):
    R=Res(); d=None
    if f.lower().endswith('.glb'):
        d=open(f,'rb').read(); n=struct.unpack('<I',d[12:16])[0]; g=json.loads(d[20:20+n]); d=d[28+n:]
    else: g=json.load(open(f,encoding='utf-8-sig'))
    B={}
    def buf(i):
        if i not in B:
            u=g['buffers'][i].get('uri'); B[i]=d if u is None else base64.b64decode(u.split(',',1)[1]) if u.startswith('data:') else open(os.path.join(os.path.dirname(f),unquote(u)),'rb').read()
        return B[i]
    def acc(i):
        a=g['accessors'][i]; t={5126:'f4',5120:'i1',5121:'u1',5122:'i2',5123:'u2',5125:'u4'}[a['componentType']]; w={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4}[a['type']]
        if 'bufferView' not in a: return np.zeros((a['count'],w))
        v=g['bufferViews'][a['bufferView']]; z=np.dtype(t).itemsize; st=v.get('byteStride') or w*z; o=v.get('byteOffset',0)+a.get('byteOffset',0)
        r=np.lib.stride_tricks.as_strided(np.frombuffer(buf(v['buffer']),t,offset=o,count=1),(a['count'],w),(st,z)).astype(float)
        return r/{'i1':127,'u1':255,'i2':32767,'u2':65535}.get(t,1) if a.get('normalized') else r
    N=g.get('nodes',[]); J={j for s in g.get('skins',[]) for j in s['joints']}; R['rig']=bool(J) and any('skin' in n for n in N)
    def mesh(i,seen=()): return 'mesh' in N[i] or i in J or any(mesh(c) for c in N[i].get('children',[]))
    def under(i): return ({i} if 'mesh' in N[i] else set()).union(*[under(c) for c in N[i].get('children',[])])
    every={i for i,n in enumerate(N) if 'mesh' in n}; spins=[]
    for k,a in enumerate(g.get('animations',[])):
        for c in a['channels']:
            t=c['target']; s=a['samplers'][c['sampler']]; i=t.get('node'); p=t.get('path')
            if p=='pointer': kind='materials'
            elif i is None or not mesh(i): continue
            else: kind='shapes' if p=='weights' else 'skeleton' if i in J else 'parts'
            v=acc(s['output']); tm=acc(s['input'])
            if p=='weights': v=v.reshape(len(tm)*(3 if s.get('interpolation')=='CUBICSPLINE' else 1),-1)
            if s.get('interpolation')=='CUBICSPLINE': v=v[1::3]
            if moving(v):
                R.add(kind,a.get('name') or f'clip {k+1}',tm.max()-tm.min())
                if kind=='parts': spins.append(p=='rotation' and under(i)==every)
    return R.show(spins)
# ---- FBX, read directly: every take, without importing
def fbx(f):
    import addon_utils; import io_scene_fbx.parse_fbx as P
    R=Res(); root,_=P.parse(f); O=next(e for e in root.elems if e.id==b'Objects'); C=next((e for e in root.elems if e.id==b'Connections'),None); T={}; name={}
    st=lambda b:b.split(b'\x00\x01')[0].decode('utf-8','replace')
    for e in O.elems:
        if len(e.props)>2: T[e.props[0]]=(e.id,e.props[2],e); name[e.props[0]]=st(e.props[1])
    up={}; dn={}
    for c in (C.elems if C else []):
        a,b=c.props[1:3]; q=c.props[3] if len(c.props)>3 else b''; up.setdefault(a,[]).append((b,q)); dn.setdefault(b,[]).append(a)
    memo={}
    def mesh(i,d=0):       # does a mesh hang below this node
        if i in memo: return memo[i]
        t=T.get(i); memo[i]=False
        r=bool(t and t[0]==b'Model' and t[1]==b'Mesh') or (d<200 and any(mesh(x,d+1) for x in dn.get(i,()) if T.get(x,(0,))[0]==b'Model')); memo[i]=r; return r
    skin=any(t[0]==b'Deformer' and t[1]==b'Cluster' for t in T.values()); R['rig']=skin; anymesh=any(t[0]==b'Geometry' and t[1]==b'Mesh' for t in T.values())
    joint={b for i,t in T.items() if t[0]==b'Deformer' and t[1]==b'Cluster' for b in dn.get(i,()) if T.get(b,(0,))[0]==b'Model'}
    def above(i,d=0): return i in joint or (d<200 and any(above(x,d+1) for x in dn.get(i,()) if T.get(x,(0,))[0]==b'Model'))
    ab={}; spins=[]; every={i for i,t in T.items() if t[0]==b'Model' and t[1]==b'Mesh'}
    def under(i):
        S=set(); W=[i]
        while W:
            x=W.pop()
            if x in S: continue
            S.add(x); W+=[c for c in dn.get(x,()) if T.get(c,(0,))[0]==b'Model']
        return S&every
    for i,(k,_,e) in T.items():
        if k!=b'AnimationCurve': continue
        K={x.id:x.props[0] for x in e.elems if x.props}; v=np.array(K.get(b'KeyValueFloat',[]),float); t=np.array(K.get(b'KeyTime',[]),float)
        if not moving(v): continue
        for cn,_q in up.get(i,()):
            if T.get(cn,(0,))[0]!=b'AnimationCurveNode': continue
            stack=[name.get(s) for l,_ in up.get(cn,()) if T.get(l,(0,))[0]==b'AnimationLayer' for s,_ in up.get(l,()) if T.get(s,(0,))[0]==b'AnimationStack']
            for m,q in up.get(cn,()):
                z=T.get(m)
                if not z: continue
                if z[0]==b'Model':
                    if z[1] in(b'Camera',b'CameraSwitcher',b'Light') or q not in(b'Lcl Translation',b'Lcl Rotation',b'Lcl Scaling',b'Visibility'): continue
                    if q!=b'Visibility' and q==b'Lcl Rotation' and not moving(v,100): continue
                    if m not in ab: ab[m]=above(m)
                    if z[1]==b'LimbNode' or ab[m]:
                        if skin and not ab[m]: continue      # a helper bone nothing is attached to
                        if not skin and anymesh and not mesh(m): continue
                        kind='skeleton' if skin or not mesh(m) else 'parts'
                    elif mesh(m): kind='parts'
                    else: continue
                elif z[0]==b'Deformer': kind='shapes'
                elif z[0] in(b'Material',b'Texture'): kind='materials'
                else: continue
                R.add(kind,(stack or ['Take'])[0],(t.max()-t.min())/46186158000)
                if kind=='parts': spins.append(q==b'Lcl Rotation' and under(m)==every)
    return R.show(spins)
# ---- Collada
def dae(f):
    import xml.etree.ElementTree as E
    try: r=E.parse(f).getroot()
    except E.ParseError:       # prefixes used without being declared
        x=open(f,encoding='utf-8',errors='replace').read(); pf=set(re.findall(r'</?([A-Za-z_][\w.-]*):',x))|set(re.findall(r'\s([A-Za-z_][\w.-]*):[\w.-]+=',x)); x=re.sub(r'^\s*<\?xml.*?\?>','',x,flags=re.S)
        x=re.sub(r'<COLLADA\b',lambda m:'<COLLADA'+''.join(f' xmlns:{q}="u:{q}"' for q in pf if q not in('xmlns','xml') and f'xmlns:{q}=' not in x),x,count=1); r=E.fromstring(x)
    R=Res(); n=lambda t:t.split('}')[-1]; ids={e.get('id'):e for e in r.iter() if e.get('id')}; R['rig']=any(n(e.tag)=='skin' for e in r.iter())
    joints={x for e in r.iter() if n(e.tag)=='node' and e.get('type')=='JOINT' for x in(e.get('id'),)}; has={e.get('id') for e in r.iter() if n(e.tag)=='node' and any(n(c.tag) in('instance_geometry','instance_controller') for c in e.iter())}
    for c in r.iter():
        if n(c.tag)!='channel': continue
        s=ids.get(c.get('source','')[1:]); t=c.get('target','').split('/')[0]; D={}
        for i in (s if s is not None else []):
            if n(i.tag)=='input':
                a=ids.get(i.get('source')[1:])
                if a is not None:
                    x=next((q for q in a.iter() if n(q.tag)=='float_array'),None); w=next((int(q.get('stride','1')) for q in a.iter() if n(q.tag)=='accessor'),1)
                    if x is not None and x.text: D[i.get('semantic')]=np.array(x.text.split(),float).reshape(-1,w)
        if 'OUTPUT' in D and moving(D['OUTPUT']) and (t in joints or t in has): tm=D.get('INPUT',np.zeros(1)); R.add('skeleton' if t in joints else 'parts','Take',tm.max()-tm.min())
    return R
# ---- USD
def usd(f):
    from pxr import Usd,UsdGeom,UsdSkel,Sdf
    R=Res(); s=Usd.Stage.Open(f); fps=s.GetTimeCodesPerSecond() or 24; hold=set()
    for p in s.Traverse():
        if p.IsA(UsdGeom.Gprim):
            q=p.GetPath()
            while q!=Sdf.Path.absoluteRootPath and q not in hold: hold.add(q); q=q.GetParentPath()
        if p.IsA(UsdSkel.Skeleton): R['rig']=True
    for p in s.Traverse():
        if p.GetTypeName() in('Camera',) or 'Light' in p.GetTypeName(): continue
        for a in p.GetAttributes():
            if not a.ValueMightBeTimeVarying(): continue
            t=a.GetTimeSamples()
            if len(t)<2: continue
            n=a.GetName(); pick=t[::max(1,len(t)//12)]; v0=a.Get(t[0]); ch=False
            for z in pick[1:]+[t[-1]]:
                v=a.Get(z)
                try: ch=len(v)!=len(v0) or not np.allclose(np.asarray(v,float),np.asarray(v0,float),atol=EPS,rtol=1e-5)
                except Exception: ch=v!=v0
                if ch: break
            if not ch: continue
            if p.GetTypeName()=='SkelAnimation': kind='shapes' if 'blendShape' in n else 'skeleton'
            elif n.startswith('xformOp') or n=='visibility':
                if p.GetPath() not in hold: continue
                kind='parts'
            elif n in('points','normals','faceVertexIndices','faceVertexCounts','extent'):
                if n=='extent': continue
                kind='cache'
            elif p.GetTypeName()=='Shader': kind='materials'
            else: continue
            R.add(kind,'Take',(t[-1]-t[0])/fps)
    return R
# ---- Maya text
def ma(f):
    s=open(f,encoding='latin-1').read(); R=Res(); R['rig']='createNode skinCluster' in s; con=dict(re.findall(r'connectAttr "([^"]+)\.o" "([^"]+)"',s)); fps={'film':24,'ntsc':30,'pal':25,'ntscf':60}.get((re.findall(r'currentUnit[^;]*-t (\w+)',s) or ['film'])[0],24); joint=set(re.findall(r'createNode joint -n "([^"]+)"',s)); cams=set(re.findall(r'createNode camera -n "[^"]+" -p "([^"]+)"',s))|set(re.findall(r'createNode \w*[lL]ight -n "[^"]+" -p "([^"]+)"',s))
    for n,b in re.findall(r'createNode animCurveT[LAU] -n "([^"]+)";(.*?)(?=createNode |\Z)',s,re.S):
        k=re.findall(r'\.ktv\[[\d:]+\]"((?:\s+[-\d.e]+)+)',b); v=np.array(' '.join(k).split(),float)
        if len(v)<4 or len(v)%2: continue
        v=v.reshape(-1,2); t=con.get(n,''); o,_,at=t.partition('.'); o=o.split('|')[-1]
        if not t or not moving(v[:,1:]) or o in cams or at.startswith(('coi','fl','horizontal')): continue
        if not re.match(r'(t|r|s)([xyz])?$|t\.|r\.|s\.|v$|w\[|w$',at): continue
        R.add('skeleton' if o in joint else 'shapes' if at.startswith('w') else 'parts','Take',(v[:,0].max()-v[:,0].min())/fps)
    if re.search(r'createNode (nCloth|hairSystem|fluidShape|nParticle|bifrostGraph|rigidSolver)\b',s): R.add('physics',None,0)
    return R
# ---- Blender scenes
def curves(a,slot=None):
    if hasattr(a,'layers') and len(a.layers):
        for l in a.layers:
            for s in l.strips:
                for c in getattr(s,'channelbags',[]):
                    if slot is None or c.slot_handle==slot.handle: yield from c.fcurves
    elif hasattr(a,'fcurves'): yield from a.fcurves
def alive(c,ref=1.):
    if any(m.type=='NOISE' and not m.mute or m.type=='GENERATOR' and len(m.coefficients)>1 and abs(m.coefficients[1])>1e-6 for m in c.modifiers): return True
    n=len(c.keyframe_points)
    if n>1: v=np.empty(n*2,'f'); c.keyframe_points.foreach_get('co',v); return moving(v[1::2],ref)
    n=len(c.sampled_points)
    if n>1: v=np.empty(n*2,'f'); c.sampled_points.foreach_get('co',v); return moving(v[1::2],ref)
    return False
def scene():
    import bpy
    R=Res(); fps=bpy.context.scene.render.fps/bpy.context.scene.render.fps_base; D=bpy.data; need=set(); todo=[o for o in D.objects if o.type in('MESH','CURVE','CURVES','SURFACE','META','FONT','VOLUME','GREASEPENCIL','POINTCLOUD') and o.users_scene]; geo=set(todo); mats=set()
    while todo:         # everything the visible geometry depends on
        o=todo.pop()
        if o in need: continue
        need.add(o); T=[o.parent]+[getattr(m,k,None) for m in getattr(o,'modifiers',[]) for k in('object','target','mirror_object','offset_object','start_cap','object_from','object_to')]+[getattr(c,'target',None) for c in o.constraints]
        if o.type=='ARMATURE' and o.pose: T+=[getattr(c,k,None) for b in o.pose.bones for c in b.constraints for k in('target','pole_target')]
        todo+=[t for t in T if isinstance(t,bpy.types.Object) and t not in need]
    for o in geo:
        for s in o.material_slots:
            if s.material: mats.add(s.material)
    R['rig']=any(m.type=='ARMATURE' and m.object and len(m.object.data.bones) for o in geo for m in o.modifiers) or any(o.parent and o.parent_type in('BONE','ARMATURE') for o in geo)
    size=max([max(o.dimensions) for o in geo]+[0]); seen=set()
    def acts(i):
        ad=i.animation_data
        if not ad: return
        if ad.action: yield ad.action,getattr(ad,'action_slot',None)
        for t in ad.nla_tracks:
            for s in t.strips:
                if s.action: yield s.action,getattr(s,'action_slot',None)
    spins=[]
    def do(i,kind):
        for a,sl in acts(i):
            seen.add(a); w=[c for c in curves(a,sl) if alive(c,size if c.data_path.endswith('location') else 1)]
            if kind=='parts' or kind=='skeleton':
                w=[c for c in w if re.search(r'(location|rotation_\w+|scale|delta_\w+|hide_viewport|hide_render|influence)$',c.data_path) or c.data_path.startswith(('modifiers','constraints','pose.bones','["'))]
            if w:
                bone=any(c.data_path.startswith('pose.bones') for c in w); spins.append(kind=='parts' and all('rotation' in c.data_path and not bone for c in w) and geo<=({i}|set(i.children_recursive) if kind=='parts' else set())); r=[c.range() for c in w]; R.add('skeleton' if bone else kind,a.name,(max(x[1] for x in r)-min(x[0] for x in r))/fps)
        ad=i.animation_data
        if ad and any(re.search(r'\bframe\b',d.driver.expression) or any(t.data_path=='frame_current' for v in d.driver.variables for t in v.targets) for d in ad.drivers if d.driver): R.add(kind,None,0)
    for o in need:
        do(o,'skeleton' if o.type=='ARMATURE' else 'parts')
        d=o.data
        if o in geo and d is not None:
            if getattr(d,'shape_keys',None): do(d.shape_keys,'shapes')
            if getattr(d,'animation_data',None): do(d,'shapes')
        elif o.type=='LATTICE' and d.shape_keys: do(d.shape_keys,'shapes')
    for m in mats:
        do(m,'materials')
        if m.node_tree: do(m.node_tree,'materials')
        if m.node_tree and any(n.type=='TEX_IMAGE' and n.image and (n.image.source=='MOVIE' or n.image.source=='SEQUENCE' and n.image_user.frame_duration>1) for n in m.node_tree.nodes): R.add('materials',None,0)
    arms=[o for o in need if o.type=='ARMATURE']; bones={b.name for o in arms for b in o.data.bones}      # clips kept in the file but not assigned to anything
    for a in D.actions:
        if a not in seen and bones:
            w=[c for c in curves(a) if c.data_path.startswith('pose.bones["') and c.data_path.split('"')[1] in bones and alive(c)]
            if w: r=[c.range() for c in w]; R.add('skeleton',a.name,(max(x[1] for x in r)-min(x[0] for x in r))/fps)
    def timed(t,d=0): return bool(t) and d<8 and any(n.bl_idname in('GeometryNodeInputSceneTime','GeometryNodeSimulationInput') or (n.type=='GROUP' and timed(n.node_tree,d+1)) for n in t.nodes)
    for o in geo:
        for m in o.modifiers:
            if m.type in('MESH_SEQUENCE_CACHE','MESH_CACHE'): R.add('cache',None,0)
            elif m.type in('CLOTH','SOFT_BODY') or (m.type=='FLUID' and m.fluid_type=='DOMAIN') or m.type=='WAVE': R.add('physics',None,0)
            elif m.type=='NODES' and timed(m.node_group): R.add('parts',None,0)
        if any(p.settings.type=='EMITTER' and p.settings.frame_end-p.settings.frame_start>1 and p.settings.count for p in getattr(o,'particle_systems',[])): R.add('physics',None,0)
        if o.rigid_body and o.rigid_body.type=='ACTIVE' and o.rigid_body.enabled: R.add('physics',None,0)
        for c in o.constraints:
            if c.type=='TRANSFORM_CACHE': R.add('cache',None,0)
    return R.show(spins)
def read(f):
    import bpy
    e=os.path.splitext(f)[1].lower()
    if e in('.gltf','.glb'): return gltf(f)
    if e=='.dae': return dae(f)
    if e.startswith('.usd'): return usd(f)
    if e=='.ma': return ma(f)
    if e=='.fbx' and open(f,'rb').read(18)==b'Kaydara FBX Binary': return fbx(f)
    if e=='.blend':
        try: bpy.ops.wm.open_mainfile(filepath=f,load_ui=False)
        except RuntimeError:
            if os.path.normcase(bpy.data.filepath)!=os.path.normcase(f): raise
        return scene()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if e=='.fbx': bpy.ops.wm.fbx_import(filepath=f)
    elif e=='.abc': bpy.ops.wm.alembic_import(filepath=f)
    else: return None
    return scene()
if __name__=='__main__':
    LIST=sys.argv[-1]
    with open(LIST+'.out','a',encoding='utf-8') as log:
        for f in open(LIST,encoding='utf-8').read().split('\n'):
            if not f: continue
            try: r=read(f); r=dict(r) if r is not None else dict(err='not readable here')
            except Exception as x: r=dict(err=repr(x)[:200])
            if 'clips' in r: r['clips']=[[k,round(v,2)] for k,v in r['clips'].items()]
            r['f']=f; log.write(json.dumps(r)+'\n'); log.flush()
