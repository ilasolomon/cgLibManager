"""Pictures and USD files for assets that are in the library already. The importer's own steps do the work in a working folder; what the asset lacks is then added to it.
Nothing that is there is replaced, except by turn(), which stands a model another way."""
import json
import os
import re
import shutil

from .. import data, libraries
from ..importer import turns
from ..importer.base import ORDER, Problem, ext, sweep, walk, wipe
from ..importer.engine import COMPLEX, Engine
from . import checks, moves
from .journal import exists, under

KEEP = {'name', 'group', 'path', 'tags', 'note', 'kind', 'imported', 'downloaded_as', 'made_by', 'author', 'url', 'license'}
BIG = 60e6            # a larger file is not kept for Undo by its content, but goes to the Recycle Bin


class Maker(Engine):
    def use(s, lib):
        super().use(lib)
        s.own = not os.path.isdir(s.inbox)          # made for the work, so it goes again afterwards
        s.stage = os.path.join(s.inbox, '_unpacked', f'{os.getpid()}o')
        sweep(os.path.dirname(s.stage))

    def validate(s, job):
        return s.target

    def file_it(s, job, A, dst, warn):
        s.ready = A

    def build(s, a, what):
        """-> (folder with the finished files, warnings). a: checks.Asset; what: picture or usd"""
        s.target, s.ready = a.d, ''
        s.log('Looking at ' + a.path)
        job = s.inspect(a.d)
        job.update(name=a.name, group=a.group, usd='both' if what == 'usd' else 'copy', recycle=False, rename='')
        note = []
        if job.get('now') and (job['size_why'] != 'as in its library before' or abs(job['size'] - job['now']) < .01 * job['now']):      # nobody has chosen a size yet
            job['size'], why = s.suggest_size(a.group, job['now']) if what == 'usd' else (job['now'], '')
            if abs(job['size'] - job['now']) > .01 * job['now']:
                note = [f'the USD version is {job["size"]:.3g} m large, not {job["now"]:.3g} m, to fit the others in {a.group} ({why})']
        s.run(job, lambda i, n, t: s.log(f'{a.path}: {t}'))
        return s.ready, job.get('warnings', []) + note

    def add(s, it, a, what):
        """the missing files and details into the asset"""
        s.work = ''
        try:
            return s._add(it, a, what)
        finally:
            if s.work and under(s.work, s.stage):       # hundreds of working copies would fill the drive
                wipe(s.work)

    def _add(s, it, a, what):
        A, warn = s.build(a, what)
        rel = lambda f: os.path.relpath(f, A).replace('\\', '/')
        new = {rel(f): f for f in walk(A) if not exists(a.p(rel(f)))}
        D = s.set['folders']
        good = ('thumbnail.jpg', 'turntable.jpg')
        T = {f for f in new if f in good or what == 'usd' and ('/' not in f and ext(f) == '.usda' or f.startswith((D['geometry'] + '/', D['material'] + '/', D['textures'] + '/preview/')))}
        L = list(T)
        while L:                                    # pictures and scenes that the new files name
            f = L.pop()
            if ext(f) == '.usda':
                for m in moves.REF.finditer(moves.read_text(new[f])):
                    r = under(os.path.join(A, os.path.dirname(f), m[1]), A)
                    g = r and r.replace('\\', '/')
                    if g in new and g not in T and g != 'metadata.json':
                        T.add(g)
                        L.append(g)
        for f in sorted(T):
            it.add(new[f], a.p(f))
        m = data.read(os.path.join(A, 'metadata.json'), {})
        old = a.meta
        if not exists(a.p('metadata.json')):
            old = checks.new_meta(a, s)
            it.write(a.p('metadata.json'), checks.as_json(old))
        if not a.bad:
            skip = KEEP | (set() if what == 'usd' else {'usd'})
            it.meta(a.p('metadata.json'), {k: v for k, v in m.items() if k not in skip and v not in (None, '', []) and (old.get(k) in (None, '', []) or what == 'usd' and k in ('width_m', 'height_m', 'depth_m')) and (k != 'source_file' or exists(a.p(str(v))))},
                    more=[COMPLEX] if (m.get('shading') or {}).get('complex') and not old.get('shading') else [])
        if not T:
            warn = warn or ['Nothing could be made']
        return warn

    # ---- standing a model another way
    def _room(s, name):
        """an empty working folder"""
        s.work = os.path.join(s.stage, name)
        wipe(s.work)
        os.makedirs(s.work)
        return s.work

    @staticmethod
    def usds(a):
        """[(composed file, geometry file)] of an asset, the main one first"""
        L = a.meta.get('usd') if isinstance(a.meta.get('usd'), list) else []
        L = [(u.get('composed'), u.get('geometry')) for u in L if isinstance(u, dict)] or [(a.name + '.usda', next((f for f in a.files if a.inside('geometry', f) and f.rpartition('/')[2].lower() in (a.name.lower() + '_geo.usd', a.name.lower() + '.usd')), ''))]
        return [(c, g) for c, g in L if isinstance(c, str) and isinstance(g, str) and c in a.files and g in a.files]

    @staticmethod
    def source(a):
        """the file the asset was made from, when Blender can open it"""
        f = a.meta.get('source_file')
        L = [f] if isinstance(f, str) and f in a.files else sorted((f for f in a.files if a.inside('source', f) and ext(f) in ORDER), key=lambda f: (ORDER.index(ext(f)), -a.files[f]))
        return next((f for f in L if ext(f) in ORDER), '')

    def ways(s, a):
        """a picture of every way the model can stand, as it is in the library now"""
        s._room('choose')
        U = s.usds(a)
        f = U[0][0] if U else s.source(a)
        if not f:
            raise Problem(f'{a.name} has no model that Blender can open')
        r = s.sides(a.lib['path'], a.path, os.path.normpath(a.p(f)))
        r['now'] = '' if U else s.turned(a.meta)        # the source may have been turned before; USD files are shown as they are
        return r

    def turn(s, it, a, t, picture=True):
        """turn the model of an asset by t: its USD geometry, sizes, picture and turntable. The source stays. Returns warnings"""
        if a.bad:
            raise Problem('Its metadata.json cannot be read. Mend it under Problems first.')
        warn, U, src = [], s.usds(a), s.source(a)
        if not U and not src:
            raise Problem('There is no model in it that Blender can open')
        before = s.turned(a.meta)
        now = turns.join(before, t)
        W = s._room('turn')
        A = os.path.join(W, 'lib', *a.path.split('/'))           # a small copy of the asset, enough for the pictures
        os.makedirs(A)
        new, ch = {}, dict(turned=now or None)
        if U:
            s.log(a.path + ': turning the geometry')
            for f in a.files:
                if a.inside('material', f) or a.inside('textures', f) and '/preview/' in f.lower() or f in [c for c, _ in U]:
                    o = os.path.join(A, *f.split('/'))
                    os.makedirs(os.path.dirname(o), exist_ok=True)
                    shutil.copy2(a.p(f), o)
            j = os.path.join(W, 'turned.json')
            for _, g in U:
                os.makedirs(os.path.dirname(os.path.join(A, *g.split('/'))), exist_ok=True)
            with open(j, 'w', encoding='utf-8') as f:
                json.dump([{'from': a.p(g), 'to': os.path.join(A, *g.split('/')), 'turn': turns.matrix(t), 'ground': not turns.level(t)} for _, g in U], f)
            s.blender('turned.py', [j])
            R = []
            if os.path.exists(j + 'l'):
                with open(j + 'l', encoding='utf-8') as f:
                    R = [json.loads(l) for l in f]
            bad = [r for r in R if not r['ok']]
            if bad or len(R) < len(U):
                raise Problem('Its USD geometry could not be turned: ' + (s.plain(bad[0]['err']) if bad else 'Blender closed unexpectedly'))
            for (c, g), r in zip(U, R):
                new[g] = os.path.join(A, *g.split('/'))
                x = moves.read_text(a.p(c))
                y = re.sub(r'(extentsHint\s*=\s*)\[[^\]]*\]', lambda m: m[1] + '[' + ', '.join('(' + ', '.join(f'{v:.7g}' for v in p) + ')' for p in (r['lo'], r['hi'])) + ']', x, count=1)
                if y != x:
                    new[c] = os.path.join(A, *c.split('/'))
                    with open(new[c], 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
                        f.write(y)
            lo, hi = R[0]['lo'], R[0]['hi']
            size = [round(h - l, 5) for l, h in zip(lo, hi)]
            ch.update(below_ground_m=round(-lo[1], 5) if lo[1] < -1e-4 else None)
        else:
            old = [a.meta.get(k) for k in ('width_m', 'height_m', 'depth_m')]
            size = turns.sizes(t, *old) if all(isinstance(x, (int, float)) for x in old) else []
        if size:
            ch.update(zip(('width_m', 'height_m', 'depth_m'), size))
        if picture and not a.hidden:
            P = s._picture(a, U, src, now, size, A, W, warn)
            if P:
                old = [a.low[n] for n in libraries.PICTURES if n in a.low]
                for n in old:
                    if n != 'thumbnail.jpg':            # another kind of file would win over the new one
                        it.bin(a.p(n))
                new['thumbnail.jpg'], ch['thumbnail'] = P, 'thumbnail.jpg'
                shutil.copyfile(P, os.path.join(A, 'thumbnail.jpg'))
            if U:
                s.log(a.path + ': making the turntable')
                T = os.path.join(W, 'turntable')
                os.makedirs(T)
                s.turntable(os.path.join(W, 'lib'), os.path.join(*a.path.split('/')), os.path.splitext(U[0][0])[0], A, warn)
                f = os.path.join(A, 'turntable.jpg')
                if os.path.exists(f):
                    new['turntable.jpg'] = f
            if 'turntable.jpg' in a.low and 'turntable.jpg' not in new:
                warn.append('The turntable still shows the old position')
        s.check()
        s.log(a.path + ': replacing the files')
        for f, p in new.items():
            if exists(a.p(f)) and os.path.getsize(a.p(f)) < BIG and os.path.getsize(p) < BIG:
                with open(p, 'rb') as h:
                    it.write(a.p(f), h.read())
            else:
                if exists(a.p(f)):
                    it.bin(a.p(f))
                it.add(p, a.p(f))
        if not exists(a.p('metadata.json')):
            it.write(a.p('metadata.json'), checks.as_json(checks.new_meta(a, s)))
        it.meta(a.p('metadata.json'), {k: v for k, v in ch.items() if v is not None or k in a.meta})
        return warn

    def _picture(s, a, U, src, now, size, A, W, warn):
        """a new thumbnail: from the source, which looks best, or from the USD files when the source looks different or does not open"""
        s.log(a.path + ': taking the picture')
        T = []
        if src:
            T.append((a.lib['path'], os.path.normpath(a.p(src)), now))
        if U:
            T.append((os.path.join(W, 'lib'), os.path.normpath(os.path.join(A, U[0][0])), ''))
        for root, f, t in T:
            r = s.look(root, os.path.join(*a.path.split('/')), f, t, save=False)
            if not r['ok']:
                continue
            if U and f != T[-1][1] and size:            # width, depth, height of the source, which has another scale
                w, d, h = r['size']
                x, y = [v / max(w, d, h) for v in (w, h, d)], [v / max(size) for v in size]
                if any(abs(i - j) > .04 for i, j in zip(x, y)):
                    continue
            p = os.path.join(W, 'thumbnail.jpg')
            s.picture(r['png'], p)
            return p
        warn.append('No new picture: ' + s.plain('; '.join(r.get('errs', ['unknown reason'])))[:200] if T else 'No new picture')
        return ''

    # ---- complex materials
    def shade(s, it, a, known, rest):
        """note in the details of an asset how its materials are made. known: {file: result}, filled for many files at once; rest: the files still to come"""
        f = os.path.normpath(a.p(s.source(a)))
        if f not in known:
            s._room('shading')
            L = [f] + [x for x in rest if x != f and x not in known][:39]
            known.update(s.shadings(L, lambda n: s.log(f'Looking at materials, {n} of the next {len(L)}')))
        r = known[f]
        if isinstance(r, str):
            raise Problem(f'Its materials could not be read: {r}')
        it.meta(a.p('metadata.json'), dict(shading=r), more=[COMPLEX] if r['complex'] else [])

    def close(s):
        wipe(s.stage)
        for d in (os.path.dirname(s.stage), s.inbox):
            try:
                os.rmdir(d) if d != s.inbox or s.own else None
            except OSError:
                pass
