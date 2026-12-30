"""A loose folder becomes assets of an organized library: first it is said what belongs together and where each file goes, then the files are moved (or copied) there.
Archives are not opened; that is what the importer is for."""
import collections
import os
import shutil

from .. import libraries
from ..importer import kinds
from ..importer.base import ARCH, IMAGE, JUNK, ORDER, OTHER, SCENE, Problem, ext, slug, stem
from . import checks, moves
from .journal import PART, REMOVED, exists, taken, under

# folders that are a part of the asset around them, not assets of their own
KNOWN = set('source sources src textures texture tex maps map images image sourceimages scenes scene models model mesh meshes geometry geo fbx obj blend blender maya max c4d gltf glb usd abc stl dae '
            'material materials export exports render renders high low lod lods'.split())
REWRITE = ('.gltf', '.obj', '.mtl', '.dae')
MODELS = set(ORDER) | OTHER


class Loose:
    """something that could become an asset"""

    def __init__(s, id, raw, files, name, whole=False):
        s.id, s.raw, s.files, s.name, s.whole = id, raw, files, name, whole
        s.group, s.groups, s.sure, s.type, s.note, s.done = '', [], False, '', '', ''
        s.roles, s.main = {}, ''

    def job(s, name='', group=''):
        return dict(source=s.raw, raw=s.raw, notes=[], roles=dict(s.roles), main=s.main, type=s.type, name=name or s.name, group=group or s.group, kind='')

    def show(s, root):
        size = 0
        for f in s.files:
            try:
                size += os.path.getsize(f)
            except OSError:
                pass
        return dict(id=s.id, place=os.path.relpath(s.raw if len(s.files) != 1 else s.files[0], root), name=s.name, group=s.group, groups=s.groups[:6], sure=s.sure, files=len(s.files), mb=round(size / 1e6, 1), note=s.note, done=s.done, whole=s.whole)


def look(F, lib, e, settings, check):
    """-> ([Loose], [(path, why it stays)])"""
    here = under(F, lib['path']) is not None
    skip = {os.path.normcase(d) for d in libraries.organized(lib, settings)} if here else set()
    tree, has = {}, {}

    def read(d, top):
        check()
        D, L = [], []
        try:
            E = sorted(os.scandir(d), key=lambda x: x.name.lower())
        except OSError:
            E = []
        for x in E:
            if x.is_dir(follow_symlinks=False) and not libraries.junction(x):
                if x.name.startswith(('.', '$')) or x.name == REMOVED or x.name.lower() == '__macosx' or x.name.startswith('_') and x.name.endswith(PART) \
                        or here and top and x.name.lower() == settings['inbox'].lower() or here and x.name.startswith('_') or os.path.normcase(x.path) in skip:
                    continue
                read(x.path, False)
                D.append(x.path)
            elif x.is_file() and not JUNK.search(x.name):
                L.append(x.path)
        tree[d] = D, L
        has[d] = any(ext(f) in MODELS for f in L) or any(has[x] for x in D)
    read(F, True)
    all = lambda d: tree[d][1] + [f for x in tree[d][0] for f in all(x)]
    O, left = [], []
    number = lambda: str(len(O) + 1)

    def whole(d):
        """a finished asset from somewhere else"""
        if not os.path.isfile(os.path.join(d, 'metadata.json')):
            return None
        old, _ = e.brought(d, all(d) + ([os.path.join(d, 'metadata.json')] if os.path.join(d, 'metadata.json') not in all(d) else []))
        return old or None

    def item(d, fs, name=''):
        old = whole(d) if d != F or F == d and here is False else None
        x = Loose(number(), d, fs, name, bool(old))
        O.append(x)
        up = os.path.relpath(d, F).replace('\\', '/').split('/')[:-1] if d != F else []
        if old:
            x.name = old['name'] or slug(os.path.basename(d)).lower()
            x.note = 'A finished asset. It is moved as it is'
        elif lib['kind'] == 'models':
            M = e.models(fs)
            x.main = M[0] if M else ''
            x.roles = e.roles(x.job(), fs)
            x.name = e.suggest_name(name or d, x.main) if not name else slug(name).lower() or 'new_asset'
            x.note = '' if M else 'Only a kind of model that Blender cannot open'
        else:
            x.roles, x.main, x.type = e.kind_roles(fs, d)
            x.name = kinds.clean(name or os.path.basename(d))
        x.groups, x.sure = e.suggest_group(' '.join([x.name, *up]), fs if lib['kind'] == 'models' else [])
        if old and old['group']:
            x.groups, x.sure = [old['group']] + [g for g in x.groups if g != old['group']], True
        elif here:
            g = '/'.join(os.path.relpath(d, lib['path']).replace('\\', '/').split('/')[:-1])          # it lies in a category already
            if '/' in g or any(k.startswith(g + '/') for k in e.groups) and g:
                try:
                    g = e.group_path(g)
                    x.groups, x.sure = [g] + [y for y in x.groups if y != g], True
                except Problem:
                    pass
        x.group = x.groups[0]
        z = [ext(f) for f in fs if ext(f) in ARCH]
        if z:
            x.note = (x.note + '. ' if x.note else '') + f'Holds {checks.plural(len(z), "archive")}, which stay{"s" * (len(z) == 1)} packed'

    def stays(p, why):
        left.append((os.path.relpath(p, F), why))

    def why(d):
        L = all(d)
        return 'empty' if not L else 'archives; use Import for these' if any(ext(f) in ARCH for f in L) else 'no model in it'

    def go(d):
        D, L = tree[d]
        direct = [f for f in L if ext(f) in MODELS]
        withm = [x for x in D if has[x]]
        if d != F and (direct or whole(d) is not None or any(os.path.basename(x).lower() in KNOWN for x in withm) or len(withm) == 1 and any(ext(f) in IMAGE for x in D if x not in withm for f in all(x))):
            return item(d, all(d))
        for x in D:
            go(x) if has[x] else stays(x, why(x))
        if d == F and direct:
            G = collections.defaultdict(list)
            for f in direct:
                G[stem(f).lower()].append(f)
            rest = [f for f in L if f not in direct]
            for k in sorted(G, key=len, reverse=True):           # chair_red before chair
                more = [f for f in rest if stem(f).lower().startswith(k)]
                rest = [f for f in rest if f not in more]
                item(F, G[k] + more, stem(G[k][0]))
            L = rest
        for f in L:
            if not libraries.JUNK.search(os.path.basename(f)):
                stays(f, 'an archive; use Import for this' if ext(f) in ARCH else 'belongs to no model')
    if lib['kind'] == 'models':
        go(F)
    else:
        fs = all(F)
        used = set()
        done = [d for d in tree if d != F and whole(d) is not None]
        for d in done:
            item(d, all(d))
            used |= set(all(d))
        S = [(n, L, kinds.common(L)) for n, m, L in kinds.split(lib['kind'], [f for f in fs if f not in used], F)]
        for n, L, d in S:
            check()
            if d != F and not any(under(f, d) is not None for _, K, _ in S if K is not L for f in K):
                L = all(d)                  # nothing else is in there, so licence and preview belong to it
            item(d, L, n)
            used |= set(L)
        rest = collections.Counter(os.path.dirname(f) for f in fs if f not in used)
        for d, n in rest.items():
            left.append((os.path.relpath(d, F), checks.plural(n, 'file') + ' that belong to nothing'))
    seen = collections.Counter()
    for x in O:                             # two with one name in one category
        n, k = x.name, 1
        while seen[x.group, x.name] or taken(moves.place(lib, x.group + '/' + x.name)):
            k += 1
            x.name = f'{n}_{k}'
        seen[x.group, x.name] += 1
    return O, left


def plan(x, e, name, group):
    """[(file, place in the asset, what for)]"""
    if x.whole:
        return []
    job = x.job(name, group)
    job['kind'] = e.kind
    job['roles'] = {r: k for r, k in job['roles'].items() if exists(os.path.join(x.raw, r))}
    e.work = ''
    return e.plan(job)


def run(it, x, e, lib, group, name, copy, F, tmp):
    """make the asset. Returns its path in the library"""
    path = f'{group}/{name}'
    dst = moves.place(lib, path)
    if taken(dst):
        raise Problem(f'{path} is in the library already. Choose another name.')
    if any(not exists(f) for f in x.files):
        raise Problem('Some of its files are gone. Look at the folder again.')
    far = os.stat(x.raw).st_dev != os.stat(lib['path']).st_dev
    keep, copy = copy, copy or far          # to another drive: copied first, and only a complete asset lets the original go
    if copy:
        need = sum(map(os.path.getsize, x.files))
        if need > shutil.disk_usage(lib['path']).free - 50_000_000:
            raise Problem(f'There is not enough free space: {need / 1e9:.2f} GB are needed.')
    if x.whole:
        m, _ = moves.read_meta(x.raw)
        old = moves.text(m, 'name') or name
        if copy and keep:
            for f in x.files:
                it.add(f, os.path.join(dst, os.path.relpath(f, x.raw)), True)
            if not exists(os.path.join(dst, 'metadata.json')):
                it.add(os.path.join(x.raw, 'metadata.json'), os.path.join(dst, 'metadata.json'), True)
        else:
            it.rename(x.raw, dst)
        moves.settle(it, dst, lib, path, moves.text(m, 'group') or group, old)
        return path
    P = plan(x, e, name, group)
    part = os.path.join(os.path.dirname(dst), f'_{name}{PART}')
    if exists(part):
        raise Problem(f'{part} is in the way. It is left over from work that was cut off; see Problems.')
    it.folder(part)
    twins = []
    for r, q, _ in P:
        a = os.path.join(x.raw, r)
        if not q:
            twins.append(a)
        elif copy:
            it.add(a, os.path.join(part, *q.split('/')), True)
        else:
            it.rename(a, os.path.join(part, *q.split('/')))
    # links in the files that can be read, worked out on copies
    R = [p for p in P if p[1] and ext(p[1]) in REWRITE and lib['kind'] == 'models']
    if R:
        shutil.rmtree(tmp, ignore_errors=True)
        for _, q, _ in R:
            os.makedirs(os.path.dirname(os.path.join(tmp, q)), exist_ok=True)
            shutil.copyfile(os.path.join(part, *q.split('/')), os.path.join(tmp, q))
        e.rewrite(dict(raw=x.raw), tmp, P)
        for _, q, _ in R:
            with open(os.path.join(tmp, q), 'rb') as h:
                it.write(os.path.join(part, *q.split('/')), h.read())
        shutil.rmtree(tmp, ignore_errors=True)
    a = checks.Asset(part, lib, e.set)
    a.name, a.group, a.path = name, group, path
    C = e.credits([f if copy else os.path.join(part, *q.split('/')) for f, q in ((os.path.join(x.raw, r), q) for r, q, _ in P if q)])
    main = next((q for _, q, w in P if w in ('main model', 'main file')), '')
    more = {k: v for k, v in C.items() if v}
    if main:
        more['source_file'] = main
    if x.type:
        more['type'] = x.type
    it.write(os.path.join(part, 'metadata.json'), checks.as_json(checks.new_meta(a, e, **more, downloaded_as=os.path.basename(x.raw if len(x.files) != 1 else x.files[0]), made_by='cgLib Manager')))
    it.rename(part, dst)
    if keep:
        return path
    if far:
        if os.path.normcase(x.raw) != os.path.normcase(F):
            it.bin(x.raw)
        else:
            for f in x.files:
                it.bin(f)
        return path
    if twins:                               # identical to a file that was taken
        d = os.path.join(x.raw, '_identical')
        for i, f in enumerate(twins):
            it.rename(f, os.path.join(d, f'{i}_{os.path.basename(f)}'))
        it.bin(d)
    if os.path.normcase(x.raw) != os.path.normcase(F) and os.path.isdir(x.raw):
        rest = [os.path.join(r, f) for r, _, L in os.walk(x.raw) for f in L]
        if not rest:
            it.rmdir(x.raw)
        elif all(JUNK.search(os.path.basename(f)) or os.path.basename(f).lower() == 'thumbs.db' for f in rest):
            it.bin(x.raw)
    return path
