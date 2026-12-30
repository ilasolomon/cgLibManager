"""Changes to files that can be taken back. Everything the organizer does goes through here.

A change is a list of items (mostly one asset each), an item is a list of steps. Every step is written to organizer-log.jsonl before it is done.
When a step fails, the steps of its item are taken back at once and the other items go on. When the program or the computer stops in the middle,
the unfinished item is taken back at the next start. What a step has done is judged by looking at the disk, never by the log alone.

Lines of the log:   {op, time, title}   {op, item, name, libs}   {op, item, n, do, ...}   {op, item, n, ok, ...}   {op, item, end}   {op, end}   {op, item, undoing}   {op, item, n, back}   {op, item, undone}
Steps:
  rename a b        a file or folder to another place on the same drive
  carry a b         to another drive: copied, compared, then the original goes to the Recycle Bin
  bin p             to the Recycle Bin; where there is none, into the folder _removed of the library
  mkdir d, rmdir d  an empty folder
  add f             a new file that was made by the program
  write f           a changed file; what was different is kept in the folder undo
  meta f            some values of a metadata.json, so that other changes to it in the meantime stay
  follow a b        an entry of the catalog has another address now, so its own picture and note go along
  forget id         an entry of the catalog is gone
"""
import contextlib
import errno
import filecmp
import hashlib
import json
import os
import shutil
import threading
import time
import zlib

from .. import data, libraries, system
from ..data import Problem
from ..importer.base import Stopped, explain, wipe
from ..system import patient

PART = '.part'
REMOVED = '_removed'


class Gone(Problem):
    pass


def exists(p):
    return os.path.lexists(p)


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def taken(p, but=None):
    """something with this name is there already. Names that differ only in capitals count, so that a library can go from Linux to Windows"""
    d, n = os.path.split(p)
    try:
        L = [x for x in os.listdir(d) if x.lower() == n.lower()]
    except OSError:
        return False
    return any(not (but and same_file(os.path.join(d, x), but)) for x in L)


def under(p, d):
    """the part of p below d, '' when it is d itself, None when it lies elsewhere"""
    a, b = os.path.normcase(os.path.normpath(p)), os.path.normcase(os.path.normpath(d))
    return '' if a == b else os.path.normpath(p)[len(os.path.normpath(d)) + 1:] if a.startswith(b.rstrip('\\/') + os.sep) else None


def files(p):
    if not os.path.isdir(p):
        return ['']
    return sorted(os.path.relpath(os.path.join(r, f), p) for r, _, F in os.walk(p) for f in F)


def equal(a, b, part=False):
    """the same files with the same content. part: b may lack some"""
    A, B = files(a), files(b)
    j = lambda d, f: os.path.join(d, f) if f else d
    return (set(B) <= set(A) if part else A == B) and all(filecmp.cmp(j(a, f), j(b, f), shallow=False) for f in B)


def one_drive(a, b):
    """can a be renamed to b? b need not exist yet"""
    d = os.path.dirname(b)
    while not os.path.isdir(d) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    return os.stat(a).st_dev == os.stat(d).st_dev


def free_to_move(p):
    """raise when a program has something in here open; Windows refuses to rename the folder then"""
    try:
        patient(os.rename, p, p)
    except OSError as x:
        raise Problem(explain(x) or f'{p} cannot be moved: {x.strerror}') if not isinstance(x, PermissionError) else \
            Problem(f'{p} is in use, or may not be changed. Close the programs and folder windows that have it open, then try again.')


class Journal:
    def __init__(s, app, stop):
        s.app, s.stop = app, stop
        s.file = os.path.join(app.folder, 'organizer-log.jsonl')
        s.kept = os.path.join(app.folder, 'undo')
        s.lock = threading.RLock()
        s.ops = {}                  # id -> {op, time, title, items: {number: {name, libs, steps, end, undone}}, end}
        s.say = lambda text: None
        s._load()

    # ---- the log
    def _load(s):
        try:
            with open(s.file, encoding='utf-8') as f:
                L = f.read().split('\n')
        except FileNotFoundError:
            return
        except (OSError, ValueError) as x:
            raise Problem(f'{s.file} cannot be read ({x}). Rename it to start again.')
        for l in L:
            try:
                s._take(json.loads(l)) if l.strip() else None
            except (ValueError, KeyError, TypeError):
                pass                # the computer stopped while this line was written

    def _take(s, r):
        """one line of the log"""
        r = dict(r)
        id, i, n = r.pop('op'), r.pop('item', None), r.pop('n', None)
        if i is None:
            o = s.ops.setdefault(id, dict(op=id, items={}, title='', time='', end=False))
            o.update(r)
            return
        I = s.ops[id]['items'].setdefault(i, dict(name='', libs=[], steps=[], end='', undone=False))
        if n is None:
            I.update(r)
        elif 'do' in r:
            I['steps'].append(r)
        else:
            I['steps'][n].update(r)

    def _write(s, sure=False, **r):
        with s.lock:
            try:
                new = not os.path.exists(s.file)
                with open(s.file, 'a', encoding='utf-8') as f:
                    if not new and f.tell() and s._cut():
                        f.write('\n')
                    f.write(json.dumps(r, ensure_ascii=False) + '\n')
                    if sure:
                        f.flush()
                        os.fsync(f.fileno())
            except OSError as x:
                raise Problem(f'{s.file} could not be written ({x.strerror}), so nothing more was changed.')
            s._take(r)

    def _cut(s):
        """the last line is not complete"""
        if getattr(s, '_whole', False):
            return False
        s._whole = True
        with open(s.file, 'rb') as f:
            f.seek(-1, 2)
            return f.read(1) != b'\n'

    def begin(s, title):
        s.recover()
        id = time.strftime('%Y%m%d-%H%M%S')
        n = 1
        while f'{id}-{n}' in s.ops:
            n += 1
        id = f'{id}-{n}'
        s._write(op=id, time=time.strftime('%Y-%m-%d %H:%M'), title=title)
        return id

    def done(s, op):
        if not s.ops[op]['items']:
            s.ops.pop(op)           # nothing happened, so it is nothing to take back
            return
        s._write(op=op, end=True)

    @contextlib.contextmanager
    def item(s, op, name, libs, root=''):
        """with log.item(...) as it: it.rename(...). An error takes back what was done in it. root: where things are put aside when there is no Recycle Bin"""
        i = max(s.ops[op]['items'], default=-1) + 1
        it = Item(s, op, i, name, list(libs), root)
        with s.app.libraries.hold(libs):
            try:
                yield it
            except BaseException as x:
                if it.steps():
                    left = s._back(op, i, now=True)
                    if not left:
                        s._write(op=op, item=i, end='failed')
                    elif isinstance(x, (Problem, OSError)) and not isinstance(x, Stopped):
                        raise Problem(f'{x if isinstance(x, Problem) else explain(x) or x} It could not be put back completely: {left}') from x
                if isinstance(x, OSError):
                    raise Problem(explain(x) or str(x)) from x
                raise
            if it.steps():
                s._write(op=op, item=i, end='ok')

    # ---- taking back
    def recover(s):
        """take back what a program that was cut off left half done. Returns what came of it, or '' """
        O = []
        for o in list(s.ops.values()):
            for i, I in list(o['items'].items()):
                again = I['end'] == 'ok' and I.get('undoing') and not I['undone']         # cut off while it was put back: go on with that
                if I['end'] and not again or not I['steps']:
                    continue
                flag = dict(undone=True) if again else dict(end='failed')
                try:
                    with s.app.libraries.hold(I['libs']):
                        left = s._back(o['op'], i, now=True)
                except Gone as x:
                    if not s._reach(I['libs']):
                        O.append(f'{I["name"]} was interrupted. It is put back when its drive is there again.')
                        continue
                    s._write(op=o['op'], item=i, **(dict(undone=True) if again else dict(end='lost')))
                    O.append(f'{I["name"]} was interrupted last time, and somebody moved it since: {x}')
                    continue
                except (Problem, OSError) as x:
                    left = str(x)
                if left and not s._reach(I['libs']):
                    O.append(f'{I["name"]} was interrupted. It is put back when its drive is there again.')
                elif left:
                    O.append(f'{I["name"]} was interrupted and could not be put back yet: {left}')
                else:
                    s._write(op=o['op'], item=i, **flag)
                    O.append(f'{I["name"]} was interrupted last time. It is back as it was before.')
        return ' '.join(O)

    def _reach(s, libs):
        return all(os.path.isdir(x['path']) for x in s.app.libraries.list if x['id'] in libs)

    def undo(s, op, tell=lambda i, n, t: None):
        """-> (number of items put back, [reasons why others were not])"""
        o = s.ops.get(op)
        if not o:
            raise Problem('This change is no longer in the list')
        L = [i for i, I in o['items'].items() if I['end'] == 'ok' and not I['undone']]
        n, bad = 0, []
        for k, i in enumerate(reversed(L)):
            if s.stop.is_set():
                bad.append('Stopped. The rest can still be undone.')
                break
            I = o['items'][i]
            tell(k, len(L), I['name'])
            try:
                with s.app.libraries.hold(I['libs']):
                    why = '' if I.get('undoing') else s._can_go_back(I)
                    if not why:
                        first = not I.get('undoing')
                        if first:
                            s._write(sure=True, op=op, item=i, undoing=True)
                        why = s._back(op, i, now=not first)
            except (Problem, OSError) as x:
                why = str(x) if isinstance(x, Problem) else explain(x) or str(x)
            if why:
                bad.append(f'{I["name"]}: {why}')
            else:
                s._write(op=op, item=i, undone=True)
                n += 1
        return n, bad

    def _now(s, p, later):
        """where a path of an earlier step is after the later steps; None when it is in the Recycle Bin"""
        for x in later:
            if x['do'] == 'bin' and under(p, x['p']) is not None:
                return None
            if x['do'] in ('rename', 'carry') and not x.get('back'):
                r = under(p, x['a'])
                if r is not None:
                    p = os.path.join(x['b'], r) if r else x['b']
        return p

    def _can_go_back(s, I):
        """'' or the reason why not. Looks only, so that an item is put back completely or not at all"""
        S = [x for x in I['steps'] if not x.get('back')]
        for k in range(len(S) - 1, -1, -1):
            x, later = S[k], S[k + 1:]
            w = x['do']
            if w in ('rename', 'carry'):
                b = s._now(x['b'], later)
                if b is None:
                    continue                # it comes back together with its folder
                if not exists(b):
                    return f'{b} is not there. Was it moved again? Undo the later change first.'
                a = s._now(x['a'], later)
                made = [y.get('a') or y.get('f') or y.get('d') for y in later if y['do'] in ('rename', 'carry', 'add', 'mkdir') or y['do'] == 'write' and y['new']]
                if a and taken(a, but=b) and not any(under(x['a'], m) == '' for m in made):
                    return f'{x["a"]} is taken by something else now.'
            elif w == 'bin':
                if exists(x['p']):
                    return f'{x["p"]} is taken by something else now.'
                if not s._in_bin(x):
                    return f'{os.path.basename(x["p"])} is not in the {system.TRASH} any more.'
        return ''

    def _in_bin(s, x):
        return exists(x['how']) if x.get('how') not in (None, 'trash') else bool(system.in_trash(x['p'], x.get('at')))

    def _back(s, op, i, now=False):
        """take back the steps of an item, last one first. now: right after a failure or an interruption, when the last step may be half done. Returns '' or what went wrong"""
        S = s.ops[op]['items'][i]['steps']
        for n in range(len(S) - 1, -1, -1):
            x = S[n]
            if x.get('back'):
                continue
            try:
                why = getattr(s, '_un' + x['do'])(x, now, op)
            except Gone:
                raise
            except Problem as e:
                why = str(e)
            except OSError as e:
                why = explain(e) or str(e)
            if why:
                return why
            s._write(op=op, item=i, n=n, back=True)
        return ''

    def _unrename(s, x, now, op):
        a, b = x['a'], x['b']
        if exists(b) and not (exists(a) and not same_file(a, b)):
            os.makedirs(os.path.dirname(a), exist_ok=True)
            patient(os.rename, b, a)
        elif not exists(a):
            raise Gone(f'Neither {a} nor {b} can be found.')
        elif not now:
            return f'{b} is not there'

    def _uncarry(s, x, now, op):
        a, b = x['a'], x['b']
        t = os.path.join(os.path.dirname(b), '_' + os.path.basename(b) + PART)
        if now:
            wipe(t) if os.path.isdir(t) else patient(os.remove, t) if exists(t) else None
        if exists(a):
            if not exists(b):
                return '' if now else f'{b} is not there'
            if equal(a, b, part=now):         # the copy only, or what is left of it when clearing it was cut off; the original never left
                wipe(b) if os.path.isdir(b) else patient(os.remove, b)
                return f'{b} could not be cleared away' if exists(b) else ''
            return f'{a} and {b} are both there and not the same'
        if not exists(b):
            raise Gone(f'Neither {a} nor {b} can be found.')
        s.carry(b, a, x.get('root', ''), True)

    def _unbin(s, x, now, op):
        p = x['p']
        if exists(p):
            return '' if now else f'{p} is taken by something else now'
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if x.get('how') in (None, 'trash'):
            if system.untrash(p, x.get('at')):
                return ''
            if x.get('how'):
                return f'{p} is not in the {system.TRASH} any more'
        h = x.get('how') or x.get('else', '')
        if h and exists(h):
            patient(os.rename, h, p)
            return ''
        return f'{p} could not be found again'

    def _unmkdir(s, x, now, op):
        with contextlib.suppress(OSError):
            if not os.listdir(x['d']):          # else somebody put something in
                patient(os.rmdir, x['d'])

    def _unrmdir(s, x, now, op):
        os.makedirs(x['d'], exist_ok=True)

    def _unadd(s, x, now, op):
        if exists(x['f']):
            q = os.stat(x['f'])
            if [q.st_size, q.st_mtime_ns] == x.get('was') or now and not x.get('was'):       # made by the program and not touched since
                patient(os.remove, x['f'])
            else:
                s.throw(x['f'], x.get('root', ''))

    def _unwrite(s, x, now, op):
        f, k = x['f'], os.path.join(s.kept, op, x['kept'])
        if not exists(f) and not x['new']:
            return f'{f} is not there'
        if exists(f + '.tmp') and now:
            patient(os.remove, f + '.tmp')
        if not exists(f):
            return ''
        with open(f, 'rb') as h:
            b = h.read()
        if hashlib.sha1(b).hexdigest() != x['sha']:
            if now and (x.get('ok') is None or hashlib.sha1(b).hexdigest() == x['was']):
                return ''           # it was not written yet, or is back already
            if x['new']:                # made by the program and changed since: out of the way, but not lost
                s.throw(f, x.get('root', ''))
                return ''
            return f'{f} was changed in the meantime'
        if x['new']:
            patient(os.remove, f)
            return ''
        with open(k, 'rb') as h:
            mid = zlib.decompress(h.read())
        put(f, b[:x['pre']] + mid + (b[-x['post']:] if x['post'] else b''))

    def _unmeta(s, x, now, op):
        f = x['f']
        if not exists(f):
            return '' if now else f'{f} is not there'
        m = data.read(f, {})
        new = dict(m)
        for k, (a, b) in x['set'].items():
            if new.get(k) == b:
                if a is None:
                    new.pop(k, None)
                else:
                    new[k] = a
        if isinstance(m.get('tags'), list):
            T = [t for t in m['tags'] if t not in x['more']]
            new['tags'] = sorted(T + [t for t in x['less'] if t not in T]) if x['more'] or x['less'] else m['tags']
        if new != m:
            data.write(f, new)

    def _unfollow(s, x, now, op):
        s.app.follow(x['b'], x['a'])

    def _unforget(s, x, now, op):
        s.app.remember(x['id'], x['kept'])

    # ---- the larger steps
    def carry(s, a, b, root='', sure=False):
        """to another drive. The original goes last, and only when the copy is complete. sure: not to be stopped, because it puts something back"""
        d = os.path.dirname(b)
        os.makedirs(d, exist_ok=True)
        need = sum(os.path.getsize(os.path.join(a, f) if f else a) for f in files(a))
        if need > shutil.disk_usage(d).free - 50_000_000:
            raise Problem(f'There is not enough free space for {os.path.basename(a)}: it needs {need / 1e9:.2f} GB.')
        free_to_move(a)
        t = os.path.join(d, '_' + os.path.basename(b) + PART)

        def copy(x, y):
            if s.stop.is_set() and not sure:
                raise Stopped()
            try:
                return shutil.copy2(x, y)
            except OSError as e:            # copytree would go on with the other files
                raise Problem(explain(e) or str(e)) from e
        wipe(t) if os.path.isdir(t) else None           # from a copy that was cut off
        try:
            if os.path.isdir(a):
                shutil.copytree(a, t, copy_function=copy)
            else:
                copy(a, t)
            if not equal(a, t):
                raise Problem(f'{a} was not copied correctly, so it stays where it is.')
            patient(os.rename, t, b)
        except BaseException:
            wipe(t) if os.path.isdir(t) else patient(os.remove, t) if exists(t) else None
            raise
        return s.throw(a, root)

    def throw(s, p, root=''):
        """to the Recycle Bin; where there is none, aside. Returns 'trash' or the new place"""
        free_to_move(p)
        if system.trash([p]) and not exists(p):
            return 'trash'
        if not exists(p):
            return 'trash'
        q = s.aside(p, root)
        os.makedirs(os.path.dirname(q), exist_ok=True)
        patient(os.rename, p, q)
        return q

    def aside(s, p, root=''):
        d = os.path.join(root if root and under(p, root) else os.path.dirname(p), REMOVED)
        n, k = os.path.basename(p), 2
        q = os.path.join(d, n)
        while exists(q):
            q, k = os.path.join(d, f'{n}_{k}'), k + 1
        return q

    def list(s, most=100):
        """the last changes, newest first"""
        with s.lock:
            O = []
            for o in list(s.ops.values())[::-1]:
                I = [i for i in o['items'].values() if i['end'] == 'ok']
                if I:
                    names = [i['name'] for i in I]
                    O.append(dict(op=o['op'], time=o['time'], title=o['title'], names=names[:200], count=len(I), undone=sum(i['undone'] for i in I)))
                if len(O) >= most:
                    break
            return O


def put(f, b):
    with open(f + '.tmp', 'wb') as h:
        h.write(b)
    patient(os.replace, f + '.tmp', f)


class Item:
    """the steps of one item. Each checks right before it acts, since other programs may have been there"""

    def __init__(s, log, op, i, name, libs, root):
        s.log, s.op, s.i, s.name, s.libs, s.root = log, op, i, name, libs, root

    def steps(s):
        I = s.log.ops[s.op]['items'].get(s.i)
        return I['steps'] if I else []

    def _do(s, do, **k):
        if s.log.stop.is_set():
            raise Stopped()
        first = not s.steps()
        if first:
            s.log._write(op=s.op, item=s.i, name=s.name, libs=s.libs)
        n = len(s.steps())
        s.log._write(sure=first, op=s.op, item=s.i, n=n, do=do, **k)
        return n

    def _ok(s, n, **k):
        s.log._write(op=s.op, item=s.i, n=n, ok=True, **k)

    def folder(s, d):
        """make a folder and those above it"""
        L = []
        while not os.path.isdir(d):
            if exists(d):
                raise Problem(f'{d} is a file, so there cannot be a folder of that name')
            L.append(d)
            up = os.path.dirname(d)
            if up == d:
                raise Problem(f'{d} is not there. Is its drive away?')
            d = up
        for d in reversed(L):
            n = s._do('mkdir', d=d)
            os.mkdir(d)
            s._ok(n)

    def rename(s, a, b):
        if os.path.normpath(a) == os.path.normpath(b):
            return
        if not exists(a):
            raise Problem(f'{a} is not there any more')
        if under(b, a):
            raise Problem(f'{a} cannot be moved into itself')
        if taken(b, but=a):
            raise Problem(f'{b} is there already')
        s.folder(os.path.dirname(b))
        if one_drive(a, b):
            free_to_move(a)
            n = s._do('rename', a=a, b=b)
            try:
                patient(os.rename, a, b)
                return s._ok(n)
            except OSError as x:
                if x.errno != errno.EXDEV and getattr(x, 'winerror', 0) != 17:
                    raise
        n = s._do('carry', a=a, b=b, root=s.root)
        s.log.say('Copying ' + os.path.basename(a))
        s._ok(n, how=s.log.carry(a, b, s.root))

    def bin(s, p):
        if not exists(p):
            raise Problem(f'{p} is not there any more')
        free_to_move(p)
        q = s.log.aside(p, s.root)
        n = s._do('bin', p=p, at=time.time(), **{'else': q})
        how = s.log.throw(p, s.root)
        s._ok(n, how=how)
        return how

    def rmdir(s, d):
        """an empty folder, with the empty ones in it"""
        for r, D, F in os.walk(d, topdown=False):
            if F:
                raise Problem(f'{r} is not empty any more')
            n = s._do('rmdir', d=r)
            patient(os.rmdir, r)
            s._ok(n)

    def add(s, src, f, keep=False):
        """a file that was made in a working folder; keep: a copy, src stays"""
        if taken(f):
            raise Problem(f'{f} is there already')
        s.folder(os.path.dirname(f))
        n = s._do('add', f=f, root=s.root)
        try:
            if keep:
                raise OSError
            patient(os.rename, src, f)
        except OSError:
            shutil.copy2(src, f)
        q = os.stat(f)
        s._ok(n, was=[q.st_size, q.st_mtime_ns])

    def write(s, f, b):
        """new content for a file, or a new file"""
        new = not exists(f)
        old = b''
        if not new:
            with open(f, 'rb') as h:
                old = h.read()
            if old == b:
                return
        k = min(len(old), len(b))
        pre = first_difference(old, b, k)
        post = first_difference(old[::-1], b[::-1], k - pre)
        d = os.path.join(s.log.kept, s.op)
        os.makedirs(d, exist_ok=True)
        kept = f'{s.i}_{len(s.steps())}.z'
        with open(os.path.join(d, kept), 'wb') as h:
            h.write(zlib.compress(old[pre:len(old) - post]))
        n = s._do('write', f=f, new=new, root=s.root, kept=kept, pre=pre, post=post, sha=hashlib.sha1(b).hexdigest(), was=hashlib.sha1(old).hexdigest())
        put(f, b)
        s._ok(n)

    def meta(s, f, values, more=(), less=()):
        """change values of a metadata.json (None takes one out), add and take off tags. Everything else in it stays"""
        m = data.read(f, {})
        T = m.get('tags') if isinstance(m.get('tags'), list) else []
        more, less = [t for t in dict.fromkeys(more) if t not in T], [t for t in T if t in set(less) - set(more)]
        ch = {k: [m.get(k), v] for k, v in values.items() if m.get(k) != v}
        if not ch and not more and not less:
            return
        new = {k: v for k, v in {**m, **values}.items() if v is not None or k in m and k not in values}
        if more or less:
            new['tags'] = sorted([t for t in T if t not in less] + more, key=str)
        n = s._do('meta', f=f, set=ch, more=more, less=less)
        data.write(f, new)
        s._ok(n)

    def follow(s, a, b):
        if a != b:
            n = s._do('follow', a=a, b=b)
            s.log.app.follow(a, b)
            s._ok(n)

    def forget(s, id):
        kept = s.log.app.recall(id)
        n = s._do('forget', id=id, kept=kept)
        s.log.app.forget(id)
        s._ok(n)


def first_difference(a, b, most):
    """how many bytes are the same at the start"""
    n, step = 0, 1 << 16
    while n < most:
        k = min(step, most - n)
        if a[n:n + k] != b[n:n + k]:
            if k == 1:
                break
            step = max(1, k // 2)
            continue
        n += k
    return n
