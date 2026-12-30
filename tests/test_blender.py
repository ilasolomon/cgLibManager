"""With the real Blender, on small models that are made here: standing a model upright, and materials that are more than textures. Skipped where Blender is missing.
TEST_BLENDER=path: with this Blender."""
import importlib.util
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Case, put
from app import data, programs, server, settings
from app.importer import engine

BLENDER = (os.environ.get('TEST_BLENDER') or programs.found({**settings.DEFAULTS})['blender']['path']) if all(map(importlib.util.find_spec, ('PIL', 'numpy'))) else ''
SCENE = '''
import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
def thing(name, x, build):
    bpy.ops.mesh.primitive_cube_add(location=(x, 0, 1)); o = bpy.context.object; o.name = name; m = bpy.data.materials.new(name); m.use_nodes = True; o.data.materials.append(m); t = m.node_tree
    build(t, next(n for n in t.nodes if n.type == 'BSDF_PRINCIPLED'))
def tex(t):
    i = bpy.data.images.get('col') or bpy.data.images.new('col', 4, 4)
    if not i.packed_file: i.pack()
    n = t.nodes.new('ShaderNodeTexImage'); n.image = i; return n.outputs[0]
thing('plain', 0, lambda t, b: t.links.new(tex(t), b.inputs['Base Color']))
if 'complex' in sys.argv: thing('marble', 3, lambda t, b: t.links.new(t.nodes.new('ShaderNodeTexNoise').outputs[1], b.inputs['Base Color']))
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
'''
NET = '''#usda 1.0
(
    defaultPrim = "r"
)
def Xform "r"
{
    def Cube "c" (
        prepend apiSchemas = ["MaterialBindingAPI"]
    )
    {
        rel material:binding = </r/m>
    }
    def Material "m"
    {
        token outputs:mtlx:surface.connect = </r/m/s.outputs:out>
        def Shader "s"
        {
            uniform token info:id = "ND_standard_surface_surfaceshader"
            color3f inputs:base_color.connect = </r/m/n.outputs:out>
            token outputs:out
        }
        def Shader "n"
        {
            uniform token info:id = "ND_fractal3d_color3"
            color3f outputs:out
        }
    }
}
'''


def box(lo, hi):
    """12 triangles of a .stl file, which has no word about which side is up"""
    P = [[(lo, hi)[i >> k & 1][k] for k in range(3)] for i in range(8)]
    for a, b, c, d in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
        for t in ((a, b, c), (a, c, d)):
            yield 'facet normal 0 0 0\nouter loop\n' + ''.join('vertex %g %g %g\n' % tuple(P[i]) for i in t) + 'endloop\nendfacet\n'


# 1 wide, 3 high and 1.5 deep with Y as height: a post with a foot that sticks out to the front (+Z)
LYING = 'solid x\n' + ''.join([*box((0, 0, 0), (1, 3, .5)), *box((0, 0, .5), (1, .3, 1.5))]) + 'endsolid x\n'
# as Houdini writes it: a preview for every program and code for Karma, both reading values of the material
CODE = '''#usda 1.0
(
    defaultPrim = "leaf"
)
def Xform "leaf"
{
    def Mesh "m" (prepend apiSchemas = ["MaterialBindingAPI"])
    {
        int[] faceVertexCounts = [3]
        int[] faceVertexIndices = [0, 1, 2]
        point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        rel material:binding = </leaf/green>
    }
    def Material "green"
    {
        color3f inputs:Cd = (0.1, 0.6, 0.1)
        token outputs:surface.connect = </leaf/green/preview.outputs:surface>
        token outputs:karma:surface.connect = </leaf/green/code.outputs:surface>
        def Shader "preview"
        {
            uniform token info:id = "UsdPreviewSurface"
            color3f inputs:diffuseColor.connect = </leaf/green.inputs:Cd>
            token outputs:surface
        }
        def Shader "code"
        {
            uniform token info:implementationSource = "sourceCode"
            uniform string info:sourceCode = "// layer, mix, noise and toon are only words here"
            color3f inputs:Cd.connect = </leaf/green.inputs:Cd>
            token outputs:surface
        }
    }
}
'''


@unittest.skipUnless(BLENDER, 'needs Blender, Pillow and numpy')
class Real(Case):
    def setUp(s):
        super().setUp()
        os.makedirs(s.p('lib', 'm_lib', '_[dl]'))
        s.app = server.App(s.d)
        s.app.libraries.add([dict(path=s.p('lib', 'm_lib'), kind='models')])
        if os.environ.get('TEST_BLENDER'):          # another version than the one that is found
            s.app.settings.change({'blender': os.environ['TEST_BLENDER']})
        s.app.settings.change({'threads_left_free': max(0, (os.cpu_count() or 1) - 3)})
        s.app.filed = lambda: None
        s.i, s.o, s.c = (s.app.tools[k] for k in ('importer', 'organizer', 'catalog'))
        s.addCleanup(s.i.end)
        s.addCleanup(s.o.end)

    def wait(s, busy):
        for _ in range(9000):
            time.sleep(.1)
            if not busy():
                return
        s.fail('still working')

    def form(s, id):
        s.i.do_item(id)
        s.wait(lambda: s.i.now or any(x.status in ('looking', 'queued') for x in s.i.items.values()))
        r = s.i.do_item(id)
        s.assertIn('form', r, r)
        return r['form']

    def bring(s, name, make='both', **change):
        """import the only download, into Props/Things"""
        id = s.i.do_scan('m_lib')['items'][0]['id']
        s.i.do_choose('m_lib', make=make)
        s.form(id)
        s.i.do_edit(id, dict(change, name=name, group='Props/Things', tags=['one', 'two']))
        s.form(id)
        s.i.do_start([id])
        s.wait(lambda: s.i.busy or s.i.now)
        r = s.i.do_item(id)
        s.assertEqual(r['status'], 'done', r)
        return s.p('lib', 'm_lib', 'Props', 'Things', name), r['text']

    def meta(s, d):
        return data.read(os.path.join(d, 'metadata.json'), {})

    def size(s, d):
        m = s.meta(d)
        return [round(m[k + '_m'], 2) for k in ('width', 'height', 'depth')]

    def job(s, what, *a, **k):
        getattr(s.o, 'do_' + what)(*a, **k)
        s.wait(lambda: s.o.busy)
        return s.o.result

    def files(s, d):
        O = {}
        for r, _, F in os.walk(d):
            for f in F:
                with open(os.path.join(r, f), 'rb') as h:
                    O[os.path.relpath(os.path.join(r, f), d)] = h.read()
        return O


class Upright(Real):
    def test_while_importing(s):
        put(s.p('lib', 'm_lib', '_[dl]', 'post.stl'), text=LYING)
        id = s.i.do_scan('m_lib')['items'][0]['id']
        f = s.form(id)
        s.assertTrue(f['unsure'])
        s.assertEqual((f['turn'], round(f['low'], 2)), ('', 0))
        S = s.i.do_sides(id)
        s.assertTrue(S['sheet'].startswith('data:image/jpeg;base64,') and len(S['sheet']) > 9000)
        s.assertEqual((len(S['ups']), len(S['fronts']), S['now']), (6, 4, ''))
        # tipped back it would hang below the ground, tipped forward it stands on it: the two are not mixed up
        s.i.do_edit(id, {'size': 6, 'turn': 'x-90'})
        f = s.form(id)
        s.assertEqual((round(f['low'], 2), f['size']), (-3, 6))              # the typed size stays
        s.i.do_edit(id, {'turn': 'x90', 'ground': False})
        f = s.form(id)
        s.assertEqual((round(f['low'], 2), f['turned'], f['unsure']), (0, 'tipped forward', False))
        d, _ = s.bring('post')
        m = s.meta(d)
        s.assertEqual((s.size(d), m['turned']), ([2, 6, 3], 'x90'))
        s.assertNotIn('below_ground_m', m)
        s.assertEqual(sorted(x for x in os.listdir(d) if '.' in x), ['metadata.json', 'post.usda', 'thumbnail.jpg', 'turntable.jpg'])
        s.assertFalse(os.path.exists(s.p('lib', 'm_lib', '_sort_plan')))

    def test_another_window_takes_over(s):
        import threading
        for n in ('gate_post', 'lamp_post'):
            put(s.p('lib', 'm_lib', '_[dl]', n + '.stl'), text=LYING)
        A, B = [x['id'] for x in s.i.do_scan('m_lib')['items']]
        s.form(A)
        s.form(B)
        got = []
        t = threading.Thread(target=lambda: got.append(s.i.do_sides(A, 'one')))
        t.start()
        s.wait(lambda: not (s.i.aside and s.i.aside.proc))
        r = s.i.do_sides(B, 'two')
        s.assertEqual(r, dict(wait=''))
        t.join(20)
        s.assertEqual(got, [dict(stopped=True)])
        s.assertIn('sheet', s.i.do_sides(B, 'two'))
        s.assertIn('sheet', s.i.do_sides(A, 'one'))              # nothing half made was kept

    def test_several_at_once(s):
        for n in ('gate_post', 'lamp_post'):
            put(s.p('lib', 'm_lib', '_[dl]', n + '.stl'), text=LYING)
        s.i.do_choose('m_lib', make='copy')
        s.i.do_start([x['id'] for x in s.i.do_scan('m_lib')['items']], group='Props/Things', turn='x90')
        s.wait(lambda: s.i.busy or s.i.now)
        s.assertEqual([x['status'] for x in s.i.do_state('m_lib')['items']], ['done'] * 2)
        s.assertEqual(sorted(os.listdir(s.p('lib', 'm_lib', 'Props', 'Things'))), ['gate_post', 'lamp_post'])
        for n in ('gate_post', 'lamp_post'):
            d = s.p('lib', 'm_lib', 'Props', 'Things', n)
            s.assertEqual(s.meta(d)['turned'], 'x90', os.listdir(d))
            s.assertTrue(os.path.isfile(os.path.join(d, 'thumbnail.jpg')))

    def test_afterwards_and_back(s):
        put(s.p('lib', 'm_lib', '_[dl]', 'post.stl'), text=LYING)
        d, _ = s.bring('post')
        id = 'm_lib/Props/Things/post'
        s.assertEqual(s.size(d), [1, 1.5, 3])
        old = s.files(d)
        S = s.o.do_sides(id)
        s.assertEqual((S['now'], S['ups'][0]), ('', ''))
        s.assertEqual(s.files(d), old)                  # looking changes nothing
        r = s.job('turn', [id], 'x90')
        s.assertEqual(r['problems'], [])
        s.assertEqual((s.size(d), s.meta(d)['turned']), ([1, 3, 1.5], 'x90'))
        new = s.files(d)
        s.assertEqual({k for k in old if new[k] != old[k]}, {os.path.normpath(x) for x in ('metadata.json', 'post.usda', 'thumbnail.jpg', 'turntable.jpg', 'geometry/post_geo.usd')})
        s.assertEqual(set(new), set(old))
        s.assertIn('(1, 3, ', new['post.usda'].decode().split('extentsHint')[1][:80])
        # the same way as an import that is turned at once
        s.job('turn', [id], 'x-90')
        s.assertNotIn('turned', s.meta(d))
        s.assertEqual(s.size(d), [1, 1.5, 3])
        for x in (0, 1):
            s.job('undo', s.o.do_history()['changes'][x]['op'])
        s.assertEqual(s.files(d), old)
        s.assertFalse(os.path.isdir(s.p('lib', 'm_lib', '_[dl]', '_unpacked')) and any(x.endswith(('o', 's')) for x in os.listdir(s.p('lib', 'm_lib', '_[dl]', '_unpacked'))))

    def test_picture_only(s):
        """an asset without USD: its picture and sizes turn, and USD files that are made later stand right"""
        put(s.p('lib', 'm_lib', '_[dl]', 'post.stl'), text=LYING)
        d, _ = s.bring('post', make='copy')
        s.assertEqual(s.job('turn', ['m_lib/Props/Things/post'], 'x90')['problems'], [])
        s.assertEqual(s.meta(d)['turned'], 'x90')
        s.job('check', ['m_lib'], ['nousd'])
        s.assertEqual(s.job('fix', list(s.o.found))['problems'], [])
        s.assertEqual(s.size(d), [1, 3, 1.5])
        s.assertEqual(s.meta(d)['turned'], 'x90')

    def test_refused(s):
        put(s.p('lib', 'm_lib', '_[dl]', 'post.stl'), text=LYING)
        d, _ = s.bring('post')
        id = 'm_lib/Props/Things/post'
        for t in ('', 'x360', 'x45', 'rm'):
            with s.assertRaises(data.Problem):
                s.o.do_turn([id], t)
        put(d, 'geometry', 'post_geo.usd', text='#usda 1.0\n(\n defaultPrim = "post"\n)\ndef Xform "post"\n{\n double3 xformOp:translate = (0, 1, 0)\n uniform token[] xformOpOrder = ["xformOp:translate"]\n}\n')
        old = s.files(d)
        r = s.job('turn', [id], 'x90')
        s.assertIn('another program', r['problems'][0])
        s.assertEqual(s.files(d), old)


class Shading(Real):
    def scene(s, f, *a):
        put(s.p('make.py'), text=SCENE)
        subprocess.run([BLENDER, '-b', '--factory-startup', '-P', s.p('make.py'), '--', *a, f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        s.assertTrue(os.path.isfile(f))

    def test_import(s):
        s.scene(s.p('lib', 'm_lib', '_[dl]', 'stone.blend'), 'complex')
        d, text = s.bring('stone')
        m = s.meta(d)
        s.assertEqual((m['shading']['complex'], m['shading']['of'], m['shading']['materials'], m['shading']['why']), (1, 2, ['marble'], ['procedural patterns']))
        s.assertIn(engine.COMPLEX, m['tags'])
        s.assertIn('1 of 2 materials has a complex shading graph', text)
        s.c._again.set()
        s.c._read()
        a = next(iter(s.c.of['m_lib']['entries'].values()))
        s.assertEqual(a['shading']['materials'], ['marble'])

    def test_plain_import(s):
        s.scene(s.p('lib', 'm_lib', '_[dl]', 'crate.blend'))
        d, text = s.bring('crate', make='copy')
        s.assertEqual(s.meta(d)['shading'], dict(of=1, complex=0))
        s.assertNotIn(engine.COMPLEX, s.meta(d)['tags'])
        s.assertNotIn('shading', text)

    def test_code_beside_a_preview(s):
        """the preview is not mistaken for a part of the code, nor words in the code for nodes"""
        d = s.p('lib', 'm_lib', 'Props', 'Things', 'leaf')
        put(d, 'source', 'leaf.usda', text=CODE)
        put(d, 'metadata.json', text=json.dumps(dict(name='leaf', group='Props/Things', path='Props/Things/leaf', tags=['mine'], source_file='source/leaf.usda')))
        s.job('check', ['m_lib'], ['shading'])
        s.job('fix', list(s.o.found))
        s.assertEqual(s.meta(d)['shading'], dict(of=1, complex=1, why=['shader code'], materials=['green'], nodes=1, renderers=['Karma']))

    def test_assets_from_before(s):
        """nothing is known about them until they are looked at, and a damaged file does not stop the others"""
        for n in ('a_net', 'b_damaged', 'c_known', 'd_plain'):
            d = s.p('lib', 'm_lib', 'Props', 'Things', n)
            put(d, 'source', n + ('.obj' if n == 'd_plain' else '.usda'), text='#usda broken' if n == 'b_damaged' else NET)
            put(d, 'metadata.json', text=json.dumps(dict(name=n, group='Props/Things', path='Props/Things/' + n, tags=['mine'], source_file='source/' + n + ('.obj' if n == 'd_plain' else '.usda'), **({'shading': {'of': 1, 'complex': 0}} if n == 'c_known' else {}))))
        s.job('check', ['m_lib'], ['shading'])
        s.assertEqual(sorted(f.path[-9:] for f in s.o.found.values()), ['b_damaged', 'ngs/a_net'])
        r = s.job('fix', list(s.o.found))
        s.assertEqual(len(r['problems']), 1)
        s.assertIn('b_damaged', r['problems'][0])
        m = s.meta(s.p('lib', 'm_lib', 'Props', 'Things', 'a_net'))
        s.assertEqual(m['tags'], [engine.COMPLEX, 'mine'])
        s.assertEqual(m['shading']['renderers'], ['MaterialX'])
        s.job('undo', r['op'])
        s.assertNotIn('shading', s.meta(s.p('lib', 'm_lib', 'Props', 'Things', 'a_net')))


del Real
if __name__ == '__main__':
    unittest.main()
