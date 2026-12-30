"""Makes the packages to give away:    python build.py

release/cgLibManager-VERSION-windows.zip      with a Python of its own, taken from the Python that runs this file: the installer of python.org for Windows, with Pillow and numpy
release/cgLibManager-VERSION-linux.tar.gz     uses the Python of the system
Only what is listed in PROGRAM goes in, so personal data beside the program (data, dev) never does. The finished files are read again and searched for traces of this computer.
"""
import fnmatch
import getpass
import hashlib
import importlib.util
import io
import json
import marshal
import os
import sys
import tarfile
import time
import zipfile

from app import VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'release')
TOP = 'cgLibManager'
PROGRAM = ['app', 'tests', 'build.py', 'Read me.txt', 'LICENSE.txt', 'Licences of others.txt']
WINDOWS, LINUX = ['cgLib Manager.cmd'], ['cglib-manager.sh']
TEXT = ('.txt', '.cmd')                     # with the line ends of Windows in its package
NEVER = ('__pycache__', '*.pyc', '*.tmp', '*.log', '.*', 'Thumbs.db', 'desktop.ini')
# parts of Python that the program does not need
NO_LIB = ('site-packages', 'test', 'tests', 'idlelib', 'turtledemo', 'ensurepip', 'venv', 'lib2to3', 'pydoc_data', 'turtle.py', '__pycache__')
NO_DLL = ('_test*', '_ctypes_test*', '_sqlite3*', 'sqlite3*', '_msi*', '*.ico', '*.cat')
NO_PACKAGE = ('__pycache__', 'tests', '*.pyi', '*.lib', '*.a', 'INSTALLER', 'REQUESTED', 'direct_url.json', 'RECORD')
NO_TCL = ('tzdata', 'demos', 'images', 'msgs', 'http1.0', 'opt0.4', '*.lib', '*.sh')          # Tcl/Tk is there for the window that asks for a folder
PACKAGES = ('PIL', 'numpy', 'numpy.libs', 'pillow.libs', 'pillow-*.dist-info', 'numpy-*.dist-info')


def fits(n, P):
    return any(fnmatch.fnmatch(n.lower(), p.lower()) for p in P)


def files(d, no):
    """relative paths of the files in a folder"""
    for r, D, F in os.walk(d):
        D[:] = sorted(x for x in D if not fits(x, no))
        for f in sorted(F):
            if not fits(f, no):
                yield os.path.relpath(os.path.join(r, f), d).replace('\\', '/')


def program(extra, windows):
    """{path in the package: content}"""
    O = {}
    for p in PROGRAM + extra:
        q = os.path.join(HERE, p)
        for f in ([p + '/' + x for x in files(q, NEVER)] if os.path.isdir(q) else [p]):
            with open(os.path.join(HERE, f), 'rb') as h:
                b = h.read()
            if f.endswith(('.py', '.pyw', '.js', '.css', '.html', '.json', '.sh') + TEXT):
                b = b.replace(b'\r\n', b'\n')
                if windows and f.endswith(TEXT):
                    b = b.replace(b'\n', b'\r\n')
            O[f] = b
    return O


def python():
    """{path in the package: content} of the Python that runs this"""
    base = sys.base_prefix
    if sys.platform != 'win32' or not os.path.isfile(os.path.join(base, 'pythonw.exe')):
        sys.exit('The package for Windows is made on Windows, with the Python of python.org')
    v = '%d%d' % sys.version_info[:2]
    O = {}

    def put(to, src):
        with open(src, 'rb') as h:
            O['python/' + to] = h.read()
    for f in ('python.exe', 'pythonw.exe', 'python3.dll', f'python{v}.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        put(f, os.path.join(base, f))
    put('LICENSE.txt', os.path.join(base, 'LICENSE.txt'))
    for f in files(os.path.join(base, 'DLLs'), NO_DLL):
        put('DLLs/' + f, os.path.join(base, 'DLLs', f))
    for d in ('tcl8.6', 'tk8.6'):
        for f in files(os.path.join(base, 'tcl', d), NO_TCL):
            put(f'tcl/{d}/{f}', os.path.join(base, 'tcl', d, f))
    site = os.path.join(base, 'Lib', 'site-packages')
    for d in sorted(os.listdir(site)):
        if fits(d, PACKAGES):
            for f in files(os.path.join(site, d), NO_PACKAGE):
                put(f'packages/{d}/{f}', os.path.join(site, d, f))
    if not {'python/packages/PIL/__init__.py', 'python/packages/numpy/__init__.py'} <= set(O):
        sys.exit('This Python lacks Pillow or numpy')
    # the standard library, compiled, without the path it had on this computer
    lib, z = os.path.join(base, 'Lib'), io.BytesIO()
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as Z:
        for f in files(lib, NO_LIB):
            if f.endswith('.py'):
                with open(os.path.join(lib, f), 'rb') as h:
                    b = h.read()
                head = importlib.util.MAGIC_NUMBER + (1).to_bytes(4, 'little') + importlib.util.source_hash(b)         # 1: never compared with the source, which is not there
                Z.writestr(zipfile.ZipInfo(f + 'c', (2020, 1, 1, 0, 0, 0)), head + marshal.dumps(compile(b, f, 'exec', dont_inherit=True)), zipfile.ZIP_DEFLATED)
    O[f'python/python{v}.zip'] = z.getvalue()
    O[f'python/python{v}._pth'] = f'python{v}.zip\r\nDLLs\r\npackages\r\n'.encode()           # with this file, no other Python on the computer and no setting of it plays a part
    return O


def traces(O):
    """personal things in the files: the name, home and data of whoever makes the package"""
    W = {getpass.getuser(), os.path.expanduser('~'), os.environ.get('COMPUTERNAME', '')}
    for l in (os.path.join(HERE, 'data', 'libraries.json'),):
        if os.path.isfile(l):
            with open(l, encoding='utf-8') as h:
                W |= {os.path.dirname(x['path']) for x in json.load(h)}
    W = {w for w in W if len(w) > 3} | {'\\Users\\' + getpass.getuser(), '/Users/' + getpass.getuser(), '/home/' + getpass.getuser()}
    W |= {w.replace('\\', '/') for w in W} | {w.replace('\\', '\\\\') for w in W}
    for f, b in O.items():
        if f.endswith('.zip'):
            with zipfile.ZipFile(io.BytesIO(b)) as Z:
                yield from ((f + '/' + g, w) for g, w in traces({n: Z.read(n) for n in Z.namelist()}))
        low = b.lower()
        for w in W:
            if w.lower().encode() in low or w.lower().encode('utf-16-le') in low:
                yield f, w


def main():
    os.makedirs(OUT, exist_ok=True)
    now, S = time.localtime()[:6], []
    for kind, O in (('windows', {**program(WINDOWS, True), **python()}), ('linux', program(LINUX, False))):
        bad = list(traces(O))
        if bad:
            sys.exit('Personal traces, so nothing was made:\n' + '\n'.join(f'{f}: {w}' for f, w in bad))
        p = os.path.join(OUT, f'cgLibManager-{VERSION}-{kind}' + ('.zip' if kind == 'windows' else '.tar.gz'))
        if kind == 'windows':
            with zipfile.ZipFile(p + '.part', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as Z:
                for f, b in O.items():
                    Z.writestr(zipfile.ZipInfo(f'{TOP}/{f}', now), b, zipfile.ZIP_DEFLATED)
        else:
            with tarfile.open(p + '.part', 'w:gz') as T:
                for f, b in O.items():
                    i = tarfile.TarInfo(f'{TOP}/{f}')           # without the name of the user
                    i.size, i.mtime, i.mode = len(b), int(time.time()), 0o755 if f.endswith('.sh') else 0o644
                    T.addfile(i, io.BytesIO(b))
        os.replace(p + '.part', p)
        with open(p, 'rb') as h:
            S.append(f'{hashlib.sha256(h.read()).hexdigest()}  {os.path.basename(p)}')
        print(f'{os.path.basename(p)}: {len(O):,} files, {sum(map(len, O.values())) / 1e6:.0f} MB, packed {os.path.getsize(p) / 1e6:.1f} MB')
    with open(os.path.join(OUT, 'SHA256SUMS.txt'), 'w', encoding='utf-8', newline='\n') as h:
        h.write('\n'.join(S) + '\n')


if __name__ == '__main__':
    main()
