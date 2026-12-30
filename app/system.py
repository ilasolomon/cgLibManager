"""Everything that differs between Windows and Linux. The other modules do not ask which system this is."""
import errno
import glob
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import webbrowser

from . import BEFORE, FOLDER, NAME


def patient(do, *a):
    """rename or delete something. A virus scanner or the search of Windows may hold a new file for a moment, so wait a little before giving up"""
    for w in (.05, .1, .2, .4, .8):
        try:
            return do(*a)
        except OSError as x:
            if getattr(x, 'winerror', None) not in (5, 32, 33, 145) and (WINDOWS or x.errno != errno.ENOTEMPTY):        # 145 is the same: something was just put into the folder
                raise
            time.sleep(w)
    return do(*a)

WINDOWS = sys.platform == 'win32'
TRASH = 'Recycle Bin' if WINDOWS else 'Trash'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
QUIET = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

if WINDOWS:
    import winreg


class NoWindow(Exception):
    """no program for choosing files is there; the person can type the path"""


# ---- where personal data goes when nothing else was said
def data_home():
    if WINDOWS:
        base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        new, old = os.path.join(base, FOLDER), os.path.join(base, BEFORE)
        return old if os.path.isfile(os.path.join(old, 'settings.json')) and not os.path.isdir(new) else new
    base = os.environ.get('XDG_DATA_HOME', '')
    if not os.path.isabs(base):
        base = os.path.expanduser('~/.local/share')
    return os.path.join(base, NAME.replace(' ', '-').lower())


def nameless(p):
    """a path to show, without the name of the user; Explorer and a shell understand it as well"""
    home = os.path.expanduser('~')
    for short, d in ([('%LOCALAPPDATA%', os.environ.get('LOCALAPPDATA')), ('%USERPROFILE%', home)] if WINDOWS else [('~', home)]):
        d = os.path.normpath(d) if d else ''
        q = os.path.normpath(p)
        if d and os.path.dirname(d) != d and (os.path.normcase(q) + os.sep).startswith(os.path.normcase(d) + os.sep):
            return short + q[len(d):]
    return p


# ---- showing things
def has_screen():
    return WINDOWS or sys.platform == 'darwin' or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


def message(text):
    """something went wrong before there is a page to say it on"""
    print(text, file=sys.stderr) if sys.stderr else None
    if WINDOWS:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, NAME, 0x30)
    elif has_screen():
        for c in (['zenity', '--error', '--no-markup', '--title', NAME, '--text', text], ['kdialog', '--title', NAME, '--error', text]):
            if shutil.which(c[0]):
                subprocess.run(c, env=clean_env(), **QUIET)
                break


def open_page(url):
    """in the browser that is the default on this computer. False when there is none"""
    if not has_screen():
        return False
    try:
        return webbrowser.open(url)
    except (webbrowser.Error, OSError):
        return False


def open_folder(p):
    """in the file manager. False when that is not possible"""
    if WINDOWS:
        os.startfile(p)
        return True
    if not has_screen():
        return False
    c = 'open' if sys.platform == 'darwin' else 'xdg-open'
    if not shutil.which(c):
        return False
    subprocess.Popen([c, p], env=clean_env(), start_new_session=True, **QUIET)
    return True


def clean_env():
    """other programs must not load libraries that belong to this one, when it was packed together with its own"""
    e = dict(os.environ)
    if 'LD_LIBRARY_PATH_ORIG' in e:
        e['LD_LIBRARY_PATH'] = e['LD_LIBRARY_PATH_ORIG']
    return e


TK = '''import sys
try: import tkinter as tk; from tkinter import filedialog as f
except ImportError: sys.exit(3)
try: import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception: pass
try: r=tk.Tk()
except tk.TclError: sys.exit(3)
r.withdraw(); r.attributes('-topmost',True)
w,t,d=sys.argv[1:4]
if w=='files':
    sys.stdout.buffer.write('\\n'.join(f.askopenfilenames(title=t,initialdir=d or None)).encode('utf-8','surrogateescape')); sys.exit()
k={'filetypes':[('Programs','*.exe')]} if sys.platform=='win32' else {}
p=f.askdirectory(title=t,initialdir=d or None,mustexist=True) if w=='folder' else f.askopenfilename(title=t,initialdir=d or None,**k)
sys.stdout.buffer.write(str(p or '').encode('utf-8','surrogateescape'))'''


def pick(what, title, start=''):
    """the system's own window for choosing a folder, a program or several files (one per line); '' when it was cancelled"""
    start = start if start and os.path.isdir(start) else ''
    folder = what == 'folder'
    title = title or 'Choose'
    C = []
    if not WINDOWS and has_screen():
        at = (start or os.path.expanduser('~')).rstrip('/') + '/'
        zen = ['zenity', '--file-selection', '--title=' + title, '--filename=' + at] + (['--directory'] if folder else ['--multiple', '--separator=\n'] if what == 'files' else [])
        kde = ['kdialog', '--title', title] + (['--multiple', '--separate-output'] if what == 'files' else []) + ['--getexistingdirectory' if folder else '--getopenfilename', at]
        C = [c for c in ([kde, zen] if 'KDE' in os.environ.get('XDG_CURRENT_DESKTOP', '').upper() else [zen, kde]) if shutil.which(c[0])]
    if has_screen():
        C.append([sys.executable, '-I', '-c', TK, what, title, start])
    for c in C:
        try:
            r = subprocess.run(c, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=clean_env(), creationflags=NO_WINDOW)
        except OSError:
            continue
        p = r.stdout.decode('utf-8', 'surrogateescape').rstrip('\r\n')
        if r.returncode == 0 or r.returncode == 1 and c[0] in ('zenity', 'kdialog'):      # 1: cancelled
            return '\n'.join(os.path.normpath(x) for x in p.split('\n') if x)
    raise NoWindow


# ---- long work
def start(cmd, threads, out, env=None, awaited=False):
    """a program in the background, on so many threads and behind everything the person does; its text goes into the open file out.
    awaited: somebody looks at the screen until it is done, so it is not put behind other programs; they could hold it up for many minutes"""
    w = dict(stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env={**clean_env(), **(env or {})})
    if WINDOWS:
        p = subprocess.Popen(cmd, creationflags=NO_WINDOW | (0 if awaited else subprocess.BELOW_NORMAL_PRIORITY_CLASS), **w)
        import ctypes
        try:
            k = ctypes.WinDLL('kernel32')
            k.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            k.SetProcessAffinityMask(int(p._handle), (1 << threads) - 1)
        except (OSError, AttributeError, ctypes.ArgumentError, OverflowError):
            pass
        return p
    p = subprocess.Popen(cmd, start_new_session=True, **w)
    try:
        os.setpriority(os.PRIO_PROCESS, p.pid, 0 if awaited else 10)
        os.sched_setaffinity(p.pid, sorted(os.sched_getaffinity(p.pid))[:threads])
    except (OSError, AttributeError):
        pass
    return p


def alive(pid):
    """is there a program with this number"""
    if WINDOWS:
        import ctypes
        k = ctypes.WinDLL('kernel32')
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
        return code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


# ---- throwing away, so that it can be taken back
def has_trash(p):
    """network drives and memory sticks have no Recycle Bin: Windows would delete there for good"""
    if not WINDOWS:
        return True
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(os.path.splitdrive(os.path.abspath(p))[0] + '\\')) not in (2, 4)


def trash(paths):
    """files and folders to the Recycle Bin or Trash. False when some of them stayed; nothing is ever deleted for good"""
    paths = [os.path.abspath(p) for p in paths]
    if WINDOWS:
        import ctypes
        from ctypes import wintypes
        if not all(map(has_trash, paths)):
            return False

        class S(ctypes.Structure):
            _fields_ = [('hwnd', wintypes.HWND), ('func', ctypes.c_uint), ('a', ctypes.c_wchar_p), ('b', ctypes.c_wchar_p), ('flags', ctypes.c_ushort),
                        ('stopped', wintypes.BOOL), ('maps', ctypes.c_void_p), ('title', ctypes.c_wchar_p)]
        names = ctypes.create_unicode_buffer('\0'.join(paths) + '\0\0')
        s = S(None, 3, ctypes.cast(names, ctypes.c_wchar_p), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)     # allow undo, no questions, but warn before a real deletion
        return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(s)) == 0 and not s.stopped
    return all([_trash(p) for p in paths])


def _trash(p):
    for c in (['gio', 'trash', '--'], ['trash-put', '--'], ['trash', '--']):
        if shutil.which(c[0]) and subprocess.run(c + [p], env=clean_env(), **QUIET).returncode == 0 and not os.path.lexists(p):
            return True
    # by hand, as freedesktop.org describes it; only on the drive of the home folder, where it is a plain move
    base = os.environ.get('XDG_DATA_HOME', '')
    t = os.path.join(base if os.path.isabs(base) else os.path.expanduser('~/.local/share'), 'Trash')
    try:
        for d in ('files', 'info'):
            os.makedirs(os.path.join(t, d), 0o700, exist_ok=True)
        if os.lstat(p).st_dev != os.stat(t).st_dev:
            return False
        a, b = os.path.splitext(os.path.basename(p))
        n, i = a + b, 2
        while True:
            try:
                h = open(os.path.join(t, 'info', n + '.trashinfo'), 'x', encoding='utf-8')
                break
            except FileExistsError:
                n, i = f'{a}_{i}{b}', i + 1
        with h:
            h.write('[Trash Info]\nPath=%s\nDeletionDate=%s\n' % (urllib.parse.quote(os.fsencode(p)), time.strftime('%Y-%m-%dT%H:%M:%S')))
        try:
            os.rename(p, os.path.join(t, 'files', n))
        except OSError:
            os.remove(os.path.join(t, 'info', n + '.trashinfo'))
            raise
        return True
    except OSError:
        return False


def in_trash(p, at=None):
    """(what it is called in there, the note about it) of the file or folder that was thrown away from p, the one nearest to the time at; None when it is not there"""
    p = os.path.abspath(p)
    L = []
    if WINDOWS:
        import struct
        for d in glob.glob(os.path.splitdrive(p)[0] + '\\$Recycle.Bin\\S-*'):
            try:
                N = [e.path for e in os.scandir(d) if e.name.startswith('$I')]
            except OSError:
                continue                    # that of another user
            for i in N:
                try:
                    with open(i, 'rb') as h:
                        b = h.read()
                    kind, _, t = struct.unpack('<qqq', b[:24])
                    was = b[28:].decode('utf-16-le').partition('\0')[0] if kind == 2 else b[24:].decode('utf-16-le').partition('\0')[0]
                except (OSError, ValueError, struct.error):
                    continue
                r = os.path.join(d, '$R' + os.path.basename(i)[2:])
                if os.path.normcase(was) == os.path.normcase(p) and os.path.lexists(r):
                    L.append((t / 1e7 - 11644473600, r, i))
    else:
        base = os.environ.get('XDG_DATA_HOME', '')
        T = [os.path.join(base if os.path.isabs(base) else os.path.expanduser('~/.local/share'), 'Trash')]
        d = os.path.dirname(p)
        while True:                         # every drive may have its own
            T += [os.path.join(d, '.Trash-%d' % os.getuid()), os.path.join(d, '.Trash', str(os.getuid()))] if hasattr(os, 'getuid') else []
            if d == os.path.dirname(d):
                break
            d = os.path.dirname(d)
        for t in T:
            for i in glob.glob(os.path.join(glob.escape(t), 'info', '*.trashinfo')):
                try:
                    with open(i, encoding='utf-8', errors='replace') as h:
                        x = dict(l.rstrip('\n').split('=', 1) for l in h if '=' in l)
                    was = os.path.join(os.path.dirname(t) if '.Trash' in os.path.basename(t) else '/', os.fsdecode(urllib.parse.unquote_to_bytes(x['Path'])))
                    when = time.mktime(time.strptime(x['DeletionDate'][:19], '%Y-%m-%dT%H:%M:%S'))
                except (OSError, ValueError, KeyError):
                    continue
                r = os.path.join(t, 'files', os.path.basename(i)[:-len('.trashinfo')])
                if os.path.normpath(was) == p and os.path.lexists(r):
                    L.append((when, r, i))
    return min(L, key=lambda x: abs(x[0] - at) if at else -x[0])[1:] if L else None


def untrash(p, at=None):
    """back to where it was. False when it is not in the Recycle Bin or its place is taken"""
    for w in (0, .3, .9):           # its note may be held by a virus scanner for a moment
        time.sleep(w)
        x = in_trash(p, at)
        if x or os.path.lexists(p):
            break
    if not x or os.path.lexists(p):
        return False
    try:
        patient(os.rename, x[0], p)
    except OSError:
        return False
    try:
        os.remove(x[1])
    except OSError:
        pass
    return True


# ---- finding programs
def is_program(f):
    return os.path.isfile(f) and (WINDOWS or os.access(f, os.X_OK))


def registry(key, value=''):
    if not WINDOWS:
        return ''
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as h:
                    return str(winreg.QueryValueEx(h, value)[0])
            except OSError:
                pass
    return ''


def program_folders():
    r = [os.environ.get(k) for k in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)')]
    r.append(os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs'))
    return [x for x in dict.fromkeys(r) if x]


def blender_places():
    """files that may be a Blender"""
    if WINDOWS:
        F = []
        for d in program_folders():
            F += glob.glob(os.path.join(glob.escape(d), 'Blender Foundation', '*', 'blender.exe'))
            F.append(os.path.join(d, 'Steam', 'steamapps', 'common', 'Blender', 'blender.exe'))
        steam = registry(r'Software\Valve\Steam', 'SteamPath') or registry(r'Software\Valve\Steam', 'InstallPath')
        if steam:
            F.append(os.path.join(steam, 'steamapps', 'common', 'Blender', 'blender.exe'))
        m = re.search(r'"([^"]+)"', registry(r'Software\Classes\blendfile\shell\open\command'))
        if m:                                       # the program that .blend files open with; often its small starter
            F.append(os.path.join(os.path.dirname(m[1]), 'blender.exe'))
        return F + [shutil.which('blender') or '']
    home = os.path.expanduser('~')
    F = [shutil.which('blender') or '', '/usr/bin/blender', '/usr/local/bin/blender', '/snap/bin/blender']
    for d in ('/opt', '/usr/local', home, *(os.path.join(home, x) for x in ('Applications', 'apps', 'bin', 'opt', 'software', 'Downloads', '.local/opt', '.local/share'))):
        d = glob.escape(d)                          # unpacked from blender.org: blender-5.1.1-linux-x64/blender
        F += glob.glob(d + '/[bB]lender*/blender') + glob.glob(d + '/[bB]lender/*/blender')
    F += [os.path.join(home, x, 'steamapps/common/Blender/blender') for x in ('.steam/steam', '.local/share/Steam')]
    return F + ['/var/lib/flatpak/exports/bin/org.blender.Blender', os.path.join(home, '.local/share/flatpak/exports/bin/org.blender.Blender')]


def any_tar():
    """a tar that also opens .rar and .7z, for when there is no 7-Zip; '' when there is none"""
    if WINDOWS:
        f = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'tar.exe')
        return f if os.path.isfile(f) else ''
    return shutil.which('bsdtar') or ''


def linux_names():
    """what this Linux calls itself, and the ones it is made from: ['ubuntu', 'debian']"""
    for f in ('/etc/os-release', '/usr/lib/os-release'):
        try:
            with open(f, encoding='utf-8', errors='replace') as h:
                x = dict(l.strip().split('=', 1) for l in h if '=' in l)
            return ' '.join(x.get(k, '').strip('"\'') for k in ('ID', 'ID_LIKE')).lower().split()
        except OSError:
            pass
    return []


def install_command(names):
    """what to type in a terminal to get Pillow and NumPy for the Python that runs this"""
    n = 'python%d%d' % sys.version_info[:2]
    ways = {'debian': ('sudo apt install', 'python3-pil', 'python3-numpy'), 'fedora': ('sudo dnf install', 'python3-pillow', 'python3-numpy'), 'arch': ('sudo pacman -S', 'python-pillow', 'python-numpy'),
            'suse': ('sudo zypper install', n + '-Pillow', n + '-numpy'), 'alpine': ('sudo apk add', 'py3-pillow', 'py3-numpy')}
    ways.update(ubuntu=ways['debian'], rhel=ways['fedora'], centos=ways['fedora'], opensuse=ways['suse'])
    if sys.platform.startswith('linux') and sys.prefix == '/usr':       # packages of the system are only for the Python of the system
        for x in linux_names():
            w = ways.get(x) or ways.get(x.split('-')[0])                # opensuse-leap
            if w:
                return ' '.join([w[0]] + [{'Pillow': w[1], 'NumPy': w[2]}[k] for k in names])
    exe = '"%s"' % sys.executable if ' ' in sys.executable else sys.executable
    return ' '.join([exe, '-m pip install'] + [k.lower() for k in names])


def rar_commands(f, to):
    """other programs that open .rar on Linux: there 7-Zip mostly comes without it, because the licence of that part is not free"""
    C = [] if WINDOWS else [['unrar', 'x', '-y', '-p-', '--', f, to + os.sep], ['unar', '-quiet', '-force-overwrite', '-no-directory', '-password', '', '-output-directory', to, f]]
    return [[shutil.which(c[0])] + c[1:] for c in C if shutil.which(c[0])]


def seven_zip_places():
    if WINDOWS:
        F = [os.path.join(p, '7z.exe') for p in (registry(r'Software\7-Zip', 'Path64'), registry(r'Software\7-Zip', 'Path')) if p]
        return F + [os.path.join(d, '7-Zip', '7z.exe') for d in program_folders()] + [shutil.which('7z') or '']
    return [shutil.which(x) or '' for x in ('7zz', '7z', '7za')]
