"""Awkward combinations: importing while the catalog reads, libraries that people changed by hand, downloads that arrive half, drives that go away."""
import json
import os
import shutil
import sys
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import put
from test_importer import Import, png
from app import data, libraries, server, system
from app.importer import engine


class Together(Import):
    """uses the folders and helpers of test_importer, not its tests"""

    def lib(s, *a):
        return s.p('lib', 'm_lib', *a)

    def obj(s, *a, n=1):
        put(s.dl(*a), text='v %d 0 0\n' % n)

    def meta(s, *a, **m):
        put(s.lib(*a, 'metadata.json'), text=json.dumps(m))

    def run_all(s, lib='m_lib', **k):
        s.i.do_start([x['id'] for x in s.i.do_scan(lib)['items'] if x['status'] in ('new', 'ready')], **k)
        s.wait()
        return {x['name']: x for x in s.i.do_state(lib)['items']}

    def catalog(s):
        c = s.app.tools['catalog']
        c.refresh()
        for _ in range(300):
            time.sleep(.02)
            if not c._one.locked() and not c._again.is_set():
                break
        return {a['path'] for v in c.of.values() for a in v['entries'].values()}

    # ---- libraries that are organized only in part, or by hand
    def test_half_organized_folder_is_no_category(s):
        put(s.lib('Props', 'Chairs', 'thumbnail.jpg'))              # known by its picture only
        s.obj('chair_red', 'chair.obj')
        x = s.scan()['chair_red']
        s.form(x['id'])
        with s.assertRaisesRegex(data.Problem, 'itself an asset'):
            s.i.do_edit(x['id'], {'group': 'Props/Chairs'}) and s.i.do_start([x['id']])

    def test_what_is_imported_is_always_in_the_catalog(s):
        for g in ('Props/Chairs', 'Props/Furniture/Beds', 'New One/Sub'):
            s.obj('thing', 'thing.obj')
            f = s.form(s.scan()['thing']['id'])
            s.i.do_edit(s.scan()['thing']['id'], {'group': g})
            s.run_all()
        s.assertEqual({p for p in s.catalog() if 'thing' in p}, {'Props/Chairs/thing', 'Props/Furniture/Beds/thing', 'New_One/Sub/thing'}, f)

    def test_downloads_folder_with_a_plain_name(s):
        s.app.settings.change({'inbox': 'Downloads'})
        s.app.changed()
        put(s.lib('Downloads', 'crate', 'textures', 'a.png'))
        put(s.lib('Downloads', 'crate', 'crate.obj'))
        s.assertEqual([p for p in s.catalog() if 'crate' in p], [])
        s.assertEqual(s.i.shelf.of('models', True), [])
        s.assertEqual(libraries.count(s.app.libraries.get('m_lib'), s.app.settings), 0)
        s.assertEqual(list(s.scan()), ['crate'])

    def test_library_with_fewer_levels(s):
        s.meta('Chairs', 'red_chair', tags=['chair'])
        put(s.lib('Chairs', 'red_chair', 'source', 'a.obj'))
        put(s.lib('lonely', 'source', 'a.obj'))
        put(s.lib('lonely', 'textures', 'a.png'))
        put(s.lib('Trees', 'oak', 'textures', 'a.png'))             # a category, although an asset in it has textures
        s.assertEqual({p for p in s.catalog() if '/' in p or p == 'lonely'} - {'robot'}, {'Chairs/red_chair', 'lonely', 'Trees/oak'})
        s.i.changed()
        e = s.i.engine('m_lib')
        s.assertIn('Chairs', e.groups)
        s.assertNotIn('', e.groups)
        s.obj('blue_chair', 'c.obj')
        x = s.scan()['blue_chair']['id']
        s.form(x)
        s.i.do_edit(x, {'group': 'Chairs'})
        s.assertEqual(s.run_all()['blue_chair']['status'], 'done')
        s.assertIn('Chairs/blue_chair', s.catalog())

    def test_category_renamed_by_hand(s):
        s.meta('Props', 'Lamps', 'a', tags=['lamp'])
        s.assertIn('Props/Lamps', s.i.do_scan('m_lib')['groups'])
        os.rename(s.lib('Props', 'Lamps'), s.lib('Props', 'Lights'))
        g = s.i.do_scan('m_lib', fresh=True)['groups']
        s.assertTrue('Props/Lights' in g and 'Props/Lamps' not in g)

    # ---- the same thing twice
    def test_imported_before_then_renamed_by_hand(s):
        s.crate()
        s.form(s.scan()['old-wooden-crate-free.zip']['id'])
        s.run_all()
        os.rename(s.lib('Props', 'Furniture', 'Safes_Crates', 'old_wooden_crate'), s.lib('Props', 'Furniture', 'my_box'))
        s.i.shelf.forget()
        s.crate()
        x = s.run_all()['old-wooden-crate-free.zip']
        s.assertEqual((x['status'], x['check']), ('ready', True))
        f = s.i.do_item(x['id'])['form']
        s.assertTrue(any('Props/Furniture/my_box' in n and 'before' in n for n in f['notes']), f['notes'])
        s.assertEqual(s.run_all()['old-wooden-crate-free.zip']['status'], 'done', s.i.do_item(x['id']))      # seen, and wanted all the same

    def test_two_downloads_that_get_one_name(s):
        s.obj('Wood Chair', 'chair.obj')
        s.obj('wood-chair', 'chair.obj', n=2)
        L = s.run_all(group='Props/Chairs')
        s.assertEqual(sorted(x['status'] for x in L.values()), ['done', 'ready'])
        with open(s.lib('Props', 'Chairs', 'wood_chair', 'source', 'wood_chair.obj')) as h:
            s.assertIn(h.read()[:3], ('v 1', 'v 2'))

    def test_an_asset_of_the_library_added_as_download(s):
        s.meta('Props', 'Chairs', 'stool', tags=['stool', 'wood'], name='stool')
        put(s.lib('Props', 'Chairs', 'stool', 'source', 'stool.obj'))
        x = s.i.do_add('m_lib', [s.lib('Props', 'Chairs', 'stool')], 'no')['added'][0]
        f = s.form(x)
        s.assertTrue(any('already' in n and 'Props/Chairs/stool' in n for n in f['notes']), f['notes'])
        for p in (s.lib(), s.p('lib', 't_lib'), s.p('lib')):
            r = s.form(s.i.do_add('m_lib', [p], 'no')['added'][0])
            s.assertEqual(r['status'], 'problem', p)

    def test_finished_asset_from_another_library(s):
        m = dict(name='brass_lamp', group='Props/Lights_Lamps', tags=['brass', 'lamp', 'favourite'], note='Broken switch', author='Ann', license=5, thumbnail='thumbnail.jpg', source_file='source/brass_lamp.obj',
                 usd=[dict(composed='brass_lamp.usda', geometry='geometry/brass_lamp_geo.usd', preview_material='material/brass_lamp_usdps.usda')], made_by='cgLib Manager')
        for f in ('metadata.json', 'thumbnail.jpg', 'turntable.jpg', 'brass_lamp.usda', 'geometry/brass_lamp_geo.usd', 'material/brass_lamp_usdps.usda', 'textures/preview/a.jpg', 'source/brass_lamp.obj', 'textures/a.png', 'info.txt'):
            put(s.dl('lamp from work', *f.split('/')), text=json.dumps(m) if f == 'metadata.json' else f)
        f = s.form(s.scan()['lamp from work']['id'])
        s.assertEqual((f['name'], f['group'], f['author'], f['license'], f['note'], f['main'].replace('\\', '/')), ('brass_lamp', 'Props/Lights_Lamps', 'Ann', '', 'Broken switch', 'source/brass_lamp.obj'))
        s.assertIn('favourite', f['tags'])
        s.assertEqual(s.run_all()['lamp from work']['status'], 'done')
        d = s.lib('Props', 'Lights_Lamps', 'brass_lamp')
        s.assertEqual(sorted(os.path.relpath(x, d).replace('\\', '/') for x in engine.walk(d)), ['info.txt', 'metadata.json', 'source/brass_lamp.obj', 'textures/a.png'])

    def test_foreign_metadata_is_not_lost(s):
        s.obj('robot_arm', 'arm.obj')
        put(s.dl('robot_arm', 'metadata.json'), text='[1, 2]')
        s.form(s.scan()['robot_arm']['id'])
        d = s.i.do_item(s.run_all(group='Props/Tool')['robot_arm']['id'])['done']
        s.assertIn('[1, 2]', [open_(f) for f in engine.walk(d)])

    # ---- downloads that are not complete, or change
    def test_still_arriving(s):
        put(s.dl('a.zip'), text='')                 # Firefox keeps the place with an empty file
        put(s.dl('a.zip.part'))
        put(s.dl('b.zip'))
        put(s.dl('b.zip.crdownload'))
        s.assertEqual(s.scan(), {})
        s.obj('chair', 'chair.obj')
        put(s.dl('chair', 'tex.zip.part'))
        s.assertEqual(s.run_all(group='Props/Chairs')['chair']['status'], 'ready')

    def test_download_changes_after_it_was_looked_at(s):
        s.obj('chair', 'chair.obj')
        x = s.scan()['chair']['id']
        s.form(x)
        put(s.dl('chair', 'late.png'))
        s.assertEqual(s.run_all(group='Props/Chairs')['chair']['status'], 'done')
        s.assertEqual(s.gone, [])
        s.assertIn('changed', s.i.do_item(x)['text'])

    def test_archive_inside_that_cannot_be_opened(s):
        s.obj('chair', 'chair.obj')
        put(s.dl('chair', 'textures.rar'), text='Rar!')
        s.assertEqual(s.run_all(group='Props/Chairs')['chair']['status'], 'ready')

    def test_no_model_in_a_model_download(s):
        with zipfile.ZipFile(s.dl('wood_chair_textures.zip'), 'w') as z:
            z.writestr('a.png', png(1))
        s.assertEqual(s.run_all(group='Props/Chairs')['wood_chair_textures.zip']['status'], 'ready')

    def test_names_in_other_letters(s):
        s.obj('木箱', '木箱.obj')
        s.obj('Café chaise', 'x.obj')
        L = s.run_all(group='Props/Chairs')
        s.assertEqual((L['木箱']['status'], L['Café chaise']['status']), ('ready', 'done'))
        s.assertTrue(os.path.isdir(s.lib('Props', 'Chairs', 'cafe_chaise')))

    def test_the_last_one_is_still_only_a_guess(s):
        s.obj('zzqq', 'a.stl')
        s.assertEqual(s.run_all()['zzqq']['check'], True)

    # ---- drives, disks and settings that change in the middle
    def test_drive_goes_away_and_comes_back(s):
        s.obj('chair', 'chair.obj')
        x = s.scan()['chair']['id']
        s.form(x)
        s.i.do_edit(x, {'name': 'my chair'})
        os.rename(s.p('lib'), s.p('away'))
        r = s.i.do_state('m_lib')
        s.assertIn('is not there', r.get('away', ''))
        with s.assertRaisesRegex(data.Problem, 'is not there'):
            s.i.do_scan('m_lib')
        with s.assertRaisesRegex(data.Problem, 'is not there'):
            s.i.do_start([x])
        os.rename(s.p('away'), s.p('lib'))
        s.assertEqual(s.form(s.scan()['chair']['id'])['name'], 'my_chair')

    def test_disk_full(s):
        s.obj('chair', 'chair.obj')
        x = s.scan()['chair']['id']
        s.form(x)
        with mock.patch.object(engine.shutil, 'copy2', side_effect=OSError(28, 'No space left on device')):
            s.run_all(group='Props/Chairs')
        r = s.i.do_item(x)
        s.assertEqual(r['status'], 'ready')
        s.assertIn('full', r['text'])
        s.assertFalse(os.path.exists(s.lib('Props')))
        s.assertEqual(s.gone, [])
        s.assertEqual(s.run_all(group='Props/Chairs')['chair']['status'], 'done')

    def test_trouble_after_the_asset_is_filed(s):
        s.obj('chair', 'chair.obj')
        os.mkdir(os.path.join(s.d, 'import-log.csv'))           # as if another program had it open
        with mock.patch.object(system, 'trash', side_effect=RuntimeError('no')):
            x = s.run_all(group='Props/Chairs')['chair']
        r = s.i.do_item(x['id'])
        s.assertEqual(r['status'], 'done')
        s.assertTrue('import-log.csv' in r['text'] and 'stays where it is' in r['text'])

    def during(s, what):
        """do something in the middle of an import"""
        s.obj('chair', 'chair.obj')
        put(s.dl('chair', 'a.png'))
        s.form(s.scan()['chair']['id'])
        real = engine.Engine.rewrite

        def f(e, *a):
            what()
            s.i.do_state('m_lib')           # the page asks all the time
            time.sleep(.05)
            return real(e, *a)
        with mock.patch.object(engine.Engine, 'rewrite', f):
            s.i.do_start([x['id'] for x in s.i.do_state('m_lib')['items']], group='Props/Chairs')
            s.wait()

    def test_folder_names_change_in_the_middle(s):
        s.during(lambda: s.app.do_settings({'folders': {'source': 'src', 'textures': 'tex'}}))
        s.assertEqual(sorted(os.listdir(s.lib('Props', 'Chairs', 'chair'))), ['metadata.json', 'source', 'textures'])
        m = data.read(s.lib('Props', 'Chairs', 'chair', 'metadata.json'), {})
        s.assertEqual((m['formats'], m['source_file']), (['obj'], 'source/chair.obj'))
        s.obj('chair_two', 'chair.obj')
        s.run_all(group='Props/Chairs')
        s.assertEqual(sorted(os.listdir(s.lib('Props', 'Chairs', 'chair_two'))), ['metadata.json', 'src'])

    def test_library_leaves_the_list_in_the_middle(s):
        s.during(lambda: s.app.do_forget('m_lib'))
        s.assertTrue(os.path.isfile(s.lib('Props', 'Chairs', 'chair', 'metadata.json')))
        s.assertFalse(os.path.exists(os.path.join(s.d, 'errors.log')))
        s.assertEqual([x['id'] for x in s.i.do_state('m_lib')['libraries']], ['t_lib'])
        s.assertFalse(os.path.exists(s.dl('_unpacked')))

    def test_library_folder_moves(s):
        s.obj('chair', 'chair.obj')
        s.form(s.scan()['chair']['id'])
        os.rename(s.lib(), s.p('lib', 'moved'))
        s.app.do_change('m_lib', path=s.p('lib', 'moved'))
        r = s.i.do_scan('m_lib')
        s.assertEqual([x['path'] for x in r['items']], [s.p('lib', 'moved', '_[dl]', 'chair')])

    def test_other_downloads_folder(s):
        s.obj('chair', 'chair.obj')
        s.scan()
        s.app.do_settings({'inbox': '_in'})
        s.assertEqual(s.scan(), {})
        s.assertTrue(os.path.isdir(s.dl('chair')))

    def test_catalog_reads_while_much_is_imported(s):
        for i in range(12):
            s.obj('chair %d' % i, 'chair.obj', n=i)
        with mock.patch.object(sys.modules['app.importer'], 'STILL', 0):        # tell the catalog after every one
            L = s.run_all(group='Props/Chairs')
        s.assertEqual({x['status'] for x in L.values()}, {'done'})
        s.assertEqual(len([p for p in s.catalog() if 'chair' in p]), 12)
        s.assertFalse(os.path.exists(os.path.join(s.d, 'errors.log')))

    # ---- the program's own files
    def test_damaged_own_files(s):
        s.i.end()
        put(os.path.join(s.d, 'importer.json'), text='{"make": 5, "patterns": "x", "pattern": 7')
        put(os.path.join(s.d, 'categories.json'), text='{"models": [1]}')
        a = server.App(s.d)
        r = a.tools['importer'].do_state('m_lib')
        s.assertIn('categories.json', r.get('away', ''))
        put(os.path.join(s.d, 'importer.json'), text='{"make": 5, "patterns": "x", "pattern": 7}')
        os.remove(os.path.join(s.d, 'categories.json'))
        a = server.App(s.d)
        r = a.tools['importer'].do_state('m_lib')
        s.assertEqual((r['make'], r['pattern']), ('copy', '<map>_<UDIM>'))

    @unittest.skipUnless(os.name == 'nt', 'Windows only')
    def test_no_recycle_bin_on_this_drive(s):
        import ctypes
        mock.patch.stopall()
        put(s.p('x.txt'))
        with mock.patch.object(ctypes.windll.kernel32, 'GetDriveTypeW', return_value=4, create=True):
            s.assertFalse(REAL_TRASH([s.p('x.txt')]))
        s.assertTrue(os.path.isfile(s.p('x.txt')))


REAL_TRASH = system.trash


def open_(f):
    with open(f, encoding='utf-8', errors='replace') as h:
        return h.read()


for n in [n for n in dir(Import) if n.startswith('test_')]:
    setattr(Together, n, None)              # those run in their own file

del Import
if __name__ == '__main__':
    unittest.main()
