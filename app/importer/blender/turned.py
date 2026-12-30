"""Turns finished USD geometry without touching anything else in it.   blender -b -P turned.py -- jobs.json      jobs: [{from, to, turn: 3 rows, ground}]; answers in jobs.jsonl"""
import sys,os,json
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import bakeg
from pxr import Usd,UsdGeom
J=sys.argv[-1]
def go(j):
    st=Usd.Stage.Open(j['from']); top=st.GetDefaultPrim() or next(iter(st.GetPseudoRoot().GetChildren()))
    for p in st.TraverseAll():       # what this program makes has neither; baking would lose it
        if any(a.GetNumTimeSamples()>1 for a in p.GetAttributes()) or p.IsA(UsdGeom.Xformable) and UsdGeom.Xformable(p).GetOrderedXformOps() or p.IsInstance(): raise RuntimeError('the geometry was made or changed by another program')
    if len(st.GetLayerStack(False))>1: raise RuntimeError('the geometry is put together from several files')
    r=bakeg.bake(st,str(top.GetPath()),lambda n:1.,j['ground'],j['turn']); st.GetRootLayer().Export(j['to'],args={'format':'usdc'}); return dict(lo=r['lo'],hi=r['hi'])
for j in json.load(open(J,encoding='utf-8')):
    try: r=dict(ok=True,to=j['to'],**go(j))
    except Exception as x: r=dict(ok=False,to=j['to'],err=str(x)[:300] or repr(x))
    with open(J+'l','a',encoding='utf-8') as o: o.write(json.dumps(r)+'\n')
