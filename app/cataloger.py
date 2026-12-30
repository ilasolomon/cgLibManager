"""The cataloger: lists what is in the libraries, with tags, notes and pictures. It never changes, moves or renames an asset.

Entries of an organized library are its assets. Their tags and note are kept in the metadata.json of the asset, as the other tools expect.
Entries of a folder that is shown as it is are the folders and files directly inside. Their tags and notes are kept in the data folder.
In the data folder:
  catalog.json        the last list, shown at once at the next start and while a drive is away; made again when it is lost
  notes.json          {"library/entry": {"tags", "note", "picture"}}   picture false: show none
  pictures/own        pictures that the person chose; they win over the others
  pictures/small      small copies, made when they are first shown
"""
import base64
import collections
import hashlib
import os
import re
import secrets
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import data, libraries, pictures, system

MODEL = {'.fbx', '.obj', '.gltf', '.glb', '.blend', '.dae', '.usd', '.usda', '.usdc', '.usdz', '.stl', '.ply', '.abc', '.ma', '.mb', '.max', '.3ds', '.c4d', '.ztl',
         '.hip', '.hipnc', '.hiplc', '.spp', '.spsm', '.sbsar', '.sc', '.rar', '.7z'}
# what the format menu lists of an organized asset: files of these types in this folder
HOLDS = {'models': ('source', MODEL), 'hdri': ('source', {'.exr', '.hdr', '.hdri', '.tex', '.tx', '.rat'}),
         'textures': ('textures', {'.png', '.jpg', '.jpeg', '.tga', '.tif', '.tiff', '.bmp', '.webp', '.exr', '.hdr', '.dds', '.psd', '.tx', '.tex'}),
         'materials': ('source', {'.mtlx', '.sbsar', '.spsm', '.sbs', '.spp', '.uasset', '.blend'})}
# what counts as the content of a folder that is shown as it is, the most telling first
MAIN = ('.blend .ma .mb .hip .hiplc .hipnc .katana .gfr .nk .usd .usda .usdc .usdz .ztl .zpr .zbp .max .c4d .lxo .spp .umap .uasset .fbx .abc .obj .gltf .glb .dae .stl .3mf .ply .3ds .vdb '
        '.ass .rib .mtlx .sbsar .spsm .hda .hdanc .otl .bgeo .osl .unitypackage .gcode .mel .py .zip .rar .7z .exr .hdr .tx .tex .tif .tiff .png .jpg .jpeg .webp .pdf .mp4 .mov').split()
RANK = {e: i for i, e in enumerate(MAIN)}
# what the page may get to see of a metadata.json, and what each has to be; anything else in the file is left alone
NUMBER, TEXT, TEXTS, NUMBERS = 'number', 'text', 'texts', 'numbers'
KNOWN = dict(polygons=NUMBER, textures=TEXT, width_m=NUMBER, height_m=NUMBER, depth_m=NUMBER, below_ground_m=NUMBER, type=TEXT, frames=NUMBER, pictures=NUMBER, resolution=NUMBERS, resolution_k=NUMBER,
             maps=TEXTS, projection=TEXT, stops=NUMBER, peak=NUMBER, colour_space=TEXT, author=TEXT, license=TEXT, url=TEXT, imported=TEXT, turned=TEXT)


def ext(n):
    return os.path.splitext(n)[1].lower()


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float('inf')


def clean(m):
    """the known details of a metadata.json, which may have been edited by hand"""
    r = {}
    for k, t in KNOWN.items():
        v = m.get(k)
        if t == NUMBER and number(v) or t == TEXT and isinstance(v, str) and v or t == TEXTS and isinstance(v, list) and all(isinstance(x, str) for x in v) \
                or t == NUMBERS and isinstance(v, list) and all(map(number, v)):
            r[k] = v
    a = m.get('shading')
    if isinstance(a, dict) and number(a.get('complex')) and number(a.get('of')):
        r['shading'] = dict(complex=a['complex'], of=a['of'], **{k: [str(x) for x in a[k]][:24] for k in ('why', 'materials', 'renderers') if isinstance(a.get(k), list)})
    a = m.get('animation')
    if isinstance(a, dict):
        texts = {k: [str(x) for x in a[k]][:12] for k in ('kinds', 'clips') if isinstance(a.get(k), list)}
        numbers = {k: a[k] for k in ('clip_count', 'seconds') if number(a.get(k))}
        r['animation'] = {**texts, **numbers, **({'file': a['file']} if isinstance(a.get('file'), str) else {})}
    return r


def tags_of(v):
    if isinstance(v, str):
        v = v.replace(',', ' ').split()
    return [str(t) for t in v] if isinstance(v, list) else []


def tag(t):
    """a typed tag as it is stored: Medieval Knight -> medieval_knight"""
    return re.sub(r'[\s,;/\\"<>]+', '_', str(t).strip().lower()).strip('_')[:60]


def walk(d, rel=''):
    """(name, size, time) of every file; links are not followed"""
    try:
        E = list(os.scandir(d))
    except OSError:
        return
    for e in E:
        try:
            if e.is_dir(follow_symlinks=False):
                if not libraries.junction(e):
                    yield from walk(e.path, rel + e.name + '/')
            elif not e.is_dir():
                s = e.stat()
                yield rel + e.name, s.st_size, s.st_mtime
        except OSError:
            pass


def asset(d, lib, settings):
    """one asset of an organized library"""
    rel = os.path.relpath(d, lib['path']).replace('\\', '/')
    F = list(walk(d))
    top = {f.lower(): (f, t) for f, _, t in F if '/' not in f}
    where, types = HOLDS[lib['kind']]
    here = {where + '/', settings['folders'][where].lower() + '/'}
    small = (settings['folders']['textures'] + '/preview/').lower(), 'textures/preview/'
    formats = {ext(f)[1:] for f, _, _ in F if ext(f) in types and f.lower().startswith(tuple(here)) and not f.lower().startswith(small)}
    m, warn = {}, ''
    if 'metadata.json' in top:
        try:
            m = data.read(os.path.join(d, top['metadata.json'][0]), {})
        except data.Problem:
            warn = 'metadata.json cannot be read'
    group, _, name = rel.rpartition('/')
    a = dict(clean(m), id=lib['id'] + '/' + rel, library=lib['id'], name=name, group=group, path=rel, formats=sorted(formats) or (['textures'] if lib['kind'] == 'materials' else []),
             tags=tags_of(m.get('tags')), note=m['note'] if isinstance(m.get('note'), str) else '', size_mb=round(sum(s for f, s, _ in F if f != 'metadata.json') / 1e6, 1),
             files=sum(f != 'metadata.json' for f, _, _ in F))
    if warn:
        a['warn'] = warn
    pic = next((top[n] for n in libraries.PICTURES if n in top), None)
    if pic:
        a['_pic'], a['v'] = [os.path.join(d, pic[0])], int(pic[1])
    if 'turntable.jpg' in top:
        a['_turn'], a['turn'] = os.path.join(d, top['turntable.jpg'][0]), int(top['turntable.jpg'][1])
    return a


def thing(e, lib, beside):
    """one folder or file of a library that is shown as it is"""
    d = e.is_dir()
    F = list(walk(e.path)) if d else [(e.name, e.stat().st_size, e.stat().st_mtime)]
    c = collections.Counter(ext(f) for f, _, _ in F if not libraries.JUNK.search(f.rpartition('/')[2]))
    K = [k for k in c if k in RANK]
    real = [k for k in K if RANK[k] < RANK['.exr']] or K or [k for k, _ in c.most_common(3) if k]
    a = dict(id=lib['id'] + '/' + e.name, library=lib['id'], name=e.name, group='' if d else 'Loose files', path=e.name, formats=sorted(k[1:] for k in real), tags=[], note='',
             size_mb=round(sum(s for _, s, _ in F) / 1e6, 1), files=len(F), loose=not d, main=min(real, key=lambda k: RANK.get(k, 999))[1:] if real else '')
    P = pictures.candidates(e.path, F) if d else [beside[os.path.splitext(e.name)[0].lower()]] if os.path.splitext(e.name)[0].lower() in beside else \
        [(e.path, F[0][2])] if ext(e.name) == '.blend' or ext(e.name) in libraries.IMAGES else []
    if P:
        a['_pic'], a['v'] = [p for p, _ in P], int(max(t for _, t in P))
    return a


class Cataloger:
    def __init__(s, app):
        s.app = app
        s.settings, s.libraries = app.settings, app.libraries
        s.pics = os.path.join(app.folder, 'pictures')
        s.list_file, s.notes_file = os.path.join(app.folder, 'catalog.json'), os.path.join(app.folder, 'notes.json')
        s.notes = data.read(s.notes_file, {})
        s.key = secrets.token_urlsafe(16)       # part of the address of every picture
        s.of = {}                   # library id -> {path, kind, entries: {entry id: entry}}
        try:
            c = data.read(s.list_file, {})
            s.of = {k: v for k, v in c['libraries'].items() if isinstance(v['entries'], dict) and v['path'] and v['kind']} if c.get('format') == 1 else {}
        except (data.Problem, KeyError, TypeError, AttributeError):
            pass                    # only a copy; it is made again
        s.version = 1
        s.busy = ''                 # name of the library that is being read
        s.at = ''
        s.edited = {}               # entry id -> when, so that a reading that began earlier does not bring old tags back
        s._again, s._one = threading.Event(), threading.Lock()
        s._making = threading.Semaphore(4)

    # ---- reading the libraries
    def refresh(s):
        s._again.set()
        threading.Thread(target=s._read, daemon=True).start()

    changed = refresh               # the list of libraries or a setting is another one now

    def _read(s):
        if not s._one.acquire(blocking=False):
            return
        try:
            while s._again.is_set():
                s._again.clear()
                for lib in s.libraries.on():
                    s.busy = lib['name']
                    if not os.path.isdir(lib['path']):
                        continue        # the drive is away: what was known stays
                    t = time.time()
                    E = s._entries(lib)
                    with data.LOCK:
                        old = s.of.get(lib['id'], {}).get('entries', {})
                        for i, a in E.items():
                            if s.edited.get(i, 0) >= t and i in old:
                                a['tags'], a['note'] = old[i]['tags'], old[i]['note']
                        if (old, s.of.get(lib['id'], {}).get('path'), s.of.get(lib['id'], {}).get('kind')) != (E, lib['path'], lib['kind']):
                            s.of[lib['id']] = dict(path=lib['path'], kind=lib['kind'], entries=E)
                            s.version += 1
                s.at = time.strftime('%Y-%m-%d %H:%M')
                s._keep()
        finally:
            s.busy = ''
            s._one.release()
        if s._again.is_set():
            s._read()

    def _entries(s, lib):
        """every entry of one library"""
        with ThreadPoolExecutor(8) as x:
            if lib['kind'] != 'any':
                A = x.map(lambda d: s._safe(asset, d, lib, s.settings), list(libraries.organized(lib, s.settings)))
            else:
                E = list(libraries.entries(lib['path']))
                P = {os.path.splitext(e.name)[0].lower(): (e.path, e.stat().st_mtime) for e in os.scandir(lib['path']) if ext(e.name) in libraries.IMAGES and e.is_file()}
                A = x.map(lambda e: s._safe(thing, e, lib, P), E)
            return {a['id']: a for a in A if a}

    def _safe(s, f, *a):
        try:
            return f(*a)
        except OSError:
            return None                 # it went away while it was being read
        except Exception:
            s.app.trouble('reading ' + str(getattr(a[0], 'path', a[0])))
            return None                 # one odd entry must not stop the others

    def _keep(s):
        with data.LOCK:
            ids = {x['id'] for x in s.libraries.list}
            s.of = {k: v for k, v in s.of.items() if k in ids}
            try:
                data.write(s.list_file, dict(format=1, libraries=s.of), small=True)
            except data.Problem:
                pass                    # it only makes the next start slower

    # ---- answering the page
    def _seen(s, a, lib):
        """an entry as the page gets it"""
        n = s.notes.get(a['id'], {})
        r = {k: v for k, v in a.items() if k[0] != '_'}
        if lib['kind'] == 'any':
            r['group'] = lib['name'].replace('/', ' ') + ('/' + a['group'] if a['group'] else '')
            r['tags'], r['note'] = tags_of(n.get('tags')), str(n.get('note') or '')
        own = n.get('picture')
        r['pic'] = 0 if own is False else 2 if isinstance(own, str) else 1 if a.get('_pic') else 0
        if r['pic'] == 2:
            r['v'] = own
        r['hidden'] = own is False
        if own is False:
            r.pop('turn', None)
        return r

    def _find(s, id):
        """(entry, its library)"""
        lib = s.libraries.get(str(id).partition('/')[0])
        a = s.of.get(lib['id'], {}).get('entries', {}).get(id)
        if not a:
            raise data.Problem('This entry is no longer there. Click Refresh.')
        return a, lib

    def do_state(s):
        return dict(version=s.version, busy=s.busy, at=s.at)

    def do_refresh(s):
        s.refresh()
        return s.do_state()

    def do_list(s):
        """everything the page shows; it searches and sorts by itself"""
        with data.LOCK:
            L = s.libraries.on()
            A = [s._seen(a, x) for x in L for a in s.of.get(x['id'], {}).get('entries', {}).values()]
            A.sort(key=lambda a: (a['path'].lower(), a['library']))
            return dict(s.do_state(), key=s.key, sep=os.sep, libraries=[dict(id=x['id'], name=x['name'], kind=x['kind'], path=x['path']) for x in L], entries=A)

    def _after(s, ids):
        s.version += 1
        return dict(version=s.version, entries=[s._seen(a, lib) for a, lib in map(s._find, ids)])

    def _edit(s, id, change):
        """change({tags, note}) on one entry, stored where it belongs"""
        a, lib = s._find(id)
        if lib['kind'] == 'any':
            n = dict(s.notes.get(id, {}))
            m = dict(tags=tags_of(n.get('tags')), note=str(n.get('note') or ''))
            change(m)
            n.update(m)
            new = dict(s.notes)
            new[id] = {k: v for k, v in n.items() if v not in ([], '', None)}
            if not new[id]:
                del new[id]
            data.write(s.notes_file, new)
            s.notes = new
            return
        d = os.path.join(lib['path'], *a['path'].split('/'))
        if not os.path.isdir(d):
            raise data.Problem(f'{d} is not there. Was it moved, or is its drive away?')
        f = os.path.join(d, 'metadata.json')
        all = data.read(f, {})          # a damaged file is reported, not overwritten
        m = dict(tags=tags_of(all.get('tags')), note=all['note'] if isinstance(all.get('note'), str) else '')
        was = dict(m, tags=list(m['tags']))
        change(m)
        if m != was:
            data.write(f, {**all, **m})
        a['tags'], a['note'] = m['tags'], m['note']
        s.edited[id] = time.time()

    def do_tags(s, ids, add=(), remove=()):
        """add tags to entries, or take them off"""
        add = [t for t in map(tag, add) if t]
        drop = {str(t) for t in remove}

        def change(m):
            m['tags'] = [t for t in m['tags'] if t not in drop]
            m['tags'] = sorted(m['tags'] + [t for t in dict.fromkeys(add) if t not in m['tags']]) if add else m['tags']
        done, bad = [], []
        with data.LOCK:
            for i in ids:
                try:
                    s._edit(i, change)
                    done.append(i)
                except data.Problem as x:
                    bad.append(str(x))
            r = s._after(done)
        if bad:
            r['problem'] = (f'{len(bad)} of {len(ids)} could not be changed. ' if len(ids) > 1 else '') + bad[0]
        return r

    def do_note(s, id, note):
        with data.LOCK:
            s._edit(id, lambda m: m.update(note=str(note).strip()[:5000]))
            return s._after([id])

    def do_folder(s, id):
        """the entry in the file manager"""
        a, lib = s._find(id)
        p = os.path.join(lib['path'], *([] if a.get('loose') else a['path'].split('/')))
        if not os.path.isdir(p):
            raise data.Problem(f'{p} is not there. Was it moved, or is its drive away?')
        s.app.open(p)
        return {}

    # ---- the organizer moved or removed something. This works while the catalog itself is switched off, too
    def _below(s, id, L):
        return [k for k in L if k == id or k.startswith(id + '/')]

    def follow(s, old, new):
        """an entry has another address now: its own picture and note go along"""
        with data.LOCK:
            mine = {new + k[len(old):]: s.notes[k] for k in s._below(old, s.notes)}
            gone = {*s._below(old, s.notes), *s._below(new, s.notes)}         # what is still noted for the new address belonged to something that is no longer there
            N = {**{k: v for k, v in s.notes.items() if k not in gone}, **mine}
            s._notes(N)
            a, b = (s.of.get(i.partition('/')[0], {}).get('entries', {}) for i in (old, new))
            lib = next((x for x in s.libraries.list if x['id'] == new.partition('/')[0]), None)
            for k in s._below(old, a):
                e = a.pop(k)
                d = lib and os.path.join(lib['path'], *(new + k[len(old):]).split('/')[1:])
                if d and os.path.isdir(d):
                    e = s._safe(asset, d, lib, s.settings)
                    if e:
                        b[e['id']] = e
            s.version += 1

    def recall(s, id):
        """what the person added to an entry, to be kept for later"""
        return {k: s.notes[k] for k in s._below(id, s.notes)}

    def forget(s, id):
        with data.LOCK:
            s._notes({k: v for k, v in s.notes.items() if k not in set(s._below(id, s.notes))})
            E = s.of.get(id.partition('/')[0], {}).get('entries', {})
            for k in s._below(id, E):
                del E[k]
            s.version += 1

    def remember(s, id, kept):
        with data.LOCK:
            s._notes({**kept, **s.notes})

    def _notes(s, new):
        if new != s.notes:
            data.write(s.notes_file, new)
            s.notes = new

    # ---- pictures
    def do_picture(s, id, picture=None, hide=False):
        """picture: one the person chose, as base64; hide: show none; neither: the automatic one again. The asset itself is left alone"""
        with data.LOCK:
            s._find(id)
            n = dict(s.notes.get(id, {}))
            old = n.pop('picture', None)
            if picture:
                try:
                    b = base64.b64decode(picture, validate=True)
                except (ValueError, TypeError):
                    raise data.Problem('The picture could not be read')
                x = pictures.kind(b)
                if not x:
                    raise data.Problem('Choose a .jpg, .png or .webp picture')
                n['picture'] = hashlib.sha256(b).hexdigest()[:24] + x
                os.makedirs(os.path.join(s.pics, 'own'), exist_ok=True)
                f = os.path.join(s.pics, 'own', n['picture'])
                try:
                    with open(f + '.tmp', 'wb') as h:
                        h.write(b)
                    system.patient(os.replace, f + '.tmp', f)
                except OSError as e:
                    raise data.Problem(f'The picture could not be stored: {e.strerror}')
            elif hide:
                n['picture'] = False
            new = {**s.notes, id: n}
            if not n:
                del new[id]
            data.write(s.notes_file, new)
            s.notes = new
            if isinstance(old, str) and not any(x.get('picture') == old for x in new.values()):
                try:
                    os.remove(os.path.join(s.pics, 'own', os.path.basename(old)))
                except OSError:
                    pass
            return s._after([id])

    def file(s, key, what, id):
        """the file of a picture for the page, or '' """
        if not secrets.compare_digest(key.encode(), s.key.encode()):
            return ''
        try:
            a, lib = s._find(id)
        except data.Problem:
            return ''
        own = s.notes.get(id, {}).get('picture')
        if what == 'turn':
            return a.get('_turn', '') if own is not False else ''
        if own is False:
            return ''
        if isinstance(own, str):
            return os.path.join(s.pics, 'own', os.path.basename(own))
        if lib['kind'] != 'any':
            return next(iter(a.get('_pic', [])), '')
        with s._making:
            return pictures.small(a.get('_pic', []), os.path.join(s.pics, 'small'))
