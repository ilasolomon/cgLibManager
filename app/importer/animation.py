"""Turn what blender/motion.py found in the source files into tags and the 'animation' entry of metadata.json"""
KINDS=('.blend','.fbx','.gltf','.glb','.dae','.usd','.usda','.usdc','.usdz','.abc','.ma')      # files motion.py can read
def summary(R,main=''):
    """R: [{f: file relative to the asset, kinds, clips, rig}, ...] -> (tags, entry or None).  The entry describes one file: the main model if that moves, else the one with the most clips"""
    M=[r for r in R if set(r.get('kinds',{}))-{'physics'}]        # cloth or physics settings alone are mostly leftovers from modelling
    rig=any(r.get('rig') or 'skeleton' in r.get('kinds',{}) for r in R); tags={'rigged'} if rig else set()
    if not M: return tags,None
    b=max(M,key=lambda r:(r['f']==main,len(r['clips']),sum(r['kinds'].values()))); c=sorted(b['clips'],key=lambda x:-x[1])
    e=dict(kinds=sorted(b['kinds'],key=lambda k:-b['kinds'][k]),clip_count=len(c),clips=[x[0] for x in c[:40]],file=b['f'])
    if c and c[0][1]: e['seconds']=round(c[0][1],2)
    o=[r['f'] for r in M if r is not b]
    if o: e['also_in']=sorted(o)[:20]
    return tags|{'animated'},e
