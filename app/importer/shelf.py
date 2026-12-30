"""What the organized libraries hold, read from their folders: the importer suggests categories, tags and sizes from it."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import data, libraries

FRESH = 120         # seconds before the folders are looked at again


def number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


class Shelf:
    def __init__(s, app):
        s.settings, s.libraries = app.settings, app.libraries
        s.seen = {}                 # asset folder -> (time of its metadata.json, what it says)
        s.kinds = {}                # kind -> (when, libraries, assets)
        s.lock = threading.RLock()

    def on(s):
        """the libraries that can be imported into"""
        return [x for x in s.libraries.on() if x['kind'] != 'any']

    def forget(s):
        with s.lock:
            s.kinds.clear()

    def one(s, folder, lib):
        rel = os.path.relpath(folder, lib['path']).replace('\\', '/')
        group, _, name = rel.rpartition('/')
        a = dict(library=lib['id'], folder=folder, path=rel, name=name, group=group)
        f = os.path.join(folder, 'metadata.json')
        try:
            t = os.stat(f).st_mtime_ns
        except OSError:
            t = 0
        old = s.seen.get(folder)
        if not old or old[0] != t:
            try:
                m = data.read(f, {}) if t else {}
            except data.Problem:
                m = {}
            tags = m.get('tags')
            origin = m.get('downloaded_as')
            old = t, dict(tags=[x for x in tags if isinstance(x, str)] if isinstance(tags, list) else [],
                          width_m=number(m.get('width_m')), height_m=number(m.get('height_m')), depth_m=number(m.get('depth_m')),
                          origin=origin if isinstance(origin, str) else '', imported=str(m.get('imported') or ''))
            s.seen[folder] = old
        a.update(old[1])
        if None in (a['width_m'], a['height_m'], a['depth_m']):
            a['height_m'] = None                                    # the size is not known
        try:
            a['thumbnail'], a['v'] = 'thumbnail.jpg', int(os.stat(os.path.join(folder, 'thumbnail.jpg')).st_mtime)
        except OSError:
            a['thumbnail'], a['v'] = '', 0
        return a

    def of(s, kind, again=False):
        """every asset in the libraries of this kind"""
        with s.lock:
            L = [x for x in s.on() if x['kind'] == kind]
            key = [(x['id'], x['path']) for x in L]
            old = s.kinds.get(kind)
            if old and old[1] == key and not again and time.time() - old[0] < FRESH:
                return old[2]
            D = [(d, x) for x in L for d in libraries.organized(x, s.settings)]
            with ThreadPoolExecutor(8) as p:
                A = list(p.map(lambda d: s.one(*d), D))
            s.kinds[kind] = time.time(), key, A
            return A

    def add(s, id, folder):
        """an asset that was just filed"""
        with s.lock:
            lib = next((x for x in s.libraries.list if x['id'] == id), None)
            if not lib:
                return              # taken off the list while the asset was made
            old = s.kinds.get(lib['kind'])
            if old:
                s.kinds[lib['kind']] = old[0], old[1], [a for a in old[2] if a['folder'] != folder] + [s.one(folder, lib)]
