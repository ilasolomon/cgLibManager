"""The organizer, on temporary folders and without Blender: moving, undoing, finding problems, sorting, and what happens when something goes wrong in the middle."""
import io
import json
import os
import shutil
import sys
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Case, put
from test_importer import NONE, png
from app import data, libraries, server, system
from app.importer import engine
from app.organizer import journal, moves

USDA = '''#usda 1.0
(
    defaultPrim = "%(n)s"
)

def Xform "%(n)s" (
    assetInfo = {
        asset identifier = @./%(n)s.usda@
        string name = "%(n)s"
    }
    prepend payload = @./geometry/%(n)s_geo.usd@
    references = [
        @./material/%(n)s_mtlx.usda@
    ]
)
{
    rel a = </%(n)s/mtl>
}
'''


def tree(d):
    """everything in a folder, to compare it later"""
    O = {}
    for r, D, F in os.walk(d):
        for x in D:
            O[os.path.relpath(os.path.join(r, x), d) + os.sep] = None
        for f in F:
            with open(os.path.join(r, f), 'rb') as h:
                O[os.path.relpath(os.path.join(r, f), d)] = h.read()
    return O


class Org(Case):
    def setUp(s):
        super().setUp()
        s.binned = {}
        for m, k, v in ((engine.programs, 'found', lambda x: NONE), (system, 'any_tar', lambda: ''), (system, 'trash', s.bin), (system, 'in_trash', s.in_bin), (system, 'untrash', s.unbin)):
            p = mock.patch.object(m, k, v)
            p.start()
            s.addCleanup(p.stop)
        for l in ('m_lib', 'n_lib', 't_lib', 'mat_lib'):
            os.makedirs(s.p('lib', l))
        s.start()
        s.app.libraries.add([dict(path=s.p('lib', l), kind=k) for l, k in (('m_lib', 'models'), ('n_lib', 'models'), ('t_lib', 'textures'), ('mat_lib', 'materials'))] + [dict(path=s.p('cg', 'maya_lib'), kind='any')])

    def start(s):
        s.app = server.App(s.d)
        s.app.filed = lambda: s.app.tools['organizer'].shelf.forget()
        s.o = s.app.tools['organizer']
        s.c = s.app.tools['catalog']

    # a Recycle Bin of our own
    def bin(s, L):
        os.makedirs(s.p('bin'), exist_ok=True)
        for p in L:
            k = s.p('bin', str(len(s.binned) + 1))
            system.patient(os.rename, p, k)
            s.binned[k] = os.path.normcase(p)
        return True

    def in_bin(s, p, at=None):
        return next(((k, k) for k, v in reversed(list(s.binned.items())) if v == os.path.normcase(p) and os.path.exists(k)), None)

    def unbin(s, p, at=None):
        x = s.in_bin(p)
        if not x or os.path.exists(p):
            return False
        os.rename(x[0], p)
        return True

    def lib(s, *a):
        return s.p('lib', 'm_lib', *a)

    def asset(s, path, lib='m_lib', **m):
        n = path.split('/')[-1]
        d = s.p('lib', lib, *path.split('/'))
        put(d, n + '.usda', text=USDA % dict(n=n))
        put(d, 'geometry', n + '_geo.usd', text='geo ' + n)
        put(d, 'material', n + '_mtlx.usda', text='#usda 1.0\n(\n defaultPrim = "%s"\n)\ndef "%s"\n{\n a = @../textures/col.png@\n}\n' % (n, n))
        put(d, 'source', n + '.obj', text='mtllib some.mtl\nv 0 0 0 ' + n * 2000)
        put(d, 'source', 'some.mtl', text='newmtl x\nmap_Kd ../textures/col.png\n')
        with open(os.path.join(d, 'thumbnail.jpg'), 'wb') as f:
            f.write(b'\xff\xd8 pic \xff\xd9')
        os.makedirs(os.path.join(d, 'textures'), exist_ok=True)
        with open(os.path.join(d, 'textures', 'col.png'), 'wb') as f:
            f.write(png(1))
        g = path.rpartition('/')[0]
        put(d, 'metadata.json', text=json.dumps({**dict(name=n, group=g, path=path, tags=sorted(moves.group_tags(g) | moves.name_tags(n) | {'mine'}), note='', source_file=f'source/{n}.obj',
                                                       usd=[dict(composed=n + '.usda', geometry=f'geometry/{n}_geo.usd', materialx=f'material/{n}_mtlx.usda')]), **m}))
        return d

    def read(s):
        s.c._again.set()
        s.c._read()

    def meta(s, *a):
        return data.read(s.lib(*a, 'metadata.json'), {})

    def wait(s):
        for _ in range(1000):
            if not s.o.busy:
                return s.o.result
            time.sleep(.01)
        s.fail('still working')

    def do(s, what, *a, **k):
        getattr(s.o, 'do_' + what)(*a, **k)
        return s.wait()

    def undo(s, n=0):
        return s.do('undo', s.o.do_history()['changes'][n]['op'])

    def links_work(s, d):
        for r, _, F in os.walk(d):
            for f in F:
                if f.endswith('.usda'):
                    for m in moves.REF.finditer(moves.read_text(os.path.join(r, f))):
                        s.assertTrue(os.path.exists(os.path.join(r, m[1])), (f, m[1]))


class Moves(Org):
    def test_move_and_undo(s):
        s.asset('Props/Chairs/red_chair')
        s.read()
        s.c.do_note('m_lib/Props/Chairs/red_chair', 'keep me')
        s.c.do_picture('m_lib/Props/Chairs/red_chair', hide=True)
        was = tree(s.lib())
        r = s.do('move', ['m_lib/Props/Chairs/red_chair'], 'n_lib', 'Vehicles/Cars')
        s.assertEqual((r['text'], r['problems']), ('1 asset moved to Vehicles/Cars', []))
        m = data.read(s.p('lib', 'n_lib', 'Vehicles', 'Cars', 'red_chair', 'metadata.json'), {})
        s.assertEqual((m['group'], m['path'], m['note']), ('Vehicles/Cars', 'Vehicles/Cars/red_chair', 'keep me'))
        s.assertTrue({'vehicle', 'car', 'mine', 'red', 'chair'} <= set(m['tags']) and 'furniture' not in m['tags'], m['tags'])
        s.assertEqual(list(s.c.notes), ['n_lib/Vehicles/Cars/red_chair'])
        s.assertIn('n_lib/Vehicles/Cars/red_chair', s.c.of['n_lib']['entries'])
        s.c.do_tags(['n_lib/Vehicles/Cars/red_chair'], ['added_later'])
        s.assertEqual(s.undo()['problems'], [])
        now = tree(s.lib())
        k = os.path.join('Props', 'Chairs', 'red_chair', 'metadata.json')
        a, b = json.loads(was.pop(k)), json.loads(now.pop(k))
        s.assertEqual(now, was)
        s.assertEqual({**a, 'tags': sorted(a['tags'] + ['added_later'])}, b)            # what was added in the meantime stays
        s.assertEqual(list(s.c.notes), ['m_lib/Props/Chairs/red_chair'])
        s.assertEqual(os.listdir(s.p('lib', 'n_lib')), [])
        s.assertEqual(s.o.do_history()['changes'][0]['undone'], 1)

    def test_rename_follows_inside(s):
        d = s.asset('Props/Chairs/old_chair')
        was = tree(s.lib())
        p = s.o.do_plan(['m_lib/Props/Chairs/old_chair'], name='Neue Bank', what='rename')['items'][0]
        s.assertIn(('old_chair.usda', 'neue_bank.usda'), p['files'])
        r = s.do('rename', 'm_lib/Props/Chairs/old_chair', 'Neue Bank')
        s.assertEqual(r['problems'], [])
        d = s.lib('Props', 'Chairs', 'neue_bank')
        s.assertEqual(sorted(tree(d)), sorted(x.replace('/', os.sep) for x in ('geometry/', 'material/', 'source/', 'textures/', 'geometry/neue_bank_geo.usd', 'material/neue_bank_mtlx.usda', 'metadata.json', 'neue_bank.usda',
                                                                              'source/neue_bank.obj', 'source/some.mtl', 'textures/col.png', 'thumbnail.jpg')))
        s.links_work(d)
        t = moves.read_text(os.path.join(d, 'neue_bank.usda'))
        s.assertNotIn('old_chair', t)
        s.assertIn('defaultPrim = "neue_bank"', t)
        s.assertIn('</neue_bank/mtl>', t)
        m = s.meta('Props', 'Chairs', 'neue_bank')
        s.assertEqual((m['source_file'], m['usd'][0]['geometry']), ('source/neue_bank.obj', 'geometry/neue_bank_geo.usd'))
        s.assertTrue({'neue', 'bank'} <= set(m['tags']) and 'old' not in m['tags'])
        s.assertEqual(s.undo()['problems'], [])
        now = tree(s.lib())
        k = os.path.join('Props', 'Chairs', 'old_chair', 'metadata.json')
        s.assertEqual(json.loads(was.pop(k)), json.loads(now.pop(k)))
        s.assertEqual(now, was)

    def test_only_capitals_change(s):
        s.asset('Props/Chairs/Chair')
        r = s.do('rename', 'm_lib/Props/Chairs/Chair', 'chair')
        s.assertEqual((r['problems'], os.listdir(s.lib('Props', 'Chairs'))), ([], ['chair']))
        s.asset('Props/Chairs/bench')
        with s.assertRaisesRegex(data.Problem, 'exists already'):
            s.o.do_rename('m_lib/Props/Chairs/bench', 'CHAIR')

    def test_refused(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Beds/a')
        s.asset('Props/Beds/b')
        s.asset('Wood/Oak/w', 't_lib', kind='textures')
        for bad, (i, l, g) in {'exists already': ('Props/Chairs/a', 'm_lib', 'Props/Beds'), 'there already': ('Props/Chairs/a', 'm_lib', 'Props/Chairs'), 'different kinds': ('Props/Chairs/a', 't_lib', 'Wood/Oak'),
                               'itself an asset': ('Props/Chairs/a', 'm_lib', 'Props/Beds/b'), 'subcategory': ('Props/Chairs/a', 'm_lib', 'Newone'), 'shown as it is': ('Props/Chairs/a', 'maya_lib', 'x/y'),
                               'not there any more': ('Props/Chairs/zz', 'm_lib', 'Props/Beds')}.items():
            with s.assertRaisesRegex(data.Problem, bad):
                s.o.do_move(['m_lib/' + i], l, g)
        for i in ('m_lib/Props', 'm_lib/Props/Chairs', 'm_lib/../m_lib/Props/Chairs/a', 'm_lib/', 'maya_lib/robot', 'm_lib/Props/Chairs/a/source'):
            with s.assertRaises(data.Problem):
                s.o.do_remove([i])
        s.assertTrue(os.path.isdir(s.lib('Props', 'Chairs', 'a')))
        r = s.do('move', ['t_lib/Wood/Oak/w'], 'mat_lib', 'Wood/Oak')           # textures and materials may change places
        s.assertEqual((r['problems'], data.read(s.p('lib', 'mat_lib', 'Wood', 'Oak', 'w', 'metadata.json'), {})['kind']), ([], 'materials'))

    def test_several_with_one_name(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Beds/a')
        s.asset('Props/Beds/c')
        r = s.do('move', ['m_lib/Props/Chairs/a', 'm_lib/Props/Beds/a', 'm_lib/Props/Beds/c'], 'm_lib', 'Vehicles/Cars')
        s.assertIn('2 assets moved', r['text'])
        s.assertIn('exists already', r['problems'][0])
        s.assertTrue(os.path.isdir(s.lib('Props', 'Beds', 'a')))

    @unittest.skipUnless(os.name == 'nt', 'only Windows locks open files')
    def test_open_file_leaves_all_as_it_was(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Chairs/b')
        was = tree(s.lib())
        with open(s.lib('Props', 'Chairs', 'a', 'source', 'a.obj')) as f:
            r = s.do('move', ['m_lib/Props/Chairs/a', 'm_lib/Props/Chairs/b'], 'n_lib', 'Vehicles/Cars')
            s.assertRegex(r['problems'][0], 'Props/Chairs/a.*in use')
            s.assertIn('1 asset moved', r['text'])
            r = s.do('remove', ['m_lib/Props/Chairs/a'])
            s.assertRegex(r['problems'][0], 'in use')
        s.undo()
        s.assertEqual({k: v for k, v in tree(s.lib()).items() if 'metadata' not in k}, {k: v for k, v in was.items() if 'metadata' not in k})

    def test_failure_inside_is_taken_back(s):
        s.asset('Props/Chairs/a')
        was = tree(s.p('lib'))
        for name in ('write', 'read'):
            real = getattr(data, name)

            def bad(p, *a, **k):
                if p.endswith('metadata.json') and 'zz' in p:
                    raise data.Problem('no writing here')
                return real(p, *a, **k)
            with mock.patch.object(data, 'write', bad) if name == 'write' else mock.patch.object(journal, 'put', mock.Mock(side_effect=OSError(28, 'full'))):
                r = s.do('rename', 'm_lib/Props/Chairs/a', 'zz')
            s.assertRegex(r['problems'][0], 'no writing here|drive is full')
            s.assertEqual(tree(s.p('lib')), was)
        s.assertEqual(s.o.do_history()['changes'], [])

    def test_remove_and_undo(s):
        s.asset('Props/Chairs/a')
        s.read()
        s.c.do_picture('m_lib/Props/Chairs/a', hide=True)
        was = tree(s.lib())
        r = s.do('remove', ['m_lib/Props/Chairs/a'])
        s.assertEqual((r['text'], r['problems'], s.c.notes, s.c.of['m_lib']['entries']), ('1 asset removed', [], {}, {}))
        s.asset('Props/Chairs/a')                       # something else with this name in the meantime
        r = s.undo()
        s.assertIn('taken by something else', r['problems'][0])
        shutil.rmtree(s.lib('Props', 'Chairs', 'a'))
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual(tree(s.lib()), was)
        s.assertEqual(s.c.notes, {'m_lib/Props/Chairs/a': {'picture': False}})

    def test_emptied_bin(s):
        s.asset('Props/Chairs/a')
        s.do('remove', ['m_lib/Props/Chairs/a'])
        shutil.rmtree(s.p('bin'))
        s.assertRegex(s.undo()['problems'][0], 'any more')

    def test_no_recycle_bin(s):
        s.asset('Props/Chairs/a')
        was = tree(s.lib())
        with mock.patch.object(system, 'trash', lambda L: False):
            r = s.do('remove', ['m_lib/Props/Chairs/a'])
        s.assertIn('_removed', r['problems'][0])
        s.assertTrue(os.path.isdir(s.lib('_removed', 'a')))
        s.read()
        s.assertEqual(s.c.of['m_lib']['entries'], {})
        s.assertEqual(s.undo()['problems'], [])
        os.rmdir(s.lib('_removed'))
        s.assertEqual(tree(s.lib()), was)

    def test_group(s):
        s.asset('Props/chairs old/a')
        s.asset('Props/chairs old/sub/b')
        put(s.lib('Props', 'chairs old', 'list.txt'))
        was = tree(s.lib())
        r = s.do('group', 'm_lib', 'Props/chairs old', 'Props/Seats')
        s.assertEqual(r['problems'], [])
        s.assertEqual((s.meta('Props', 'Seats', 'a')['group'], s.meta('Props', 'Seats', 'sub', 'b')['path']), ('Props/Seats', 'Props/Seats/sub/b'))
        s.assertTrue(os.path.isfile(s.lib('Props', 'Seats', 'list.txt')))
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual(sorted(tree(s.lib())), sorted(was))
        s.asset('Props/Beds/c')
        s.asset('Props/Beds/a')
        r = s.do('group', 'm_lib', 'Props/chairs old', 'Props/Beds')            # joined; one name is taken
        s.assertIn('already has something called a', r['problems'][0])
        s.assertTrue(os.path.isdir(s.lib('Props', 'Beds', 'sub', 'b')) and os.path.isdir(s.lib('Props', 'chairs old', 'a')))
        with s.assertRaisesRegex(data.Problem, 'into itself'):
            s.o.do_group('m_lib', 'Props/Beds', 'Props/Beds/More')
        r = s.do('group', 'm_lib', 'Props/Beds', 'Props/beds')
        s.assertEqual((r['problems'], 'beds' in os.listdir(s.lib('Props'))), ([], True))

    def test_undo_out_of_order(s):
        s.asset('Props/Chairs/a')
        s.do('move', ['m_lib/Props/Chairs/a'], 'm_lib', 'Vehicles/Cars')
        s.do('rename', 'm_lib/Vehicles/Cars/a', 'b')
        r = s.undo(1)
        s.assertIn('Undo the later change first', r['problems'][0])
        s.assertEqual((s.undo(0)['problems'], s.undo(1)['problems']), ([], []))
        s.assertTrue(os.path.isfile(s.lib('Props', 'Chairs', 'a', 'a.usda')))

    def test_unreadable_metadata(s):
        s.asset('Props/Chairs/a')
        put(s.lib('Props', 'Chairs', 'a', 'metadata.json'), text='{"name": ')
        s.assertEqual(s.do('move', ['m_lib/Props/Chairs/a'], 'm_lib', 'Vehicles/Cars')['problems'], [])
        with open(s.lib('Vehicles', 'Cars', 'a', 'metadata.json')) as f:
            s.assertEqual(f.read(), '{"name": ')


class Drives(Org):
    """to another drive; here that is only acted out"""
    def setUp(s):
        super().setUp()
        p = mock.patch.object(journal, 'one_drive', lambda a, b: ('m_lib' in a) == ('m_lib' in b))
        p.start()
        s.addCleanup(p.stop)
        s.asset('Props/Chairs/a')
        s.was = tree(s.lib())

    def test_there_and_back(s):
        s.assertEqual(s.do('move', ['m_lib/Props/Chairs/a'], 'n_lib', 'Vehicles/Cars')['problems'], [])
        s.assertFalse(os.path.exists(s.lib('Props', 'Chairs', 'a')))
        s.assertEqual(len(s.binned), 1)
        s.assertEqual(s.undo()['problems'], [])
        now = tree(s.lib())
        s.assertEqual(sorted(now), sorted(s.was))
        s.assertEqual(json.loads(now[os.path.join('Props', 'Chairs', 'a', 'metadata.json')]), json.loads(s.was[os.path.join('Props', 'Chairs', 'a', 'metadata.json')]))
        s.assertEqual(tree(s.p('lib', 'n_lib')), {})

    def fails(s, **k):
        with mock.patch.object(shutil, **k) if 'target' not in k else mock.patch.object(**k):
            r = s.do('move', ['m_lib/Props/Chairs/a'], 'n_lib', 'Vehicles/Cars')
        s.assertEqual((tree(s.lib()), tree(s.p('lib', 'n_lib'))), (s.was, {}))
        return r['problems'][0]

    def test_full_or_wrong_copy(s):
        s.assertIn('free space', s.fails(attribute='disk_usage', new=lambda d: mock.Mock(free=10)))
        real = shutil.copy2

        def full(a, b):
            if b.endswith('thumbnail.jpg'):
                raise OSError(28, 'no space')
            return real(a, b)
        s.assertIn('drive is full', s.fails(attribute='copy2', new=full))

        def short(a, b):
            real(a, b)
            if b.endswith('.obj'):
                with open(b, 'r+') as f:
                    f.write('X')
        s.assertIn('not copied correctly', s.fails(attribute='copy2', new=short))

    def test_no_bin_there(s):
        with mock.patch.object(system, 'trash', lambda L: False):
            s.do('move', ['m_lib/Props/Chairs/a'], 'n_lib', 'Vehicles/Cars')
        s.assertTrue(os.path.isdir(s.lib('_removed', 'a')))


class Cut(Org):
    """the program is stopped at every possible moment, and started again"""
    def cut_everywhere(s, act, far=False):
        class Off(BaseException):
            pass
        base = tree(s.p('lib'))
        for n in range(1, 200):
            count = [0]
            real = journal.Journal._write

            def write(j, sure=False, **k):
                count[0] += 1
                if count[0] == n:
                    raise Off()                 # before this line is written
                real(j, sure, **k)

            def back(j, *a, **k):
                raise Off()
            with mock.patch.object(journal.Journal, '_write', write), mock.patch.object(journal.Journal, '_back', back), mock.patch.object(journal.Journal, 'done', lambda j, op: None):
                try:
                    act()
                    ended = True
                except Off:
                    ended = False
            if ended:
                s.assertGreater(n, 5)
                return n
            s.start()                           # a new start of the program
            s.o.begin()
            r = s.wait()
            now = tree(s.p('lib'))
            mk = [k for k in base if k.endswith('metadata.json')]
            s.assertEqual({k: json.loads(now.pop(k, 'null')) for k in mk}, {k: json.loads(base[k]) for k in mk}, n)
            s.assertEqual(now, {k: v for k, v in base.items() if k not in mk}, f'stopped at {n}: {r}')
            for k in mk:
                with open(s.p('lib', k), 'wb') as f:
                    f.write(base[k])

    def direct(s, fn):
        """in this thread, so that the exception arrives here"""
        def act():
            op = s.o.log.begin('x')
            with s.o.log.item(op, 'a', ['m_lib'], s.lib()) as it:
                fn(it)
        return act

    def test_move_rename(s):
        s.asset('Props/Chairs/a')
        L = {x['id']: x for x in s.app.libraries.list}
        s.cut_everywhere(s.direct(lambda it: moves.relocate(it, 'Props/Chairs/a', L['m_lib'], L['n_lib'], 'Vehicles/Cars', 'b')))

    def test_remove(s):
        s.asset('Props/Chairs/a')

        def act(it):
            moves.remove(it, 'Props/Chairs/a', s.app.libraries.get('m_lib'))
            it.write(s.lib('Props', 'x.txt'), b'1')
        s.cut_everywhere(s.direct(act))

    def test_other_drive(s):
        s.asset('Props/Chairs/a')
        L = {x['id']: x for x in s.app.libraries.list}
        with mock.patch.object(journal, 'one_drive', lambda a, b: ('m_lib' in a) == ('m_lib' in b)):
            s.cut_everywhere(s.direct(lambda it: moves.relocate(it, 'Props/Chairs/a', L['m_lib'], L['n_lib'], 'Vehicles/Cars', 'b')))

    def test_clearing_a_copy_cut_off(s):
        """the original never left, and only half of the copy is still there"""
        s.asset('Props/Chairs/a')
        was = tree(s.p('lib'))
        op = s.o.log.begin('x')
        L = {x['id']: x for x in s.app.libraries.list}
        with mock.patch.object(journal, 'one_drive', lambda a, b: False), mock.patch.object(journal.Journal, '_back', mock.Mock(side_effect=KeyboardInterrupt)), mock.patch.object(journal.Journal, 'throw', mock.Mock(side_effect=KeyboardInterrupt)):
            with s.assertRaises(KeyboardInterrupt):
                with s.o.log.item(op, 'a', ['m_lib', 'n_lib'], s.lib()) as it:
                    moves.relocate(it, 'Props/Chairs/a', L['m_lib'], L['n_lib'], 'Vehicles/Cars', 'b')
        os.remove(s.p('lib', 'n_lib', 'Vehicles', 'Cars', 'b', 'thumbnail.jpg'))
        s.start()
        s.o.begin()
        s.assertIn('back as it was', s.wait()['text'])
        s.assertEqual(tree(s.p('lib')), was)

    def test_undo_cut_off(s):
        """stopped anywhere while a change is put back: the next start finishes that"""
        class Off(BaseException):
            pass
        far = mock.patch.object(journal, 'one_drive', lambda a, b: ('m_lib' in a) == ('m_lib' in b))
        for away in (False, True):
            for n in range(1, 100):
                shutil.rmtree(s.p('lib'))
                for l in ('m_lib', 'n_lib', 't_lib', 'mat_lib'):
                    os.makedirs(s.p('lib', l))
                s.asset('Props/Chairs/a')
                was = tree(s.lib())
                L = {x['id']: x for x in s.app.libraries.list}
                far.start() if away else None
                op = s.o.log.begin('x')
                with s.o.log.item(op, 'a', ['m_lib', 'n_lib'], s.lib()) as it:
                    moves.relocate(it, 'Props/Chairs/a', L['m_lib'], L['n_lib'], 'Vehicles/Cars', 'b')
                s.o.log.done(op)
                count, real = [0], journal.Journal._write

                def write(j, sure=False, **k):
                    count[0] += 1
                    if count[0] == n:
                        raise Off()
                    real(j, sure, **k)
                with mock.patch.object(journal.Journal, '_write', write):
                    try:
                        s.o.log.undo(op)
                        ended = True
                    except Off:
                        ended = False
                s.start()
                s.o.begin()
                s.wait()
                if n == 1:
                    s.assertEqual(s.undo()['problems'], [])          # nothing had begun
                now = tree(s.lib())
                k = os.path.join('Props', 'Chairs', 'a', 'metadata.json')
                s.assertIn(k, now, (away, n, s.o.result, tree(s.p('lib', 'n_lib')).keys()))
                s.assertEqual(json.loads(now.pop(k)), json.loads(was.pop(k)), n)
                s.assertEqual((now, tree(s.p('lib', 'n_lib'))), (was, {}), n)
                far.stop() if away else None
                if ended:
                    break
            s.assertGreater(n, 8)

    def test_drive_away_at_the_next_start(s):
        s.asset('Props/Chairs/a')
        op = s.o.log.begin('x')
        L = {x['id']: x for x in s.app.libraries.list}
        with mock.patch.object(journal.Journal, '_back', mock.Mock(side_effect=KeyboardInterrupt)):
            with s.assertRaises(KeyboardInterrupt):
                with s.o.log.item(op, 'a', ['m_lib'], s.lib()) as it:
                    moves.relocate(it, 'Props/Chairs/a', L['m_lib'], L['m_lib'], 'Vehicles/Cars', 'b')
                    raise KeyboardInterrupt
        os.rename(s.lib(), s.p('away'))
        s.start()
        s.o.begin()
        s.assertIn('when its drive is there again', s.wait()['text'])
        os.rename(s.p('away'), s.lib())
        s.start()
        s.o.begin()
        s.assertIn('back as it was', s.wait()['text'])
        s.assertTrue(os.path.isfile(s.lib('Props', 'Chairs', 'a', 'a.usda')))

    def test_log_with_half_a_line(s):
        s.asset('Props/Chairs/a')
        s.do('rename', 'm_lib/Props/Chairs/a', 'b')
        with open(s.p('data', 'organizer-log.jsonl'), 'a') as f:
            f.write('{"op": "2028')
        s.start()
        s.assertEqual(s.do('rename', 'm_lib/Props/Chairs/b', 'c')['problems'], [])
        s.start()
        s.assertEqual([s.undo(0)['problems'], s.undo(1)['problems']], [[], []])
        s.assertTrue(os.path.isfile(s.lib('Props', 'Chairs', 'a', 'a.usda')))


class Problems(Org):
    def check(s, *want, libs=('m_lib',)):
        r = s.do('check', list(libs), want or list(__import__('app.organizer.checks', fromlist=['x']).CHECKS))
        s.assertEqual(r['problems'], [])
        s.assertFalse(os.path.exists(s.p('data', 'errors.log')))
        return s.o.do_checks()['found']

    def fix(s, F):
        r = s.do('fix', [f['id'] for f in F])
        s.assertEqual(r['problems'], [])
        s.assertFalse(os.path.exists(s.p('data', 'errors.log')))
        return r

    def test_nothing_wrong(s):
        s.asset('Props/Chairs/a')
        was = tree(s.p('lib'))
        s.assertEqual(s.check(), [])
        s.assertEqual(tree(s.p('lib')), was)

    def test_renamed_by_hand(s):
        s.asset('Props/Chairs/a')
        s.read()
        s.c.do_picture('m_lib/Props/Chairs/a', hide=True)
        os.makedirs(s.lib('Vehicles', 'Cars'))
        os.rename(s.lib('Props', 'Chairs', 'a'), s.lib('Vehicles', 'Cars', 'z'))
        F = s.check('moved')
        s.assertEqual(len(F), 1)
        s.assertTrue(F[0]['sure'])
        s.fix(F)
        m = s.meta('Vehicles', 'Cars', 'z')
        s.assertEqual((m['path'], m['usd'][0]['composed']), ('Vehicles/Cars/z', 'z.usda'))
        s.links_work(s.lib('Vehicles', 'Cars', 'z'))
        s.assertEqual(list(s.c.notes), ['m_lib/Vehicles/Cars/z'])
        s.assertEqual(s.check('moved'), [])

    def test_copied_by_hand(s):
        s.asset('Props/Chairs/a')
        shutil.copytree(s.lib('Props', 'Chairs', 'a'), s.lib('Props', 'Chairs', 'a - Copy'))
        F = s.check()
        s.assertEqual(sorted({f['check'] for f in F}), ['moved', 'names', 'twice'])
        t = next(f for f in F if f['check'] == 'twice')
        s.assertEqual((t['ids'], t['fix']), (['m_lib/Props/Chairs/a', 'm_lib/Props/Chairs/a - Copy'], False))
        s.fix([f for f in F if f['check'] in ('moved', 'names')])
        s.fix(s.check('moved'))
        s.links_work(s.lib('Props', 'Chairs', 'a_copy'))
        s.assertEqual(s.check('moved', 'names'), [])
        t = s.check('twice')[0]
        s.do('keep', t['id'], 'm_lib/Props/Chairs/a')
        s.assertEqual(os.listdir(s.lib('Props', 'Chairs')), ['a'])

    def test_details_missing_or_damaged(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Chairs/b')
        os.remove(s.lib('Props', 'Chairs', 'a', 'metadata.json'))
        put(s.lib('Props', 'Chairs', 'b', 'metadata.json'), text='{oops')
        F = s.check()
        s.assertEqual(sorted((f['check'], f['sure']) for f in F), [('badmeta', False), ('nometa', True)])
        s.fix(F)
        s.assertEqual((s.meta('Props', 'Chairs', 'a')['name'], s.meta('Props', 'Chairs', 'b')['group']), ('a', 'Props/Chairs'))
        s.assertTrue(os.path.isfile(s.lib('Props', 'Chairs', 'b', 'metadata.damaged.json')))
        s.assertEqual(s.undo()['problems'], [])
        with open(s.lib('Props', 'Chairs', 'b', 'metadata.json')) as f:
            s.assertEqual(f.read(), '{oops')

    def test_links(s):
        d = s.asset('Props/Chairs/a')
        os.makedirs(d + '/textures/jpg')
        os.rename(d + '/textures/col.png', d + '/textures/jpg/col.png')
        put(d, 'source', 'x.gltf', text='{"images": [{"uri": "my%20pic.png"}, {"uri": "data:image/png;base64,aaaa"}]}')
        os.rename(shutil.copy(d + '/textures/jpg/col.png', d + '/textures/t.png'), d + '/textures/my pic.png')
        os.remove(d + '/geometry/a_geo.usd')
        F = s.check('links')
        s.assertEqual(sorted((f['text'].split()[0], f['fix']) for f in F), [('a.usda', False), ('material/a_mtlx.usda', True), ('source/some.mtl', True), ('source/x.gltf', True)])
        s.fix([f for f in F if f['fix']])
        s.assertIn('@../textures/jpg/col.png@', moves.read_text(d + '/material/a_mtlx.usda'))
        s.assertRegex(moves.read_text(d + '/source/some.mtl'), r'map_Kd ../textures/jpg/col.png\r?\n')
        s.assertIn('"../textures/my%20pic.png"', moves.read_text(d + '/source/x.gltf'))
        s.assertEqual(len(s.check('links')), 1)

    def test_hidden(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Chairs/a/inner')
        s.asset('Props/Beds/b')
        put(s.lib('Props', 'Beds', 'thumbnail.jpg'))
        s.read()
        s.assertEqual(sorted(a['path'] for a in s.c.of['m_lib']['entries'].values()), ['Props/Beds', 'Props/Chairs/a'])
        F = s.check('hidden')
        s.assertEqual([(f['path'], f['fix']) for f in F], [('Props/Beds', True), ('Props/Chairs/a', True)])
        s.fix(F)
        s.read()
        s.assertEqual(sorted(a['path'] for a in s.c.of['m_lib']['entries'].values()), ['Props/Beds/b', 'Props/Chairs/a', 'Props/Chairs/inner'])
        s.assertEqual(s.meta('Props', 'Chairs', 'inner')['path'], 'Props/Chairs/inner')

    def test_archives(s):
        d = s.asset('Props/Chairs/a')
        for n, more in (('all.zip', {}), ('more.zip', {'other.txt': 'not here'})):
            with zipfile.ZipFile(os.path.join(d, 'source', n), 'w') as z:
                z.write(d + '/textures/col.png', 'maps/Renamed.png')
                for k, v in more.items():
                    z.writestr(k, v)
        put(d, 'source', 'x.zip')
        F = {f['text'].split(',')[0]: f['fix'] for f in s.check('archives')}
        s.assertEqual(F, {'source/all.zip': True, 'source/more.zip': False, 'source/x.zip': False})
        s.fix([f for f in s.check('archives') if f['fix']])
        s.assertFalse(os.path.exists(d + '/source/all.zip'))

    def test_identical_textures(s):
        d = s.asset('Props/Chairs/a')
        for n in ('col (1).png', 'sub/col.png', 'used.png', 'rough.png'):
            os.makedirs(os.path.dirname(d + '/textures/' + n), exist_ok=True)
            shutil.copy(d + '/textures/col.png', d + '/textures/' + n)
        put(d, 'source', 'x.ma', text='file "C:/somewhere/Used.png";')
        F = s.check('same')
        s.assertEqual([f['fix'] for f in F], [False, True])          # rough.png looks the same but has a name of its own
        s.assertIn('rough.png', F[0]['text'])
        s.fix(F[1:])
        s.assertEqual(sorted(tree(d + '/textures')), ['col.png', 'rough.png', 'sub' + os.sep, os.path.join('sub', 'col.png'), 'used.png'])        # the scene asks for col.png and used.png; which col.png cannot be known
        with open(d + '/source/packed.blend', 'wb') as f:
            f.write(b'\x28\xb5\x2f\xfd...')
        shutil.copy(d + '/textures/col.png', d + '/textures/b.png')
        s.assertEqual(s.check('same'), [])              # a packed scene may use it

    def test_nothing_to_render(s):
        put(s.p('lib', 'mat_lib', 'Wood', 'Oak', 'w', 'source', 'w.sbsar'))
        put(s.p('lib', 'mat_lib', 'Wood', 'Oak', 'w', 'metadata.json'), text='{"name": "w", "group": "Wood/Oak", "path": "Wood/Oak/w"}')
        for n, L in (('brushes', ('dots.png', 'lines.png')), ('oak', ('oak_color.png', 'oak_normal.png'))):
            for f in L:
                put(s.p('lib', 't_lib', 'Wood', 'Oak', n, 'textures', f), text=f)
            put(s.p('lib', 't_lib', 'Wood', 'Oak', n, 'metadata.json'), text=json.dumps(dict(name=n, group='Wood/Oak', path='Wood/Oak/' + n)))
        F = s.check('nopicture', 'nousd', libs=('mat_lib', 't_lib'))
        s.assertEqual(sorted((f['check'], f['path'], f['fix']) for f in F), [('nopicture', 'Wood/Oak/brushes', True), ('nopicture', 'Wood/Oak/oak', True), ('nopicture', 'Wood/Oak/w', False), ('nousd', 'Wood/Oak/oak', True)])

    def test_around(s):
        s.asset('Props/Chairs/a')
        os.makedirs(s.lib('Props', 'Chairs', 'a', 'converted', 'x'))
        os.makedirs(s.lib('Old', 'One', 'Two'))
        put(s.lib('_[dl]', 'x.zip'))
        put(s.lib('Props', 'note.pdf'))
        put(s.lib('Props', 'Stuff', 'model.fbx'))
        put(s.lib('Props', 'Chairs', '_b.part', 'x'))
        put(s.lib('single', 'metadata.json'), text='{"tags": []}')
        F = s.check('empty', 'loose', 'left', 'level')
        s.assertEqual(sorted((f['check'], f['path'], f['fix']) for f in F), [('empty', 'Old', True), ('empty', 'Props/Chairs/a', True), ('left', 'Props/Chairs/_b.part', True), ('level', 'single', False),
                                                                          ('loose', 'Props', False), ('loose', 'Props/Stuff', False)])
        s.fix([f for f in F if f['fix']])
        s.assertEqual(sorted((f['check'], f['path']) for f in s.o.do_checks()['found']), [('level', 'single'), ('loose', 'Props'), ('loose', 'Props/Stuff')])
        s.assertFalse(os.path.exists(s.lib('Old')) or os.path.exists(s.lib('Props', 'Chairs', '_b.part')) or os.path.exists(s.lib('Props', 'Chairs', 'a', 'converted')))
        s.assertEqual(s.undo()['problems'], [])
        s.assertTrue(os.path.isdir(s.lib('Old', 'One', 'Two')) and os.path.isdir(s.lib('Props', 'Chairs', 'a', 'converted', 'x')))

    def test_changed_since_it_was_found(s):
        s.asset('Props/Chairs/a')
        s.asset('Props/Chairs/b')
        for n in 'ab':
            os.remove(s.lib('Props', 'Chairs', n, 'metadata.json'))
        F = s.check('nometa')
        put(s.lib('Props', 'Chairs', 'a', 'metadata.json'), text='{"tags": ["by_hand"]}')
        shutil.rmtree(s.lib('Props', 'Chairs', 'b'))
        s.assertIn('2 were fine already', s.fix(F)['text'])
        s.assertEqual(s.meta('Props', 'Chairs', 'a'), {'tags': ['by_hand']})

    def test_odd_metadata(s):
        for i, m in enumerate(({'name': 5, 'path': None, 'tags': 'a b'}, {'path': '../../x'}, {'name': 'x', 'usd': 'none', 'source_file': 7}, {'path': 'Props\\Chairs\\c3'})):
            put(s.asset(f'Props/Chairs/c{i}'), 'metadata.json', text=json.dumps(m))
        F = s.check()
        s.fix([f for f in F if f['fix']])
        s.do('move', [f'm_lib/Props/Chairs/c{i}' for i in range(4)], 'm_lib', 'Vehicles/Cars')
        s.assertEqual(s.o.result['problems'], [])

    def test_hidden_categories_get_no_pictures(s):
        s.app.settings.change({'no_preview_groups': ['Props/Chairs']})
        for g in ('Chairs', 'Beds'):
            d = s.asset(f'Props/{g}/a')
            os.remove(d + '/thumbnail.jpg')
            os.remove(d + '/a.usda')
        s.assertEqual([(f['check'], f['path']) for f in s.check('nopicture', 'nousd')], [('nopicture', 'Props/Beds/a'), ('nousd', 'Props/Beds/a')])
        with s.assertRaisesRegex(data.Problem, 'Blender was not found'):
            s.o.do_fix([f['id'] for f in s.check('nopicture')])


class Loose(Org):
    def loose(s, *a):
        return s.p('stuff', *a)

    def look(s, lib='m_lib', folder=None, copy=False):
        r = s.do('look', folder or s.loose(), lib, copy)
        s.assertEqual(r['problems'], [])
        return s.o.do_sorting()

    def sort(s, L, **k):
        r = s.do('sort', [dict(id=x['id'], name=x['name'], group=x['group']) for x in L], **k)
        s.assertFalse(os.path.exists(s.p('data', 'errors.log')))
        return r

    def some(s):
        put(s.loose('cars', 'red bmw', 'BMW.obj'), text='mtllib BMW.mtl\nv 0 0 0\n')
        put(s.loose('cars', 'red bmw', 'BMW.mtl'), text='newmtl a\nmap_Kd maps/BMW_col.png\n')
        put(s.loose('cars', 'red bmw', 'license.txt'), text='author: Some One\n')
        os.makedirs(s.loose('cars', 'red bmw', 'maps'))
        os.makedirs(s.loose('cars', 'red bmw', 'old'))
        for f in ('maps/BMW_col.png', 'old/BMW_col.png'):
            with open(s.loose('cars', 'red bmw', *f.split('/')), 'wb') as h:
                h.write(png(3))
        put(s.loose('cars', 'red bmw', 'Thumbs.db'))
        put(s.loose('Kitchen Chair', 'source', 'model.gltf'), text='{"images": [{"uri": "../textures/a%20b.png"}]}')
        os.makedirs(s.loose('Kitchen Chair', 'textures'))
        with open(s.loose('Kitchen Chair', 'textures', 'a b.png'), 'wb') as h:
            h.write(png(4))
        put(s.loose('lamp.fbx'))
        put(s.loose('lamp_big.fbx'))
        put(s.loose('lamp_big_normal.png'))
        put(s.loose('notes.pdf'))
        put(s.loose('packed', 'x.zip'))
        put(s.loose('holiday', 'me.jpg'))

    def test_models(s):
        s.some()
        was = tree(s.loose())
        r = s.look()
        X = {x['place'].replace('\\', '/'): x for x in r['items']}
        s.assertEqual(sorted(X), ['.', 'Kitchen Chair', 'cars/red bmw', 'lamp.fbx'])
        s.assertEqual(sorted(p for p, _ in r['left']), ['holiday', 'notes.pdf', 'packed'])
        s.assertEqual((X['cars/red bmw']['group'], X['Kitchen Chair']['name']), ('Vehicles/Cars', 'kitchen_chair'))
        w = {f['file'].replace('\\', '/'): f['to'] for f in s.o.do_where(X['cars/red bmw']['id'], 'red bmw', 'Vehicles/Cars')['files']}
        s.assertEqual(w['BMW.obj'], 'source/red_bmw.obj')
        s.assertEqual(tree(s.loose()), was)             # looking changes nothing
        r = s.sort(X.values())
        s.assertEqual(r['problems'], [])
        d = s.lib('Vehicles', 'Cars', X['cars/red bmw']['name'])
        s.assertEqual(sorted(k for k in tree(d) if tree(d)[k] is not None), sorted(x.replace('/', os.sep) for x in ('license.txt', 'metadata.json', f'source/{X["cars/red bmw"]["name"]}.obj', 'source/BMW.mtl', 'textures/BMW_col.png')))
        s.assertIn('../textures/BMW_col.png', moves.read_text(d + '/source/BMW.mtl'))
        m = data.read(d + '/metadata.json', {})
        s.assertEqual((m['author'], m['group']), ('Some One', 'Vehicles/Cars'))
        s.assertEqual(sorted(tree(s.loose())), sorted(['cars' + os.sep, 'holiday' + os.sep, 'packed' + os.sep, 'notes.pdf', os.path.join('holiday', 'me.jpg'), os.path.join('packed', 'x.zip')]))
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual(tree(s.loose()), was)
        s.assertEqual(tree(s.lib()), {})

    def test_undo_after_the_details_changed(s):
        s.some()
        was = tree(s.loose())
        s.sort(s.look()['items'])
        s.read()
        s.c.do_tags(['m_lib/' + a['path'] for a in s.c.of['m_lib']['entries'].values()], ['mine'])
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual((tree(s.loose()), tree(s.lib())), (was, {}))
        s.assertEqual(sum('metadata.json' in v for v in s.binned.values()), 4)         # nothing that was typed is lost

    def test_copy_leaves_the_original(s):
        s.some()
        was = tree(s.loose())
        s.assertEqual(s.sort(s.look(copy=True)['items'])['problems'], [])
        s.assertEqual(tree(s.loose()), was)
        s.assertEqual(len(list(libraries.organized(s.app.libraries.get('m_lib'), s.app.settings))), 4)
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual((tree(s.lib()), tree(s.loose())), ({}, was))

    def test_other_drive(s):
        s.some()
        was = tree(s.loose())
        real = os.stat

        class Far:
            st_dev = 77

            def __init__(s, r):
                s.r = r

            def __getattr__(s, k):
                return getattr(s.r, k)

        def stat(p, *a, **k):
            r = real(p, *a, **k)
            return Far(r) if 'stuff' in str(p) else r
        with mock.patch.object(os, 'stat', stat):
            r = s.sort(s.look()['items'])
        s.assertEqual(r['problems'], [])
        s.assertFalse(os.path.exists(s.loose('Kitchen Chair')) or os.path.exists(s.loose('lamp.fbx')))
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual((tree(s.loose()), tree(s.lib())), (was, {}))

    def test_fails_in_the_middle(s):
        s.some()
        was = tree(s.loose())
        L = s.look()['items']
        with mock.patch.object(engine.Engine, 'credits', mock.Mock(side_effect=OSError(5, 'gone'))):
            r = s.sort(L)
        s.assertEqual(len(r['problems']), 4)
        s.assertEqual((tree(s.loose()), tree(s.lib())), (was, {}))

    def test_inside_the_library(s):
        s.asset('Props/Chairs/a')
        put(s.lib('Props', 'Chairs', 'my stool', 'stool.fbx'))
        put(s.lib('_[dl]', 'waiting', 'x.fbx'))
        r = s.look(folder=s.lib())
        s.assertEqual([(x['name'], x['group'], x['sure']) for x in r['items']], [('my_stool', 'Props/Chairs', True)])
        s.assertEqual(s.sort(r['items'])['problems'], [])
        s.assertEqual(sorted(os.listdir(s.lib('Props', 'Chairs'))), ['a', 'my_stool'])

    def test_finished_asset_from_elsewhere(s):
        d = s.asset('Props/Chairs/a', made_by='cgLib Manager', note='mine')
        os.makedirs(s.loose())
        os.rename(d, s.loose('some folder'))
        r = s.look()
        s.assertEqual([(x['name'], x['group'], x['whole']) for x in r['items']], [('a', 'Props/Chairs', True)])
        s.sort([dict(r['items'][0], group='Vehicles/Cars', name='b')])
        s.assertEqual((s.o.result['problems'], s.meta('Vehicles', 'Cars', 'b')['note'], s.meta('Vehicles', 'Cars', 'b')['path']), ([], 'mine', 'Vehicles/Cars/b'))
        s.links_work(s.lib('Vehicles', 'Cars', 'b'))

    def test_textures(s):
        for n in ('Wood_BaseColor.png', 'Wood_Normal.png', 'Wood_Roughness.png', 'license.txt'):
            put(s.loose('Oak Planks', n), text=n)
        put(s.loose('photo.jpg'))
        r = s.look('t_lib')
        s.assertEqual(len(r['items']), 2)
        was = tree(s.loose())
        s.assertEqual(s.sort(r['items'])['problems'], [])
        s.assertEqual(tree(s.loose()), {})
        s.assertEqual(s.undo()['problems'], [])
        s.assertEqual(tree(s.loose()), was)

    def test_refused(s):
        os.makedirs(s.lib('_[dl]'))
        for p, w in ((s.p('cg', 'maya_lib'), 'shown as it is'), (s.p('cg', 'maya_lib', 'robot'), 'shown as it is'), (s.p('lib'), 'lies in this folder'), (s.d, 'program or its data'), (s.lib('_[dl]'), 'downloads folder'), ('stuff', 'no folder'),
                     (os.path.expanduser('~'), 'home folder'), (os.path.abspath(os.sep), 'whole drive')):
            with s.assertRaisesRegex(data.Problem, w):
                s.o.do_look(p, 'm_lib')
        s.look(folder=s.p('cg', 'maya_lib'), copy=True)

    def test_same_name_twice(s):
        put(s.loose('a', 'chair', 'x.fbx'))
        put(s.loose('b', 'chair', 'x.fbx'))
        L = s.look()['items']
        s.assertEqual(sorted(x['name'] for x in L), ['chair', 'chair_2'])
        with s.assertRaisesRegex(data.Problem, 'twice'):
            s.o.do_sort([dict(id=x['id'], name='chair', group='Props/Chairs') for x in L])


class Together(Org):
    def test_one_thing_at_a_time(s):
        s.asset('Props/Chairs/a')
        with s.o.one:
            with s.assertRaisesRegex(data.Problem, 'still going on'):
                s.o.do_remove(['m_lib/Props/Chairs/a'])
        s.assertTrue(s.app.tools['organizer'].do_state()['busy'] == '')

    def test_windows_that_ask_for_all_sides(s):
        """the last window that asks gets its pictures; one that was closed late does not stop the next"""
        import threading
        for n in 'ab':
            s.asset('Props/Chairs/' + n)
        A, B, got = 'm_lib/Props/Chairs/a', 'm_lib/Props/Chairs/b', {}

        class Maker:
            def __init__(m, lib, stop, log):
                m.stop, m.stage, m.closed = stop, '', False

            def ways(m, a):
                if a.name == 'b' and m.quick or not m.stop.wait(20):
                    return dict(sheet=a.name)
                raise engine.Stopped()

            def close(m):
                m.closed = True
        Maker.quick = True
        ask = lambda id, w: threading.Thread(target=lambda: got.update({w: s.o.do_sides(id, w)}), daemon=True)

        def until(f):
            for _ in range(400):
                if f():
                    return
                time.sleep(.01)
            s.fail('took too long')
        with mock.patch.object(s.o, '_maker', Maker):
            with s.o.one:                                       # a turn is still being made
                s.o.title, s.o.i, s.o.n = 'Turning 3 models', 1, 3
                s.assertEqual(s.o.do_sides(A), dict(wait='Turning 3 models (1 of 3)'))
            ask(A, 'first').start()
            until(lambda: s.o.aside)
            s.o.do_enough('another')
            s.assertFalse(s.o.aside.stop.is_set())
            s.assertEqual(s.o.do_sides(B, 'second'), dict(wait=''))
            until(lambda: not s.o.aside)
            s.assertEqual(got, {'first': dict(stopped=True)})
            s.assertEqual(s.o.do_sides(B, 'second'), dict(sheet='b'))
            ask(A, 'third').start()
            until(lambda: s.o.aside)
            s.o.do_enough('third')
            until(lambda: 'third' in got)
            s.assertEqual(got['third'], dict(stopped=True))
            s.assertIsNone(s.o.aside)

    def test_import_waits_for_the_move(s):
        s.asset('Props/Chairs/a')
        i = s.app.tools['importer']
        s.addCleanup(i.end)
        e = i.engine('m_lib')
        A = s.p('ready')
        os.makedirs(A)
        import threading
        with s.app.libraries.hold(['m_lib']):
            t = threading.Thread(target=lambda: e.into_place(A, s.lib('Props', 'Chairs', 'a')) if False else s.hold_and_file(e, A))
            t.start()
            time.sleep(.2)
            s.assertTrue(os.path.isdir(A))
        t.join()
        s.assertFalse(os.path.isdir(A))

    def hold_and_file(s, e, A):
        with e.app.libraries.hold([e.id]):
            e.into_place(A, s.lib('Props', 'Chairs', 'new'))

    def test_works_without_the_other_tools(s):
        s.app.settings.change({'tools': {'catalog': False, 'importer': False}})
        s.asset('Props/Chairs/a')
        s.assertEqual([a['id'] for a in s.o.do_list()['assets']], ['m_lib/Props/Chairs/a'])
        s.assertEqual(s.do('rename', 'm_lib/Props/Chairs/a', 'b')['problems'], [])
        s.assertEqual([x['id'] for x in s.o.do_groups(['m_lib/Props/Chairs/b'])['libraries']], ['m_lib', 'n_lib'])

    def test_library_taken_off_or_away(s):
        s.asset('Props/Chairs/a')
        s.do('rename', 'm_lib/Props/Chairs/a', 'b')
        os.rename(s.lib(), s.p('away'))
        s.assertEqual(s.o.do_list(True)['away'], ['M'])
        with s.assertRaisesRegex(data.Problem, 'drive away'):
            s.o.do_rename('m_lib/Props/Chairs/b', 'c')
        r = s.undo()
        s.assertTrue(r['problems'])
        os.rename(s.p('away'), s.lib())
        s.app.libraries.forget('m_lib')
        s.assertEqual(s.undo()['problems'], [])
        s.assertTrue(os.path.isdir(s.lib('Props', 'Chairs', 'a')))


class Real(Case):
    @unittest.skipUnless(os.name == 'nt', 'the real Recycle Bin of Windows')
    def test_bin_and_back(s):
        put(s.t, 'Ünï thing', 'in', 'a.txt', text='hello')
        p = s.p('Ünï thing')
        s.assertTrue(system.trash([p]))
        s.assertFalse(os.path.exists(p))
        s.assertTrue(system.untrash(p, time.time()))
        with open(os.path.join(p, 'in', 'a.txt')) as f:
            s.assertEqual(f.read(), 'hello')
        s.assertIsNone(system.in_trash(p))


if __name__ == '__main__':
    unittest.main()
