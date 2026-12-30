"""The importer: downloads become finished assets in an organized library. It needs the list of libraries and nothing else.

This file keeps the list of downloads, works on them one after another and answers the page. How a download becomes an asset is in engine.py.
An item of the list is one download. Its status:
  new        not looked at yet
  looking    being unpacked and measured, or waiting for that
  ready      the suggestions can be checked and changed
  queued     waiting to be imported, then importing
  done, problem
  split      it held several assets, which are items of their own now
In the data folder: importer.json (the last choices), import-log.csv, categories.json (optional, the person's own categories), ai (optional, the picture model).
"""
import collections
import copy
import itertools
import os
import queue
import secrets
import shutil
import threading
import time

from .. import data, programs, system
from . import kinds, texnames, turns, vision
from .base import ARCH, ORDER, Problem, Stopped, explain, ext, inside, slug, sweep, walk, wipe
from .engine import Engine, Several

PATTERNS = ['<map>_<UDIM>', '<asset>_<map>_<UDIM>', '<set>_<map>_<UDIM>', '<asset>_<set>_<map>_<UDIM>', '<map>_<res>_<UDIM>', '<Asset>_<Map>.<UDIM>']
MAKES = {'models': ('both', 'mtlx', 'usdps', 'geo', 'copy'), 'hdri': ('both', 'copy'), 'textures': ('both', 'mtlx', 'usdps', 'copy'), 'materials': ('both', 'mtlx', 'usdps', 'copy')}
ROLES = {'models': ('model', 'texture', 'work', 'info', 'skip'), 'hdri': ('model', 'made', 'plate', 'work', 'info', 'skip'),
         'textures': ('texture', 'model', 'work', 'info', 'skip'), 'materials': ('model', 'texture', 'work', 'info', 'skip')}
TEXTS = ('author', 'url', 'license', 'note')
CLICKED, IMPORT, LATER = 0, 1, 2            # what is worked on first
STILL = 30          # seconds between two messages to the other tools while many downloads are imported


class Item:
    def __init__(s, id, lib, path, hand=False):
        s.id, s.lib, s.path = id, lib, path
        s.hand = hand               # added by the person, not found in the downloads folder
        s.reset()

    def reset(s):
        s.status, s.text = 'new', ''
        s.job = None                # what engine.inspect() found, with the person's changes
        s.check = False             # held back: the person has to look at it
        s.seen = False              # the person has seen its form
        s.auto = None               # import it as soon as it was looked at: {group, ground}
        s.gone = False              # the download itself went to the Recycle Bin
        s.done = s.group = ''       # its folder in the library, and the category it went to

    def name(s):
        return os.path.basename(s.path)


class Importer:
    def __init__(s, app):
        from .shelf import Shelf
        s.app = app
        s.shelf = Shelf(app)
        s.file_ = os.path.join(app.folder, 'importer.json')
        s.last = s._last()
        s.key = secrets.token_urlsafe(16)           # part of the address of every picture
        s.engines = {}
        s.items = {}
        s.numbers = itertools.count(1)
        s.todo = queue.PriorityQueue()
        s.stop = threading.Event()
        s.lock = threading.RLock()
        s.worker = None
        s.now = None                # (item, what) that is worked on
        s.step = (0, 0, '')
        s.tally = collections.Counter()             # of the present batch: all, imported, held, failed
        s.result = ''               # what came out of the last work
        s.told = 0
        s.ticked = None             # (the setting, what the person ticked instead) for moving downloads to the Recycle Bin
        s.aside = None              # a second engine, making the pictures to choose a turn from
        s.eye = vision.Eye(os.path.join(app.folder, 'ai'))

    def _last(s):
        """the last choices; a damaged file only means that there are none"""
        try:
            v = data.read(s.file_, {})
        except Problem:
            return {}
        good = dict(lib=str, make=dict, rename=bool, pattern=str, patterns=list)
        v = {k: x for k, x in v.items() if k in good and isinstance(x, good[k])}
        for k in ('pattern', 'patterns'):
            for p in [v[k]] if k == 'pattern' and k in v else v.get(k, []):
                try:
                    texnames.check(p)
                except (ValueError, TypeError):
                    v.pop(k, None)
        return v

    # ---- what the rest of the program needs
    @property
    def busy(s):
        """an import must not be cut off because the last page was closed"""
        return any(i.status == 'queued' or i.auto is not None for i in list(s.items.values()))

    def changed(s):
        """the list of libraries or a setting is another one now"""
        s.shelf.forget()
        with s.lock:
            on = {x['id']: x for x in s.shelf.on()}
            for id, e in list(s.engines.items()):
                e.old = True
                if not s._working(id):
                    s._renew(id, on.get(id))

    def _working(s, id):
        return any(i.lib == id and i.status in ('looking', 'queued') for i in s.items.values())

    def _renew(s, id, lib):
        """after a change of the list or a setting, but never while an import is using the old ones"""
        e = s.engines[id]
        if not lib or (lib['path'], lib['kind']) != (e.lib, e.kind):
            return s._leave(id)
        e.old = False
        e.D, e.gw = e.set['folders'], e.words_of(e.kind)
        d = os.path.join(e.lib, e.set['inbox'])
        if d != e.inbox:
            e.inbox = d
            for i in [i for i in s.items.values() if i.lib == id and not i.hand]:
                s._drop(i)
        e.load_library()

    def end(s):
        """the program stops: nothing half done stays behind"""
        s.stop.set()
        for e in [*s.engines.values(), *filter(None, [s.aside])]:
            e.stop.set()
            p = e.proc
            if p:
                try:
                    p.kill()
                    p.wait(5)
                except Exception:
                    pass
        w = s.worker
        if w:
            s.todo.put((-1, 0, None, None))
            w.join(5)
        for id in list(s.engines):
            s._leave(id)

    def _leave(s, id):
        e = s.engines.pop(id)
        s.items = {k: i for k, i in s.items.items() if i.lib != id}
        wipe(e.stage)
        try:
            os.rmdir(os.path.dirname(e.stage))
        except OSError:
            pass

    def engine(s, id):
        with s.lock:
            e = s.engines.get(id)
            if e and e.old and not s._working(id):
                s._renew(id, next((x for x in s.shelf.on() if x['id'] == id), None))
                e = s.engines.get(id)
            if e and not os.path.isdir(e.lib):
                raise Problem(f'{e.lib} is not there. Was it moved, or is its drive away?')
            if not e:
                lib = next((x for x in s.shelf.on() if x['id'] == id), None)
                if not lib:
                    raise Problem('This library is not in the list of organized libraries any more')
                if not os.path.isdir(lib['path']):
                    raise Problem(f'{lib["path"]} is not there. Was it moved, or is its drive away?')
                e = s.engines[id] = Engine(s.app, lib, s.shelf, s.stop, s._say)
                e.eye, e.old = s.eye, False
                sweep(os.path.dirname(e.stage))
            return e

    def _say(s, text):
        s.step = (*s.step[:2], text)

    # ---- the list
    def _new(s, lib, path, hand=False):
        i = Item(str(next(s.numbers)), lib, path, hand)
        s.items[i.id] = i
        return i

    def _at(s, lib, path):
        k = os.path.normcase(path)
        return next((i for i in s.items.values() if i.lib == lib and os.path.normcase(i.path) == k), None)

    def _drop(s, i):
        if i.job:
            wipe(i.job['work'])
        s.items.pop(i.id, None)

    def _scan(s, lib):
        """what waits in the downloads folder now"""
        e = s.engine(lib)
        with s.lock:
            L = e.waiting()
            here = {os.path.normcase(p) for p in L}
            for p in L:
                i = s._at(lib, p)
                if not i:
                    s._new(lib, p)
                elif i.status == 'done' and i.gone:
                    i.reset()               # a new download under an old name
            for i in [i for i in s.items.values() if i.lib == lib]:
                if i.status in ('new', 'ready', 'problem') and os.path.normcase(i.path) not in here and not os.path.exists(i.path):
                    s._drop(i)
        return e

    def _item(s, id):
        try:
            return s.items[str(id)]
        except KeyError:
            raise Problem('This download is no longer in the list')

    # ---- the work, one thing after another
    def _put(s, order, what, i):
        if not s.worker:
            s.worker = threading.Thread(target=s._work, daemon=True)
            s.worker.start()
        s.todo.put((order, next(s.numbers), what, i))

    def _work(s):
        while True:
            _, _, what, i = s.todo.get()
            if what is None:
                return
            if i.id not in s.items or i.status not in ('looking', 'queued'):
                continue                # stopped or taken off the list in the meantime
            s.now, s.step = (i, what), (0, 0, 'Looking at it' if what != 'run' else 'Starting')
            s.stop.clear()
            try:
                e = s.engine(i.lib)
                if what == 'look':
                    i.job = e.inspect(i.path)
                elif what == 'measure':
                    e.measure(i.job)
                else:
                    i.done = e.run(i.job, lambda k, n, t: setattr(s, 'step', (k, n, t)))
                with s.lock:
                    s._finished(e, i, what)
            except Several as x:
                with s.lock:
                    s._several(e, i, x)
            except Stopped:
                with s.lock:
                    i.auto = None
                    i.status = 'ready' if i.job else 'new'
                    s.result = 'Stopped'
            except Exception as x:
                plain = str(x) if isinstance(x, Problem) else explain(x) if isinstance(x, OSError) else ''
                away = i.lib in s.engines and not os.path.isdir(s.engines[i.lib].lib)
                if away:
                    plain = 'The library could not be reached any more. Try again when its drive is back.'
                if not isinstance(x, Problem):
                    s.app.trouble('importing ' + i.path)
                with s.lock:
                    s._failed(i, what, plain or f'Something went wrong: {x}. The details are in errors.log in the data folder.')
            s.now = None
            with s.lock:
                if not s.busy:
                    s._batch_over()
                e = s.engines.get(i.lib)
                if e and e.old and not s._working(i.lib):
                    s._renew(i.lib, next((x for x in s.shelf.on() if x['id'] == i.lib), None))

    def _finished(s, e, i, what):
        if what != 'run':
            i.status = 'ready'
            if i.auto is not None:
                a, i.auto = i.auto, None
                s._queue(e, i, a.get('group', ''), a.get('ground'), turn=a.get('turn'))
            return
        j, i.job = i.job, None
        i.status, i.group, i.check = 'done', j['group'], False
        i.gone = not os.path.exists(i.path)
        i.text = '\n'.join(['Filed as ' + i.done] + j['warnings'])
        s.tally['imported'] += 1
        s.result = 'Imported: ' + i.done
        if time.time() - s.told > STILL:
            s._tell()

    def _failed(s, i, what, text):
        i.text = s.result = text
        if what == 'run' or i.auto is not None:
            s.tally['failed'] += 1
        i.auto = None
        if i.job:
            wipe(os.path.join(i.job['work'], 'lib'))       # the half made asset
        away = i.lib in s.engines and not os.path.isdir(s.engines[i.lib].lib)
        i.status = 'ready' if i.job and (away or os.path.isdir(i.job['raw'])) else 'problem'
        i.check = i.status == 'ready'

    def _several(s, e, i, x):
        """a download that turned out to hold several assets: one item for each"""
        if ext(i.path) in ARCH and os.path.isfile(i.path) and s.recycle and e.is_download(i.path):
            system.trash([i.path])          # it is unpacked beside it now
        i.status, a, i.auto = 'split', i.auto, None
        under = lambda p: all(inside(y, p) for y in x.sets)
        for p in e.waiting():
            if under(p):
                (s._at(i.lib, p) or s._new(i.lib, p)).status = 'split'          # the folder it was unpacked to
        L = [s._at(i.lib, y) or s._new(i.lib, y, True) for y in x.sets]
        s.result = f'{i.name()} holds {len(L)} separate assets. They are listed one by one now.' + \
            (f" {x.left} other file{'s belong' if x.left > 1 else ' belongs'} to none of them." if x.left else '')
        if a is not None:
            s.tally['all'] += len(L) - 1
            for k in L:
                s._launch(e, k, a)

    def _batch_over(s):
        t = s.tally
        if t['all'] > 1:
            s.result = ', '.join(f'{t[k]} {w}' for k, w in (('imported', 'imported'), ('held', 'waiting for your check'), ('failed', 'could not be imported')) if t[k]) or s.result
        if t['imported']:
            s._tell()
        t.clear()

    def _tell(s):
        """the other tools may want to know that there are new assets"""
        s.told = time.time()
        s.app.filed()

    # ---- importing
    def _launch(s, e, i, a):
        if i.status == 'ready':
            s._queue(e, i, a.get('group', ''), a.get('ground'), told=bool(a.get('told')), turn=a.get('turn'))
        else:
            i.auto = a
            if i.status == 'new':
                i.status = 'looking'
                s._put(LATER, 'look', i)

    def _queue(s, e, i, group='', ground=None, told=False, turn=None):
        """import a download that was looked at, or hold it back for the person"""
        j, why = i.job, ''
        if turn is not None and j.get('main') and not e.need() and turns.clean(turn) != j.get('turn', ''):        # a new picture first
            s._turned(j, turn)
            i.auto, i.status = dict(group=group, ground=ground, told=told), 'looking'
            return s._put(LATER, 'measure', i)
        s._choices(e, j)
        j['recycle'] = s.recycle and e.is_download(i.path)
        if ground is not None:
            j['ground'] = bool(ground)
        if group:
            j['group'], j['sure'] = group, True
            e.retag(j)
        try:
            s._check(e, j)
        except Problem as x:
            why = str(x)
        if not why and not (j['sure'] or i.seen or told):
            why = 'The category is only a guess. Correct it if needed, then import it.'
        if not why and not i.seen and e.doubts(j):
            why = 'Please look at the remarks, then import it.'
        if why:
            i.check, i.text = True, why
            s.tally['held'] += 1
        else:
            i.check, i.text, i.status = False, '', 'queued'
            s._put(IMPORT, 'run', i)

    def _check(s, e, j):
        if j['now'] and j['usd'] != 'copy' and not 0 < j['size'] < 1e6:
            raise Problem('Type the size as a number of metres, for example 1.8')
        e.validate(j)

    def _make(s, e):
        """what to make: the last choice for this kind of library, as far as this computer can"""
        k = s.last.get('make', {}).get(e.kind, 'both')
        return 'copy' if e.need() else k if k in MAKES[e.kind] else 'both'

    def _choices(s, e, j):
        j['usd'] = s._make(e)
        j['rename'] = s.last.get('pattern', PATTERNS[0]) if s.last.get('rename') and e.kind != 'hdri' else ''

    @property
    def recycle(s):
        """downloads go to the Recycle Bin: as in the settings, until the tick on the page is changed. A changed setting counts again"""
        on = s.app.settings['recycle_download']
        return s.ticked[1] if s.ticked and s.ticked[0] == on else on

    # ---- what the page asks
    def do_state(s, lib=''):
        """the libraries, the list of one of them, and what is going on"""
        L = [x for x in s.shelf.on()]
        ids = [x['id'] for x in L]
        lib = lib if lib in ids else s.last.get('lib') if s.last.get('lib') in ids else ids[0] if ids else ''
        r = dict(libraries=[dict(id=x['id'], name=x['name'], kind=x['kind']) for x in L], lib=lib, items=[], work=None, result=s.result, key=s.key, busy=s.busy)
        if not lib:
            return r
        try:
            e = s.engine(lib)
        except Problem as x:
            return dict(r, away=str(x))
        with s.lock:
            r.update(kind=e.kind, inbox=e.inbox, groups=e.groups, need=e.need(), make=s._make(e), makes=MAKES[e.kind], roles=ROLES[e.kind], rename=bool(s.last.get('rename')), pattern=s.last.get('pattern', PATTERNS[0]),
                     patterns=PATTERNS + s.last.get('patterns', []), recycle=s.recycle,
                     items=[dict(id=i.id, name=i.name(), path=i.path, status='importing' if s.now == (i, 'run') else i.status, check=i.check, hand=i.hand, auto=i.auto is not None,
                                 group=i.group or (i.job or {}).get('group', '')) for i in s.items.values() if i.lib == lib and i.status != 'split'])
            n = s.now
            if n:
                t = s.tally
                r['work'] = dict(id=n[0].id, name=n[0].name(), what=n[1], step=s.step[0], of=s.step[1], text=s.step[2],
                                 number=t['imported'] + t['held'] + t['failed'] + 1, all=t['all'])
        return r

    def _keep(s, **v):
        with data.LOCK:
            s.last = {**s.last, **v}
            data.write(s.file_, s.last)

    def do_scan(s, lib, fresh=False):
        """the downloads folder again; fresh: the categories in the library too"""
        e = s._scan(lib)
        if fresh:
            e.load_library(True)
        if s.last.get('lib') != lib:
            s._keep(lib=lib)
        return s.do_state(lib)

    def do_choose(s, lib, make=None, rename=None, pattern=None, recycle=None):
        """choices that stay for the next downloads. recycle stays until the program ends; what it starts with is a setting"""
        if recycle is not None:
            s.ticked = (s.app.settings['recycle_download'], bool(recycle))
        e = s.engine(lib)
        v = {}
        if make is not None:
            if make not in MAKES[e.kind]:
                raise Problem('This cannot be made here')
            v['make'] = {**s.last.get('make', {}), e.kind: make}
        if rename is not None:
            v['rename'] = bool(rename)
        if pattern is not None:
            pattern = str(pattern).strip()
            try:
                texnames.check(pattern)
            except ValueError as x:
                raise Problem('Texture names: ' + str(x))
            v['pattern'] = pattern
            if pattern not in PATTERNS:
                v['patterns'] = [pattern, *(p for p in s.last.get('patterns', []) if p != pattern)][:8]
        s._keep(**v)
        return s.do_state(lib)

    def do_pick(s, lib, what):
        """the system's window for choosing downloads, starting in the downloads folder"""
        e = s.engine(lib)
        r = s.app.do_pick('files' if what == 'files' else 'folder', 'Choose downloads' if what == 'files' else 'Choose a downloaded folder', e.inbox)
        return dict(paths=[p for p in r['path'].split('\n') if p], type=r.get('type', False))

    def do_add(s, lib, paths, answer=''):
        """downloads that lie anywhere. When it is not clear what belongs together, the answer is a question; answer: yes or no"""
        e = s.engine(lib)
        P = []
        for p in paths:
            p = os.path.normpath(os.path.expanduser(str(p).strip().strip('"')))
            if not os.path.isabs(p) or not os.path.exists(p):
                raise Problem('There is no file or folder ' + p)
            P.append(p)
        D, F = [p for p in P if os.path.isdir(p)], [p for p in P if not os.path.isdir(p)]
        same = lambda a, b: os.path.normcase(a) == os.path.normcase(b)
        O = []
        for d in D:
            if same(d, e.inbox):
                continue                    # these are listed already
            E = [x for x in os.scandir(d) if not x.name.startswith(('_', '.'))]
            one = lambda x: any(ext(f) in ARCH or ext(f) in ORDER for f in walk(x.path)) if x.is_dir() else ext(x.name) in ARCH
            if e.kind == 'models' and len(E) > 1 and all(map(one, E)):
                if not answer:
                    return dict(ask=f'"{os.path.basename(d)}" holds {len(E)} separate downloads. Add each one as its own asset?', yes='Each on its own', no='Together as one', paths=P)
                if answer == 'yes':
                    O += [x.path for x in E]
                    continue
            O.append(d)
        if e.kind == 'models':
            for f in F:
                d = os.path.dirname(f)
                if any(same(d, x) for x in O):
                    continue
                N = os.listdir(d)
                if ext(f) in ORDER and not same(d, e.inbox) and 1 < len(N) < 500 and not any(ext(n) in ARCH for n in N):
                    if not answer:
                        return dict(ask=f'Take the whole folder "{os.path.basename(d)}" with its textures, or only {os.path.basename(f)}?', yes='Whole folder', no='Only the file', paths=P)
                    if answer == 'yes':
                        f = d
                O.append(f)
        else:                               # several maps or sizes of one thing are one item
            O += [f for f in F if ext(f) in ARCH]
            by = collections.defaultdict(list)
            for f in F:
                if ext(f) not in ARCH:
                    by[os.path.dirname(f)].append(f)
            for d, L in by.items():
                for n, m, fs in kinds.split(e.kind, L, d):
                    e.sets[m] = (n, fs)
                    O.append(m)
        if F and not O:
            raise Problem('There is nothing in this that the importer knows')
        ids = []
        with s.lock:
            for p in dict.fromkeys(O):
                i = s._at(lib, p) or s._new(lib, p, True)
                if i.status in ('done', 'problem', 'split'):
                    i.reset()
                i.hand = i.hand or not inside(p, e.inbox)
                ids.append(i.id)
        return dict(s.do_state(lib), added=ids)

    def do_drop(s, ids):
        """off the list again; the download itself is left alone"""
        with s.lock:
            for i in [s._item(x) for x in ids]:
                if i.status not in ('looking', 'queued'):
                    s._drop(i)
        return {}

    def do_item(s, id):
        """the form of one download. A new one is looked at first"""
        with s.lock:
            i = s._item(id)
            if i.status == 'new':
                i.status, i.text = 'looking', ''
                s._put(CLICKED, 'look', i)
            r = dict(id=i.id, name=i.name(), path=i.path, status=i.status, text=i.text, check=i.check)
            if i.status == 'done':
                r.update(done=i.done, pic=os.path.isfile(os.path.join(i.done, 'thumbnail.jpg')))
            if i.status != 'ready':
                return r
            i.seen = True
            return dict(r, form=s._form(s.engine(i.lib), i))

    def _form(s, e, i):
        j = i.job
        s._choices(e, j)
        rel = lambda p: os.path.relpath(p, j['raw']) if p else ''
        P = e.plan(j)
        try:
            P = e.named(j, P)
        except Problem:
            pass                            # a pattern that does not work yet; the page says so beside it
        l = j.get('look') or {}
        notes = e.doubts(j) + j['notes']
        if (l.get('shading') or {}).get('complex'):
            notes.append(e.shading_note(l['shading'], j['usd']))
        if l.get('gone'):
            notes.append('Pictures the model asks for but the download lacks: ' + ', '.join(l['gone'][:6]))
        fact = j.get('fact', '')
        if l.get('ok'):
            fact = f"{l.get('polys', 0):,} polygons, {l.get('mats', 0)} material{'' if l.get('mats') == 1 else 's'}, {l.get('tex', 0)} with textures"
        n = slug(j['name']).lower()
        g = j['group'].strip('/')
        d = os.path.join(e.lib, *g.split('/'), n) if g and n else ''
        return dict(name=j['name'], group=g, groups=j['groups'][:3], tags=j['tags'], **{k: j[k] for k in TEXTS}, main=rel(j['main']),
                    mains=[rel(m) for m in e.models([os.path.join(j['raw'], r) for r in j['roles']])] if e.kind == 'models' else [],
                    size=j['size'], now=j['now'], size_why=j['size_why'], low=l.get('low'), real=l.get('real'), ground=j.get('ground', True), turn=j.get('turn', ''), turned=turns.text(j.get('turn', '')), unsure=bool(l.get('unsure')) and not j.get('turn'), extra_models=j['extra_models'],
                    others=[os.path.splitext(os.path.basename(x))[0] for x in e.others(P)] if e.kind == 'models' else [], notes=notes, fact=fact,
                    pic=os.path.getmtime(j['preview']) if j['preview'] and os.path.isfile(j['preview']) else 0, to=d, taken=bool(d) and os.path.exists(d),
                    plan=[dict(file=r, to=q, why=w, role=j['roles'].get(r)) for r, q, w in P] + [dict(file=r, to='', why='left out', role=k) for r, k in j['roles'].items() if k == 'skip'])

    def do_edit(s, id, change):
        """what the person changed in the form"""
        with s.lock:
            i = s._item(id)
            if i.status != 'ready':
                raise Problem('This download is being worked on')
            e, j = s.engine(i.lib), i.job
            for k in TEXTS:
                if k in change:
                    j[k] = str(change[k]).strip()[:5000]
            if 'tags' in change:
                j['tags'] = list(dict.fromkeys(t for t in (slug(str(t)).lower() for t in change['tags']) if t))
            if 'size' in change:
                try:
                    j['size'] = float(str(change['size']).replace(',', '.'))
                except ValueError:
                    raise Problem('Type the size as a number of metres, for example 1.8')
            for k in ('ground', 'extra_models'):
                if k in change:
                    j[k] = bool(change[k])
            if 'name' in change or 'group' in change:
                j['name'] = slug(str(change.get('name', j['name']))).lower()
                j['group'] = str(change.get('group', j['group'])).strip('/ ')
                e.retag(j)
            for r, k in change.get('roles', {}).items():
                if r in j['roles'] and k in ROLES[e.kind] and os.path.join(j['raw'], r) != j['main']:
                    j['roles'][r] = k
            if 'turn' in change and j.get('main') and turns.clean(change['turn']) != j.get('turn', ''):
                s._turned(j, change['turn'])
                i.status = 'looking'
                s._put(CLICKED, 'measure', i)
            m = change.get('main')
            if m and m in j['roles'] and os.path.join(j['raw'], m) != j['main']:
                j['main'], j['notes'], j['turn'] = os.path.join(j['raw'], m), [], ''
                j.pop('kept', None)
                i.status = 'looking'
                s._put(CLICKED, 'measure', i)
            return s.do_item(id)

    @staticmethod
    def _turned(j, turn):
        """stand it another way. A size that was typed stays, since a turn does not change the largest side"""
        j['turn'], j['kept'] = turns.clean(turn), (j['size'], j['size_why'])

    def do_sides(s, id, window=''):
        """pictures of every way the model can stand, while the importer goes on working. {wait: ''}: not yet, the page asks again"""
        with s.lock:
            i = s._item(id)
            if i.status != 'ready' or not i.job.get('main'):
                raise Problem('This download is being worked on')
            e, j = s.engine(i.lib), i.job
            if e.need():
                raise Problem(e.need() + '. Without it, a model cannot be turned.')
            if s.aside:
                s.aside.stop.set()
                return dict(wait='')
            a = s.aside = copy.copy(e)
            a.stop, a.proc, a.log, a.work = threading.Event(), None, lambda t: None, os.path.join(j['work'], 'choose')
            a.window = window
        try:
            if j.get('sides', ('',))[0] != j['main']:
                j['sides'] = j['main'], a.sides(j['work'], 'raw', j['main'])
            return dict(j['sides'][1], now=j.get('turn', ''))
        except Stopped:
            return dict(stopped=True)
        finally:
            wipe(a.work)
            s.aside = None

    def do_enough(s, window):
        """this window was closed, so its pictures are not needed"""
        with s.lock:
            if s.aside and s.aside.window == window:
                s.aside.stop.set()
        return {}

    def do_category(s, lib, group):
        """make a category: its folder"""
        e = s.engine(lib)
        try:
            return dict(group=e.add_group(str(group)))
        except OSError as x:
            raise Problem(f'The folder could not be made: {x.strerror}')

    def do_start(s, ids, group='', ground=None, turn=None):
        """import these; ones not looked at yet are looked at first. group: file all of them there. ground, turn: for all of them; None leaves each as it is"""
        turn = turns.clean(turn) if turn is not None else None
        with s.lock:
            L = [i for i in map(s._item, ids) if i.status in ('new', 'looking', 'ready') and i.auto is None]
            if not L:
                return {}
            e = s.engine(L[0].lib)
            if group:
                group = e.group_path(str(group))
            if s.last.get('rename') and e.kind != 'hdri':
                e.texture_names(dict(rename=s.last.get('pattern', PATTERNS[0]), name='x'), [])
            if len(ids) == 1 and L[0].status == 'ready':
                s._choices(e, L[0].job)
                s._check(e, L[0].job)               # say at once what is missing
            if not s.busy:
                s.tally.clear()
            s.result = ''
            s.tally['all'] += len(L)
            for i in L:
                s._launch(e, i, dict(group=group, ground=ground, told=bool(group), turn=turn))
            if not s.busy:
                s._batch_over()
            return s.do_state(e.id)

    def do_stop(s):
        """stop the one being worked on and everything waiting"""
        with s.lock:
            for i in s.items.values():
                i.auto = None
                if (not s.now or s.now[0] is not i) and i.status in ('looking', 'queued'):
                    i.status = 'ready' if i.job else 'new'
            if s.now:
                s.stop.set()
                s.result = 'Stopping…'
            s.tally.clear()
        return {}

    def do_folder(s, id=''):
        """a finished asset in the file manager"""
        i = s._item(id)
        if not i.done or not os.path.isdir(i.done):
            raise Problem('Its folder is not there any more')
        s.app.open(i.done)
        return {}

    def do_inbox(s, lib):
        e = s.engine(lib)
        os.makedirs(e.inbox, exist_ok=True)
        s.app.open(e.inbox)
        return {}

    def file(s, key, what, id):
        """the file of a picture for the page, or '' """
        i = s.items.get(id)
        if not secrets.compare_digest(key.encode(), s.key.encode()) or not i:
            return ''
        return os.path.join(i.done, 'thumbnail.jpg') if what == 'done' and i.done else (i.job or {}).get('preview', '')
