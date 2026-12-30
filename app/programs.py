"""Finds Blender, 7-Zip and the Python packages on this computer."""
import importlib.util
import os
import re
import subprocess

from . import system

WANTED = (5, 1)            # the version the conversion scripts are made for
_versions = {}


def version(exe):
    """(5, 1, 0), or None when it is not a Blender that starts"""
    try:
        key = (os.path.normcase(exe), os.path.getmtime(exe))
    except OSError:
        return None
    if key not in _versions:
        try:
            t = subprocess.run([exe, '--version'], capture_output=True, text=True, errors='replace', timeout=30,
                               stdin=subprocess.DEVNULL, creationflags=system.NO_WINDOW, env=system.clean_env()).stdout
        except (OSError, subprocess.SubprocessError):
            t = ''
        m = re.search(r'Blender (\d+)\.(\d+)(?:\.(\d+))?', t)
        _versions[key] = tuple(int(x or 0) for x in m.groups()) if m else None
    return _versions[key]


def blenders():
    """every Blender found, newest first: [(version, path)]"""
    seen = {}
    for f in system.blender_places():
        if f and system.is_program(f):
            seen.setdefault(os.path.normcase(os.path.realpath(f)), os.path.normpath(f))
    return sorted(((version(f), f) for f in seen.values() if version(f)), reverse=True)


def seven_zip():
    return next((os.path.normpath(f) for f in system.seven_zip_places() if f and system.is_program(f)), '')


def packages():
    """the Python packages that pictures and USD files need: {missing: [names], command: what installs them}"""
    importlib.invalidate_caches()                   # they may have been installed a moment ago
    L = [n for n, m in (('Pillow', 'PIL'), ('NumPy', 'numpy')) if not importlib.util.find_spec(m)]
    return dict(missing=L, command=system.install_command(L) if L else '')


def found(settings):
    """what will be used: {name: {path, own, version, note}}. own: chosen by the person"""
    B = blenders()
    new = next((b for b in B if b[0][:2] == WANTED), None) or next((b for b in B if b[0][:2] > WANTED), None) or (B[0] if B else None)
    old = next((b for b in B if b[0] < (5,)), None)
    R = {}
    for k, auto in (('blender', new), ('blender_for_dae', old)):
        own = settings[k]
        p = own or (auto[1] if auto else '')
        v = version(p) if own else auto[0] if auto else None
        note = ''
        if own and not v:
            note = 'This file does not start as Blender'
        elif v and k == 'blender' and v[:2] != WANTED:
            note = 'Made for Blender %d.%d; other versions may give errors' % WANTED
        elif v and k == 'blender_for_dae' and v >= (5,):
            note = 'Blender 5 cannot read .dae files; choose 4.5 or older'
        R[k] = dict(path=p, own=bool(own), version='.'.join(map(str, v)) if v else '', note=note)
    own = settings['seven_zip']
    R['seven_zip'] = dict(path=own or seven_zip(), own=bool(own), version='', note='')
    return R
