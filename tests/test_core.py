"""python -m unittest discover tests      (from the program folder; uses temporary folders only)"""
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import bring, data, libraries, main, server, system
from app.settings import Settings


def put(*p, text='x'):
    f = os.path.join(*p)
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, 'w', encoding='utf-8') as h:
        h.write(text)


class Case(unittest.TestCase):
    def setUp(s):
        t = tempfile.TemporaryDirectory()
        s.addCleanup(system.patient, t.cleanup)
        s.t = os.path.realpath(t.name)
        s.d = os.path.join(s.t, 'data')
        os.makedirs(s.d)
        put(s.t, 'cg', 'maya_lib', 'robot', 'a.ma')
        put(s.t, 'cg', 'maya_lib', 'loose.ma')
        put(s.t, 'cg', 'maya_lib', 'Thumbs.db')
        put(s.t, 'cg', 'maya_lib', 'loose.jpg')
        os.makedirs(os.path.join(s.t, 'cg', 'maya_lib', 'empty', 'inner'))
        put(s.t, 'cg', 'mine_lib', 'Props', 'Books', 'atlas', 'source', 'a.obj')
        put(s.t, 'cg', 'mine_lib', 'Props', 'Books', 'atlas', 'metadata.json', text='{"type": null}')
        put(s.t, 'cg', 'mine_lib', 'Props', 'Food', 'pie', 'mdl', 'a.obj')
        put(s.t, 'cg', 'sky', 'Outdoor', 'Night', 'moon', 'metadata.json', text='{"type": "hdri"}')
        put(s.t, 'cg', '_[dl]', 'x.zip')
        put(s.t, 'Ünïcode drive', 'x.blend')

    def p(s, *a):
        return os.path.join(s.t, *a)


class Data(Case):
    def test_damaged_file_is_never_overwritten(s):
        put(s.d, 'libraries.json', text='[{"id": ')
        with s.assertRaises(data.Problem):
            libraries.Libraries(s.d)
        with open(os.path.join(s.d, 'libraries.json')) as f:
            s.assertEqual(f.read(), '[{"id": ')

    def test_settings(s):
        S = Settings(s.d)
        S.change({'folders': {'source': 'mdl'}, 'threads_left_free': 0})
        s.assertEqual(data.read(S.file, {}), {'folders': {'source': 'mdl'}, 'threads_left_free': 0})
        s.assertEqual((Settings(s.d)['folders']['source'], Settings(s.d)['folders']['work']), ('mdl', '_work'))
        for bad in ({'folders': {'source': 'Textures'}}, {'inbox': 'mdl'}, {'folders': {'source': 'a/b'}}, {'folders': {'source': 'con'}}, {'folders': {'x': 'y'}},
                    {'threads_left_free': 9999}, {'theme': 'pink'}, {'theme': None}, {'recycle_download': 1}, {'grid': [0, 5]}, {'grid': [13, 5]}, {'grid': [5]}, {'grid': [5, True]}, {'grid': 5}, {'grid': [2.5, 5]}, {'threads_left_free': None}, {'blender': 'C:/none.exe'}, {'nonsense': 1}, {'ready': 'yes'}, {'inbox': 'ok', 'nonsense': 1}):
            with s.assertRaises(data.Problem, msg=bad):
                S.change(bad)
        s.assertEqual(S['inbox'], '_[dl]')
        S.change({'grid': [8, 3]})
        s.assertEqual(Settings(s.d)['grid'], [8, 3])
        S.change({'grid': [5, 5]})
        S.change({'folders': {'source': 'source'}, 'threads_left_free': 2})
        s.assertEqual(data.read(S.file, {}), {})


class Lib(Case):
    def test_add_change_forget(s):
        L = libraries.Libraries(s.d)
        L.add([dict(path=s.p('cg', 'maya_lib'), kind='any'), dict(path=s.p('Ünïcode drive'), kind='any', name='Umlaut')])
        s.assertEqual([x['name'] for x in L.list], ['Maya', 'Umlaut'])
        before = json.dumps(L.list)
        for bad in ([dict(path=s.p('cg'), kind='any')], [dict(path=s.p('cg', 'maya_lib', 'robot'), kind='any')], [dict(path=s.p('cg', 'MAYA_LIB' if os.name == 'nt' else 'maya_lib') + os.sep, kind='any')], [dict(path=s.p('none'), kind='any')], [dict(path='', kind='any')],
                    [dict(path=s.p('cg', 'sky'), kind='any'), dict(path=s.p('cg', 'mine_lib'), kind='any', name='maya')], [dict(path=s.p('cg', 'sky'), kind='what')]):
            with s.assertRaises(data.Problem, msg=bad):
                L.add(bad)
        s.assertEqual(json.dumps(L.list), before)
        L.change('maya_lib', off=True, name='Scenes')
        L = libraries.Libraries(s.d)
        s.assertEqual([x['name'] for x in L.on()], ['Umlaut'])
        os.rename(s.p('cg', 'maya_lib'), s.p('moved'))
        s.assertIsNone(libraries.count(L.get('maya_lib'), Settings(s.d)))
        L.change('maya_lib', path=s.p('moved'), off=False)
        s.assertEqual(libraries.count(L.get('maya_lib'), Settings(s.d)), 2)
        L.forget('maya_lib')
        s.assertTrue(os.path.exists(s.p('moved', 'robot', 'a.ma')))
        s.assertEqual(len(libraries.Libraries(s.d).list), 1)

    def test_kinds_and_counts(s):
        s.assertEqual([libraries.guess(s.p('cg', x)) for x in ('maya_lib', 'mine_lib', 'sky')], ['any', 'models', 'hdri'])
        # the first asset may be of another kind, or say nothing that is known
        for lib, T in (('tex', ['collection', 'brush', 'texture set']), ('mat', ['texture set', 'materialx', 'substance']), ('sky2', ['sequence', 'hdri', 'hdri']), ('odd', ['something new']), ('mod', ['something new', None])):
            for i, x in enumerate(T):
                put(s.t, 'cg', lib, 'A', f'G{i}', 'a', 'metadata.json', text=json.dumps({'type': x} if x else {}))
        put(s.t, 'cg', 'bad', 'A', 'G', 'a', 'metadata.json', text='{')
        s.assertEqual([libraries.guess(s.p('cg', x)) for x in ('tex', 'mat', 'sky2', 'odd', 'mod', 'bad')], ['textures', 'materials', 'hdri', 'models', 'models', 'models'])
        S = Settings(s.d)
        x = dict(path=s.p('cg', 'mine_lib'), kind='models')
        s.assertEqual(libraries.count(x, S), 1)
        S.change({'folders': {'source': 'mdl'}})
        s.assertEqual(libraries.count(x, S), 2)

    def test_bring(s):
        put(s.t, 'cg', '__old', 'settings.json', text='{"threads_left_free": 1, "folders": {"model": "source", "texture": "textures", "work": "_work"}}')
        put(s.t, 'cg', '__old', 'libraries.json', text='{"maya_lib": {"name": "Maya", "kind": "view", "off": true}, "mine_lib": "Mine", "gone": "Gone"}')
        S, L = Settings(s.d), libraries.Libraries(s.d)
        s.assertEqual(bring.bring(s.p('cg', '__old'), S, L), 2)
        s.assertEqual([(x['name'], x['kind'], x.get('off', False)) for x in L.list], [('Maya', 'any', True), ('Mine', 'models', False)])
        s.assertTrue(S['ready'])
        s.assertEqual(bring.bring(s.p('cg', '__old'), S, L), 0)


class Web(Case):
    def setUp(s):
        super().setUp()
        s.app = server.App(s.d)
        s.srv = server.start(s.app)
        s.addCleanup(s.srv.server_close)
        s.addCleanup(s.srv.shutdown)

    def ask(s, what, q=None, key=None, **h):
        r = urllib.request.Request(f'http://127.0.0.1:{s.srv.server_port}/{what}', None if q is None else json.dumps(q).encode(), {'X-Key': s.app.key if key is None else key, **h})
        try:
            with urllib.request.urlopen(r, timeout=20) as a:
                return a.status, a.read()
        except urllib.error.HTTPError as a:
            return a.code, a.read()

    def test_doors(s):
        s.assertEqual(s.ask('')[0], 200)
        s.assertEqual(s.ask('app.js')[0], 200)
        for bad in ('../main.py', '..%2fmain.py', 'C:/Windows/win.ini', 'none.js', '..\\main.py'):
            s.assertEqual(s.ask(bad)[0], 404, bad)
        s.assertEqual(s.ask('api/state', {}, key='wrong')[0], 403)
        s.assertEqual(s.ask('api/state', {}, key='')[0], 403)
        s.assertEqual(s.ask('api/state', {}, Host='evil.example')[0], 403)
        s.assertEqual(s.ask('api/recount', {})[0], 404)
        s.assertEqual(s.ask('api/state', [1])[0], 400)

    def test_about(s):
        """the logo is there, without anything about whoever made the picture"""
        c, b = s.ask('vpl.png')
        s.assertEqual((c, b[:8]), (200, b'\x89PNG\r\n\x1a\n'))
        for x in (b'tEXt', b'iTXt', b'zTXt', b'eXIf'):
            s.assertNotIn(x, b)
        a = json.loads(s.ask('api/state', {})[1])
        s.assertEqual((a['copyright'], a['email'], a['version']), (server.COPYRIGHT, server.EMAIL, server.VERSION))

    def test_colours_from_the_first_moment(s):
        s.assertIn(b'<html data-theme="dark" lang', s.ask('')[1])
        s.app.settings.change({'theme': 'light'})
        s.assertIn(b'<html data-theme="light" lang', s.ask('')[1])
        s.app.settings.own['theme'] = '"><script>'            # edited by hand
        s.assertIn(b'<html data-theme="dark" lang', s.ask('')[1])

    def test_ticket_and_pages(s):
        t = s.app.ticket()
        s.assertEqual(s.ask('api/enter', {'ticket': t}, key='', Host='evil.example')[0], 403)
        c, a = s.ask('api/enter', {'ticket': t}, key='')
        s.assertEqual((c, json.loads(a)), (200, {'key': s.app.key}))
        s.assertEqual(s.ask('api/enter', {'ticket': t}, key='')[0], 400)
        s.assertEqual(s.ask('api/enter', {'ticket': 'guess'}, key='')[0], 400)
        for p in 'ab':
            s.ask('api/ping', {}, **{'X-Page': p})
        s.assertEqual(s.ask('api/bye', {'key': 'wrong', 'page': 'a'}, key='')[0], 403)
        s.ask('api/bye', {'key': s.app.key, 'page': 'a'}, key='')
        s.assertEqual(list(s.app.pages), ['b'])

    def test_type_path_when_there_is_no_window(s):
        with mock.patch.object(server.system, 'pick', side_effect=server.system.NoWindow):
            s.assertEqual(json.loads(s.ask('api/pick', {'what': 'folder'})[1]), {'path': '', 'type': True})
        put(s.t, 'cg', 'file.zip', text='x')
        ask = lambda what, p: s.ask('api/typed', {'what': what, 'path': p})
        s.assertEqual(json.loads(ask('folder', ' "%s" ' % s.p('cg'))[1]), {'path': s.p('cg')})
        s.assertEqual(json.loads(ask('files', s.p('cg', 'file.zip'))[1]), {'path': s.p('cg', 'file.zip')})
        s.assertEqual(json.loads(ask('folder', '~')[1]), {'path': os.path.expanduser('~')})
        for what, p in (('folder', ''), ('folder', 'cg'), ('folder', s.p('cg', 'file.zip')), ('files', s.p('none')), ('program', s.p('cg'))):
            s.assertEqual(ask(what, p)[0], 400, p)

    def test_ends_with_the_last_page(s):
        with mock.patch.object(main.time, 'sleep'), mock.patch.object(main.system, 'open_page', return_value=True) as o:
            s.app.pages, s.app.met = {'gone': main.FORGOTTEN - 3}, True
            s.app.show.set()
            main.wait(s.app, 1)
            s.assertEqual(o.call_count, 1)

    def test_answers(s):
        a = json.loads(s.ask('api/look', {'path': s.p('cg')})[1])
        s.assertEqual([(x['folder'], x['kind']) for x in a['inside']], [('maya_lib', 'any'), ('mine_lib', 'models'), ('sky', 'hdri')])
        c, a = s.ask('api/add', {'libraries': [{'path': s.p('cg', 'maya_lib'), 'kind': 'any'}]})
        s.assertEqual(c, 200)
        for _ in range(50):
            L = json.loads(s.ask('api/state', {})[1])['libraries']
            if L[0]['state'] != 'looking':
                break
            time.sleep(.1)
        s.assertEqual((L[0]['state'], L[0]['entries']), ('ok', 2))
        c, a = s.ask('api/add', {'libraries': [{'path': s.p('cg'), 'kind': 'any'}]})
        s.assertEqual(c, 400)
        s.assertIn('inside each other', json.loads(a)['error'])
        s.assertEqual(s.ask('api/change', {'id': 'none', 'off': True})[0], 400)


if __name__ == '__main__':
    unittest.main()
