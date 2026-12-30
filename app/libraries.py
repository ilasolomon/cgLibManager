"""The libraries: folders anywhere on this computer or network. Adding or taking one off the list never touches its files.

libraries.json in the data folder: [{"id", "path", "name", "kind", "off"}]
kind: any      any folder, shown as it is and never changed
      models, hdri, textures, materials      organized: Category/Subcategory/asset
"""
import contextlib
import os
import re
import threading

from . import data

KINDS = ('any', 'models', 'hdri', 'textures', 'materials')
PICTURES = ('thumbnail.jpg', 'thumbnail.jpeg', 'thumbnail.png', 'thumbnail.webp')
IMAGES = {'.jpg', '.jpeg', '.png', '.webp'}
# not worth an entry of its own when it lies directly in a folder that is shown as it is
JUNK = re.compile(r'^(\.|\$|~)|(~|\.(blend\d+|bak|tmp|ini|db|lnk|url))$|^(thumbs\.db|desktop\.ini|system volume information|__pycache__|license.*|read ?me.*)$', re.I)
SKIP = ('_', '.', '$', '[')
TYPES = {'hdri': 'hdri', 'texture set': 'textures', 'image': 'textures', 'sequence': 'textures', 'collection': 'textures', 'brush': 'textures',
         'materialx': 'materials', 'substance': 'materials', 'unreal': 'materials'}


def junction(e):
    """a Windows folder link; Python before 3.12 cannot tell"""
    return hasattr(e, 'is_junction') and e.is_junction()


def same(p):
    if os.sep == '/':                   # links are common on Linux, and may lead into another library
        p = os.path.realpath(p)
    return os.path.normcase(os.path.normpath(p)).rstrip('\\/') + os.sep


def label(p):
    """a name to start with: V:\\cg\\maya_lib -> Maya"""
    n = os.path.basename(os.path.normpath(p)) or os.path.splitdrive(p)[0]
    n = re.sub(r'(?i)[_ -]?lib(rary)?$', '', n).replace('_', ' ').strip() or n
    return n[0].upper() + n[1:]


def folders(d):
    try:
        return sorted((e for e in os.scandir(d) if e.is_dir() and not junction(e) and not e.name.startswith(SKIP)
                       and e.name.lower() != 'system volume information'), key=lambda e: e.name.lower())
    except OSError:
        return []


def is_asset(names, parts):
    """names: what a folder holds, in small letters"""
    return bool(names & (parts | {'metadata.json', *PICTURES}))


def organized(lib, settings):
    """the asset folders of an organized library"""
    return assets(lib['path'], parts(settings), skip={settings['inbox'].lower()})


def assets(d, parts, depth=0, links=None, skip=()):
    """the asset folders of an organized library: they hold metadata.json, a thumbnail or one of the standard sub-folders.
    skip: folders directly in the library that are something else, such as the downloads folder"""
    links = {os.path.realpath(d)} if links is None else links
    try:
        E = list(os.scandir(d))
    except OSError:
        return
    names = {e.name.lower() for e in E}
    if depth > 1 and is_asset(names, parts):
        yield d
        return
    if depth == 1 and is_asset(names, parts):           # directly in the library: an asset without a category, or a category that happens to hold such a name
        if 'metadata.json' in names or not any(e.is_dir() and e.name.lower() not in parts and not e.name.startswith(SKIP) for e in E):
            yield d
            return
    for e in E:
        if e.name.startswith(('_', '.', '$')) or not e.is_dir() or junction(e) or not depth and e.name.lower() in skip:
            continue
        if e.is_symlink():                  # follow a link once, and never back to where it came from
            r = os.path.realpath(e.path)
            if r in links or (d + os.sep).startswith(r + os.sep):
                continue
            links.add(r)
        yield from assets(e.path, parts, depth + 1, links)


def parts(settings):
    """names of the sub-folders that make a folder an asset; the standard names keep working when the person uses other ones"""
    from .settings import DEFAULTS
    return {v.lower() for F in (DEFAULTS['folders'], settings['folders']) for k, v in F.items() if k != 'work'}


def guess(d):
    """organized libraries are recognised by their metadata.json; everything else is shown as it is. Some libraries hold a few assets of another kind,
    so up to 24 are looked at, not more than 4 of a category, and most of them decide"""
    n, found, V = 0, False, {}
    for a in folders(d)[:12]:
        for b in folders(a.path)[:12]:
            k = 0
            for c in [b.path] + [x.path for x in folders(b.path)[:12]]:
                n += 1
                f = os.path.join(c, 'metadata.json')
                if k < 4 and os.path.isfile(f):
                    k, found = k + 1, True
                    try:
                        t = data.read(f, {}).get('type')
                    except data.Problem:
                        continue
                    if not t or str(t) in TYPES:            # models have no type
                        v = TYPES[str(t)] if t else 'models'
                        V[v] = V.get(v, 0) + 1
                if n > 300 or sum(V.values()) >= 24:
                    break
            if n > 300 or sum(V.values()) >= 24:
                break
        if n > 300 or sum(V.values()) >= 24:
            break
    return max(V, key=V.get) if V else 'models' if found else 'any'


def entries(d):
    """what is listed of a folder that is shown as it is. A picture named like a file belongs to that file; empty folders are left out"""
    E = [e for e in os.scandir(d) if not JUNK.search(e.name)]
    ext = lambda e: os.path.splitext(e.name)[1].lower()
    beside = {os.path.splitext(e.name)[0].lower() for e in E if e.is_file() and ext(e) not in IMAGES}
    for e in E:
        if e.is_dir():
            if any(f for _, _, f in os.walk(e.path)):
                yield e
        elif ext(e) not in IMAGES or os.path.splitext(e.name)[0].lower() not in beside:
            yield e


def count(lib, settings):
    """entries in a library; None when its folder cannot be reached"""
    if not os.path.isdir(lib['path']):
        return None
    if lib['kind'] != 'any':
        return sum(1 for _ in organized(lib, settings))
    try:
        return sum(1 for _ in entries(lib['path']))
    except OSError:
        return None


class Libraries:
    def __init__(s, folder):
        s.file = os.path.join(folder, 'libraries.json')
        s.locks = {}
        s.list = data.read(s.file, [])
        for x in s.list:
            if not isinstance(x, dict) or not x.get('id') or not x.get('path') or x.get('kind') not in KINDS:
                raise data.Problem(s.file + ' has a library without an id, a path or a known kind.')
            x.setdefault('name', label(x['path']))

    def get(s, id):
        for x in s.list:
            if x['id'] == id:
                return x
        raise data.Problem('This library is no longer in the list')

    @contextlib.contextmanager
    def hold(s, ids):
        """while a tool puts assets into these libraries or moves them, no other tool does"""
        L = [s.locks.setdefault(i, threading.RLock()) for i in sorted(set(ids))]
        for l in L:
            l.acquire()
        try:
            yield
        finally:
            for l in reversed(L):
                l.release()

    def on(s):
        return [x for x in s.list if not x.get('off')]

    def _path(s, p, but=None):
        """a folder that can be added: it exists and does not overlap another library"""
        p = os.path.expanduser(str(p).strip().strip('"'))
        if not os.path.isabs(p):
            raise data.Problem('Choose a folder')
        p = os.path.abspath(p)
        if not os.path.isdir(p):
            raise data.Problem('There is no folder ' + p)
        for x in s.list:
            if x['id'] != but:
                a, b = same(p), same(x['path'])
                if a == b:
                    raise data.Problem(f'{p} is already in the list, as {x["name"]}')
                if a.startswith(b) or b.startswith(a):
                    raise data.Problem(f'{p} and {x["path"]} ({x["name"]}) lie inside each other, so their assets would be listed twice')
        return p

    def _name(s, n, but=None):
        n = str(n).strip()
        if not n:
            raise data.Problem('Give the library a name')
        if any(x['id'] != but and x['name'].lower() == n.lower() for x in s.list):
            raise data.Problem(f'There is already a library called {n}')
        return n

    def _save(s, new):
        data.write(s.file, new)
        s.list = new

    def add(s, new):
        """[{path, name, kind}]: all of them, or none when one cannot be added"""
        with data.LOCK:
            old = s.list
            s.list = list(old)
            try:
                for x in new:
                    p = s._path(x.get('path', ''))
                    n, i = x.get('name') or label(p), 2
                    if not x.get('name'):
                        while any(y['name'].lower() == n.lower() for y in s.list):
                            n, i = f'{label(p)} {i}', i + 1
                    if x.get('kind') not in KINDS:
                        raise data.Problem('Unknown kind of library')
                    b = re.sub(r'[^\w.-]+', '_', os.path.basename(p)) or ('drive_' + p[0] if p[0].isalnum() else 'root')
                    id, i = b, 2
                    while any(y['id'].lower() == id.lower() for y in s.list):
                        id, i = f'{b}_{i}', i + 1
                    s.list.append(dict(id=id, path=p, name=s._name(n), kind=x['kind']))
                new = s.list
            finally:
                s.list = old
            s._save(new)

    def change(s, id, **v):
        """name, kind, off or path (the folder was moved, or its drive is somewhere else now)"""
        with data.LOCK:
            x = dict(s.get(id))
            if 'name' in v:
                x['name'] = s._name(v['name'], id)
            if 'path' in v:
                x['path'] = s._path(v['path'], id)
            if 'kind' in v:
                if v['kind'] not in KINDS:
                    raise data.Problem('Unknown kind of library')
                x['kind'] = v['kind']
            if 'off' in v:
                x.pop('off', None)
                if v['off']:
                    x['off'] = True
            s._save([x if y['id'] == id else y for y in s.list])

    def forget(s, id):
        """off the list; the folder stays as it is"""
        with data.LOCK:
            s.get(id)
            s._save([x for x in s.list if x['id'] != id])
