"""The importer, on temporary folders and without Blender: everything that is decided before and after the conversion."""
import io
import json
import os
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Case, put
from app import data, importer, pictures, server, settings, system
from app.importer import base, engine, tags, texnames, turns

NONE = dict(blender=dict(path='', version=''), blender_for_dae=dict(path='', version=''), seven_zip=dict(path=''))


def png(n):
    return pictures.png(2, 2, [bytes([n, 2, 3, 255] * 2)] * 2)


class WriteProtected(unittest.TestCase):
    def test_writable_keeps_the_other_rights(s):
        with tempfile.TemporaryDirectory() as t:
            f = put(t, 'a.txt', text='x') or os.path.join(t, 'a.txt')
            os.chmod(f, 0o444)
            base.writable(f)
            with open(f, 'a') as h:
                h.write('y')
            with open(f) as h:
                s.assertEqual(h.read(), 'xy')
            if os.name != 'nt':
                s.assertEqual(os.stat(f).st_mode & 0o777, 0o644)

    def test_wipe(s):
        with tempfile.TemporaryDirectory() as t:
            put(t, 'work', 'in', 'a.txt', text='x')
            os.chmod(os.path.join(t, 'work', 'in', 'a.txt'), 0o444)
            os.chmod(os.path.join(t, 'work', 'in'), 0o555)
            base.wipe(os.path.join(t, 'work'))
            s.assertFalse(os.path.exists(os.path.join(t, 'work')))


class Import(Case):
    def setUp(s):
        super().setUp()
        s.gone = []
        for m, k, v in ((engine.programs, 'found', lambda x: NONE), (system, 'any_tar', lambda: ''), (system, 'rar_commands', lambda f, to: []), (system, 'trash', s.bin)):
            p = mock.patch.object(m, k, v)
            p.start()
            s.addCleanup(p.stop)
        for l in ('m_lib', 't_lib'):
            os.makedirs(s.p('lib', l, '_[dl]'))
        s.app = server.App(s.d)
        s.app.settings.change({'recycle_download': True})
        s.app.libraries.add([dict(path=s.p('lib', 'm_lib'), kind='models'), dict(path=s.p('lib', 't_lib'), kind='textures'), dict(path=s.p('cg', 'maya_lib'), kind='any')])
        s.app.filed = lambda: None
        s.i = s.app.tools['importer']
        s.addCleanup(s.i.end)

    def bin(s, L):
        os.makedirs(s.p('bin'), exist_ok=True)
        for p in L:
            s.gone.append(p)
            os.rename(p, s.p('bin', str(len(s.gone))))
        return True

    def dl(s, *a):
        return s.p('lib', 'm_lib', '_[dl]', *a)

    def zip(s, f, **names):
        with zipfile.ZipFile(f, 'w') as z:
            for n, b in names.items():
                z.writestr(n.replace('__', '/').replace('_DOT_', '.'), b)

    def crate(s):
        b = io.BytesIO()
        with zipfile.ZipFile(b, 'w') as z:
            z.writestr('a/crate.obj', 'mtllib crate.mtl\nv 0 0 0\n')
            z.writestr('a/crate.mtl', 'newmtl x\nmap_Kd C:\\old\\Crate_BaseColor.png\n')
            z.writestr('a/Crate_BaseColor.png', png(1))
            z.writestr('b/Crate_BaseColor.png', png(1))
            z.writestr('a/Crate_Normal.png', png(2))
            z.writestr('__MACOSX/a/._crate.obj', 'x')
            z.writestr('license.txt', '* author: Some One (https://x.y)\n* license type: CC0\n')
        with zipfile.ZipFile(s.dl('old-wooden-crate-free.zip'), 'w') as z:
            z.writestr('source/inner.zip', b.getvalue())
            z.writestr('../../escape.txt', 'x')

    def wait(s):
        for _ in range(400):
            time.sleep(.02)
            with s.i.lock:
                if not s.i.now and not any(x.status in ('looking', 'queued') for x in s.i.items.values()):
                    return
        s.fail('still working')

    def scan(s, lib='m_lib'):
        return {x['name']: x for x in s.i.do_scan(lib)['items']}

    def form(s, id):
        s.i.do_item(id)
        s.wait()
        r = s.i.do_item(id)
        return r.get('form') or r

    def test_import(s):
        s.crate()
        s.assertEqual(s.i.do_state()['need'], 'Blender was not found')
        x = s.scan()['old-wooden-crate-free.zip']
        f = s.form(x['id'])
        s.assertEqual((f['name'], f['group'], f['author'], f['license']), ('old_wooden_crate', 'Props/Furniture/Safes_Crates', 'Some One', 'CC0'))
        s.assertTrue({'crate', 'wood', 'prop'} <= set(f['tags']))
        s.assertFalse(os.path.exists(s.p('lib', 'escape.txt')))
        plan = {(p['file'].replace('\\', '/').split('/', 2)[-1]): p['to'] for p in f['plan']}
        s.assertEqual(sorted(plan.values()), sorted(['source/old_wooden_crate.obj', 'source/crate.mtl', 'textures/Crate_BaseColor.png', 'textures/Crate_Normal.png', '', 'license.txt', 'escape.txt']))
        # edits: a new category brings its tags, what was typed stays
        f = s.i.do_edit(x['id'], {'tags': f['tags'] + ['Red Paint']})['form']
        f = s.i.do_edit(x['id'], {'group': 'Props/Containers', 'name': 'Red Crate'})['form']
        s.assertEqual(f['name'], 'red_crate')
        s.assertTrue({'red_paint', 'container', 'red'} <= set(f['tags']) and 'storage' not in f['tags'])
        s.i.do_choose('m_lib', rename=True, pattern='<asset>_<map>')
        with s.assertRaisesRegex(data.Problem, 'not known'):
            s.i.do_choose('m_lib', pattern='<nothing>')
        s.assertIn('textures/red_crate_baseColor.png', [p['to'] for p in s.i.do_item(x['id'])['form']['plan']])
        s.i.do_edit(x['id'], {'group': 'Props'})
        with s.assertRaisesRegex(data.Problem, 'subcategory of Props'):
            s.i.do_start([x['id']])
        s.i.do_edit(x['id'], {'group': 'Props/Containers'})
        s.i.do_start([x['id']])
        s.wait()
        d = s.p('lib', 'm_lib', 'Props', 'Containers', 'red_crate')
        r = s.i.do_item(x['id'])
        s.assertEqual((r['status'], r['done']), ('done', d), r)
        m = data.read(d + '/metadata.json', {})
        s.assertEqual((m['path'], m['formats'], m['source_file'], m['renamed_textures']['textures/red_crate_baseColor.png'] if 'textures/red_crate_baseColor.png' in m['renamed_textures'] else ''),
                      ('Props/Containers/red_crate', ['obj'], 'source/red_crate.obj', 'textures/Crate_BaseColor.png'))
        with open(d + '/source/crate.mtl') as h:
            s.assertIn('map_Kd ../textures/red_crate_baseColor.png', h.read())
        s.assertEqual(s.gone, [s.dl('old-wooden-crate-free.zip')])
        s.assertFalse(os.path.exists(s.i.engines['m_lib'].stage) and os.listdir(s.i.engines['m_lib'].stage))
        with open(os.path.join(s.d, 'import-log.csv'), encoding='utf-8-sig') as h:
            s.assertIn('red_crate', h.read())
        # known at once, without reading everything again
        s.assertIn('red_crate', [a['name'] for a in s.i.shelf.of('models')])
        # the same name again is refused
        s.crate()
        x = s.scan()['old-wooden-crate-free.zip']
        s.assertEqual(x['status'], 'new')
        s.form(x['id'])
        s.assertTrue(s.i.do_edit(x['id'], {'name': 'red crate', 'group': 'Props/Containers'})['form']['taken'])
        with s.assertRaisesRegex(data.Problem, 'already in the library'):
            s.i.do_start([x['id']])

    def test_own_folder_names(s):
        s.app.settings.change({'folders': {'source': 'src', 'textures': 'tex', 'work': 'wip'}, 'recycle_download': False})
        s.i.changed()
        s.crate()
        x = s.scan()['old-wooden-crate-free.zip']
        s.form(x['id'])
        s.i.do_start([x['id']])
        s.wait()
        d = s.p('lib', 'm_lib', 'Props', 'Furniture', 'Safes_Crates', 'old_wooden_crate')
        s.assertEqual(sorted(os.listdir(d)), ['escape.txt', 'license.txt', 'metadata.json', 'src', 'tex'])
        with open(d + '/src/crate.mtl') as h:
            s.assertIn('map_Kd ../tex/Crate_BaseColor.png', h.read())
        s.assertEqual(s.gone, [])
        with s.assertRaisesRegex(data.Problem, 'folder name inside assets'):
            s.i.do_category('m_lib', 'Props/tex')

    def test_downloads_stay_unless_asked(s):
        s.assertFalse(settings.DEFAULTS['recycle_download'])
        s.app.settings.change({'recycle_download': False})
        s.assertFalse(s.i.do_state('m_lib')['recycle'])
        s.assertTrue(s.i.do_choose('m_lib', recycle=True)['recycle'])           # only for now
        s.assertFalse(s.app.settings['recycle_download'])
        s.app.settings.change({'recycle_download': True})                   # a changed setting counts again
        s.assertTrue(s.i.do_state('m_lib')['recycle'])
        s.assertFalse(s.i.do_choose('m_lib', recycle=False)['recycle'])
        s.assertTrue(s.app.settings['recycle_download'])

    def test_turns(s):
        s.assertEqual(len(turns.ALL), 24)
        for u in turns.UPS:
            for f in turns.FRONTS:
                t = f'{u} {f}'.strip()
                s.assertEqual(turns.clean(t), t)
                s.assertEqual(turns.join(t, ''), t)
                s.assertTrue(any(not turns.join(t, x) for x in turns.ALL.values()))         # every turn has a way back
        s.assertEqual((turns.join('x90', 'x90'), turns.join('x90', 'x-90'), turns.clean('x360')), ('x180', '', ''))
        s.assertEqual((turns.sizes('x90', 1, 2, 3), turns.sizes('y90', 1, 2, 3), turns.sizes('z90', 1, 2, 3)), ((1, 3, 2), (2, 1, 3), (3, 2, 1)))
        s.assertTrue(turns.level('z90') and not turns.level('x180'))
        for bad in ('x45', 'q90', 'x90;', 'left'):
            with s.assertRaises(data.Problem):
                turns.clean(bad)

    def test_guesses_wait(s):
        put(s.dl('zzqq', 'a.stl'))
        s.crate()
        L = s.scan()
        s.i.do_start([x['id'] for x in L.values()])
        s.wait()
        L = s.scan()
        s.assertEqual((L['old-wooden-crate-free.zip']['status'], L['zzqq']['status'], L['zzqq']['check']), ('done', 'ready', True)) if 'old-wooden-crate-free.zip' in L else s.fail(L)
        s.assertEqual(s.i.result, '1 imported, 1 waiting for your check')
        s.i.do_start([L['zzqq']['id']], group='Props/Tool')         # chosen by the person
        s.wait()
        s.assertTrue(os.path.isfile(s.p('lib', 'm_lib', 'Props', 'Tool', 'zzqq', 'source', 'zzqq.stl')))

    def test_several_sets(s):
        F = {f'{n}/{n}_{m}.png': png(i) for i, (n, m) in enumerate((n, m) for n in ('red_brick', 'oak_wood') for m in ('diffuse', 'normal', 'roughness'))}
        with zipfile.ZipFile(s.p('lib', 't_lib', '_[dl]', 'surfaces.zip'), 'w') as z:
            for n, b in F.items():
                z.writestr(n, b)
        s.i.do_start([s.scan('t_lib')['surfaces.zip']['id']])
        s.wait()
        L = s.scan('t_lib')
        s.assertEqual({x['status'] for x in L.values()} - {'done', 'ready'}, set(), L)
        s.assertEqual(len(L), 2)
        s.i.do_start([x['id'] for x in L.values() if x['status'] == 'ready'], group='Masonry/Bricks')
        s.wait()
        A = {a['name'] for a in s.i.shelf.of('textures', True)}
        s.assertEqual(A, {'red_brick', 'oak_wood'})

    def test_add(s):
        put(s.p('else', 'robot', 'robot.fbx'))
        put(s.p('else', 'robot', 'tex.png'))
        r = s.i.do_add('m_lib', [s.p('else', 'robot', 'robot.fbx')])
        s.assertIn('whole folder "robot"', r['ask'])
        r = s.i.do_add('m_lib', r['paths'], 'yes')
        s.assertEqual([(x['path'], x['hand']) for x in r['items']], [(s.p('else', 'robot'), True)])
        s.i.do_drop(r['added'])
        s.assertEqual(s.scan(), {})
        s.assertTrue(os.path.isfile(s.p('else', 'robot', 'tex.png')))
        with s.assertRaisesRegex(data.Problem, 'no file or folder'):
            s.i.do_add('m_lib', ['nothing'])
        f = s.form(s.i.do_add('m_lib', [s.p('else', 'robot')], 'no')['added'][0])
        s.i.do_edit(s.i.do_state('m_lib')['items'][0]['id'], {'group': 'Characters/Robots_Mechas'})
        s.i.do_start([s.i.do_state('m_lib')['items'][0]['id']])
        s.wait()
        s.assertEqual((s.gone, s.i.do_state('m_lib')['items'][0]['status']), ([], 'done'), f)            # not from the downloads folder: stays
        with s.assertRaisesRegex(data.Problem, 'holds the downloads'):
            s.i.engine('m_lib').inspect(s.p('lib'))

    def test_archives(s):
        e = s.i.engine('m_lib')
        with tarfile.open(s.dl('a.tar.gz'), 'w:gz') as t:
            for n, l in (('ok/x.txt', None), ('../out.txt', None), ('ok/link', '/etc')):
                i = tarfile.TarInfo(n)
                if l:
                    i.type, i.linkname = tarfile.SYMTYPE, l
                    t.addfile(i)
                else:
                    i.size = 2
                    t.addfile(i, io.BytesIO(b'hi'))
        e.unpack(s.dl('a.tar.gz'), s.p('un'))
        s.assertEqual(sorted(os.path.relpath(x, s.p('un')).replace('\\', '/') for x in engine.walk(s.p('un'))), ['ok/x.txt', 'out.txt'])
        with open(s.dl('b.rar'), 'wb') as h:
            h.write(b'Rar!')
        with s.assertRaisesRegex(data.Problem, 'needs 7-Zip'):
            e.unpack(s.dl('b.rar'), s.p('un2'))
        # 7-Zip without .rar, as on Ubuntu: the next program is tried, and nothing of the failed one stays
        no = [sys.executable, '-c', "import sys; open(sys.argv[1] + '/half.txt', 'w'); print('Can\\'t open as archive: 1'); sys.exit(2)", s.p('un3')]
        yes = [sys.executable, '-c', "import sys; open(sys.argv[1] + '/whole.txt', 'w')", s.p('un3')]
        with mock.patch.object(system, 'rar_commands', lambda f, to: [no, yes]):
            e.unpack(s.dl('b.rar'), s.p('un3'))
        s.assertEqual(os.listdir(s.p('un3')), ['whole.txt'])
        with mock.patch.object(system, 'rar_commands', lambda f, to: [no]), mock.patch.object(system, 'WINDOWS', False), s.assertRaisesRegex(data.Problem, "Can't open as archive.*7zip-rar"):
            e.unpack(s.dl('b.rar'), s.p('un4'))
        bad = [sys.executable, '-c', "import sys; print('ERROR: CRC Failed : a.png'); sys.exit(2)"]
        with mock.patch.object(system, 'rar_commands', lambda f, to: [no, bad]), mock.patch.object(system, 'WINDOWS', False), s.assertRaisesRegex(data.Problem, 'CRC Failed : a.png$'):
            e.unpack(s.dl('b.rar'), s.p('un5'))
        with open(s.dl('c.zip'), 'wb') as h:
            h.write(b'nothing')
        r = s.form(s.scan()['c.zip']['id'])
        s.assertEqual(r['status'], 'problem')

    def test_leftovers_and_end(s):
        d = s.dl('_unpacked')
        for n in ('999999999', str(os.getppid()), 'mine'):
            put(os.path.join(d, n, 'x.txt'))
        s.crate()
        s.form(s.scan()['old-wooden-crate-free.zip']['id'])
        s.assertEqual(sorted(os.listdir(d)), sorted({str(os.getpid()), str(os.getppid()), 'mine'}))
        s.assertFalse(s.i.busy)
        s.i.end()
        s.assertEqual(sorted(os.listdir(d)), sorted({str(os.getppid()), 'mine'}))

    def test_categories(s):
        put(s.p('lib', 'm_lib', 'Props', 'Drones', 'quad', 'metadata.json'))
        with open(s.p('lib', 'm_lib', 'Props', 'Drones', 'quad', 'metadata.json'), 'w') as h:
            json.dump(dict(tags=['quadcopter', 5], width_m='x'), h)
        with open(os.path.join(s.d, 'categories.json'), 'w') as h:
            json.dump({'models': {'Props/Kites': 'kite'}}, h)
        e = s.i.engine('m_lib')
        s.assertTrue({'Props/Drones', 'Props/Kites', 'Props/Food'} <= set(e.groups))
        s.assertEqual(e.suggest_group('big_quadcopter', [])[0][0], 'Props/Drones')
        s.assertEqual(e.suggest_group('red_kite', []), (['Props/Kites'], True))
        s.app.settings.change({'starter_categories': False})
        s.i.changed()
        s.assertEqual(s.i.engine('m_lib').groups, ['Props/Drones', 'Props/Kites'])
        s.assertIn('drone', tags.tags('Props/Drones/quad'))
        put(s.d, 'tags.json', text='{"Props/Drones": "flying -prop", "Props/Kites": 5}')
        type(s.app)(s.d)
        s.assertEqual(sorted(tags.tags('Props/Drones/quad')), ['flying', 'quad'])
        put(s.d, 'tags.json', text='{"Props')
        type(s.app)(s.d)
        s.assertIn('drone', tags.tags('Props/Drones/quad'))

    def test_page_questions(s):
        with s.assertRaises(data.Problem):
            s.i.do_item('77')
        s.assertEqual(s.i.do_state('no such')['lib'], 'm_lib')
        s.assertEqual(s.i.file('wrong', 'preview', '1'), '')
        s.app.libraries.change('m_lib', off=True)
        s.i.changed()
        s.assertEqual([x['id'] for x in s.i.do_state()['libraries']], ['t_lib'])
        s.app.libraries.change('t_lib', off=True)
        s.assertEqual(s.i.do_state()['libraries'], [])


class Names(unittest.TestCase):
    def test_small_helpers(s):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = lambda n, b: (open(os.path.join(d, n), 'wb').write(b), os.path.join(d, n))[1]
            good = png(1)
            s.assertEqual([base.damaged(p('a.png', good)), base.damaged(p('b.png', good[:-12])), base.damaged(p('c.png', b'')), base.damaged(p('d.jpg', good)), base.damaged(p('e.tga', b'x'))], [False, True, True, False, False])
            os.makedirs(os.path.join(d, 'w', 'x'))
            f = p(os.path.join('w', 'x', 'r.txt'), b'1')
            os.chmod(f, 0o444)
            base.wipe(os.path.join(d, 'w'))
            base.wipe(os.path.join(d, 'not there'))
            s.assertFalse(os.path.exists(os.path.join(d, 'w')))
        s.assertEqual(base.slug('Café Größe 木'), 'Cafe_Gro_e')
        s.assertIn('full', base.explain(OSError(28, 'x')))

    def test_names(s):
        F = ['T_Crate_BaseColor.1001.png', 'T_Crate_BaseColor.1002.png', 'T_Crate_Rough.1001.png', 'T_Crate_Rough.1002.png']
        s.assertEqual(sorted(texnames.names(F, '<map>_<UDIM>', 'crate').values()), ['baseColor_1001.png', 'baseColor_1002.png', 'roughness_1001.png', 'roughness_1002.png'])


class Scripts(unittest.TestCase):
    def test_all_there(s):
        import re
        d = os.path.join(os.path.dirname(engine.__file__), 'blender')
        for f in [os.path.join(d, x) for x in os.listdir(d)] + [os.path.join(os.path.dirname(d), x) for x in ('engine.py', 'kinds.py')]:
            if f.endswith('.py'):
                with open(f, encoding='utf-8') as h:
                    t = h.read()
                compile(t, f, 'exec')
                for n in re.findall(r"(?:__file__\)\),|\.blender\()'(\w+\.\w+)'", t):
                    s.assertTrue(os.path.isfile(os.path.join(d, n)), f'{n}, needed by {f}')


if __name__ == '__main__':
    unittest.main()
