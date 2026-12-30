# point every picture (and linked scene) a .blend, .usd, .usdc or .usda cannot find at the file of the same name inside its asset.
# args: LIST.json = [[asset folder, blend], ...]; one line per scene in LIST.jsonl. A scene is only saved when something was found.
import bpy,sys,os,json
L=sys.argv[-1]; out=open(L[:-5]+'.jsonl','a',encoding='utf-8')
FN={**dict(source='source',textures='textures',geometry='geometry',material='material',work='_work'),**json.loads(os.environ.get('IMPORT_FOLDERS') or '{}')}      # names of the folders inside an asset
def counts():
    D=bpy.data; return [len(getattr(D,k)) for k in('objects','meshes','armatures','actions','materials','images','collections','node_groups','scenes','texts','worlds')]+[sum(len(m.vertices) for m in D.meshes)]
def path(i):
    p=bpy.path.abspath(i.filepath) if i.filepath else ''
    return p.replace('<UDIM>',str(i.tiles[0].number)) if getattr(i,'source','')=='TILED' and i.tiles else p
def usd(f,F,r,NEW):
    """the same for a USD file: every picture or layer it names"""
    from pxr import Sdf,UsdUtils
    y=Sdf.Layer.FindOrOpen(f); src=os.path.dirname(f)
    if not y: r['err']='cannot be opened'; return
    def to(x):
        if not x or '://' in x or '[' in x: return x
        n=x.replace('\\','/'); z=NEW.get(os.path.normcase(os.path.normpath(os.path.join(src,n))))
        if z: r['fixed']+=1; z=os.path.relpath(z,src).replace('\\','/'); return z if z.startswith('.') else './'+z
        u='<UDIM>' in n; q=n.replace('<UDIM>','1001')
        if os.path.isfile(q if os.path.isabs(q) else os.path.join(src,q)): return x
        C=F.get(q.split('/')[-1].lower(),[])
        if not C: r['left'].append(x); return x
        r['fixed']+=1; w=os.path.relpath(min(C,key=len),src).replace('\\','/')
        w=w if w.startswith('.') else './'+w
        return w.replace('1001','<UDIM>') if u else w
    c0=len(y.ExportToString()); UsdUtils.ModifyAssetPaths(y,to)
    if not r['fixed']: return
    t=os.path.splitext(f)[0]+'.new'+os.path.splitext(f)[1]; y.Export(t); n=Sdf.Layer.FindOrOpen(t); ok=bool(n) and len(n.ExportToString())>=c0*.9; del n
    y.Reload(True); del y
    if ok: os.replace(t,f)
    else: os.remove(t); r.update(fixed=0,err='the saved copy was not complete, file left as it was')
for A,f,NEW in json.load(open(L,encoding='utf-8')):
    r=dict(file=f,fixed=0,left=[])
    try:
        F={}
        for d,D,N in os.walk(A):
            if os.path.basename(d) in('preview','tx') and os.path.basename(os.path.dirname(d))==FN['textures']: D[:]=[]; continue
            for n in N: F.setdefault(n.lower(),[]).append(os.path.join(d,n))
        for o,n in NEW.items(): F.setdefault(os.path.basename(o).lower().replace('<udim>','1001'),[]).append(n.replace('<UDIM>','1001'))        # renamed pictures are also found under their old name
        if not f.lower().endswith('.blend'): usd(f,F,r,NEW); out.write(json.dumps(r)+'\n'); out.flush(); continue
        bpy.ops.wm.open_mainfile(filepath=f,load_ui=False); c0=counts(); src=os.path.dirname(f)
        for i in list(bpy.data.images)+list(bpy.data.libraries):
            if getattr(i,'library',None) or i.packed_file or not i.filepath or (hasattr(i,'source') and i.source not in('FILE','TILED','SEQUENCE','MOVIE')): continue
            p=path(i); z=NEW.get(os.path.normcase(os.path.normpath(p))) if p else None
            if z:
                w='//'+os.path.relpath(z,src); i.filepath=w.replace(str(i.tiles[0].number),'<UDIM>') if getattr(i,'source','')=='TILED' and i.tiles else w; r['fixed']+=1; continue
            if os.path.isfile(p): continue
            t=[x.lower() for x in p.replace('\\','/').split('/') if x]; C=F.get(t[-1],[]) if t else []
            if not C: r['left'].append(i.name); continue
            def tail(q):
                u=[x.lower() for x in q.replace('\\','/').split('/')]; k=0
                while k<min(len(t),len(u)) and t[-1-k]==u[-1-k]: k+=1
                return (k,-len(u))
            q=max(C,key=tail); w='//'+os.path.relpath(q,src)
            if getattr(i,'source','')=='TILED': w=w.replace(str(i.tiles[0].number),'<UDIM>')
            i.filepath=w; r['fixed']+=1
        if r['fixed']:
            for c in('materials','images','meshes','objects','node_groups','actions','textures','worlds','texts','collections','armatures','curves','lights','cameras','brushes','linestyles'):
                for d in getattr(bpy.data,c,[]):
                    if d.users==0 and not d.library:
                        try: d.use_fake_user=True
                        except Exception: pass
            bpy.context.preferences.filepaths.save_version=0; t=f+'.new'; cp=open(f,'rb').read(7)!=b'BLENDER'
            bpy.ops.wm.save_as_mainfile(filepath=t,copy=True,compress=cp,relative_remap=False)
            bpy.ops.wm.open_mainfile(filepath=t,load_ui=False); c1=counts(); bpy.ops.wm.read_factory_settings(use_empty=True)
            if all(b>=a for a,b in zip(c0,c1)): os.replace(t,f)
            else: os.remove(t); r.update(fixed=0,err='the saved copy was not complete, scene left as it was',c=[c0,c1])
    except Exception as x: r['err']=str(x)[:200]
    out.write(json.dumps(r)+'\n'); out.flush()
