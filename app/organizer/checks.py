"""What can be wrong in an organized library, and how it is put right. Finding changes nothing.

A check looks at one asset (or at a whole library) and yields Find objects. A Find knows in words what is wrong and what its fix does; fix(it) does it, in steps
that can be undone. Right before a fix the check runs again, so nothing is done to an asset that changed in the meantime.
"""
import collections
import hashlib
import json
import os
import re
import urllib.parse
import zipfile
import zlib

from .. import libraries
from ..importer.base import ARCH, IMAGE, JUNK, ORDER, OTHER, SCENE, damaged, ext, md5, slug
from ..importer.kinds import role
from . import moves
from .journal import PART, REMOVED, taken, under

# name: (title, what it is about, ticked at the start)
CHECKS = {
    'moved': ('Renamed or moved by hand', 'The details inside the asset still have the old name or category.', True),
    'nometa': ('No details stored', 'There is no metadata.json, so tags and notes have no place.', True),
    'badmeta': ('Details that cannot be read', 'metadata.json is damaged. It is kept under another name when a new one is made.', False),
    'links': ('Broken links to files', 'A USD, .mtl or .gltf file names a file that is not where it says.', True),
    'level': ('Without a category', 'The asset lies directly in the library.', False),
    'hidden': ('Hidden assets', 'They lie inside another asset, so the catalog does not show them.', False),
    'loose': ('Not organized yet', 'Folders and files that are not part of any asset.', False),
    'nopicture': ('No picture', 'Blender can make one.', False),
    'nousd': ('No USD version', 'Blender can make one. The original stays as it is.', False),
    'shading': ('Materials not looked at yet', 'Blender can look into .blend and USD models for complex shading graphs. Those get a mark in the catalog. Nothing but the details changes.', False),
    'names': ('Untidy names', 'Spaces, accents or other signs that some programs cannot handle.', False),
    'archives': ('Archives left behind', 'Packed files inside an asset.', False),
    'twice': ('The same asset twice', 'The main files are identical.', False),
    'same': ('Identical textures', 'The same picture is there more than once, and nothing uses the extra copy.', False),
    'empty': ('Empty folders', '', False),
    'left': ('Remains of interrupted work', 'Half copied folders of this program.', True),
    'damaged': ('Damaged pictures', 'Empty or cut off files. They can only be replaced by the originals.', False),
}
SLOW = ('twice', 'same', 'damaged', 'shading')         # these read the files themselves, or are many
BLENDER = ('nopicture', 'nousd', 'shading')
USED = 'source textures geometry material'.split()
MAP = re.compile(rb'(?i)^(\s*(?:map_\w+|bump|disp|decal|refl|norm)\s+(?:-\w+\s+(?:[-\d.]+\s+|on\s+|off\s+|\w\s+)*)*)(.+?)(\s*)$')


class Find:
    def __init__(s, check, lib, path, text, does='', fix=None, key='', sure=None, act='', ids=(), around=False):
        s.around = around           # it is about what lies around the assets
        s.check, s.lib, s.path, s.text, s.does, s.fix, s.act = check, lib, path, text, does, fix, act
        s.ids = list(ids) or [f'{lib["id"]}/{path}']
        s.key = key
        s.sure = CHECKS[check][2] if sure is None else sure
        s.id = hashlib.sha1('\n'.join([check, lib['id'], path, key]).encode('utf-8', 'surrogateescape')).hexdigest()[:16]
        s.done = ''

    def show(s):
        return dict(id=s.id, check=s.check, lib=s.lib['id'], path=s.path, text=s.text, does=s.does, fix=bool(s.fix), sure=bool(s.fix) and s.sure, act=s.act, ids=s.ids, done=s.done)


def some(L, n=3):
    L = list(L)
    return ', '.join(L[:n]) + (f' and {len(L) - n} more' if len(L) > n else '')


def plural(n, one, more=''):
    return f'{n:,} {one if n == 1 else more or one + "s"}'


class Asset:
    """one asset as it is on the drive now"""

    def __init__(s, d, lib, settings):
        s.d, s.lib, s.set = d, lib, settings
        s.path = os.path.relpath(d, lib['path']).replace('\\', '/')
        s.group, _, s.name = s.path.rpartition('/')
        s.id = f'{lib["id"]}/{s.path}'
        s.files, s.dirs = {}, []                # rel -> size; folders without any file below
        s._walk(d, '')
        s.low = {f.lower(): f for f in s.files}
        s.by = collections.defaultdict(list)
        for f in s.files:
            s.by[f.rpartition('/')[2].lower()].append(f)
        s.meta, s.bad = moves.read_meta(d)
        s.F = {k: {settings['folders'][k].lower(), k} for k in settings['folders']}
        s.hidden = any((s.group.lower() + '/').startswith(x.lower() + '/') for x in settings['no_preview_groups'])

    def _walk(s, d, rel):
        n = 0
        try:
            E = list(os.scandir(d))
        except OSError:
            return 1
        for e in E:
            if e.is_dir(follow_symlinks=False) and not libraries.junction(e):
                k = s._walk(e.path, rel + e.name + '/')
                if not k:
                    s.dirs.append(rel + e.name)
                n += k
            else:
                n += 1
                if e.is_file():
                    s.files[rel + e.name] = e.stat().st_size
        return n

    def p(s, f):
        return os.path.join(s.d, *f.split('/'))

    def inside(s, k, f):
        """is this file in the source (textures, geometry ...) folder"""
        return '/' in f and f.split('/')[0].lower() in s.F[k]

    def has(s, *names):
        return any(n in s.low for n in names)


# ---- one asset
def moved(a, e):
    m = a.meta
    was = moves.text(m, 'path') or ('/'.join(filter(None, (moves.text(m, 'group'), moves.text(m, 'name')))) if moves.text(m, 'name') else '')
    was = was.replace('\\', '/').strip('/')
    if not was or a.bad:
        return
    group, _, name = was.rpartition('/')
    name = moves.text(m, 'name') or name
    main = next((x for x in a.files if '/' not in x and x.lower().endswith('.usda')), '')
    old = name if name.lower() != a.name.lower() else os.path.splitext(main)[0] if main and len([x for x in a.files if '/' not in x and x.lower().endswith('.usda')]) == 1 else a.name
    tidy = slug(a.name) == a.name            # otherwise the folder gets another name first
    N = moves.own_files(a.d, old, a.name) if old.lower() != a.name.lower() and tidy else {}
    if group == a.group and name == a.name and not N:
        return
    O = []
    if name != a.name:
        O.append(f'renamed from {name}' if not os.path.isdir(moves.place(a.lib, was)) or was == a.path else f'a copy of {was}, or renamed from it')
    if group != a.group:
        O.append(f'moved from {group or "no category"}')
    if not O:
        O.append(f'its files are still called {old}')

    def fix(it):
        moves.settle(it, a.d, a.lib, a.path, group, old if N or name == a.name else name, files=tidy)
        if was != a.path and not os.path.isdir(moves.place(a.lib, was)):
            it.follow(f'{a.lib["id"]}/{was}', a.id)
    yield Find('moved', a.lib, a.path, ', '.join(O).capitalize(), 'Correct name, category and tags' + (f', and rename {some(N.values())}' if N else ''), fix)


def nometa(a, e):
    if 'metadata.json' not in a.low:
        yield Find('nometa', a.lib, a.path, 'No metadata.json', 'Write one, with ' + plural(len(new_meta(a, e)['tags']), 'tag'), lambda it: it.write(a.p('metadata.json'), as_json(new_meta(a, e))) and None)


def badmeta(a, e):
    if a.bad:
        f = a.low['metadata.json']

        def fix(it):
            n = 'metadata.damaged.json'
            while taken(a.p(n)):
                n = n.replace('.json', '_.json')
            it.rename(a.p(f), a.p(n))
            it.write(a.p(f), as_json(new_meta(a, e)))
        yield Find('badmeta', a.lib, a.path, a.bad.split(' cannot be read ')[-1].strip('().')[:200], 'Keep it as metadata.damaged.json and write a new one. Tags and notes start again', fix)


def as_json(m):
    return json.dumps(m, ensure_ascii=False, indent=2).encode('utf-8')


def new_meta(a, e, **more):
    from ..cataloger import HOLDS
    where, types = HOLDS[a.lib['kind']]
    m = dict(name=a.name, group=a.group, path=a.path)
    if a.lib['kind'] != 'models':
        m['kind'] = a.lib['kind']
    m.update(tags=e.suggest_tags(a.group, a.name) if a.group else sorted(moves.name_tags(a.name)), formats=sorted({ext(f)[1:] for f in a.files if a.inside(where, f) and ext(f) in types}), note='')
    m['thumbnail'] = next((a.low[n] for n in libraries.PICTURES if n in a.low), '')
    m.update(more)
    return m


def unresolved(a):
    """[(file, its text as bytes, start, end, the name as written, candidates)] for links to files inside the asset that do not work"""
    O = []

    def look(f, raw, i, j, ref, quoted=False):
        x = urllib.parse.unquote(ref) if quoted else ref
        n = x.replace('\\', '/')
        if not n.strip() or re.match(r'(?i)data:|\w\w+://', n):
            return
        base = os.path.dirname(a.p(f))
        q = n.replace('<UDIM>', '1001').replace('<udim>', '1001')
        full = q if os.path.isabs(q) or re.match(r'\w:', q) else os.path.join(base, q)
        if os.path.exists(full):
            return
        b = n.split('/')[-1].lower()
        if '<udim>' in b:
            p = re.compile(re.escape(b).replace(re.escape('<udim>'), r'1\d\d\d'))
            C = sorted({os.path.dirname(x) for k, L in a.by.items() if p.fullmatch(k) for x in L})
            C = [(d + '/' if d else '') + n.split('/')[-1] for d in C]
        else:
            C = a.by.get(b, [])
        O.append((f, i, j, ref, quoted, C))
    for f in a.files:
        x = ext(f)
        if x == '.usda' and a.files[f] < 5e7 and '/_' not in '/' + f:
            t = moves.read_text(a.p(f)).encode('utf-8', 'surrogateescape')
            for m in re.finditer(rb'@([^@\n]+)@', t):
                look(f, t, *m.span(1), m[1].decode('utf-8', 'replace'))
        elif x == '.mtl' and a.inside('source', f):
            with open(a.p(f), 'rb') as h:
                t = h.read()
            i = 0
            for l in t.splitlines(True):
                m = MAP.match(l)
                if m:
                    look(f, t, i + m.start(2), i + m.end(2), m[2].decode('utf-8', 'replace'))
                i += len(l)
        elif x == '.gltf' and a.inside('source', f) and a.files[f] < 5e7:
            with open(a.p(f), 'rb') as h:
                t = h.read()
            for m in re.finditer(rb'"uri"\s*:\s*"([^"]+)"', t):
                if not m[1].startswith(b'data:'):
                    look(f, t, *m.span(1), m[1].decode('utf-8', 'replace').replace('\\/', '/'), True)
    return O


def links(a, e):
    by = collections.defaultdict(list)
    for x in unresolved(a):
        by[x[0]].append(x)
    for f, L in by.items():
        good = [x for x in L if len(x[5]) == 1]
        lost = sorted({x[3].replace('\\', '/').split('/')[-1] for x in L if len(x[5]) != 1})

        def fix(it, f=f, good=good):
            with open(a.p(f), 'rb') as h:
                b = h.read()
            for _, i, j, ref, quoted, C in sorted(good, key=lambda x: -x[1]):
                to = os.path.relpath(C[0], os.path.dirname(f) or '.').replace('\\', '/')
                to = urllib.parse.quote(to) if quoted else './' + to if f.lower().endswith('.usda') and not to.startswith('.') else to
                b = b[:i] + to.encode() + b[j:]
            it.write(a.p(f), b)
        if good:
            yield Find('links', a.lib, a.path, f'{f} does not find {some(sorted({x[3].split("/")[-1] for x in good}))}', f'Point {"it" if len(good) == 1 else "them"} at {some(sorted({x[5][0] for x in good}))}', fix, key=f)
        if lost and f.lower().endswith('.usda'):            # in .mtl files of downloads this is common, and nothing can be done
            yield Find('links', a.lib, a.path, f'{f} needs {some(lost)}, which {"is" if len(lost) == 1 else "are"} not in this asset', key=f + '|lost')


def level(a, e):
    if not a.group:
        yield Find('level', a.lib, a.path, 'Lies directly in ' + a.lib['name'], act='move')


def hidden(a, e):
    parts = libraries.parts(a.set)
    L = []
    for x in os.scandir(a.d):
        if not x.is_dir() or x.name.startswith(libraries.SKIP) or x.name.lower() in parts:
            continue
        for r, D, F in os.walk(x.path):
            N = {n.lower() for n in D + F}
            if 'metadata.json' in N or len(N & (parts | set(libraries.PICTURES))) > 1:
                L.append(os.path.relpath(r, a.d).replace('\\', '/'))
                D[:] = []
            D[:] = [n for n in D if not n.startswith(('_', '.'))]
    if not L:
        return
    if 'metadata.json' in a.low:
        for x in L:
            n = x.rpartition('/')[2]
            to = (a.group + '/' if a.group else '') + n
            free = not taken(moves.place(a.lib, to))

            def fix(it, x=x, to=to):
                it.rename(a.p(x), moves.place(a.lib, to))
                g, _, n = to.rpartition('/')
                m, bad = moves.read_meta(moves.place(a.lib, to))
                moves.settle(it, moves.place(a.lib, to), a.lib, to, moves.text(m, 'group') or g, n)
                it.follow(f'{a.id}/{x}', f'{a.lib["id"]}/{to}')
                return [a.path, to]
            yield Find('hidden', a.lib, a.path, f'{x} is an asset inside this asset', f'Move it out, to {to}' if free else f'Cannot be moved out: there is already something called {to}', fix if free else None, key=x)
        return
    stray = [x.name for x in os.scandir(a.d) if x.name.lower() in parts | set(libraries.PICTURES) | {'turntable.jpg'}]

    def fix(it):
        for n in stray:
            it.rename(os.path.join(a.d, n), os.path.join(a.d, '_loose', n))
        return L and [f'{a.path}/{x}' for x in L]
    yield Find('hidden', a.lib, a.path, f'This is a category with {plural(len(L), "asset")} in it, but {some(stray)} in it make{"s" * (len(stray) == 1)} it look like an asset', f'Move {some(stray)} into a folder _loose', fix)


def nopicture(a, e):
    if a.has(*libraries.PICTURES) or a.hidden:
        return
    M = [f for f in a.files if a.inside('source', f) and ext(f) in ORDER] if a.lib['kind'] == 'models' else \
        [f for f in a.files if (a.inside('source', f) or a.inside('textures', f)) and (ext(f) in IMAGE or ext(f) in ('.mtlx', '.blend', '.hdr', '.exr'))]
    yield Find('nopicture', a.lib, a.path, 'No picture' + ('' if M else ', and nothing here that Blender can open. You can choose a picture of your own in the catalog'), 'Make a picture' if M else '', 'picture' if M else None)


def nousd(a, e):
    if a.hidden or a.lib['kind'] == 'hdri' or any('/' not in f and ext(f) in ('.usda', '.usd') for f in a.files):
        return
    M = [f for f in a.files if a.inside('source', f) and ext(f) in ORDER] if a.lib['kind'] == 'models' else \
        [f for f in a.files if a.inside('source', f) and ext(f) in ('.mtlx', '.blend')] if a.lib['kind'] == 'materials' else [f for f in a.files if a.inside('textures', f) and ext(f) in IMAGE]
    if M and a.lib['kind'] == 'textures':           # brushes, single pictures and sequences are no material
        R = {role(f)[1] for f in M} - {''}
        if a.meta.get('type', 'texture set') != 'texture set' or len(R) < 2:
            return
    if M:
        yield Find('nousd', a.lib, a.path, 'No USD version', 'Make geometry and materials', 'usd')


def shading(a, e):
    if a.lib['kind'] != 'models' or a.bad or 'metadata.json' not in a.low or 'shading' in a.meta:
        return
    from .make import Maker
    f = Maker.source(a)
    if ext(f) in ('.blend', '.usd', '.usda', '.usdc', '.usdz'):
        yield Find('shading', a.lib, a.path, f, 'Look at its materials', 'shading')


def names(a, e):
    n = slug(a.name)
    if n and n != a.name:
        n = n.lower() if a.name.lower() != a.name and e.lower else n
        if not taken(moves.place(a.lib, (a.group + '/' if a.group else '') + n), but=a.d):
            yield Find('names', a.lib, a.path, 'Name with other signs than letters, digits and _', f'Rename to {n}', lambda it: [moves.relocate(it, a.path, a.lib, a.lib, a.group, n)])
        else:
            yield Find('names', a.lib, a.path, f'Name with other signs than letters, digits and _, and {n} exists already', act='rename')


def archives(a, e):
    for f in a.files:
        if ext(f) not in ARCH or f.split('/')[0].startswith('_'):
            continue
        all, why = unpacked(a, f)
        if all:
            yield Find('archives', a.lib, a.path, f'{f}, {a.files[f] / 1e6:,.1f} MB. Everything in it is also here unpacked', 'Put it into the ' + e.trash, lambda it, f=f: it.bin(a.p(f)) and None, key=f, sure=True)
        else:
            yield Find('archives', a.lib, a.path, f'{f}, {a.files[f] / 1e6:,.1f} MB. {why}', key=f)


def unpacked(a, f):
    """is every file of this .zip also in the asset, whatever its name is now"""
    if ext(f) != '.zip':
        return False, 'Only .zip files can be compared with what is here'
    try:
        with zipfile.ZipFile(a.p(f)) as z:
            L = [x for x in z.infolist() if not x.is_dir() and x.file_size and not JUNK.search(x.filename.rpartition('/')[2]) and '__MACOSX' not in x.filename]
        sizes = collections.defaultdict(list)
        for g, n in a.files.items():
            if g != f:
                sizes[n].append(g)
        C, lost = {}, []
        for x in L:
            for g in sizes.get(x.file_size, []):
                C[g] = C[g] if g in C else crc(a.p(g))
                if C[g] == x.CRC:
                    break
            else:
                lost.append(x.filename.rpartition('/')[2])
                if len(lost) > 3:
                    break
        return not lost and bool(L), ('Not everything in it is here unpacked: ' + some(lost)) if lost else 'It is empty'
    except (zipfile.BadZipFile, OSError, NotImplementedError):
        return False, 'It cannot be opened'


def crc(p):
    n = 0
    with open(p, 'rb') as h:
        for b in iter(lambda: h.read(1 << 20), b''):
            n = zlib.crc32(b, n)
    return n


def same(a, e):
    """identical pictures in the textures folder, of which nothing in the asset uses all but one"""
    T = collections.defaultdict(list)
    for f, n in a.files.items():
        if a.inside('textures', f) and ext(f) in IMAGE and n and '/preview/' not in f.lower():
            T[n].append(f)
    G = collections.defaultdict(list)
    for L in T.values():
        if len(L) > 1:
            for f in L:
                G[md5(a.p(f))].append(f)
    G = [L for L in G.values() if len(L) > 1]
    if not G:
        return
    U, open_ = uses(a)
    if not open_:
        return
    drop, other = [], []
    for L in G:
        need = lambda f: f.lower() in U or f.rpartition('/')[2].lower() in U
        L = sorted(L, key=lambda f: (not need(f), f.count('/'), len(f), f))
        # Black_Normal = White_Normal belong to different materials and only happen to look the same, so only real copies are offered: x.png and old/x.png, x (1).png, x_copy.png
        for f in L[1:]:
            if not need(f):
                k = next((k for k in L[:L.index(f)] if bare_name(k) == bare_name(f)), None)
                drop.append((f, k)) if k else other.append((f, L[0]))
    say = lambda D: f'{plural(len(D), "copy", "copies")}, {sum(a.files[f] for f, _ in D) / 1e6:,.1f} MB: ' + some(f'{f.split("/", 1)[1]} = {k.split("/", 1)[1]}' for f, k in D)
    if other:
        yield Find('same', a.lib, a.path, say(other) + '. The names differ, so they may be meant for different materials or maps', key='other')
    if drop:
        def fix(it):
            for f, k in drop:
                if md5(a.p(f)) == md5(a.p(k)):
                    it.bin(a.p(f))
        yield Find('same', a.lib, a.path, say(drop), f'Put {some([f for f, _ in drop])} into the {e.trash}', fix)


def bare_name(f):
    n = f.rpartition('/')[2].lower()
    n, x = os.path.splitext(n)
    return re.sub(r'(?:\s*\(\d+\)|[ _-]+copy(?:[ _-]*\d+)?|\s+-\s+copy.*)+$', '', n) + x


def uses(a):
    """(names and places of the pictures that something in the asset uses, False when a scene cannot be looked into)"""
    U = set()
    names = {f.rpartition('/')[2].lower() for f in a.files if a.inside('textures', f)}
    for f, n in a.files.items():
        x = ext(f)
        if x == '.usda':
            for m in moves.REF.finditer(moves.read_text(a.p(f))):
                r = under(os.path.join(a.d, os.path.dirname(f), m[1]), a.d)
                U.add(r.replace('\\', '/').lower() if r and '<' not in r else m[1].split('/')[-1].lower())
                if '<UDIM>' in m[1]:
                    p = re.compile(re.escape(m[1].split('/')[-1].lower()).replace(re.escape('<udim>'), r'1\d\d\d'))
                    U |= {k for k in names if p.fullmatch(k)}
        elif x in {'.usd', '.usdc'} and a.inside('geometry', f):
            pass
        elif x in ORDER or x in OTHER or x in SCENE or x in ('.mtl', '.mtlx', '.sbs'):
            if n > 4e8 or x in ('.usdc', '.usd', '.usdz', '.max', '.ztl', '.zpr', '.c4d', '.spp', '.hip', '.hiplc', '.hipnc'):
                return U, False                     # packed inside; its names cannot be read
            with open(a.p(f), 'rb') as h:
                b = h.read()
            if x == '.blend' and not b.startswith(b'BLENDER'):
                return U, False
            b = b.lower()
            U |= {k for k in names if k.encode('utf-8') in b or urllib.parse.quote(k).lower().encode() in b or k.encode('utf-16-le') in b}
    return U, True


def damaged_(a, e):
    L = [f for f in a.files if ext(f) in ('.png', '.jpg', '.jpeg') and damaged(a.p(f)) or ext(f) in IMAGE and not a.files[f]]
    if L:
        yield Find('damaged', a.lib, a.path, some(L, 5))


def empty(a, e):
    if a.dirs:
        L = [d for d in a.dirs if not any(d.startswith(x + '/') for x in a.dirs)]
        yield Find('empty', a.lib, a.path, some(L), 'Remove ' + ('it' if len(L) == 1 else 'them'), lambda it: [it.rmdir(a.p(d)) for d in L] and None, sure=True)


ONE = dict(moved=moved, nometa=nometa, badmeta=badmeta, links=links, level=level, hidden=hidden, nopicture=nopicture, nousd=nousd, shading=shading, names=names, archives=archives, same=same, damaged=damaged_, empty=empty)


# ---- a library as a whole
def tree(lib, settings, want, A, e):
    """what lies around the assets. A: the asset folders"""
    here = {os.path.normcase(d) for d in A}
    parts = libraries.parts(settings)

    def go(d, rel):
        """-> (assets below, files below; what an interruption left is neither, only not nothing)"""
        try:
            E = sorted(os.scandir(d), key=lambda x: x.name.lower())
        except OSError:
            return 0, 1
        n = m = 0
        F, D = [], []
        for x in E:
            if x.is_dir(follow_symlinks=False) and not libraries.junction(x):
                if x.name.startswith('_') and x.name.endswith(PART) and rel:
                    if 'left' in want:
                        yield Find('left', lib, rel + x.name, 'Half copied folder', 'Put it into the ' + e.trash, lambda it, p=x.path: it.bin(p) and None, around=True)
                    m += .001
                elif x.name.startswith(('_', '.', '$')) or not rel and x.name.lower() == settings['inbox'].lower():
                    m += 1 if rel else 0
                elif os.path.normcase(x.path) in here:
                    n += 1
                else:
                    a, b = yield from go(x.path, rel + x.name + '/')
                    n, m = n + a, m + b
                    if a == 0 and b >= 1:
                        D.append((x.name, int(b)))
                    if a == b == 0 and 'empty' in want:
                        yield Find('empty', lib, rel + x.name, 'Nothing in it', 'Remove it', lambda it, p=x.path: it.rmdir(p), around=True)
                    if a and slug(x.name) != x.name and slug(x.name) and 'names' in want:
                        yield Find('names', lib, rel + x.name, 'Category name with other signs than letters, digits and _', '', act='group', around=True)
            elif not JUNK.search(x.name) and not libraries.JUNK.search(x.name):
                F.append(x.name)
        m += len(F)
        if (n or not rel) and 'loose' in want:
            if F:
                yield Find('loose', lib, rel.rstrip('/'), f'{plural(len(F), "file")}: {some(F)}', act='sort', key='files', around=True)
            for x, k in D:
                yield Find('loose', lib, rel + x, f'Folder with {plural(k, "file")}, but no asset', act='sort', around=True)
        return n, m
    yield from go(lib['path'], '')


def signature(a):
    """(kind, size) of the file that makes an asset what it is"""
    k = 'textures' if a.lib['kind'] == 'textures' else 'source'
    L = [(n, f) for f, n in a.files.items() if a.inside(k, f) and n > 1000]
    return max(L) if L else None


def twice(S, e):
    """S: [(asset, its largest file)]. The same model under two names, in any of the libraries"""
    by = collections.defaultdict(list)
    for a, (n, f) in S:
        by[moves.ALIKE.get(a['kind'], a['kind']), n].append((a, f))
    for L in by.values():
        if len(L) < 2:
            continue
        same = collections.defaultdict(list)
        for a, f in L:
            e.check()
            try:
                same[md5(os.path.join(a['d'], *f.split('/'))), a['geo']].append((a, f))
            except OSError:
                pass
        for K in same.values():
            if len(K) > 1:
                K.sort(key=lambda x: x[0]['id'].lower())
                a, f = K[0]
                yield Find('twice', a['lib'], a['path'], f'{f.split("/")[-1]} is the same in ' + ', '.join(x['lib']['name'] + ' / ' + x['path'] for x, _ in K), act='keep', ids=[x['id'] for x, _ in K], key='|'.join(x['id'] for x, _ in K))
