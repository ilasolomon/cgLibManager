"""The organizer: move, rename and remove assets, find and fix problems, turn a loose folder into assets. It needs the list of libraries and nothing else.

Work is done by one thread, one job at a time. Every change goes through journal.py, so it is logged and can be undone.
Folders that are shown as they are (kind any) are never changed.
In the data folder: organizer-log.jsonl, undo.
"""
import json
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import data, libraries, programs, system
from ..importer import turns
from ..importer.base import Problem, Stopped, explain, ext, wipe
from ..importer.engine import Engine
from ..importer.shelf import Shelf
from . import checks, make, moves, sort
from .journal import Journal, exists, taken, under


class Tools(Engine):
    """what the checks and the sorting borrow from the importer: categories, suggestions, plans"""

    def __init__(s, app, lib, shelf, stop, log):
        super().__init__(app, lib, shelf, stop, log)
        s.trash = system.TRASH
        N = [a['name'] for a in s.assets]
        s.lower = sum(n == n.lower() for n in N) >= len(N) / 2          # how the names in this library are written


class Organizer:
    def __init__(s, app):
        s.app = app
        s.shelf = Shelf(app)
        s.stop = threading.Event()
        s.one = threading.Lock()
        s.thread = None
        s._log = None
        s.title, s.text, s.i, s.n = '', '', 0, 0
        s.result = None             # what came out of the last job: {text, problems, op}
        s.jobs = 0                  # number of the last job
        s.found = {}                # id -> Find
        s.checked = None            # {libs, checks, at}
        s.loose = {}                # id -> Loose
        s.sorting = None            # {folder, lib, left}
        s.version = 1               # of the list of assets
        s.proc = None
        s.aside = None              # makes the pictures to choose a turn from
        s.look = threading.Lock()   # held while that begins
        s.closing = False

    # ---- what the rest of the program needs
    @property
    def busy(s):
        return s.one.locked()

    def begin(s):
        """something was cut off last time: put it back"""
        if any(I['steps'] and (not I['end'] or I.get('undoing') and not I['undone']) for o in s.log.ops.values() for I in o['items'].values()):
            s._go('Putting back what was interrupted', lambda: dict(text=s._recover(), problems=[]))

    def _recover(s):
        t = s.log.recover()
        s.shelf.forget()
        s.version += 1
        s.app.filed()
        return t

    def changed(s):
        s.shelf.forget()
        s.version += 1

    def end(s):
        s.closing = True
        s.stop.set()
        if s.aside:
            s.aside.stop.set()
        for p in filter(None, (getattr(m, 'proc', None) for m in (s.proc, s.aside))):
            try:
                p.kill()
                p.wait(5)
            except Exception:
                pass
        t = s.thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(20)

    def file(s, key, what, id):
        """the thumbnail of an asset, unless the person hid it"""
        c = s.app.tools['catalog']
        if key != c.key or what != 'asset':
            return ''
        try:
            lib, a = s._asset(id)
        except Problem:
            return ''
        own = c.notes.get(id, {}).get('picture')
        if own is False:
            return ''
        if own:
            return os.path.join(c.pics, 'own', os.path.basename(own))
        return next((f for f in (os.path.join(moves.place(lib, a), n) for n in libraries.PICTURES) if os.path.isfile(f)), '')

    # ---- work in the background
    @property
    def log(s):
        if not s._log:
            s._log = Journal(s.app, s.stop)
            s._log.say = s._say
        return s._log

    def _say(s, t):
        s.text = t

    def _tell(s, i, n, t):
        s.i, s.n, s.text = i, n, t

    def _go(s, title, fn):
        """fn() -> {text, problems, op} in the background"""
        if s.closing:
            raise Problem('The program is about to end')
        if not s.one.acquire(blocking=False):
            raise Problem(f'Something else is still going on: {s.title}. Wait until it is done, or stop it.')
        s.stop.clear()
        s.title, s.text, s.i, s.n, s.result = title, '', 0, 0, None
        s.jobs += 1

        def run():
            r = dict(text='', problems=[])
            try:
                r = fn() or r
            except Stopped:
                r['text'] = 'Stopped'
            except Problem as x:
                r['problems'] = [str(x)]
            except OSError as x:
                r['problems'] = [explain(x) or str(x)]
            except Exception as x:
                s.app.trouble(title)
                r['problems'] = [f'Something went wrong: {x}. The details are in errors.log in the data folder.']
            finally:
                s.result = r
                s.title = ''
                s.one.release()
        s.thread = threading.Thread(target=run, daemon=True)
        s.thread.start()
        return s.do_state()

    def _batch(s, title, L, one):
        """one journal entry with an item for each of L. L: [(name, libs, root, argument)]; one(it, argument)"""
        op = s.log.begin(title)
        bad, n, stopped = [], 0, False
        try:
            for i, (name, libs, root, x) in enumerate(L):
                if s.stop.is_set():
                    stopped = True
                    break
                s._tell(i, len(L), name)
                try:
                    with s.log.item(op, name, libs, root) as it:
                        one(it, x)
                    n += 1
                except Stopped:
                    stopped = True
                    break
                except Problem as x:
                    bad.append(f'{name}: {x}' if name not in str(x) else str(x))
                    if any(not os.path.isdir(s.app.libraries.get(l)['path']) for l in libs):
                        bad.append('The drive of the library is gone, so the rest was left as it is.')
                        break
        finally:
            kept = op in s.log.ops and any(I['end'] == 'ok' for I in s.log.ops[op]['items'].values())
            s.log.done(op)
            s.shelf.forget()
            s.version += 1
            s.app.filed()
        return n, dict(problems=bad, op=op if kept else '', stopped=stopped)

    @staticmethod
    def _sum(text, r):
        r['text'] = text + (', then stopped' if r.pop('stopped', False) else '')
        return r

    # ---- libraries and assets
    def _libs(s):
        return [x for x in s.app.libraries.on() if x['kind'] != 'any']

    def _lib(s, id):
        lib = s.app.libraries.get(id)
        if lib['kind'] == 'any':
            raise Problem(f'{lib["name"]} is shown as it is and never changed')
        if not os.path.isdir(lib['path']):
            raise Problem(f'{lib["path"]} is not there. Is its drive away?')
        return lib

    def _asset(s, id):
        """(library, path), only for something that is an asset right now"""
        l, _, a = str(id).partition('/')
        lib = s._lib(l)
        P = a.split('/')
        d = moves.place(lib, a)
        if not a or any(p in ('', '.', '..') or '\\' in p or ':' in p for p in P) or P[0].lower() == s.app.settings['inbox'].lower():
            raise Problem('Unknown asset')
        if not os.path.isdir(d):
            raise Problem(f'{d} is not there any more. Click Refresh.')
        if not libraries.is_asset({n.lower() for n in os.listdir(d)}, libraries.parts(s.app.settings)):
            raise Problem(f'{d} is not an asset')
        return lib, a

    def _tools(s, lib):
        return Tools(s.app, lib, s.shelf, s.stop, s._say)

    def _all(s, fresh=False):
        """every asset of the organized libraries that are used"""
        kinds = dict.fromkeys(x['kind'] for x in s._libs())
        return [a for k in kinds for a in s.shelf.of(k, fresh)]

    def do_state(s):
        return dict(busy=s.title if s.one.locked() else '', text=s.text, i=s.i, n=s.n, job=s.jobs, result=s.result, version=s.version, key=s.app.tools['catalog'].key)

    def do_stop(s):
        s.stop.set()
        return s.do_state()

    def do_list(s, fresh=False):
        L = s._libs()
        A = s._all(fresh)
        away = [x['name'] for x in L if not os.path.isdir(x['path'])]
        return dict(s.do_state(), libraries=[dict(id=x['id'], name=x['name'], kind=x['kind'], path=x['path']) for x in L], away=away,
                    assets=[dict(id=a['library'] + '/' + a['path'], library=a['library'], group=a['group'], name=a['name'], v=a['v']) for a in sorted(A, key=lambda a: a['path'].lower())])

    def do_groups(s, ids):
        """where these assets can go: the libraries that take them, with their categories"""
        K = {s._asset(i)[0]['id'] for i in ids}
        K = [s._lib(k) for k in K]
        L = [x for x in s._libs() if os.path.isdir(x['path']) and all(moves.fits(x['kind'], k['kind']) for k in K)]
        return dict(libraries=[dict(id=x['id'], name=x['name'], groups=s._tools(x).groups) for x in L], now=K[0]['id'] if len(K) == 1 else '')

    def _size(s, d):
        n = k = 0
        for r, _, F in os.walk(d):
            for f in F:
                try:
                    n += os.path.getsize(os.path.join(r, f))
                    k += 1
                except OSError:
                    pass
        return k, round(n / 1e6, 1)

    def do_plan(s, ids, lib='', group='', name='', what='move'):
        """what will happen, before anything does: [{id, from, to, problem}]"""
        O = []
        if what == 'remove':
            for i in ids:
                l, a = s._asset(i)
                f, mb = s._size(moves.place(l, a))
                O.append(dict(id=i, name=a.rpartition('/')[2], place=moves.place(l, a), files=f, mb=mb, problem=''))
            return dict(items=O, trash=system.TRASH, bin=all(system.has_trash(x['place']) for x in O))
        if what == 'rename':
            l, a = s._asset(ids[0])
            g, _, old = a.rpartition('/')
            n = moves.asset_name(name)
            to = (g + '/' if g else '') + n
            bad = 'This is its name already' if to == a else f'{to} exists already' if taken(moves.place(l, to), but=moves.place(l, a)) else ''
            return dict(items=[dict(id=ids[0], name=old, to=to, files=list(moves.own_files(moves.place(l, a), old, n).items()), problem=bad)])
        to = s._lib(lib)
        g = s._tools(to).group_path(group)
        seen = set()
        for i in ids:
            l, a = s._asset(i)
            n = a.rpartition('/')[2]
            p = f'{g}/{n}'
            bad = f'{l["name"]} and {to["name"]} hold different kinds of assets' if not moves.fits(l['kind'], to['kind']) else 'It is there already' if l is to and p == a else \
                f'{p} exists already' if taken(moves.place(to, p), but=moves.place(l, a)) or p.lower() in seen else ''
            seen.add(p.lower())
            O.append(dict(id=i, name=n, to=p, problem=bad, far=os.stat(l['path']).st_dev != os.stat(to['path']).st_dev))
        return dict(items=O, group=g, new=not os.path.isdir(moves.place(to, g)))

    def do_move(s, ids, lib, group, tags=True):
        p = s.do_plan(ids, lib, group)
        to, g = s._lib(lib), p['group']
        L = []
        for x in p['items']:
            if x['problem']:
                if len(ids) == 1:
                    raise Problem(x['problem'])
                continue
            l, a = s._asset(x['id'])
            L.append((a, {l['id'], to['id']}, l['path'], (l, a)))
        skipped = [f'{x["name"]}: {x["problem"]}' for x in p['items'] if x['problem']]

        def one(it, x):
            l, a = x
            moves.relocate(it, a, l, to, g, a.rpartition('/')[2], drop=bool(tags))

        def fn():
            n, r = s._batch(f'Moved to {g}' + ('' if all(x[3][0] is to for x in L) else f' in {to["name"]}'), L, one)
            r['problems'] = skipped + r['problems']
            return s._sum(f'{checks.plural(n, "asset")} moved to {g}', r)
        return s._go('Moving', fn)

    def do_rename(s, id, name, files=True):
        l, a = s._asset(id)
        n = moves.asset_name(name)
        g = a.rpartition('/')[0]
        s._ok(s.do_plan([id], name=n, what='rename'))

        def fn():
            k, r = s._batch(f'Renamed {a.rpartition("/")[2]} to {n}', [(a, {l['id']}, l['path'], None)], lambda it, x: moves.relocate(it, a, l, l, g, n, files=bool(files)))
            return s._sum(f'Renamed to {n}' if k else '', r)
        return s._go('Renaming', fn)

    @staticmethod
    def _ok(p):
        bad = [x['problem'] for x in p['items'] if x['problem']]
        if bad:
            raise Problem(bad[0])

    def do_remove(s, ids):
        L = []
        for i in dict.fromkeys(ids):
            l, a = s._asset(i)
            L.append((a, {l['id']}, l['path'], (l, a)))
        how = []

        def fn():
            n, r = s._batch(f'Removed {checks.plural(len(L), "asset")}' if len(L) > 1 else 'Removed ' + L[0][0].rpartition('/')[2], L, lambda it, x: how.append(moves.remove(it, x[1], x[0])))
            if any(h != 'trash' for h in how):
                r['problems'].append(f'This drive has no {system.TRASH}, so they were moved into the folder _removed of the library. Delete them there yourself to get the space back.')
            return s._sum(f'{checks.plural(n, "asset")} removed', r)
        return s._go('Removing', fn)

    # ---- the right side up
    def _maker(s, lib, stop=None, log=None):
        if not programs.found(s.app.settings)['blender']['version']:
            raise Problem('Blender was not found. Choose it on the Settings page.')
        m = make.Maker(s.app, lib, s.shelf, stop or s.stop, log or s._say)
        if m.need():
            raise Problem(m.need())
        return m

    def _model(s, id):
        l, a = s._asset(id)
        if l['kind'] != 'models':
            raise Problem(f'{a.rpartition("/")[2]} is not a model')
        return l, a

    def do_sides(s, id, window=''):
        """pictures of every way a model can stand. Changes nothing. {wait: why}: not yet, the page asks again. The window that asks last gets its pictures, the one before is {stopped}"""
        l, a = s._model(id)
        with s.look:
            if s.closing:
                raise Problem('The program is about to end')
            if s.busy:
                return dict(wait=' '.join(filter(None, (s.title, f'({s.i} of {s.n})' if s.n > 1 else ''))))
            if s.aside:
                s.aside.stop.set()
                return dict(wait='')
            m = s.aside = s._maker(l, threading.Event(), lambda t: None)
            m.window = window
        try:
            m.stage += 's'              # its own working folder
            return m.ways(checks.Asset(moves.place(l, a), l, s.app.settings))
        except Stopped:
            return dict(stopped=True)
        finally:
            m.close()
            s.aside = None

    def do_enough(s, window):
        """this window was closed, so its pictures are not needed"""
        with s.look:
            if s.aside and s.aside.window == window:
                s.aside.stop.set()
        return {}

    def do_turn(s, ids, turn, picture=True):
        """stand models another way, all by the same turn"""
        t = turns.clean(turn)
        if not t:
            raise Problem('Choose another side first')
        L = []
        for i in dict.fromkeys(ids):
            l, a = s._model(i)
            L.append((a, {l['id']}, l['path'], (l, a)))
        s._maker(L[0][3][0])

        def fn():
            M, warn = {}, []

            def one(it, x):
                l, a = x
                m = s.proc = M.get(l['id']) or M.setdefault(l['id'], s._maker(l))
                warn.extend(f'{a}: {w}' for w in m.turn(it, checks.Asset(moves.place(l, a), l, s.app.settings), t, bool(picture)))
            try:
                n, r = s._batch(f'Turned {checks.plural(len(L), "model")}' if len(L) > 1 else 'Turned ' + L[0][0].rpartition('/')[2], L, one)
            finally:
                s.proc = None
                for m in M.values():
                    m.close()
            r['problems'] += warn[:50]
            return s._sum(f'{checks.plural(n, "model")} {turns.text(t)}', r)
        return s._go('Turning', fn)

    def do_group(s, lib, old, new):
        """rename a category, or join it with another one"""
        l = s._lib(lib)
        e = s._tools(l)
        old = str(old).strip('/')
        paths = [a['path'] for a in e.assets if a['path'].startswith(old + '/')]
        if not old or not paths or not os.path.isdir(moves.place(l, old)):
            raise Problem(f'There is no category {old} with assets in it')
        want = '/'.join(x for x in str(new).replace('\\', '/').split('/') if x.strip())
        deep = any('/' in a[len(old) + 1:] for a in paths)
        g = '/'.join(e.group_path(want + ('/qqqq' if deep else '')).split('/')[:-1 if deep else None])
        if g.lower() == want.lower().replace(' ', '_') and g.lower() == old.lower():
            g = '/'.join(map(moves.slug, want.split('/')))          # only the capitals are other ones
        if g == old:
            raise Problem('This is its name already')
        if (g + '/').startswith(old + '/'):
            raise Problem('A category cannot be moved into itself')
        whole = not taken(moves.place(l, g), but=moves.place(l, old))

        def fn():
            if whole:
                k, r = s._batch(f'Category {old} renamed to {g}', [(old, {l['id']}, l['path'], None)], lambda it, x: moves.rename_group(it, l, old, g, paths))
                return s._sum(f'{old} is now {g}' if k else '', r)

            def one(it, a):
                to = g + a[len(old):]
                moves.relocate(it, a, l, l, to.rpartition('/')[0], to.rpartition('/')[2])
            k, r = s._batch(f'Category {old} joined with {g}', [(a, {l['id']}, l['path'], a) for a in paths], one)
            for d, _, _ in os.walk(moves.place(l, old), topdown=False):
                try:
                    os.rmdir(d)
                except OSError:
                    pass
            if os.path.isdir(moves.place(l, old)) and not r['problems']:
                r['problems'].append(f'{old} still holds files that belong to no asset, so it stays')
            return s._sum(f'{checks.plural(k, "asset")} moved from {old} to {g}', r)
        return s._go('Renaming the category', fn)

    def do_folder(s, id):
        """an asset or something that was found, in the file manager"""
        l, _, a = str(id).partition('/')
        lib = s._lib(l)
        d = os.path.normpath(moves.place(lib, a)) if a else lib['path']
        if under(d, lib['path']) is None or not exists(d):
            raise Problem(f'{d} is not there any more')
        s.app.open(d if os.path.isdir(d) else os.path.dirname(d))
        return {}

    # ---- problems
    def do_checks(s):
        """what can be looked for, and what was found last"""
        p = programs.found(s.app.settings)
        return dict(s.do_state(), checks=[dict(id=k, title=t, about=a, slow=k in checks.SLOW) for k, (t, a, _) in checks.CHECKS.items()], checked=s.checked, blender=bool(p['blender']['version']),
                    libraries=[dict(id=x['id'], name=x['name'], there=os.path.isdir(x['path'])) for x in s._libs()], found=[f.show() for f in s.found.values()], trash=system.TRASH)

    def _around(s, lib, W, D, e):
        """what lies around the assets; of empty folders in each other only the top one"""
        T = list(checks.tree(lib, s.app.settings, W, D, e))
        none = {f.path for f in T if f.check == 'empty'}
        return [f for f in T if f.check != 'empty' or not any(f.path.startswith(x + '/') for x in none)]

    def do_check(s, libs, want):
        L = [s._lib(i) for i in dict.fromkeys(libs)]
        W = [k for k in checks.CHECKS if k in set(want)]
        if not L or not W:
            raise Problem('Choose at least one library and one check')

        def fn():
            O = []
            s.found = {}
            bad = []
            S = []
            for lib in L:
                e = s._tools(lib)
                D = list(libraries.organized(lib, s.app.settings))
                s._tell(0, len(D), lib['name'])

                def one(d):
                    if s.stop.is_set():
                        return []
                    try:
                        a = checks.Asset(d, lib, s.app.settings)
                        if 'twice' in W:
                            x = checks.signature(a)
                            geo = max([n for f, n in a.files.items() if a.inside('geometry', f)], default=0)
                            x and S.append((dict(id=a.id, d=a.d, path=a.path, lib=lib, kind=lib['kind'], geo=geo), x))
                        return [f for k in W if k in checks.ONE for f in checks.ONE[k](a, e)]
                    except OSError:
                        return []           # it went away
                    except Exception:
                        s.app.trouble('checking ' + d)
                        bad.append(d)
                        return []
                with ThreadPoolExecutor(4) as p:
                    for i, F in enumerate(p.map(one, D)):
                        s.i, s.text = i + 1, lib['name']
                        O += F
                e.check()
                O += s._around(lib, W, D, e)
            if 'twice' in W:
                s.text = 'Comparing assets'
                O += checks.twice(S, e)
            rank = {k: i for i, k in enumerate(checks.CHECKS)}
            s.found = {f.id: f for f in sorted(O, key=lambda f: (rank[f.check], f.lib['name'], f.path.lower()))}
            s.checked = dict(libs=[x['id'] for x in L], checks=W, at=time.strftime('%Y-%m-%d %H:%M'))
            return dict(text=f'{checks.plural(len(O), "thing")} found' if O else 'Nothing found', problems=[f'{len(bad)} assets could not be checked, such as {bad[0]}. The details are in errors.log in the data folder.'] if bad else [])
        return s._go('Looking for problems', fn)

    def _again(s, f, e):
        """the same finding as it is now, or None"""
        if f.around or f.check not in checks.ONE:
            return f
        d = moves.place(f.lib, f.path)
        if not os.path.isdir(d):
            return None
        a = checks.Asset(d, f.lib, s.app.settings)
        return next((x for x in checks.ONE[f.check](a, e) if x.id == f.id), None)

    def do_fix(s, ids):
        F = [s.found[i] for i in ids if i in s.found and s.found[i].fix and not s.found[i].done]
        if not F:
            raise Problem('Nothing that can be fixed is chosen')
        if any(f.check in checks.BLENDER for f in F) and not programs.found(s.app.settings)['blender']['version']:
            raise Problem('Blender was not found. Choose it on the Settings page.')
        last = {'names': 2, 'hidden': 1, 'nopicture': 4, 'nousd': 3}        # making a USD version also makes the picture
        F.sort(key=lambda f: last.get(f.check, 0))
        W = (s.checked or {}).get('checks', [])

        def fn():
            E, M, touched, fine, warn = {}, {}, [], 0, []
            known, rest = {}, []            # materials are looked at for many assets at once
            for f in F:
                if f.check == 'shading':
                    a = checks.Asset(moves.place(f.lib, f.path), f.lib, s.app.settings)
                    rest.append(os.path.normpath(a.p(make.Maker.source(a) or '.')))
            now = {}                        # assets that got another name in this run

            def one(it, f):
                nonlocal fine
                lib = f.lib
                if lib['id'] not in E:
                    E[lib['id']] = s._tools(lib)
                e = E[lib['id']]
                old = f
                path = now.get((lib['id'], f.path), f.path)
                if path != f.path:
                    a = checks.Asset(moves.place(lib, path), lib, s.app.settings)
                    f = next((x for x in checks.ONE[f.check](a, e) if x.key == f.key), None)
                else:
                    f = s._again(f, e)
                if not f or not f.fix:
                    fine += 1
                    old.done = 'Fine already'
                    return
                if f.check in checks.BLENDER:
                    m = M.get(lib['id'])
                    if not m:
                        m = M[lib['id']] = make.Maker(s.app, lib, s.shelf, s.stop, s._say)
                    s.proc = m
                    a = checks.Asset(moves.place(lib, f.path), lib, s.app.settings)
                    if f.fix == 'shading':
                        m.shade(it, a, known, rest)
                    else:
                        warn.extend(f'{f.path}: {w}' for w in m.add(it, a, f.fix))
                    P = None
                else:
                    P = f.fix(it)
                old.done = 'Fixed'
                if P and f.check == 'names':
                    now[lib['id'], f.path] = P[0]
                touched.append((lib, f.path, [x for x in P or [f.path] if x]))
            try:
                n, r = s._batch('Fixed problems: ' + ', '.join(dict.fromkeys((lambda t: t[0].lower() + t[1:])(checks.CHECKS[f.check][0]) for f in F)), [(f.path or f.lib['name'], {f.lib['id']}, f.lib['path'], f) for f in F], one)
            finally:
                s.proc = None
                for m in M.values():
                    m.close()
            # the assets that were touched, looked at again
            for lib, old, P in touched:
                for i in [i for i, f in s.found.items() if f.lib['id'] == lib['id'] and f.path in (old, *P) and f.check in checks.ONE and (f.done or f.check not in checks.SLOW or f.path not in P)]:
                    del s.found[i]
                for p in P:
                    d = moves.place(lib, p)
                    if os.path.isdir(d) and libraries.is_asset({x.lower() for x in os.listdir(d)}, libraries.parts(s.app.settings)):
                        a = checks.Asset(d, lib, s.app.settings)
                        for k in W:
                            if k in checks.ONE and k not in checks.SLOW:
                                s.found.update({f.id: f for f in checks.ONE[k](a, E[lib['id']])})
            for lib in {x['id']: x for x, _, _ in touched}.values():
                L = s._around(lib, W, list(libraries.organized(lib, s.app.settings)), E[lib['id']])
                s.found = {i: f for i, f in s.found.items() if not (f.around and f.lib['id'] == lib['id'])}
                s.found.update({f.id: f for f in L})
            s.found = {i: f for i, f in s.found.items() if not f.done}
            r['problems'] += warn[:50]
            return s._sum(f'{checks.plural(n - fine, "problem")} fixed' + (f', {fine} were fine already' if fine else ''), r)
        return s._go('Fixing', fn)

    def do_keep(s, id, keep):
        """of the same asset twice: one stays, the others are removed"""
        f = s.found.get(id)
        if not f or f.act != 'keep' or keep not in f.ids:
            raise Problem('This is no longer in the list')
        r = s.do_remove([i for i in f.ids if i != keep])
        s.found.pop(id, None)
        return r

    # ---- a loose folder
    def _source(s, folder, copy):
        """may this folder be taken apart"""
        F = os.path.expanduser(str(folder).strip().strip('"'))
        if not os.path.isabs(F) or not os.path.isdir(F):
            raise Problem('There is no folder ' + F)
        F = os.path.abspath(F)
        if os.path.dirname(F) == F or os.path.normcase(F) in {os.path.normcase(os.path.expanduser('~'))} or under(os.path.expanduser('~'), F) is not None:
            raise Problem('This holds a whole drive or home folder. Choose a folder inside it.')
        for v in ('SystemRoot', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData'):
            if os.environ.get(v) and under(F, os.environ[v]) is not None:
                raise Problem('This folder belongs to the system or to a program')
        if under(F, data.PROGRAM) is not None or under(data.PROGRAM, F) is not None or under(s.app.folder, F) is not None:
            raise Problem('This folder holds this program or its data')
        for x in s.app.libraries.list:
            if x['kind'] == 'any' and not copy and (under(F, x['path']) is not None or under(x['path'], F) is not None):
                raise Problem(f'{x["name"]} is shown as it is and never changed. Choose "Copy", or take that library off the list first.')
            if under(x['path'], F):
                raise Problem(f'The library {x["name"]} lies in this folder. Choose a folder inside or beside it.')
        return F

    def do_look(s, folder, lib, copy=False):
        """what is in a loose folder, and what it could become in a library"""
        T = s._lib(lib)
        F = s._source(folder, copy)
        if under(F, os.path.join(T['path'], s.app.settings['inbox'])) is not None:
            raise Problem('This is the downloads folder. Use Import for it.')

        def fn():
            s.loose, s.sorting = {}, None
            O, left = sort.look(F, T, s._tools(T), s.app.settings, lambda: s._check())
            s.loose = {x.id: x for x in O}
            s.sorting = dict(folder=F, lib=T['id'], copy=bool(copy), left=left)
            return dict(text=f'{checks.plural(len(O), "asset")} found' if O else 'No assets found here', problems=[])
        return s._go('Looking at the folder', fn)

    def _check(s):
        if s.stop.is_set():
            raise Stopped()

    def do_sorting(s):
        x = s.sorting
        r = dict(s.do_state(), libraries=[dict(id=l['id'], name=l['name'], path=l['path']) for l in s._libs()], sorting=x and {k: v for k, v in x.items() if k != 'left'}, items=[], left=[], groups=[],
                 blender=bool(programs.found(s.app.settings)['blender']['version']), trash=system.TRASH)
        if x and any(l['id'] == x['lib'] for l in s._libs()):
            r.update(items=[i.show(x['folder']) for i in s.loose.values()], left=x['left'][:300], groups=s._tools(s._lib(x['lib'])).groups)
        return r

    def do_where(s, id, name, group):
        """which file goes where"""
        x = s.loose.get(id)
        if not x or not s.sorting:
            raise Problem('This is no longer in the list')
        e = s._tools(s._lib(s.sorting['lib']))
        return dict(files=[dict(file=r, to=q, why=w) for r, q, w in sort.plan(x, e, moves.asset_name(name), group)], whole=x.whole)

    def do_sort(s, items, relink=True):
        """items: [{id, name, group}]"""
        S = s.sorting
        if not S:
            raise Problem('Look at a folder first')
        s._source(S['folder'], S['copy'])
        T = s._lib(S['lib'])
        e = s._tools(T)
        L, seen = [], set()
        for x in items:
            o = s.loose.get(x.get('id'))
            if not o or o.done:
                continue
            n, g = moves.asset_name(x.get('name', '')), e.group_path(str(x.get('group', '')))
            if f'{g}/{n}'.lower() in seen or taken(moves.place(T, f'{g}/{n}')):
                raise Problem(f'{g}/{n} is there twice or in the library already. Give one of them another name.')
            seen.add(f'{g}/{n}'.lower())
            L.append((f'{g}/{n}', {T['id']}, S['folder'], (o, n, g)))
        if not L:
            raise Problem('Nothing is chosen')
        able = relink and bool(programs.found(s.app.settings)['blender']['version'])

        def fn():
            tmp = os.path.join(s.app.folder, 'undo', '_work')
            new = []

            def one(it, x):
                o, n, g = x
                if o == 'links':
                    return s._relink(it, T, e, n, tmp)
                p = sort.run(it, o, e, T, g, n, S['copy'], S['folder'], tmp)
                o.done = p
                new.append(p)
            k, r = 0, None
            title = f'{"Copied" if S["copy"] else "Sorted"} {checks.plural(len(L), "asset")} from {os.path.basename(S["folder"])}'
            scenes = [('Picture links in Blender and USD files', {T['id']}, S['folder'], ('links', new, ''))] if able else []
            k, r = s._batch(title, L + scenes, one)
            k = len(new)
            wipe(tmp) if os.path.isdir(tmp) else None
            return s._sum(f'{checks.plural(k, "asset")} {"copied" if S["copy"] else "moved"} into {T["name"]}', r)
        return s._go('Sorting', fn)

    def _relink(s, it, lib, e, new, tmp):
        """Blender scenes and USD files that lost their pictures by the move find them again. Blender works on a copy beside each"""
        J, back = [], {}
        try:
            for p in new:
                d = moves.place(lib, p)
                for r, _, F in os.walk(d):
                    if os.path.basename(r).lower() in {s.app.settings['folders']['source'].lower(), 'source'}:
                        for f in F:
                            if ext(f) in ('.blend', '.usd', '.usda', '.usdc'):
                                a, b = os.path.join(r, f), os.path.join(r, '_relink_' + f)
                                shutil.copyfile(a, b)
                                back[os.path.normcase(b)] = a, b
                                J.append([d, b, {}])
            if not J:
                return
            s._say(f'Checking the picture links of {checks.plural(len(J), "scene")}')
            os.makedirs(tmp, exist_ok=True)
            e.work, s.proc = tmp, e
            j = os.path.join(tmp, 'relink.json')
            with open(j, 'w', encoding='utf-8') as h:
                json.dump(J, h)
            if exists(j + 'l'):
                os.remove(j + 'l')
            e.blender('relink.py', [j])
            for l in open(j + 'l', encoding='utf-8').read().splitlines() if exists(j + 'l') else []:
                x = json.loads(l)
                a, b = back[os.path.normcase(os.path.normpath(x['file']))]
                if x.get('fixed') and not x.get('err'):
                    with open(b, 'rb') as h:
                        it.write(a, h.read())
        finally:
            s.proc = None
            for a, b in back.values():
                if exists(b):
                    os.remove(b)

    # ---- taking back
    def do_history(s):
        return dict(s.do_state(), changes=s.log.list(), trash=system.TRASH)

    def do_undo(s, op):
        o = s.log.ops.get(op)
        if not o:
            raise Problem('This change is no longer in the list')

        def fn():
            try:
                n, bad = s.log.undo(op, s._tell)
            finally:
                s.shelf.forget()
                s.version += 1
                s.found, s.checked = {}, None
                s.loose, s.sorting = {}, None
                s.app.filed()
            return dict(text='Undone: ' + o['title'] if n and not bad else f'{n} put back, {len(bad)} not' if bad else 'Nothing to undo', problems=bad[:50])
        return s._go('Putting back', fn)
