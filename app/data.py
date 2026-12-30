"""Where personal data lives, and how it is written.

Nothing personal is ever kept in the program folder, so the program can be replaced or shared as it is. The data folder is
  1. the one given with --data,
  2. a folder called data beside the app folder, when there is one (portable use), or
  3. the usual place for such data: %LOCALAPPDATA%\\cgLibManager, or ~/.local/share/cglib-manager.
"""
import json
import os
import threading

from . import system

PROGRAM = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = threading.RLock()       # held while a data file is read, changed and written back


class Problem(Exception):
    """something the person has to know; the text is shown as it is"""


def place(given=None):
    """the data folder; made when it is not there yet"""
    portable = os.path.join(PROGRAM, 'data')
    if given:
        d = os.path.abspath(os.path.expanduser(given))
    elif os.path.isdir(portable):
        d = portable
    else:
        d = system.data_home()
    try:
        os.makedirs(d, 0o700, exist_ok=True)
    except OSError as x:
        raise Problem(f'The data folder {d} could not be made: {x.strerror}')
    return d


def read(path, default):
    """a JSON file. Missing: the default. Damaged: an error, so that it is never overwritten with an empty one"""
    try:
        with open(path, encoding='utf-8-sig') as f:
            v = json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as x:
        raise Problem(f'{path} cannot be read ({x}). Correct it, or rename it to start again.')
    if not isinstance(v, type(default)):
        raise Problem(f'{path} does not hold what was expected. Correct it, or rename it to start again.')
    return v


def write(path, value, private=False, small=False):
    """written beside the old file first, so a crash never leaves half a file. small: without spaces. private: other users of the computer cannot read it"""
    t = path + '.tmp'
    try:
        if private and os.path.exists(t):
            os.remove(t)
        with open(t, 'w', encoding='utf-8', opener=lambda p, n: os.open(p, n, 0o600 if private else 0o666)) as f:
            json.dump(value, f, ensure_ascii=False, indent=None if small else 2)
        system.patient(os.replace, t, path)
    except OSError as x:
        raise Problem(f'{path} could not be written: {x.strerror}')
