"""The cataloger, on temporary folders."""
import base64
import json
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_core import Case, put
from app import bring, cataloger, data, pictures, server


def blend(w=2, h=2, px=None):
    px = px or bytes([200, 100, 50, 255] * (w * h))
    b = struct.pack('<2i', w, h) + px
    return b'BLENDER-v405' + b'TEST' + struct.pack('<i', len(b)) + b'\0' * 16 + b + b'ENDB' + b'\0' * 20


PNG = pictures.png(2, 2, [bytes([1, 2, 3, 255] * 2)] * 2)


class Catalog(Case):
    def setUp(s):
        super().setUp()
        with open(s.p('cg', 'maya_lib', 'robot', 'scene.blend'), 'wb') as f:
            f.write(blend())
        s.app = server.App(s.d)
        s.app.libraries.add([dict(path=s.p('cg', 'mine_lib'), kind='models'), dict(path=s.p('cg', 'maya_lib'), kind='any')])
        s.c = s.app.tools['catalog']
        s.read()

    def read(s):
        s.c._again.set()
        s.c._read()

    def of(s, id):
        return next(a for a in s.c.do_list()['entries'] if a['id'] == id)

    def meta(s):
        with open(s.p('cg', 'mine_lib', 'Props', 'Books', 'atlas', 'metadata.json'), encoding='utf-8') as f:
            return json.load(f)

    def test_list(s):
        L = s.c.do_list()['entries']
        s.assertEqual([(a['id'], a['group'], a['formats']) for a in L], [('maya_lib/loose.ma', 'Maya/Loose files', ['ma']), ('mine_lib/Props/Books/atlas', 'Props/Books', ['obj']), ('maya_lib/robot', 'Maya', ['blend', 'ma'])])
        s.assertFalse([k for a in L for k in a if k[0] == '_'])

    def test_tags_of_an_asset_go_into_its_metadata(s):
        put(s.t, 'cg', 'mine_lib', 'Props', 'Books', 'atlas', 'metadata.json', text='{"tags": "old, book", "mine": {"x": 1}, "polygons": "many", "maps": 3, "animation": {"kinds": 5, "clips": [1]}}')
        s.read()
        i = 'mine_lib/Props/Books/atlas'
        s.assertNotIn('polygons', s.of(i))
        r = s.c.do_tags([i], add=['Medieval Knight', 'book', ' '], remove=['old'])
        s.assertEqual(r['entries'][0]['tags'], ['book', 'medieval_knight'])
        s.assertEqual((s.meta()['tags'], s.meta()['mine']), (['book', 'medieval_knight'], {'x': 1}))
        s.c.do_note(i, ' hello ')
        s.assertEqual(s.meta()['note'], 'hello')
        put(s.t, 'cg', 'mine_lib', 'Props', 'Books', 'atlas', 'metadata.json', text='{"tags": [')
        with s.assertRaises(data.Problem):
            s.c.do_note(i, 'x')
        r = s.c.do_tags([i, 'maya_lib/robot', 'maya_lib/none'], add=['new'])
        s.assertEqual([a['id'] for a in r['entries']], ['maya_lib/robot'])
        s.assertIn('2 of 3', r['problem'])
        with open(s.p('cg', 'mine_lib', 'Props', 'Books', 'atlas', 'metadata.json')) as f:
            s.assertEqual(f.read(), '{"tags": [')

    def test_folders_shown_as_they_are_stay_untouched(s):
        before = sorted((f, os.path.getmtime(os.path.join(d, f))) for d, _, F in os.walk(s.p('cg', 'maya_lib')) for f in F)
        s.c.do_tags(['maya_lib/robot'], add=['rig'])
        s.c.do_note('maya_lib/robot', 'mine')
        s.c.do_picture('maya_lib/robot', base64.b64encode(PNG).decode())
        s.c.file(s.c.key, 'pic', 'maya_lib/robot')
        s.assertEqual(before, sorted((f, os.path.getmtime(os.path.join(d, f))) for d, _, F in os.walk(s.p('cg', 'maya_lib')) for f in F))
        c = server.App(s.d).tools['catalog']         # a new start
        a = next(a for a in c.do_list()['entries'] if a['id'] == 'maya_lib/robot')
        s.assertEqual((a['tags'], a['note'], a['pic']), (['rig'], 'mine', 2))
        s.c.do_tags(['maya_lib/robot'], remove=['rig'])
        s.c.do_note('maya_lib/robot', '')
        s.c.do_picture('maya_lib/robot')
        s.assertEqual(data.read(s.c.notes_file, {}), {})
        s.assertEqual(os.listdir(os.path.join(s.d, 'pictures', 'own')), [])

    def test_pictures(s):
        f = s.c.file(s.c.key, 'pic', 'maya_lib/robot')
        with open(f, 'rb') as h:
            s.assertEqual(pictures.kind(h.read()), '.png')
        s.assertTrue(f.startswith(s.d))
        for key, what, id in (('wrong', 'pic', 'maya_lib/robot'), (s.c.key, 'pic', '../settings.json'), (s.c.key, 'pic', 'maya_lib/../x'), (s.c.key, 'turn', 'maya_lib/robot'), (s.c.key, 'pic', '')):
            s.assertEqual(s.c.file(key, what, id), '')
        with s.assertRaises(data.Problem):
            s.c.do_picture('maya_lib/robot', base64.b64encode(b'<svg onload=1>').decode())
        s.c.do_picture('maya_lib/robot', hide=True)
        s.assertEqual((s.c.file(s.c.key, 'pic', 'maya_lib/robot'), s.of('maya_lib/robot')['pic']), ('', 0))
        s.assertIsNone(pictures.blend(__file__))
        with open(s.p('empty.blend'), 'wb') as h:
            h.write(blend(px=bytes([0, 0, 0, 255] * 4)))
        s.assertEqual(pictures.small([s.p('empty.blend')], s.p('small')), '')
        s.assertEqual(pictures.small([s.p('empty.blend')], s.p('small')), '')

    def test_which_picture(s):
        F = [(n, 20000, 1) for n in ('textures/render.png', 'wood_BaseColor.png', 'a/b/shot.png', 'images/preview.jpg', 'x.blend')]
        s.assertEqual([os.path.basename(p) for p, _ in pictures.candidates('d', F)], ['preview.jpg', 'x.blend'])

    def test_change_by_hand_and_drive_away(s):
        v = s.c.version
        s.read()
        s.assertEqual(s.c.version, v)
        os.rename(s.p('cg', 'mine_lib', 'Props', 'Books'), s.p('cg', 'mine_lib', 'Props', 'Novels'))
        s.read()
        s.assertEqual(s.of('mine_lib/Props/Novels/atlas')['group'], 'Props/Novels')
        os.rename(s.p('cg', 'mine_lib'), s.p('cg', 'away'))
        s.read()
        s.assertTrue(s.of('mine_lib/Props/Novels/atlas'))
        with s.assertRaises(data.Problem):
            s.c.do_tags.__self__._edit('mine_lib/Props/Novels/atlas', lambda m: m.update(note='x'))
        s.app.libraries.change('mine_lib', off=True)
        s.assertEqual(len(s.c.do_list()['entries']), 2)

    def test_edit_while_reading(s):
        old, i = s.c._entries, 'mine_lib/Props/Books/atlas'

        def slow(lib):
            E = old(lib)
            if lib['id'] == 'mine_lib':
                s.c.do_tags([i], add=['meanwhile'])
            return E
        with mock.patch.object(s.c, '_entries', slow):
            s.read()
        s.assertEqual(s.of(i)['tags'], ['meanwhile'])

    def test_lost_list_is_made_again(s):
        put(s.d, 'catalog.json', text='{"format": 1, "libr')
        s.assertEqual(server.App(s.d).tools['catalog'].do_list()['entries'], [])

    def test_bring_notes(s):
        put(s.t, 'old', 'view', 'notes.json', text='{"Maya_lib/robot": {"picture": false, "tags": ["rig"]}, "gone/x": {"note": "n"}}')
        os.makedirs(s.p('old', 'view', 'pictures', 'maya_lib'))
        with open(s.p('old', 'view', 'pictures', 'maya_lib', 'loose.ma.png'), 'wb') as f:
            f.write(PNG)
        s.assertEqual(bring.notes(s.p('old'), s.c), (1, 1))
        s.assertEqual((s.of('maya_lib/robot')['tags'], s.of('maya_lib/robot')['pic'], s.of('maya_lib/loose.ma')['pic']), (['rig'], 0, 2))


if __name__ == '__main__':
    unittest.main()
