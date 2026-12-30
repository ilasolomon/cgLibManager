# blender -b -P usdx.py -- jobs.json   : jobs [[asset, source file, output .usd], ...]
import bpy,sys,os,json,re,math,time,shutil,traceback,hashlib
import numpy as np
from mathutils import Vector,Matrix
from pxr import Usd,UsdGeom,UsdShade,Sdf,Gf,Tf,UsdUtils,Vt
LIST=sys.argv[-1]; SAFE=os.environ.get('TSAFE')=='1'; B=os.environ['IMPORT_ROOT'].rstrip('\\/')+os.sep
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
def load(f):
    e=os.path.splitext(f)[1].lower()
    if e=='.blend':
        try: bpy.ops.wm.open_mainfile(filepath=f,load_ui=False)
        except RuntimeError:
            if os.path.normcase(bpy.data.filepath)!=os.path.normcase(f) or not bpy.data.objects: raise
        return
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
        for m in bpy.data.materials:
            for b in (m.node_tree.nodes if m.node_tree else []):
                if b.type=='BSDF_PRINCIPLED' and b.inputs['Alpha'].default_value<.05: b.inputs['Alpha'].default_value=1
    elif e.startswith('.usd'):
        bpy.ops.wm.usd_import(filepath=f)
        exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'panes.py')).read(),globals()); cutouts()
        for o in bpy.data.objects:      # a broken scale in the file, such as 1e15
            if max(map(abs,o.scale))>1e6: o.scale=(1,1,1)
    elif e=='.abc': bpy.ops.wm.alembic_import(filepath=f)
    elif e=='.stl': bpy.ops.wm.stl_import(filepath=f)
    elif e=='.ply': bpy.ops.wm.ply_import(filepath=f)
    else: raise RuntimeError('cannot open '+e)
# ---- material reading: follow links (through groups) to the image/attribute/constant that drives a socket
def src(sock,st):
    if not sock.is_linked: return None,st
    l=sock.links[0]; n,s=l.from_node,l.from_socket
    while n.type=='REROUTE':
        if not n.inputs[0].is_linked: return None,st
        l=n.inputs[0].links[0]; n,s=l.from_node,l.from_socket
    if n.type=='GROUP' and n.node_tree:
        o=next((x for x in n.node_tree.nodes if x.type=='GROUP_OUTPUT' and x.is_active_output),None)
        if not o: return None,st
        i=next((x for x in o.inputs if x.identifier==s.identifier),None)
        if i is None: return None,st
        if not i.is_linked: return ('const',i),st
        return src(i,st+[n])
    if n.type=='GROUP_INPUT':
        if not st: return None,st
        i=next((x for x in st[-1].inputs if x.identifier==s.identifier),None)
        if i is None: return None,st
        if not i.is_linked: return ('const',i),st[:-1]
        return src(i,st[:-1])
    return (n,s),st
def val(i,n=3):
    v=getattr(i,'default_value',None)
    if v is None: return None
    try: return tuple(float(x) for x in v)[:n]
    except TypeError: return (float(v),)*n
def usable(im):
    if not im or im.source not in('FILE','TILED'): return False
    if im.packed_file or len(im.packed_files): return True
    p=bpy.path.abspath(im.filepath,library=im.library) if im.filepath else ''
    if im.source=='TILED': p=p.replace('<UDIM>',str(im.tiles[0].number)) if im.tiles else ''
    return os.path.isfile(p)
def times(q,c):
    """the same picture or colour, multiplied by a constant (glTF factors)"""
    if not q or 'attr' in q or all(abs(x-1)<.005 for x in c): return q
    if not any(c): return dict(c=(0.,)*3)
    q=dict(q)
    if 'img' in q: q['k']=tuple(a*b for a,b in zip(q.get('k',(1,1,1)),c))
    else: q['c']=tuple(a*b for a,b in zip(q['c'],c))
    return q
def tr(sock,st,d=0):
    """-> dict(img,ch,inv,uv,xf) | dict(attr) | dict(c) | None"""
    if d>40: return None
    r,st=src(sock,st)
    if r is None: return None
    n,s=r
    if n=='const': return dict(c=val(s))
    t=n.type
    if t=='TEX_IMAGE':
        if not usable(n.image): return None
        uv=None; xf=None; v=n.inputs['Vector']; z,s2=src(v,st)
        for _ in range(6):
            if not z or z[0]=='const': break
            q=z[0]
            if q.type=='MAPPING' and q.vector_type in('POINT','TEXTURE') and not any(q.inputs[k].is_linked for k in('Location','Rotation','Scale') if k in q.inputs):
                L,R,S=(val(q.inputs[k]) if k in q.inputs else None for k in('Location','Rotation','Scale'))
                if q.vector_type=='POINT' and L and R and S and (L[:2]!=(0,0) or S[:2]!=(1,1) or R[2]) and not xf: xf=(L[:2],math.degrees(R[2]),S[:2])
                z,s2=src(q.inputs['Vector'],s2); continue
            if q.type=='UVMAP': uv=q.uv_map or None
            elif q.type=='ATTRIBUTE': uv=q.attribute_name or None
            break
        return dict(img=n.image,ch='a' if s.name=='Alpha' else 'rgb',inv=False,uv=uv,xf=xf,wrap=n.extension)
    if t in('VERTEX_COLOR','ATTRIBUTE'):
        k=n.layer_name if t=='VERTEX_COLOR' else n.attribute_name
        return dict(attr=k) if s.name=='Color' and k!='' else (dict(attr=None) if t=='VERTEX_COLOR' and s.name=='Color' else None)
    if t=='RGB': return dict(c=tuple(n.outputs[0].default_value)[:3])
    if t=='VALUE': return dict(c=(n.outputs[0].default_value,)*3)
    if t in('SEPARATE_COLOR','SEPRGB','SEPXYZ'):
        q=tr(n.inputs[0],st,d+1)
        if q: q=dict(q); q['ch']='rgb'[max(0,list(n.outputs).index(s))] if q.get('ch','rgb')=='rgb' else q['ch']
        return q
    if t=='INVERT':
        q=tr(n.inputs['Color'],st,d+1)
        if q:
            q=dict(q); f=val(n.inputs['Fac'] if 'Fac' in n.inputs else n.inputs[0],1)[0]
            if f>.5:
                if 'img' in q: q['inv']=not q['inv']
                elif 'c' in q: q['c']=tuple(1-x for x in q['c'])
        return q
    if t=='MATH' and n.operation=='SUBTRACT' and not n.inputs[0].is_linked and abs(n.inputs[0].default_value-1)<.01:
        q=tr(n.inputs[1],st,d+1)
        if q and 'img' in q: q=dict(q); q['inv']=not q['inv']
        return q
    if t=='MATH' and n.operation=='MULTIPLY' and n.inputs[0].is_linked!=n.inputs[1].is_linked:
        i,j=(0,1) if n.inputs[0].is_linked else (1,0); return times(tr(n.inputs[i],st,d+1),val(n.inputs[j]))
    if t=='MATH' and n.operation in('LESS_THAN','GREATER_THAN') and n.inputs[0].is_linked and not n.inputs[1].is_linked:      # cut-out: alpha below a limit
        q=tr(n.inputs[0],st,d+1)
        if q and 'img' in q: q=dict(q,thr=n.inputs[1].default_value); q['inv']=q['inv']!=(n.operation=='LESS_THAN')
        return q
    if t=='VALTORGB':
        q=tr(n.inputs[0],st,d+1); e=n.color_ramp.elements
        if q and 'img' in q:
            if sum(e[0].color[:3])>sum(e[-1].color[:3]): q=dict(q); q['inv']=not q['inv']
            return q
        c=[x.color[:3] for x in e]; return dict(c=tuple(sum(x[i] for x in c)/len(c) for i in range(3)))
    if t in('MIX','MIX_RGB'):
        I=[i for i in n.inputs if i.enabled]; F=next((i for i in I if i.name in('Factor','Fac')),None); A=[i for i in I if i is not F and i.type==('RGBA' if t=='MIX_RGB' or n.data_type=='RGBA' else 'VALUE')][:2]
        if len(A)<2: return None
        g=[tr(i,st,d+1) or (dict(c=val(i)) if not i.is_linked else None) for i in A]; b=getattr(n,'blend_type','MIX'); f=F.default_value if F and not F.is_linked else .5
        f=f if isinstance(f,float) else .5
        if b=='MULTIPLY' and F and not F.is_linked and A[0].is_linked!=A[1].is_linked:
            i=0 if A[0].is_linked else 1; c=val(A[1-i])
            if i==0: return times(g[0],tuple(1-f+f*x for x in c))
            if f>.99: return times(g[1],c)
        o=(0,1) if b!='MIX' or f<=.5 else (1,0)
        if b=='MIX' and F and not F.is_linked and f in(0.,1.): return g[int(f)]
        for k in('img','attr','c'):
            for i in o:
                if g[i] and k in g[i]:
                    if k=='c' and b=='MIX' and F and F.is_linked and g[1-i] and 'c' in g[1-i]: return dict(c=tuple((x+y)/2 for x,y in zip(g[0]['c'],g[1]['c'])))      # a pattern between two colours: their middle
                    return g[i]
        return None
    if t=='BSDF_PRINCIPLED' or t.startswith('TEX_') : return None
    for i in sorted(n.inputs,key=lambda i:0 if i.name in('Color','Image','Vector','Value','A') else 1):
        if i.enabled and i.is_linked:
            q=tr(i,st,d+1)
            if q: return q
    return None
def shaders(sock,st,d=0):
    if d>30: return []
    r,st=src(sock,st)
    if r is None or r[0]=='const': return []
    n=r[0]
    if n.type in('MIX_SHADER','ADD_SHADER'): return [x for i in n.inputs if i.type=='SHADER' for x in shaders(i,st,d+1)]
    return [(n,st)]
def clear(sock,st,d=0):
    """how much of a mixed shader is plain see-through, 0..1; None when it depends on something that cannot be read"""
    r,st=src(sock,st)
    if r is None or r[0]=='const' or d>8: return 0.
    n=r[0]
    if n.type=='BSDF_TRANSPARENT': return 1.
    if n.type!='MIX_SHADER': return 0.
    a,b=clear(n.inputs[1],st,d+1),clear(n.inputs[2],st,d+1)
    if a is None or b is None: return None
    if a==b: return a
    f,s2=src(n.inputs[0],st) or (None,None)
    if f is None or f[0]=='const': w=val(n.inputs[0] if f is None else f[1],1)[0]
    elif f[0].type in('FRESNEL','LAYER_WEIGHT'): w=.1
    else: return None
    return a*(1-w)+b*w
def get(n,st,names):
    for k in names:
        i=n.inputs.get(k)
        if i is None: continue
        q=tr(i,st)
        if q: return q
        if not i.is_linked and hasattr(i,'default_value'): return dict(c=val(i))
    return None
def read(m):
    o=dict(color=dict(c=tuple(m.diffuse_color)[:3]),rough=dict(c=(m.roughness,)*3),metal=dict(c=(m.metallic,)*3))
    if not m.node_tree or not getattr(m,'use_nodes',True): return o
    N=m.node_tree.nodes; out=next((x for x in N if x.type=='OUTPUT_MATERIAL' and x.is_active_output),None)
    S=shaders(out.inputs['Surface'],[]) if out else []
    if not S: S=[(x,[]) for x in N if x.type=='BSDF_PRINCIPLED'][:1]
    P=[x for x in S if x[0].type not in('BSDF_TRANSPARENT','EMISSION','HOLDOUT')] or [x for x in S if x[0].type=='EMISSION']
    if not P: return dict(o,opacity=dict(c=(.0,)*3)) if S and S[0][0].type=='BSDF_TRANSPARENT' else o
    def score(x):
        c=get(x[0],x[1],('Base Color','Color')); return (bool(c and 'img' in c),x[0].type=='BSDF_PRINCIPLED')
    n,st=max(P,key=score); t=n.type
    q=get(n,st,('Base Color','Color'))
    if t=='EMISSION':
        if q: o['emis']=q; o['color']=dict(c=(0,0,0)) if 'c' in q else q
        return o
    if q: o['color']=q
    elif n.inputs.get('Base Color') and n.inputs['Base Color'].is_linked: z=val(n.inputs['Base Color']); o['color']=dict(c=z if max(z)>.02 else (.5,)*3); o['lost']=1
    for k,a in(('rough',('Roughness',)),('metal',('Metallic',))):
        z=get(n,st,a); o[k]=z if z else dict(c=(.5 if k=='rough' else 0.,)*3)
    if t in('BSDF_GLOSSY','BSDF_ANISOTROPIC','BSDF_METALLIC'): o['metal']=dict(c=(1.,)*3)
    if t=='BSDF_DIFFUSE': o['rough']=dict(c=(.9,)*3)
    if t in('BSDF_GLASS','BSDF_REFRACTION'): o['opacity']=dict(c=(.2,)*3)
    if t=='BSDF_PRINCIPLED':
        a=tr(n.inputs['Alpha'],st) or (dict(c=val(n.inputs['Alpha'])) if not n.inputs['Alpha'].is_linked else None)
        tw=n.inputs['Transmission Weight']; w=0 if tw.is_linked else tw.default_value
        # old formats arrive as fully 'transmissive' though the surface is solid: a picture on it and no glassy name means solid
        if w>.95 and 'img' in o['color'] and not re.search(r'glass|window|lens|water|crystal|liquid|\bice\b|bottle',m.name,re.I): w=0; o['solid']=1
        if w>.05: o['trans']=w
        cw=n.inputs['Coat Weight']; o['coat']=0 if cw.is_linked else cw.default_value; cr=n.inputs['Coat Roughness']; o['coatr']=.03 if cr.is_linked else cr.default_value
        if a and ('img' in a or a.get('c',(1,))[0]<.999): o['opacity']=a
        elif w>.05: o['opacity']=dict(c=(1-.8*w,)*3); o['fake']=1
        o['ior']=n.inputs['IOR'].default_value
        if o['ior']>=100:      # how Blender reads glTF specular/glossiness: the tint is the reflection colour, roughness is the glossiness turned round
            z=tr(n.inputs['Specular Tint'],st) if n.inputs['Specular Tint'].is_linked else dict(c=val(n.inputs['Specular Tint']))
            o['spec']=z or dict(c=(.04,)*3); q=o['rough']
            if q.get('ch')=='a' and 'img' in q: o['rough']=dict(q,inv=not q['inv'])
        e=tr(n.inputs['Emission Color'],st); es=n.inputs['Emission Strength']; g=1 if es.is_linked else es.default_value; ei=tr(es,st) if es.is_linked else None
        if g>0:
            e=(e if e and 'img' in e else None) or (ei if ei and 'img' in ei else None) or e or dict(c=val(n.inputs['Emission Color']))
            if ei and 'c' in ei: g=ei['c'][0]
            if g>0 and ('img' in e or 'attr' in e or any(e.get('c',(0,)))): o['emis']=dict(e,c=tuple(min(x*g,10) for x in e['c'])) if 'c' in e else dict(e,gain=min(g,10))
    elif any(x[0].type=='BSDF_TRANSPARENT' for x in S) and out:
        r,s2=src(out.inputs['Surface'],[])
        if r and r[0]!='const' and r[0].type=='MIX_SHADER':
            a=tr(r[0].inputs[0],s2)
            if a and 'img' in a: 
                f=shaders(r[0].inputs[1],s2); a=dict(a)
                if not(f and f[0][0].type=='BSDF_TRANSPARENT'): a['inv']=not a['inv']
                o['opacity']=a
    if 'emis' not in o:      # glow that is mixed in
        for y,s3 in S:
            if y.type=='EMISSION':
                e=get(y,s3,('Color',)); g=y.inputs['Strength']; g=1 if g.is_linked else g.default_value
                if e and g>0: o['emis']=dict(e,c=tuple(min(x*g,10) for x in e['c'])) if 'c' in e else dict(e,gain=min(g,10))
                # a picture decides where it glows: that picture, tinted, is the glow
                if e and g>0 and 'c' in e:
                    for l in y.outputs[0].links:
                        p=l.to_node
                        if p.type!='MIX_SHADER' or not p.inputs[0].is_linked: continue
                        w=tr(p.inputs[0],s3)
                        if w and 'img' in w: o['emis']=dict(w,k=tuple(x*w.get('gain',1) for x in e['c']),gain=min(g,10),inv=bool(w.get('inv'))!=(l.to_socket==p.inputs[1]))
                break
    if 'opacity' not in o and out:
        w=clear(out.inputs['Surface'],[])
        if w and w>.05: o['opacity']=dict(c=(1-w,)*3)
    z=n.inputs.get('Normal'); r,s2=src(z,st) if z else (None,st); k=0
    while r and r[0]!='const' and k<8:
        x=r[0]; k+=1
        if x.type=='NORMAL_MAP':
            c=tr(x.inputs['Color'],s2)
            if c and 'img' in c:
                w,_=src(x.inputs['Color'],s2); fl=False; h=0
                while w and w[0]!='const' and h<8:
                    y=w[0]; h+=1
                    if y.type=='CURVE_RGB':
                        p=y.mapping.curves[1].points; fl=p[0].location[1]>p[len(p)-1].location[1]; break
                    i=next((i for i in y.inputs if i.is_linked),None)
                    if y.type=='TEX_IMAGE' or i is None: break
                    if y.type=='INVERT': fl=True; break
                    w,_=src(i,s2)
                g=x.inputs['Strength']; o['normal']=dict(c,inv=False,ch='rgb',flip=fl or bool(re.search(r'(?i)direct.?x|(?<![a-z])dx(?![a-z])',os.path.basename(c['img'].filepath.replace('\\','/')) or c['img'].name)),g=1 if g.is_linked else g.default_value)
            break
        if x.type=='BUMP' and x.inputs['Normal'].is_linked: r,s2=src(x.inputs['Normal'],s2); continue
        break
    return o
def snap(im,A,used):
    """file for this image inside the asset, unpacking packed ones"""
    T=os.path.join(A,FN['textures']); p=bpy.path.abspath(im.filepath,library=im.library) if im.filepath else ''
    if im.source=='TILED':
        if os.path.dirname(p): return os.path.normpath(p)
        return None
    if not (im.packed_file or len(im.packed_files)): return os.path.normpath(p)
    if p and os.path.isfile(p) and os.path.normpath(p).lower().startswith(A.lower()+os.sep): return os.path.normpath(p)
    data=(im.packed_file or im.packed_files[0].packed_file).data; h=hashlib.md5(data).hexdigest()
    if h in used: return used[h]
    for d,_,fs in os.walk(T):
        for f in fs:
            q=os.path.join(d,f)
            if os.path.getsize(q)==len(data) and hashlib.md5(open(q,'rb').read()).hexdigest()==h: used[h]=q; return q
    e={b'\x89PNG':'.png',b'\xff\xd8\xff':'.jpg',b'BM':'.bmp',b'RIFF':'.webp',b'II*\0':'.tif',b'MM\0*':'.tif',b'v/1\x01':'.exr',b'#?RA':'.hdr'}
    x=next((v for k,v in e.items() if data[:len(k)]==k),None) or os.path.splitext(p)[1].lower() or '.tga'
    b=re.sub(r'[^\w\-. ]','_',os.path.splitext(re.split(r'[\\/]',p)[-1] or im.name)[0]).strip(' .') or 'texture'; i=0
    while True:
        q=os.path.join(T,b+('_%d'%i if i else '')+x)
        if not os.path.exists(q): break
        i+=1
    os.makedirs(T,exist_ok=True); open(q,'wb').write(data); used[h]=q; NEWTEX.append(q[len(B):]); return q
def pname(f,A,ch):
    T=os.path.join(A,FN['textures'])+os.sep; rel=f[len(T):] if f.lower().startswith(T.lower()) else os.path.basename(f); st,e=os.path.splitext(rel); d=os.path.dirname(f); b=os.path.splitext(os.path.basename(f))[0].lower()
    if os.path.isdir(d) and sum(os.path.splitext(x)[0].lower()==b and os.path.splitext(x)[1].lower() in('.png','.jpg','.jpeg','.tga','.tif','.tiff','.bmp','.webp','.exr','.hdr') for x in os.listdir(d))>1: st+='_'+e[1:].lower()
    return os.path.join(T,'preview',re.sub(r'[\\/]','_',st)+('_alpha' if ch=='a' else '')+'.jpg')
def preview(f,A,ch):
    o=pname(f,A,ch)
    if '<UDIM>' in f:
        for u in range(1001,1100):
            if os.path.isfile(f.replace('<UDIM>',str(u))): PREV[o.replace('<UDIM>',str(u))]=[f.replace('<UDIM>',str(u)),ch]
    else: PREV[o]=[f,ch]
    return o
def vid(s): return Tf.MakeValidIdentifier(re.sub(r'[^A-Za-z0-9_]','_',s))
EXTRA=json.loads(os.environ.get('IMPORT_EXTRA','{}'))   # {asset: {drop: [objects to leave out], flat: 1 = no parents, outline: [materials], alpha: [materials whose colour picture holds the opacity]}}
def outlines(dg,names,R):
    """materials of cartoon outline shells: a plain dark copy around the model with its faces turned inward, which only works where the near side is hidden"""
    C={}
    for q in dg.object_instances:
        o=q.object
        if o.type!='MESH' or not q.show_self or not len(o.data.polygons): continue
        me=o.data; M=np.array(q.matrix_world); v=np.empty(len(me.vertices)*3,np.float32); me.vertices.foreach_get('co',v); v=v.reshape(-1,3)@M[:3,:3].T+M[:3,3]
        me.calc_loop_triangles(); t=np.empty(len(me.loop_triangles)*3,np.int32); me.loop_triangles.foreach_get('vertices',t); t=t.reshape(-1,3); x=np.empty(len(t),np.int32); me.loop_triangles.foreach_get('material_index',x); sg=-1 if np.linalg.det(M[:3,:3])<0 else 1
        for i in np.unique(x):
            s=o.material_slots[i].material if i<len(o.material_slots) else None; k=names.get(s.original) if s else None; a,b,c=(v[t[x==i][:,j]] for j in range(3)); m=a.mean(0)
            C.setdefault(k,[]).append((float(np.einsum('ij,ij->i',a-m,np.cross(b-m,c-m)).sum()/6*sg),np.minimum(np.minimum(a,b),c).min(0),np.maximum(np.maximum(a,b),c).max(0),bool(re.search(r'(?i)out.?line',o.name))))
    out=[]
    for k,X in C.items():
        if k is None or k not in R: continue
        r=R[k]; plain=all('c' in r.get(z,{'c':(0,)}) for z in('color','emis')); dark=plain and max(max(r.get(z,{'c':(0,)})['c']) for z in('color','emis'))<.1; vn=-sum(x[0] for x in X if x[0]<0); vp=sum(x[0] for x in X if x[0]>0); O=[y for z,Y in C.items() if z!=k for y in Y]
        if vn<=2*vp or not O: continue
        lo,hi=np.min([x[1] for x in X],0),np.max([x[2] for x in X],0); l2,h2=np.min([x[1] for x in O],0),np.max([x[2] for x in O],0); d=np.linalg.norm(hi-lo)
        named=bool(re.search(r'(?i)out.?line',k)) or all(x[3] for x in X)
        if named or (dark and np.abs(lo-l2).max()<.06*d and np.abs(hi-h2).max()<.06*d): out.append(k)
    return out
SCALE=json.loads(os.environ.get('IMPORT_SCALE','{}'))   # now = measured size, new = wanted size (metres, largest side)
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import bakeg
def factor(a,main):
    """scale for a model: the main one gets exactly the wanted size, others in the same asset the same factor"""
    def f(now):
        if not SCALE or abs(SCALE['new']/SCALE['now']-1)<.002: return 1.
        return SCALE['new']/now if main else SCALE['new']/SCALE['now']
    return f
def layer(path,rp,sub,note):
    st=Usd.Stage.CreateNew(path); root=st.DefinePrim(rp); st.SetDefaultPrim(root); UsdGeom.SetStageUpAxis(st,'Y'); UsdGeom.SetStageMetersPerUnit(st,1); st.DefinePrim(rp+'/mtl','Scope'); st.DefinePrim(rp+'/mtl/'+sub,'Scope'); st.SetMetadata('comment',note); return st
def bind(st,binds,rp,sub,purposes):
    for p,name in binds:
        o=st.OverridePrim(p); UsdShade.MaterialBindingAPI.Apply(o)
        for x in purposes: o.CreateRelationship('material:binding'+x,False).SetTargets([rp+'/mtl/'+sub+'/'+name])
def usdps(path,mats,A,rp,nm,binds):
    """light materials: UsdPreviewSurface with the small textures"""
    st=layer(path,rp,'usdps','Preview materials for '+nm+' (UsdPreviewSurface, 512 px textures)')
    for name in sorted(mats): mats[name]['path']=UsdShade.Material.Define(st,rp+'/mtl/usdps/'+name).GetPath()
    n=author(st,mats,A,path,rp); bind(st,binds,rp,'usdps',('',':preview')); st.GetRootLayer().Save(); return n
def author(stage,mats,A,out,rp):
    used={}; n=0; od=os.path.dirname(out)
    for name,o in mats.items():
        mp=UsdShade.Material(stage.GetPrimAtPath(o['path']))
        for c in list(mp.GetPrim().GetChildren()): stage.RemovePrim(c.GetPath())
        for pr in list(mp.GetPrim().GetProperties()):
            if pr.GetName().startswith('outputs:'): mp.GetPrim().RemoveProperty(pr.GetName())
        P=mp.GetPath(); pb=UsdShade.Shader.Define(stage,P.AppendChild('preview_surface')); pb.CreateIdAttr('UsdPreviewSurface')
        mp.CreateSurfaceOutput().ConnectToSource(pb.CreateOutput('surface',Sdf.ValueTypeNames.Token)); rd={}
        def reader(uv,xf):
            k=(uv,xf)
            if k not in rd:
                i=len(rd); r=UsdShade.Shader.Define(stage,P.AppendChild('preview_uv'+(str(i) if i else ''))); r.CreateIdAttr('UsdPrimvarReader_float2'); r.CreateInput('varname',Sdf.ValueTypeNames.String).Set(uv); op=r.CreateOutput('result',Sdf.ValueTypeNames.Float2)
                if xf:
                    t=UsdShade.Shader.Define(stage,P.AppendChild('preview_transform'+(str(i) if i else ''))); t.CreateIdAttr('UsdTransform2d'); t.CreateInput('in',Sdf.ValueTypeNames.Float2).ConnectToSource(op)
                    t.CreateInput('translation',Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(*xf[0])); t.CreateInput('rotation',Sdf.ValueTypeNames.Float).Set(xf[1]); t.CreateInput('scale',Sdf.ValueTypeNames.Float2).Set(Gf.Vec2f(*xf[2])); op=t.CreateOutput('result',Sdf.ValueTypeNames.Float2)
                rd[k]=op
            return rd[k]
        ts={}
        def tex(q,data,nm):
            f=snap(q['img'],A,used)
            if not f: return None
            f=preview(f,A,'a' if q.get('ch')=='a' and data else 'rgb')
            uv=q.get('uv'); uv=vid(uv) if uv and uv not in ACT else 'st'
            nrmap=nm=='normal'; k=(f,data,nrmap,q.get('gain'),q.get('k'),q.get('inv'),q.get('flip'),uv,q.get('xf'))      # one reader per picture and use
            if k not in ts:
                s=UsdShade.Shader.Define(stage,P.AppendChild('preview_'+nm)); s.CreateIdAttr('UsdUVTexture')
                try: rel=os.path.relpath(f,od).replace('\\','/')
                except ValueError: return None
                s.CreateInput('file',Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(rel)); s.CreateInput('st',Sdf.ValueTypeNames.Float2).ConnectToSource(reader(uv,q.get('xf')))
                s.CreateInput('sourceColorSpace',Sdf.ValueTypeNames.Token).Set('raw' if data else 'sRGB' if q['img'].colorspace_settings.name=='sRGB' or nm in('color','emission') else 'raw'); w={'REPEAT':'repeat','EXTEND':'clamp','CLIP':'black','MIRROR':'mirror'}.get(q.get('wrap'),'repeat')
                s.CreateInput('wrapS',Sdf.ValueTypeNames.Token).Set(w); s.CreateInput('wrapT',Sdf.ValueTypeNames.Token).Set(w)
                if nrmap:
                    y=-1 if q.get('flip') else 1; s.CreateInput('scale',Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(2,2*y,2,1)); s.CreateInput('bias',Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(-1,-y,-1,0))
                elif q.get('gain',1)!=1 or q.get('k') or q.get('inv'):
                    z=[x*q.get('gain',1) for x in q.get('k',(1,1,1))]; v=-1 if q.get('inv') else 1; s.CreateInput('scale',Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(z[0]*v,z[1]*v,z[2]*v,v))
                    if v<0: s.CreateInput('bias',Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(z[0],z[1],z[2],1))
                ts[k]=s
            return ts[k]
        def put(key,inp,vt,nm,data):
            q=o['r'].get(key); nonlocal n
            if not q: return
            rgb=vt==Sdf.ValueTypeNames.Color3f or vt==Sdf.ValueTypeNames.Normal3f; i=pb.CreateInput(inp,vt)
            if 'img' in q:
                s=tex(q,data,nm)
                if s:
                    if rgb: i.ConnectToSource(s.CreateOutput('rgb',Sdf.ValueTypeNames.Float3))
                    else: c=q['ch'] if q['ch'] not in('rgb','a') else 'r'; i.ConnectToSource(s.CreateOutput(c,Sdf.ValueTypeNames.Float))
                    n+=1; return
                q=dict(c=(.5,)*3)
            if 'attr' in q:
                if rgb:
                    r=UsdShade.Shader.Define(stage,P.AppendChild('preview_'+nm+'_attribute')); r.CreateIdAttr('UsdPrimvarReader_float3'); r.CreateInput('varname',Sdf.ValueTypeNames.String).Set(vid(q['attr']) if q['attr'] else CA[0]); r.CreateInput('fallback',Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(.5)); i.ConnectToSource(r.CreateOutput('result',Sdf.ValueTypeNames.Float3)); return
                q=dict(c=(.5,)*3)
            if q.get('c'): i.Set(Gf.Vec3f(*[max(0,x) for x in q['c']]) if rgb else float(q['c'][0]))
        V=Sdf.ValueTypeNames
        put('color','diffuseColor',V.Color3f,'color',False); put('rough','roughness',V.Float,'roughness',True); put('metal','metallic',V.Float,'metallic',True)
        put('opacity','opacity',V.Float,'opacity',True); put('emis','emissiveColor',V.Color3f,'emission',False)
        if 'img' in (o['r'].get('opacity') or {}) or (o['r'].get('opacity') or {}).get('c',(1,))[0]==0: pb.CreateInput('opacityMode',V.Token).Set('presence')
        z=(o['r'].get('opacity') or {}).get('thr')
        if z and 'img' in o['r']['opacity']: pb.CreateInput('opacityThreshold',V.Float).Set(float(z))      # cut-outs vanish instead of shining like glass
        if 'spec' in o['r']: pb.CreateInput('useSpecularWorkflow',V.Int).Set(1); put('spec','specularColor',V.Color3f,'specular',False)
        elif 'ior' in o['r']: pb.CreateInput('ior',V.Float).Set(float(o['r']['ior']))
    return n
def mtlx(path,mats,A,rp,nm,binds):
    """full materials: MaterialX standard surface with the full size textures"""
    V=Sdf.ValueTypeNames; used={}; od=os.path.dirname(path); n=0; st=layer(path,rp,'mtlx','Full materials for '+nm+' (MaterialX standard surface, full size textures)')
    for name in sorted(mats):
        r=mats[name]['r']; M=UsdShade.Material.Define(st,rp+'/mtl/mtlx/'+name); P=M.GetPath(); C={}
        def node(i,id_,ty,**kw):
            j=i; z=1
            while st.GetPrimAtPath(P.AppendChild(j)): j=f'{i}_{z}'; z+=1
            s=UsdShade.Shader.Define(st,P.AppendChild(j)); s.CreateIdAttr(id_)
            for k,(t,v) in kw.items():
                x=s.CreateInput(k.rstrip('_'),t); x.ConnectToSource(v) if isinstance(v,UsdShade.Output) else x.Set(v)
            return s.CreateOutput('out',ty)
        def uv(q):
            u=q.get('uv'); u=vid(u) if u and u not in ACT else 'st'; k=('uv',u,q.get('xf'))
            if k not in C:
                o=C.get(('uv',u,None)) or node('uv' if u=='st' else 'uv_'+u,'ND_geompropvalue_vector2',V.Float2,geomprop=(V.String,u)); C[('uv',u,None)]=o
                if q.get('xf'):
                    L,R,S=q['xf']; o=node('uv_scale','ND_multiply_vector2',V.Float2,in1=(V.Float2,o),in2=(V.Float2,Gf.Vec2f(*S)))
                    if abs(R)>1e-4: o=node('uv_rotate','ND_rotate2d_vector2',V.Float2,in_=(V.Float2,o),amount=(V.Float,-R))
                    if any(L): o=node('uv_offset','ND_add_vector2',V.Float2,in1=(V.Float2,o),in2=(V.Float2,Gf.Vec2f(*L)))
                C[k]=o
            return C[k]
        def image(q,nm_,kind,data):
            f=snap(q['img'],A,used)
            if not f: return None
            k=(f,kind,data,q.get('uv'),q.get('xf'))
            if k not in C:
                try: rel=os.path.relpath(f,od).replace('\\','/')
                except ValueError: return None
                T={'color3':V.Color3f,'color4':V.Color4f,'float':V.Float,'vector3':V.Float3}[kind]; w={'REPEAT':'periodic','EXTEND':'clamp','CLIP':'constant','MIRROR':'mirror'}.get(q.get('wrap'),'periodic')
                o=node(nm_+'_texture','ND_image_'+kind,T,file=(V.Asset,Sdf.AssetPath(rel)),texcoord=(V.Float2,uv(q)),uaddressmode=(V.String,w),vaddressmode=(V.String,w))
                cs='raw' if data else ('lin_rec709' if f.lower().endswith(('.exr','.hdr')) else 'srgb_texture'); o.GetPrim().GetAttribute('inputs:file').SetColorSpace(cs); C[k]=o
            return C[k]
        def fl(q,nm_):
            c=q.get('ch','rgb')
            if c=='rgb': o=image(q,nm_,'float',True)
            else:
                k='color4' if c=='a' else 'color3'; o=image(q,nm_,k,True)
                if o: o=node(nm_+'_channel','ND_extract_'+k,V.Float,in_=(V.Color4f if c=='a' else V.Color3f,o),index=(V.Int,'rgba'.index(c)))
            if o and q.get('inv'): o=node(nm_+'_invert','ND_invert_float',V.Float,in_=(V.Float,o))
            if o and q.get('k'): o=node(nm_+'_factor','ND_multiply_float',V.Float,in1=(V.Float,o),in2=(V.Float,float(q['k'][0])))
            return o
        S=UsdShade.Shader.Define(st,P.AppendChild('standard_surface')); S.CreateIdAttr('ND_standard_surface_surfaceshader'); M.CreateSurfaceOutput('mtlx').ConnectToSource(S.CreateOutput('out',V.Token))
        def setc(inp,q,nm_):
            nonlocal n
            if not q: return False
            i=S.CreateInput(inp,V.Color3f)
            if 'img' in q:
                o=image(q,nm_,'color3',False)
                if o:
                    if q.get('inv'): o=node(nm_+'_invert','ND_invert_color3',V.Color3f,in_=(V.Color3f,o))
                    if q.get('k'): o=node(nm_+'_factor','ND_multiply_color3',V.Color3f,in1=(V.Color3f,o),in2=(V.Color3f,Gf.Vec3f(*q['k'])))
                    i.ConnectToSource(o); n+=1; return True
                i.Set(Gf.Vec3f(.5)); return True
            if 'attr' in q: i.ConnectToSource(node(nm_+'_attribute','ND_geompropvalue_color3',V.Color3f,geomprop=(V.String,vid(q['attr']) if q['attr'] else CA[0]),default=(V.Color3f,Gf.Vec3f(.5)))); return True
            i.Set(Gf.Vec3f(*[max(0,x) for x in q['c']])); return True
        def setf(inp,q,nm_,dv):
            nonlocal n
            i=S.CreateInput(inp,V.Float); o=fl(q,nm_) if q and 'img' in q else None
            if o: i.ConnectToSource(o); n+=1
            else: i.Set(float(q['c'][0]) if q and q.get('c') else dv)
        S.CreateInput('base',V.Float).Set(1.); setc('base_color',r['color'],'color'); setf('specular_roughness',r.get('rough'),'roughness',.5); setf('metalness',r.get('metal'),'metalness',0.)
        S.CreateInput('specular_IOR',V.Float).Set(float(max(1.,r.get('ior',1.5))))
        if r.get('spec'): setc('specular_color',r['spec'],'specular')
        if r.get('coat',0)>0: S.CreateInput('coat',V.Float).Set(float(r['coat'])); S.CreateInput('coat_roughness',V.Float).Set(float(r['coatr']))
        if r.get('trans'):
            S.CreateInput('transmission',V.Float).Set(float(r['trans'])); setc('transmission_color',r['color'],'color')
        q=r.get('opacity')
        if q and not r.get('fake'):
            i=S.CreateInput('opacity',V.Color3f); o=fl(q,'opacity') if 'img' in q else None
            if o: i.ConnectToSource(node('opacity_color','ND_convert_float_color3',V.Color3f,in_=(V.Float,o))); n+=1
            elif q.get('c'): i.Set(Gf.Vec3f(float(q['c'][0])))
        q=r.get('emis')
        if q: setc('emission_color',q,'emission'); S.CreateInput('emission',V.Float).Set(float(q.get('gain',1)))
        q=r.get('normal')
        if q:
            o=image(q,'normal','vector3',True)
            if o:
                if q.get('flip'): o=node('normal_flip','ND_multiply_vector3',V.Float3,in1=(V.Float3,o),in2=(V.Float3,Gf.Vec3f(1,-1,1))); o=node('normal_offset','ND_add_vector3',V.Float3,in1=(V.Float3,o),in2=(V.Float3,Gf.Vec3f(0,1,0)))
                S.CreateInput('normal',V.Float3).ConnectToSource(node('normal_map','ND_normalmap_float',V.Float3,in_=(V.Float3,o),scale=(V.Float,float(q.get('g',1))))); n+=1
    bind(st,binds,rp,'mtlx',('',))
    st.GetRootLayer().Save(); return n
def compose(path,rp,nm,A,ext):
    L=Sdf.Layer.CreateNew(path); st=Usd.Stage.Open(L); p=UsdGeom.Xform.Define(st,rp).GetPrim(); st.SetDefaultPrim(p); UsdGeom.SetStageUpAxis(st,'Y'); UsdGeom.SetStageMetersPerUnit(st,1); m=Usd.ModelAPI(p)
    m.SetKind('component'); m.SetAssetName(nm); m.SetAssetIdentifier(Sdf.AssetPath('./'+nm+'.usda')); p.GetPayloads().AddPayload('./'+FN['geometry']+'/'+nm+'.usd'); p.GetReferences().SetReferences([Sdf.Reference('./'+FN['material']+'/'+nm+'_mtlx.usda'),Sdf.Reference('./'+FN['material']+'/'+nm+'_usdps.usda')])
    UsdGeom.ModelAPI.Apply(p).SetExtentsHint(Vt.Vec3fArray([Gf.Vec3f(*ext[0]),Gf.Vec3f(*ext[1])]))
    if os.path.isfile(os.path.join(A,'thumbnail.jpg')):
        try:
            from pxr import UsdMedia; UsdMedia.AssetPreviewsAPI.Apply(p).SetDefaultThumbnails(UsdMedia.AssetPreviewsAPI.Thumbnails(defaultImage=Sdf.AssetPath('./thumbnail.jpg')))
        except Exception as x: print('PV',x)
    L.Save()
def convert(a,f,out):
    global NEWTEX,ACT,CA,PREV
    PREV={}
    NEWTEX=[]; t0=time.time(); load(f); A=B+a; sc=bpy.context.scene; vl=bpy.context.view_layer; nm=os.path.splitext(os.path.basename(out))[0]
    if bpy.context.object and bpy.context.object.mode!='OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
    X=EXTRA.get(a.replace('\\','/'),{})
    if X.get('flat'):
        dg=bpy.context.evaluated_depsgraph_get(); W={o:o.evaluated_get(dg).matrix_world.copy() for o in vl.objects}
        for o in W:
            if o.library: continue
            o.animation_data_clear()
            for c in list(o.constraints): o.constraints.remove(c)
            o.parent=None
        for o,m in W.items():
            if not o.library: o.matrix_world=m
        vl.update()
    for o in bpy.data.objects:
        if o.name in X.get('drop',[]) or vid(o.name) in X.get('drop',[]): o.hide_render=True
    for o in bpy.data.objects:       # studio floors, light domes, rig shapes: names given by the importer, * allowed
        if any(__import__('fnmatch').fnmatchcase(o.name,p) for p in json.loads(os.environ.get('IMPORT_DROP','[]'))): o.hide_render=True
    # what renders is what gets exported
    def lc(l):
        l.hide_viewport=False
        for c in l.children: lc(c)
    lc(vl.layer_collection)
    for c in bpy.data.collections:
        if not c.library: c.hide_viewport=c.hide_render
    for o in bpy.data.objects:
        try:
            o.hide_viewport=o.hide_render
            if o.name in vl.objects: o.hide_set(False)
        except Exception: pass
        if o.library: continue
        for m in o.modifiers:
            try: m.show_viewport=m.show_render
            except Exception: pass
            if m.type=='PARTICLE_SYSTEM' and m.particle_system and m.particle_system.settings.type=='HAIR' and m.particle_system.settings.render_type=='PATH': m.show_viewport=False
    sub=[]
    for o in sc.objects:
        if o.type=='MESH' and not o.library and o.modifiers and o.modifiers[-1].type=='SUBSURF' and o.modifiers[-1].show_viewport and o.modifiers[-1].subdivision_type=='CATMULL_CLARK': sub.append(o.name); o.modifiers[-1].show_viewport=False
    vl.update(); dg=bpy.context.evaluated_depsgraph_get()
    # curves, text and surfaces become meshes
    cv=0
    for o in list(vl.objects):
        if o.type in('CURVE','SURFACE','FONT','META') and not o.hide_viewport and o.visible_get():
            try: me=bpy.data.meshes.new_from_object(o.evaluated_get(dg),preserve_all_data_layers=True,depsgraph=dg)
            except Exception: continue
            if not len(me.polygons): bpy.data.meshes.remove(me); continue
            n=bpy.data.objects.new(o.name+'_mesh',me); sc.collection.objects.link(n); n.matrix_world=o.matrix_world.copy(); cv+=1
    for o in list(vl.objects):
        if o.type in('CURVE','SURFACE','FONT','META'):
            try: o.hide_viewport=True
            except Exception: pass
    vl.update(); dg=bpy.context.evaluated_depsgraph_get(); po=0; lo=np.full(3,np.inf); hi=-lo; ACT=set(); CA=['displayColor']; used=set(); inst=0
    for q in dg.object_instances:
        o=q.object
        if o.type!='MESH' or not len(o.data.polygons): continue
        if not q.show_self: continue
        inst+=q.is_instance; po+=len(o.data.polygons); M=np.array(q.matrix_world); v=np.empty(len(o.data.vertices)*3,np.float32); o.data.vertices.foreach_get('co',v); v=v.reshape(-1,3)
        w=v@M[:3,:3].T+M[:3,3]; w=w[np.isfinite(w).all(1)]
        if len(w): lo=np.minimum(lo,w.min(0)); hi=np.maximum(hi,w.max(0))
        for s in o.material_slots:
            if s.material: used.add(s.material.original)
        for s in o.data.materials:      # given by geometry nodes
            if s: used.add(s.original)
        for u in o.data.uv_layers:
            if u.active_render: ACT.add(u.name)
        if o.data.color_attributes and o.data.color_attributes.active_color: CA=[vid(o.data.color_attributes.active_color.name)]
    if not po: raise RuntimeError('no visible geometry')
    other={u.name for o in bpy.data.objects if o.type=='MESH' for u in o.data.uv_layers if not u.active_render}; ACT-=other
    # materials: remember, then swap for empty uniquely named ones
    names={}; seen=set(); k=0
    for m in used:
        i=vid(m.name); j=i; z=1
        while j.lower() in seen: j=f'{i}_{z}'; z+=1
        seen.add(j.lower()); names[m]=j
    R={names[m]:read(m) for m in used}
    if sum(1 for r in R.values() if r.get('solid') or (r.get('fake') and r.get('trans',0)>.95))>max(1,len(R)*.5):      # nearly everything 'transmissive': a leftover of the old format, not glass
        for z,r in R.items():
            if r.get('fake') and not re.search(r'glass|window|lens|water|crystal|liquid|bottle',z,re.I): r.pop('opacity',None); r.pop('fake'); r.pop('trans',None)
    for z in X.get('alpha',[]):
        if 'img' in R.get(z,{}).get('color',{}) and 'opacity' not in R[z]: R[z]['opacity']=dict(R[z]['color'],ch='a')
    OL=[j for j in names.values() if j in X.get('outline',[])] or outlines(bpy.context.evaluated_depsgraph_get(),names,R)
    for j in OL: R[j]['opacity']=dict(c=(0.,)*3); R[j].pop('fake',None)
    for m in used:
        try: m.name='tmp_%d'%k
        except Exception: pass
        k+=1
    lost=[j for j,r in R.items() if r.get('lost')]
    for m in used:
        if m.library: m.make_local()
    for m in bpy.data.materials:      # an unused material must not hold on to a name that is needed
        if m not in used and not m.library: m.name='unused_%d'%k; k+=1
    for m in used: m.name=names[m]
    assert all(m.name==names[m] for m in used),'material names'
    for m in used:
        if m.node_tree: m.node_tree.nodes.clear(); m.node_tree.nodes.new('ShaderNodeOutputMaterial'); 
    # the exporter binds slot 0 when a mesh uses one material only: put the used one there
    wrong=0
    for o in vl.objects:
        if o.type!='MESH' or len(o.material_slots)<2 or not len(o.data.polygons): continue
        ix=np.empty(len(o.data.polygons),np.int32); o.data.polygons.foreach_get('material_index',ix); ix=np.unique(np.clip(ix,0,len(o.material_slots)-1))
        if len(ix)==1 and ix[0]:
            try: o.material_slots[0].material=o.material_slots[int(ix[0])].material; wrong+=1
            except Exception: pass
    for n in sub: bpy.data.objects[n].modifiers[-1].show_viewport=True
    vl.update(); tmp=os.path.join(os.path.dirname(os.path.abspath(LIST)),'utmp','%d.usdc'%os.getpid()); os.makedirs(os.path.dirname(out),exist_ok=True); rp='/'+vid(nm)
    KW=dict(selected_objects_only=False,export_animation=False,export_hair=False,export_uvmaps=True,rename_uvmaps=True,export_mesh_colors=True,export_normals=True,export_materials=True,export_subdivision='BEST_MATCH',export_armatures=False,export_shapekeys=False,use_instancing=False,evaluation_mode='VIEWPORT',generate_preview_surface=True,generate_materialx_network=False,convert_orientation=True,export_global_forward_selection='NEGATIVE_Z',export_global_up_selection='Y',export_textures_mode='KEEP',relative_paths=True,root_prim_path=rp+'/geo',export_custom_properties=False,author_blender_name=False,convert_world_material=False,allow_unicode=False,export_meshes=True,export_lights=False,export_cameras=False,export_curves=False,export_points=False,export_volumes=False,triangulate_meshes=False,merge_parent_xform=False,convert_scene_units='METERS')
    ok=set(bpy.ops.wm.usd_export.get_rna_type().properties.keys()); bpy.ops.wm.usd_export(filepath=tmp,**{k:v for k,v in KW.items() if k in ok})
    st=Usd.Stage.Open(tmp); mats={}
    for p in st.Traverse():
        if p.IsA(UsdShade.Material) and p.GetName() in R: mats[p.GetName()]=dict(path=p.GetPath(),r=R[p.GetName()])
    top=st.GetPrimAtPath(rp); top.SetTypeName('Xform'); binds=[]; old=[]
    # geometry carries no materials: remember what is assigned where, then strip it
    for p in st.TraverseAll():
        q=p.GetRelationship('material:binding')
        if q and q.GetTargets() and q.GetTargets()[0].name in mats: binds.append((p.GetPath(),q.GetTargets()[0].name))
        if p.GetTypeName()=='Material': old.append(p.GetPath())
    for p in st.TraverseAll():
        for q in list(p.GetAuthoredProperties()):
            if q.GetName().startswith('material:binding'): p.RemoveProperty(q.GetName())
        if p.HasAPI(UsdShade.MaterialBindingAPI): p.RemoveAPI(UsdShade.MaterialBindingAPI)
    if st.GetPrimAtPath(rp+'/geo/_materials'): st.RemovePrim(rp+'/geo/_materials')
    left=[str(x) for x in old if st.GetPrimAtPath(x)]; assert not left,('materials left',left[:3])
    bk=bakeg.bake(st,rp,factor(a,nm==os.path.basename(a)),os.environ.get('IMPORT_GROUND','1')!='0',json.loads(os.environ.get('IMPORT_TURN') or 'null')); ext=(bk['lo'],bk['hi']); dy=bk['dy']
    if os.environ.get('MATERIALS_ONLY'):      # new material files beside the old ones, for checking before they replace them
        D=os.path.join(A,FN['material'],nm)+'_new'; nt=usdps(D+'_usdps.usda',mats,A,rp,nm,binds); nf=mtlx(D+'_mtlx.usda',mats,A,rp,nm,binds); del st; os.remove(tmp)
        return dict(mats=len(R),matsout=len(mats),links=nt,full=nf,outline=OL,newtex=NEWTEX,prev=[[k]+v for k,v in PREV.items()],sec=round(time.time()-t0,1))
    if bk['scale']!=1: st.GetPrimAtPath(rp).SetCustomDataByKey('sourceScale',bk['scale'])
    st.SetDefaultPrim(st.GetPrimAtPath(rp)); Usd.ModelAPI(st.GetDefaultPrim()).SetKind('component'); Usd.ModelAPI(st.GetDefaultPrim()).SetAssetName(nm)
    st.SetMetadata('comment','Converted from '+FN['source']+'/'+os.path.basename(f)); st.GetRootLayer().Export(out,args={'format':'usdc'})
    D=os.path.join(A,FN['material'],nm); os.makedirs(os.path.join(A,FN['material']),exist_ok=True); fx=D+'_mtlx.usda'; fp=D+'_usdps.usda'; fc=os.path.join(A,nm+'.usda')
    for x in(fx,fp,fc,D+'_mtl.usda'):
        if os.path.exists(x): os.remove(x)
    nt=usdps(fp,mats,A,rp,nm,binds); nf=mtlx(fx,mats,A,rp,nm,binds); compose(fc,rp,nm,A,ext); del st
    os.remove(tmp)
    return dict(polys=po,lo=[float(x) for x in lo],hi=[float(x) for x in hi],mats=len(R),matsout=len(mats),links=nt,lost=lost,outline=OL,imgs=sum(1 for r in R.values() if 'img' in r['color']),slot0=wrong,inst=inst,curves=cv,sub=len(sub),newtex=NEWTEX,full=nf,bake=bk,prev=[[k]+v for k,v in PREV.items()],sec=round(time.time()-t0,1))
def main():
    log=os.path.splitext(LIST)[0]+'.jsonl'
    for a,f,out in json.load(open(LIST)):
        open(LIST+'.cur','w').write(out); r=dict(asset=a,src=f,out=out,ok=False)
        try: r.update(convert(a,f,out)); r['ok']=True
        except Exception as x: r['err']=str(x)[:200] or repr(x); r['tb']=traceback.format_exc()[-500:]
        open(log,'a').write(json.dumps(r)+'\n')
main()
