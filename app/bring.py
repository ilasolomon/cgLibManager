"""Takes the settings and the library list of the first, separate library manager (settings.json and libraries.json in one folder). Also its own tags, notes and pictures of view-only libraries, and its picture model. It only reads there."""
import base64
import os
import shutil

from . import data


def notes(old, catalog):
    """view\\notes.json and view\\pictures. What the person already has here wins"""
    N = data.read(os.path.join(old, 'view', 'notes.json'), {})
    ids = {x['id'].lower(): x['id'] for x in catalog.libraries.list}
    new = {}
    for k, v in N.items():
        lib, _, n = k.partition('/')
        if lib.lower() in ids and n and isinstance(v, dict):
            new[ids[lib.lower()] + '/' + n] = {a: b for a, b in v.items() if a in ('tags', 'note') or a == 'picture' and b is False}
    with data.LOCK:
        catalog.notes = {**new, **catalog.notes}
        data.write(catalog.notes_file, catalog.notes)
    n = 0
    for x in catalog.libraries.list:
        d = os.path.join(old, 'view', 'pictures', x['id'])
        for f in os.listdir(d) if os.path.isdir(d) else []:
            id = x['id'] + '/' + os.path.splitext(f)[0]
            if 'picture' not in catalog.notes.get(id, {}):
                try:
                    with open(os.path.join(d, f), 'rb') as h:
                        catalog.do_picture(id, base64.b64encode(h.read()).decode())
                    n += 1
                except (data.Problem, OSError):
                    pass            # not a picture, or its entry is gone
    return len(new), n


def model(old, folder):
    """the folder ai: the model that guesses categories from pictures, and what it has seen so far"""
    a, b = os.path.join(old, 'ai'), os.path.join(folder, 'ai')
    if not os.path.isdir(a) or os.path.exists(b):
        return False
    shutil.rmtree(b + '.part', ignore_errors=True)
    shutil.copytree(a, b + '.part', ignore=shutil.ignore_patterns('__pycache__'))
    os.rename(b + '.part', b)
    return True


def bring(old, settings, libraries):
    S = data.read(os.path.join(old, 'settings.json'), {})
    L = data.read(os.path.join(old, 'libraries.json'), {})
    root = S.get('root') or os.path.dirname(os.path.abspath(old))
    new = {k: S[k] for k in ('threads_left_free', 'inbox', 'no_preview_groups', 'map_names') if k in S}
    f = S.get('folders', {})
    new['folders'] = {b: f[a] for a, b in (('model', 'source'), ('texture', 'textures'), ('work', 'work')) if a in f}
    settings.change(new)
    have = {x['id'].lower() for x in libraries.list}
    n = 0
    for k, v in L.items():
        v = {'name': v} if isinstance(v, str) else v
        p = os.path.join(root, k)
        if k.lower() in have or not os.path.isdir(p):
            continue
        libraries.add([dict(path=p, name=v.get('name'), kind={'view': 'any'}.get(v.get('kind'), v.get('kind', 'models')))])
        if v.get('off'):
            libraries.change(libraries.list[-1]['id'], off=True)
        n += 1
    settings.change({'ready': True})
    return n
