"""Settings: the defaults below, and what the person changed. Only the changes are stored, so better defaults arrive with a new version."""
import os
import re

from . import data, system

DEFAULTS = {
    'ready': False,                 # first-time setup is finished
    'blender': '',                  # empty: found by itself
    'blender_for_dae': '',          # Collada needs Blender 4.5 or older
    'seven_zip': '',
    'threads_left_free': 2,
    'recycle_download': False,     # importer: the download goes to the Recycle Bin when it is imported
    'tools': {'catalog': True, 'importer': True, 'organizer': True},     # which tools this program shows
    'theme': 'dark',
    'grid': [5, 5],                 # catalog: columns and rows on a page
    'inbox': '_[dl]',               # downloads folder inside a library
    'starter_categories': True,     # importer: suggest the categories that come with the program, beside those of the person's libraries
    'picture_guess': True,          # importer: guess the category from the picture too, when the picture model is there
    'no_preview_groups': [],        # importer: no pictures are made of assets in these categories
    # importer: what a texture map is called in a file name
    'map_names': {k: k for k in ('baseColor diffuse normal normal_dx normal_gl roughness gloss metallic height displacement bump ao opacity emission '
                                 'specular subsurface mask orm metallic_roughness').split()},
    # folder names inside an organized asset
    'folders': {'source': 'source', 'textures': 'textures', 'geometry': 'geometry', 'material': 'material',
                'converted': 'converted', 'backplates': 'backplates', 'work': '_work'},
}
THEMES = ('light', 'grey', 'dark')
MANY = ('folders', 'tools', 'map_names')         # settings with several values, changed one by one
GRID = 12                           # most columns or rows
RESERVED = re.compile(r'(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?')


def folder_name(n):
    """a name that every system accepts for a folder, so that a library can move between computers"""
    n = str(n).strip()
    if not n or re.search(r'[<>:"/\\|?*\x00-\x1f]', n) or n.endswith('.') or RESERVED.fullmatch(n):
        raise data.Problem(f'"{n}" cannot be used as a folder name')
    return n


def check(k, v):
    """a changed value, cleaned; or a Problem"""
    if k not in DEFAULTS:
        raise data.Problem('There is no setting called ' + str(k))
    if k in ('ready', 'recycle_download', 'starter_categories', 'picture_guess'):
        if not isinstance(v, bool):
            raise data.Problem(k + ' must be on or off')
    elif k in ('blender', 'blender_for_dae', 'seven_zip'):
        v = os.path.expanduser(str(v).strip().strip('"'))
        if v and not os.path.isfile(v):
            raise data.Problem('There is no file ' + v)
        if v and not system.is_program(v):
            raise data.Problem(v + ' is not a program that can be started')
    elif k == 'threads_left_free':
        most = max(0, (os.cpu_count() or 1) - 1)
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= most:
            raise data.Problem(f'Threads left free must be a number from 0 to {most}')
    elif k == 'theme':
        if v not in THEMES:
            raise data.Problem('The theme must be one of: ' + ', '.join(THEMES))
    elif k == 'grid':
        if not isinstance(v, list) or len(v) != 2 or not all(type(x) is int and 1 <= x <= GRID for x in v):
            raise data.Problem(f'Columns and rows must be numbers from 1 to {GRID}')
    elif k == 'inbox':
        v = folder_name(v)
    elif k == 'no_preview_groups':
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise data.Problem('Categories without pictures must be a list of names')
        v = [x for x in ('/'.join(p.strip() for p in x.replace('\\', '/').split('/') if p.strip()) for x in v) if x]
    elif k == 'map_names':
        if not isinstance(v, dict) or set(v) - set(DEFAULTS[k]):
            raise data.Problem('Unknown texture map')
        v = {a: str(b).strip() for a, b in v.items()}
        for a, b in v.items():
            if not re.fullmatch(r'\w[\w-]*', b):
                raise data.Problem(f'"{b}" cannot be used as the name of a texture map. Use letters, digits, _ and -')
    elif k == 'tools':
        if not isinstance(v, dict) or set(v) - set(DEFAULTS[k]) or not all(isinstance(x, bool) for x in v.values()):
            raise data.Problem('Unknown tool')
    elif k == 'folders':
        if not isinstance(v, dict) or set(v) - set(DEFAULTS['folders']):
            raise data.Problem('Unknown folder in the layout')
        v = {a: folder_name(b) for a, b in v.items()}
    return v


class Settings:
    def __init__(s, folder):
        s.file = os.path.join(folder, 'settings.json')
        s.own = data.read(s.file, {})

    def __getitem__(s, k):
        d = DEFAULTS[k]
        return {**d, **s.own.get(k, {})} if isinstance(d, dict) else s.own.get(k, d)

    def all(s):
        return {k: s[k] for k in DEFAULTS}

    def change(s, new):
        """all of the changes, or none when one of them is wrong"""
        with data.LOCK:
            new = {k: check(k, v) for k, v in new.items()}
            for k in MANY:
                if k in new:
                    new[k] = {**s[k], **new[k]}
            names = [x.lower() for x in [*new.get('folders', s['folders']).values(), new.get('inbox', s['inbox'])]]
            if len(set(names)) < len(names):
                raise data.Problem('Two folders have the same name. Each needs its own.')
            own = {**s.own, **new}
            for k in MANY:
                if k in own:
                    own[k] = {a: b for a, b in own[k].items() if b != DEFAULTS[k][a]}
            own = {k: v for k, v in own.items() if v != DEFAULTS.get(k) and v != {}}
            data.write(s.file, own)
            s.own = own
