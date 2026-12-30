"""Which materials of a .blend or USD file are more than pictures and values on a surface. The materials made here take one picture for each map, so of those they show only a part.
Loaded by thumb.py, or by itself:  blender -b -P shading.py -- jobs.json      jobs: [file, ...]; answers in jobs.jsonl, one line each"""
import bpy,sys,os,json,re
PATTERN='procedural patterns'; MIXED='several textures or surfaces mixed'; VIEW='effects that depend on view, light or place'; NOUV='textures placed without UVs'; CODE='shader code'; TOON='cartoon shading'; VOLUME='volumes'; SPECIAL='hair or skin shaders'
COLOUR='colour corrections'; BUMPS='displacement'; SKIN='light below the surface'; WEAK=(COLOUR,BUMPS,SKIN); MANY=30        # a weak reason alone is no reason
LOOK={'FRESNEL','LAYER_WEIGHT','NEW_GEOMETRY','OBJECT_INFO','AMBIENT_OCCLUSION','BEVEL','WIREFRAME','LIGHT_PATH','CAMERA','PARTICLE_INFO','HAIR_INFO','POINT_INFO'}
AO=re.compile(r'(?i)(^|[_\W])(ao|occlusion|ambient.?occ\w*)([_\W]|$)|ambientocc|occlusion')
def nodes(m):
    """every node that takes part in the picture, looking into groups: (node, whether it only works on the normals)"""
    out=next((x for x in m.node_tree.nodes if x.type=='OUTPUT_MATERIAL' and x.is_active_output),None); seen=set(); L=[]; T=[(i,(),False) for i in (out.inputs if out else []) if i.is_linked]
    while T:
        i,st,nm=T.pop()
        for l in i.links:
            n,s=l.from_node,l.from_socket; k=(n.as_pointer(),tuple(g.as_pointer() for g in st),s.identifier if n.type in('GROUP','GROUP_INPUT') else '')
            if k in seen or l.is_muted: continue
            seen.add(k)
            if n.type=='GROUP':
                o=next((x for x in n.node_tree.nodes if x.type=='GROUP_OUTPUT' and x.is_active_output),None) if n.node_tree else None
                T+=[(x,st+(n,),nm) for x in (o.inputs if o else []) if x.identifier==s.identifier and x.is_linked]; continue
            if n.type=='GROUP_INPUT':
                if st: T+=[(x,st[:-1],nm) for x in st[-1].inputs if x.identifier==s.identifier and x.is_linked]
                continue
            if n.type!='REROUTE' and not n.mute: L.append((n,nm))
            T+=[(x,st,nm or n.type in('NORMAL_MAP','BUMP')) for x in n.inputs if x.is_linked and x.enabled]
    return out,L
def picture(sock,d=0):
    """the pictures right behind a socket"""
    for l in sock.links:
        n=l.from_node
        if n.type=='TEX_IMAGE' and n.image: yield n.image.name+' '+os.path.basename(n.image.filepath.replace('\\','/'))
        elif d<6:
            for x in n.inputs: yield from picture(x,d+1)
def mixes(n):
    """does this node really bring two different things together"""
    I=[i for i in n.inputs if i.enabled]; F=next((i for i in I if i.name in('Factor','Fac')),None); A=[i for i in I if i is not F and i.type in('RGBA','VALUE','VECTOR')][:2]; b=getattr(n,'blend_type','MIX')
    if len(A)<2: return False
    f=F.default_value if F and not F.is_linked else None; f=f if isinstance(f,float) else None
    if f==0 or b=='MIX' and f==1: return False
    if F and F.is_linked: return True
    if not all(i.is_linked for i in A): return False
    if b=='MULTIPLY' and any(AO.search(' '.join(picture(i))) or all(l.from_node.type in('VERTEX_COLOR','ATTRIBUTE') for l in i.links) for i in A): return False       # ambient occlusion or vertex colours on top
    return True
def blend(m):
    """-> (reasons, number of nodes)"""
    out,L=nodes(m); W=set(); B=set()
    if not out: return W,0
    if out.inputs['Volume'].is_linked: W.add(VOLUME)
    if out.inputs['Displacement'].is_linked: W.add(BUMPS)
    for n,nm in L:
        t=n.type
        if t.startswith('TEX_') and t not in('TEX_IMAGE','TEX_COORD','TEX_ENVIRONMENT'): W.add(PATTERN)
        elif t in LOOK: W.add(VIEW)
        elif t=='SCRIPT': W.add(CODE)
        elif t in('BSDF_TOON','SHADERTORGB'): W.add(TOON)
        elif t in('BSDF_HAIR','BSDF_HAIR_PRINCIPLED','SUBSURFACE_SCATTERING','BSDF_SHEEN','BSDF_VELVET'): W.add(SPECIAL); B.add(n)
        elif t.startswith('BSDF_') and t!='BSDF_TRANSPARENT': B.add(n)
        elif t in('MIX','MIX_RGB') and mixes(n): W.add(MIXED)
        elif t in('CURVE_RGB','HUE_SAT','BRIGHTCONTRAST','GAMMA','VALTORGB','MAP_RANGE','CURVE_FLOAT') and not nm: W.add(COLOUR)
        elif t=='TEX_IMAGE' and n.projection!='FLAT': W.add(NOUV)
        elif t=='TEX_COORD' and any(o.is_linked for o in n.outputs if o.name not in('UV','Generated') or o.name=='Generated' and any(l.to_node.type in('MAPPING','TEX_IMAGE') for l in o.links)): W.add(NOUV)
        if t=='BSDF_PRINCIPLED' and not n.inputs['Subsurface Weight'].is_linked and n.inputs['Subsurface Weight'].default_value>.05: W.add(SKIN)
    if len(B)>1: W.add(MIXED)
    return W,len(L)
WHOSE={'mtlx':'MaterialX','ri':'RenderMan','arnold':'Arnold','mdl':'MDL','kma':'Karma','karma':'Karma','redshift':'Redshift','Redshift':'Redshift','vray':'V-Ray','octane':'Octane','glslfx':'Storm','cycles':'Cycles','nsi':'3Delight'}
def usd(f):
    """{material: (reasons, nodes, renderers)} of a USD file, as it is written there. Blender itself only reads the preview"""
    from pxr import Usd,UsdShade,Sdf
    st=Usd.Stage.Open(f); M={}; used=set(); R={}
    for p in Usd.PrimRange.Stage(st,Usd.TraverseInstanceProxies()):
        if p.IsA(UsdShade.Material) and not p.IsInstanceProxy(): M[p.GetPath()]=UsdShade.Material(p)
        for r in p.GetRelationships():
            if r.GetName().startswith('material:binding'): used|=set(r.GetForwardedTargets())
    for q,m in M.items():
        if used&set(M) and q not in used: continue
        W=set(); who=set(); most=0; plain=False
        for o in m.GetOutputs():
            c,_,k=o.GetBaseName().rpartition(':')
            if k not in('surface','volume','displacement') or not o.HasConnectedSource(): continue
            T=[o]; seen=set(); ids=[]
            while T:
                for s in T.pop().GetConnectedSources()[0]:
                    s_=s.source.GetPrim()
                    if not s_.IsA(UsdShade.Shader):          # a material or node graph passes on one value: only that one, not its other outputs
                        a=s_.GetPath(),s.sourceName,s.sourceType; y=s.source.GetInput(s.sourceName) if s.sourceType==UsdShade.AttributeType.Input else s.source.GetOutput(s.sourceName)
                        if a not in seen and y and y.HasConnectedSource(): T.append(y)
                        seen.add(a); continue
                    a=s_.GetPath()
                    if a in seen: continue
                    seen.add(a); x=UsdShade.Shader(s_)
                    if x:
                        i=x.GetIdAttr().Get() or ''; code=[y for y in s_.GetAttributes() if re.search(r'info:.*source(Asset|Code)$',y.GetName()) and y.Get()]; ids.append(i or ' '.join(str(y.Get()) for y in code if y.GetName().lower().endswith('asset'))[:200] or '?')        # the name of a shader file says something, words in the code itself do not
                        if code: who.add('MDL' if '.mdl' in str(code[0].Get()) else CODE)
                    T+=[y for y in s.source.GetInputs() if y.HasConnectedSource()]
            if k=='volume': W.add(VOLUME)
            if k=='displacement': W.add(BUMPS); continue
            if not ids: continue
            if all(re.match(r'Usd(PreviewSurface|UVTexture|PrimvarReader|Transform2d)',i) for i in ids): plain=True; continue
            who.add(WHOSE.get(c) or ('MaterialX' if any(i.startswith('ND_') for i in ids) else '') or c or 'another renderer'); most=max(most,len(ids)); t=' '.join(ids).lower()
            if re.search(r'noise|fractal|worley|voronoi|cellular|\bnd_cell|checker|flakes|_ramp|pxr(dirt|voronoise|roundcube)',t): W.add(PATTERN)
            if re.search(r'nd_(mix|layer|add)_\w*(bsdf|surfaceshader|edf|color|vector|float)|(?:^|[ _:])mix|layer|blend|composite|triplanar',t) and not (len(re.findall(r'nd_(?:mix|add)_',t))==1 and len(ids)<6): W.add(MIXED)
            if re.search(r'facingratio|viewdirection|nd_position|nd_normal_|fresnel|curvature|ambient_occlusion|pxrfacing|triplanar',t): W.add(VIEW)
            if re.search(r'toon',t): W.add(TOON)
            if re.search(r'hair|marschner',t): W.add(SPECIAL)
            if re.search(r'color_?correct|hsv|remap|colorcorrect|\brange|_contrast',t): W.add(COLOUR)
        if CODE in who: who.discard(CODE); W.add(CODE)
        if who and not plain: W.add('no simple version for other programs, only for '+', '.join(sorted(who)))
        if q.name in R: q=Sdf.Path(q.GetParentPath().AppendChild(q.name+'_2'))
        R[q.name]=(W,most,who)
    return R
def look(f):
    """dict(of, complex, why, materials, nodes, renderers) for the file; a .blend must be open already"""
    if os.path.splitext(f)[1].lower().startswith('.usd'): R=usd(f)
    else:
        S=[o for o in bpy.data.objects if not o.hide_render and hasattr(o,'material_slots')]; R={m.name:(*blend(m),set()) for m in {s.material for o in S for s in o.material_slots if s.material and s.material.node_tree}}
    C={n:x for n,x in R.items() if set(x[0])-set(WEAK) or len(x[0])>1 or x[1]>MANY}; W=[w for n in C for w in C[n][0]]
    r=dict(of=len(R),complex=len(C))
    if C: r.update(why=sorted(set(W),key=lambda w:(w in WEAK,-W.count(w),w)) or ['very many nodes'],materials=sorted(C)[:24],nodes=max(x[1] for x in C.values()))
    who=sorted({w for x in R.values() for w in x[2]})
    if who: r['renderers']=who
    return r
if __name__=='__main__':
    J=sys.argv[-1]
    for f in json.load(open(J,encoding='utf-8')):
        r=dict(f=f)
        try:
            if f.lower().endswith('.blend'):
                try: bpy.ops.wm.open_mainfile(filepath=f,load_ui=False)
                except RuntimeError:
                    if os.path.normcase(bpy.data.filepath)!=os.path.normcase(f): raise
            r['shading']=look(f)
        except Exception as x: r['err']=str(x)[:200] or repr(x)
        with open(J+'l','a',encoding='utf-8') as o: o.write(json.dumps(r)+'\n')
