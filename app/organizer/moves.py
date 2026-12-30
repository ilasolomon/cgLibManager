"""Move, rename and remove assets: what has to change along with the folder.

metadata.json gets the new name, category and tags; the files that carry the name of the asset (chair.usda, geometry/chair_geo.usd, source/chair.fbx ...) and the links
between the USD files follow a new name; the picture and note that the catalog keeps go along. Scenes elsewhere that use the asset are not looked for.
"""
import os
import re

from .. import data, libraries
from ..importer.base import ORDER, OTHER, Problem, ext, slug, words
from .journal import exists, taken, under

REF = re.compile(r'@([^@\n]+)@')
MADE = re.compile(r'(?i)(_geo|_usdps|_mtlx)$')
ALIKE = {'textures': 'surface', 'materials': 'surface'}


def fits(a, b):
    """can an asset of a library of this kind live in one of that kind"""
    return a != 'any' and ALIKE.get(a, a) == ALIKE.get(b, b)


def tag_set(path):
    from ..importer import tags
    return set(tags.tags(path))


def group_tags(g):
    return tag_set(g + '/qqqq') - {'qqqq'} if g else set()


def name_tags(n):
    return tag_set('qqqq/' + n) - {'qqqq'}


def read_meta(d):
    """({}, '') without a metadata.json, ({}, reason) when it cannot be read"""
    try:
        return data.read(os.path.join(d, 'metadata.json'), {}), ''
    except Problem as x:
        return {}, str(x)


def text(m, k):
    return m[k] if isinstance(m.get(k), str) else ''


def prim(n):
    """the name of the asset as a USD file may use it"""
    return re.sub(r'^(?=\d)', '_', re.sub(r'\W', '_', n))


def read_text(f):
    with open(f, encoding='utf-8', errors='surrogateescape', newline='') as h:
        return h.read()


def own_files(d, old, new):
    """{file: new name} for the files of the asset in d that carry its old name"""
    N, O = {}, old.lower()
    for sub in [''] + [e.name for e in os.scandir(d) if e.is_dir() and not e.name.startswith(('_', '.'))]:
        for e in os.scandir(os.path.join(d, sub)):
            s, x = os.path.splitext(e.name)
            if not e.is_file() or not s.lower().startswith(O):
                continue
            end = s[len(old):]
            if not end and x.lower() in ORDER + ['.mtlx', '.sbsar', '.spsm'] + sorted(OTHER) or end and MADE.fullmatch(end) and x.lower().startswith('.usd'):
                to = new + end + x
                if not taken(os.path.join(d, sub, to), but=e.path):
                    N[f'{sub}/{e.name}' if sub else e.name] = f'{sub}/{to}' if sub else to
    return N


def renamed(v, N):
    """the same value with the new file names"""
    if isinstance(v, str):
        return N.get(v.replace('\\', '/'), v)
    if isinstance(v, list):
        return [renamed(x, N) for x in v]
    if isinstance(v, dict):
        return {k: renamed(x, N) for k, x in v.items()}
    return v


def relinked(t, at, N, d):
    """the text of a .usda file with links to the new file names. at: its folder in the asset d"""
    L = {k.lower(): v for k, v in N.items()}

    def new(m):
        r = under(os.path.join(d, at, m[1]), d) if not re.match(r'\w\w+:|/|\w:', m[1]) else None
        to = L.get(r.replace('\\', '/').lower()) if r else None
        if not to:
            return m[0]
        p = os.path.relpath(to, at or '.').replace('\\', '/')
        return '@' + (p if p.startswith('.') else './' + p) + '@'
    return REF.sub(new, t)


def rename_inside(it, d, old, new):
    """the files of the asset in d that are called old, the USD files that name them, and the values for its metadata.json"""
    N = own_files(d, old, new)
    U = [f'{s}/{n}' if s else n for s in [''] + [e.name for e in os.scandir(d) if e.is_dir()] for n in os.listdir(os.path.join(d, s)) if n.lower().endswith('.usda') and not s.startswith('_')]
    for a, b in N.items():
        it.rename(os.path.join(d, a), os.path.join(d, b))
    for f in U:
        p = os.path.join(d, N.get(f, f))
        t = read_text(p)
        n = relinked(t, os.path.dirname(f), N, d)
        if f in N and '/' not in f:                 # the file that puts the asset together also has its name inside
            m = re.search(r'defaultPrim\s*=\s*"([^"]+)"', n)
            if m and m[1] in (old, prim(old), '_' + old[1:]):          # Pixar's own rule replaces a digit in front, others put _ before it
                a, b = re.escape(m[1]), prim(new)
                n = re.sub(rf'(defaultPrim\s*=\s*"){a}"', rf'\g<1>{b}"', n)
                n = re.sub(rf'(?m)^((?:def|over|class)\b[^"\n]*"){a}"', rf'\g<1>{b}"', n)
                n = re.sub(rf'<(/){a}(?=[/>.])', rf'<\g<1>{b}', n)
            n = re.sub(rf'(string name = "){re.escape(old)}"', rf'\g<1>{new}"', n)
        if n != t:
            it.write(p, n.encode('utf-8', 'surrogateescape'))
    m, bad = read_meta(d)
    return {k: v for k, v in renamed(m, N).items() if v != m[k]}


def asset_name(n):
    """a typed name as it is stored; what may not be a folder name is refused"""
    n = slug(str(n)).lower()
    if not n:
        raise Problem('Give the asset a name, with letters from a to z or digits')
    if n in ('con', 'prn', 'aux', 'nul') or re.fullmatch(r'(com|lpt)\d', n):
        raise Problem('Windows does not allow the name ' + n)
    return n


def place(lib, path):
    return os.path.join(lib['path'], *path.split('/'))


def relocate(it, a, lib, to, group, name, drop=True, files=True):
    """the asset at path a in lib becomes group/name in the library to. Returns its new path"""
    old_group, _, old = a.rpartition('/')
    src, new = place(lib, a), (group + '/' if group else '') + name
    dst = place(to, new)
    if not os.path.isdir(src):
        raise Problem(f'{src} is not there any more. Click Refresh.')
    if lib['id'] == to['id'] and a == new:
        raise Problem(f'{old} is already in {group}')
    if taken(dst, but=src):
        raise Problem(f'{group or to["name"]} already has something called {name}')
    it.rename(src, dst)
    settle(it, dst, to, new, old_group, old, drop, files)
    it.follow(f'{lib["id"]}/{a}', f'{to["id"]}/{new}')
    return new


def settle(it, d, to, path, old_group, old, drop=True, files=True):
    """what is inside an asset, after its folder has got its new place"""
    group, _, name = path.rpartition('/')
    ch = rename_inside(it, d, old, name) if files and name != old else {}
    f = os.path.join(d, 'metadata.json')
    m, bad = read_meta(d)
    if bad or not exists(f):
        return
    ch.update(name=name, group=group, path=path)
    if m.get('kind') in libraries.KINDS and m['kind'] != to['kind']:
        ch['kind'] = to['kind']
    more, less = set(), set()
    if group != old_group:
        more |= group_tags(group)
        less |= group_tags(old_group) - set(words(name)) if drop else set()
    if name != old:
        more |= name_tags(name) - name_tags(old)
        less |= name_tags(old) - name_tags(name) - group_tags(group)
    it.meta(f, ch, sorted(more), less - more)


def remove(it, a, lib):
    d = place(lib, a)
    if not os.path.isdir(d):
        raise Problem(f'{d} is not there any more. Click Refresh.')
    how = it.bin(d)
    it.forget(f'{lib["id"]}/{a}')
    return how


def rename_group(it, lib, old, new, paths):
    """a whole category, with everything in its folder. paths: the assets in it"""
    it.rename(place(lib, old), place(lib, new))
    for a in paths:
        b = new + a[len(old):]
        settle(it, place(lib, b), lib, b, a.rpartition('/')[0], a.rpartition('/')[2])
    it.follow(f'{lib["id"]}/{old}', f'{lib["id"]}/{new}')
