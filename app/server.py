"""The program behind the window: serves the pages and answers them, on this computer only.

Every request needs the key that was made when the program started, so other pages in a browser cannot use it.
The address that opens a page only carries a ticket. It is good for one page, which gets the key for it.
"""
import hmac
import json
import mimetypes
import os
import secrets
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from . import COPYRIGHT, EMAIL, NAME, VERSION, cataloger, data, importer, libraries, organizer, programs, settings, system
from .importer import tags
from .importer.vision import MODEL

PAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pages')


class App:
    """everything the pages can ask for: do_NAME answers /api/NAME; in a tool, do_NAME answers /api/TOOL.NAME"""

    def __init__(s, folder):
        s.folder = folder
        s.settings = settings.Settings(folder)
        s.libraries = libraries.Libraries(folder)
        s.key = secrets.token_urlsafe(24)
        s.counts = {}              # id -> (path, kind, entries or None)
        s.programs = None
        s.tickets = set()
        s.pages = {}               # open pages -> seconds without a sign of life
        s.met = False              # a page has been there
        s.show = threading.Event()      # a second start asks for a page
        s.picking = threading.Lock()
        s._counting = threading.Lock()
        s._again = threading.Event()
        tags.load(folder)
        s.tools = {'catalog': cataloger.Cataloger(s), 'importer': importer.Importer(s), 'organizer': organizer.Organizer(s)}

    def begin(s):
        """look at the libraries, once the program is running"""
        s.recount()
        s.changed()
        s.tools['organizer'].begin()

    def changed(s):
        """tell the tools that the libraries or settings are others now"""
        for k, t in s.tools.items():
            if s.settings['tools'][k]:
                t.changed()

    def filed(s):
        """a tool added assets to a library"""
        s.recount()
        s.changed()

    def follow(s, old, new):
        """an entry library/path has another address now"""
        s.tools['catalog'].follow(old, new)

    def recall(s, id):
        return s.tools['catalog'].recall(id)

    def forget(s, id):
        s.tools['catalog'].forget(id)

    def remember(s, id, kept):
        s.tools['catalog'].remember(id, kept)

    def busy(s):
        """a tool is in the middle of something that must not be cut off"""
        return any(getattr(t, 'busy', False) for t in s.tools.values())

    def end(s):
        for t in s.tools.values():
            if hasattr(t, 'end'):
                t.end()

    def trouble(s, what):
        """keep the details of an unexpected error"""
        with open(os.path.join(s.folder, 'errors.log'), 'a', encoding='utf-8', errors='replace') as f:
            f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + what + '\n' + traceback.format_exc() + '\n')

    def open(s, p):
        if not system.open_folder(p):
            raise data.Problem('No file manager could be started. The folder is ' + p)

    def ticket(s):
        t = secrets.token_urlsafe(16)
        s.tickets.add(t)
        return t

    # ---- background
    def recount(s):
        """count the entries of every library again, one after another"""
        s._again.set()
        threading.Thread(target=s._count, daemon=True).start()

    def _count(s):
        if not s._counting.acquire(blocking=False):
            return
        try:
            while s._again.is_set():
                s._again.clear()
                for x in list(s.libraries.list):
                    try:
                        n = libraries.count(x, s.settings)
                    except OSError:
                        n = None
                    s.counts[x['id']] = (x['path'], x['kind'], n)
        finally:
            s._counting.release()
        if s._again.is_set():
            s._count()

    # ---- what the pages ask
    def do_state(s):
        L = []
        for x in s.libraries.list:
            c = s.counts.get(x['id'])
            known = bool(c) and c[:2] == (x['path'], x['kind'])
            L.append(dict(id=x['id'], path=x['path'], name=x['name'], kind=x['kind'], on=not x.get('off'),
                          entries=c[2] if known else None, state='looking' if not known else 'missing' if c[2] is None else 'ok'))
        return dict(name=NAME, version=VERSION, copyright=COPYRIGHT, email=EMAIL, data=system.nameless(s.folder), settings=s.settings.all(), defaults=settings.DEFAULTS,
                    threads=os.cpu_count() or 1, trash=system.TRASH, libraries=L, programs=s.programs, packages=programs.packages(), model=os.path.isfile(os.path.join(s.folder, 'ai', MODEL)))

    def do_programs(s, again=False):
        if again or s.programs is None:
            s.programs = programs.found(s.settings)
        return s.do_state()

    def do_settings(s, change):
        s.settings.change(change)
        if set(change) & {'blender', 'blender_for_dae', 'seven_zip'}:
            s.programs = programs.found(s.settings)
        if 'folders' in change:
            s.counts.clear()
            s.recount()
        if set(change) & {'folders', 'tools', 'inbox', 'starter_categories', 'no_preview_groups'}:
            s.changed()
        return s.do_state()

    def do_pick(s, what, title='', start=''):
        """the system's own window for choosing a folder or a program; '' when it was cancelled"""
        if what not in ('folder', 'program', 'files'):
            raise data.Problem('Unknown question')
        if not s.picking.acquire(blocking=False):
            raise data.Problem('A window for choosing is already open')
        try:
            return dict(path=system.pick(what, str(title), str(start)))
        except system.NoWindow:
            return dict(path='', type=True)         # the page asks for the path
        finally:
            s.picking.release()

    def do_typed(s, what, path):
        """a path that was typed, because there is no window for choosing: complete, and only when it is there"""
        path = str(path).strip().strip('"\'')
        p = os.path.expanduser(path)
        if not path or not os.path.isabs(p):
            raise data.Problem('Type the whole path, from the %s on' % ('drive letter' if system.WINDOWS else 'first /'))
        if not (os.path.isdir if what == 'folder' else system.is_program if what == 'program' else os.path.exists)(p):
            raise data.Problem('There is no %s %s' % ({'folder': 'folder', 'program': 'program'}.get(what, 'file or folder'), p))
        return dict(path=os.path.abspath(p))

    def do_look(s, path):
        """a chosen folder: what it seems to be, and the folders inside that could be libraries of their own"""
        path = os.path.expanduser(str(path).strip().strip('"'))
        if not os.path.isabs(path) or not os.path.isdir(path):
            raise data.Problem('There is no folder ' + path)
        path = os.path.abspath(path)

        def one(p):
            try:
                s.libraries._path(p)
                why = ''
            except data.Problem as x:
                why = str(x)
            return dict(path=p, folder=os.path.basename(p) or p, name=libraries.label(p), kind=libraries.guess(p), why=why)
        me = one(path)
        inside = [one(e.path) for e in libraries.folders(path)[:200]] if me['kind'] == 'any' else []
        return dict(me=me, inside=inside)

    def do_add(s, libraries):
        s.libraries.add(libraries)
        s.recount()
        s.changed()
        return s.do_state()

    def do_change(s, id, **v):
        s.libraries.change(id, **{k: v[k] for k in ('name', 'kind', 'off', 'path') if k in v})
        if set(v) & {'kind', 'path'}:
            s.recount()
        if set(v) & {'kind', 'path', 'off'}:
            s.changed()
        return s.do_state()

    def do_forget(s, id):
        s.libraries.forget(id)
        s.changed()
        return s.do_state()

    def do_count(s):
        s.counts.clear()
        s.recount()
        return s.do_state()

    def do_open(s, id=''):
        """a library, or the data folder, in the file manager"""
        p = s.libraries.get(id)['path'] if id else s.folder
        if not os.path.isdir(p):
            raise data.Problem('There is no folder ' + p)
        s.open(p)
        return {}

    def do_ping(s):
        return {}

    def do_enter(s, ticket):
        """the key, for a page that was opened by this program"""
        try:
            s.tickets.remove(ticket)
        except KeyError:
            raise data.Problem('This address has been used already. Start the program again to open a page.')
        return dict(key=s.key)

    def do_hello(s):
        return {}

    def do_show(s):
        s.show.set()
        return {}


class Handler(BaseHTTPRequestHandler):
    server_version = NAME.replace(' ', '')
    protocol_version = 'HTTP/1.1'

    def log_message(s, *a):
        pass

    def send(s, code, body, kind='application/json; charset=utf-8', cache='no-store'):
        s.send_response(code)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', cache), ('X-Content-Type-Options', 'nosniff'),
                     ('Referrer-Policy', 'no-referrer'), ('X-Frame-Options', 'DENY'),
                     ('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")):
            s.send_header(k, v)
        s.end_headers()
        if s.command != 'HEAD':
            s.wfile.write(body)

    def mine(s):
        """the address that was typed must be this one, so that another site cannot pose as it"""
        return s.headers.get('Host') in (f'127.0.0.1:{s.server.server_port}', f'localhost:{s.server.server_port}')

    def do_GET(s):
        n = s.path.partition('?')[0].lstrip('/') or 'index.html'
        if n.startswith('picture/') and s.mine():
            return s.picture(n)
        f = os.path.join(PAGES, n)
        if not s.mine() or '/' in n or '\\' in n or ':' in n or n not in os.listdir(PAGES):
            return s.send(404, b'{}')
        with open(f, 'rb') as h:
            b = h.read()
        if n == 'index.html':           # the colours are right from the first moment
            t = s.server.app.settings['theme']
            b = b.replace(b'<html ', f'<html data-theme="{t if t in settings.THEMES else "dark"}" '.encode(), 1)
        t = {'.js': 'text/javascript', '.svg': 'image/svg+xml', '.png': 'image/png'}.get(os.path.splitext(f)[1]) or mimetypes.guess_type(f)[0] or 'application/octet-stream'
        s.send(200, b, t + ('; charset=utf-8' if t.startswith('text/') else ''))

    def picture(s, n):
        """/picture/KEY/WHAT/ENTRY: an image element cannot send the key in a header, so the pictures of each tool have one of their own"""
        n = (n.split('/', 3) + ['', '', ''])[1:4]
        f = next(filter(None, (t.file(n[0], n[1], unquote(n[2])) for t in s.server.app.tools.values())), '')
        t = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp'}.get(os.path.splitext(f)[1].lower())
        try:
            if not t:
                raise OSError
            with open(f, 'rb') as h:
                b = h.read()
        except OSError:
            return s.send(404, b'')
        s.send(200, b, t, 'private, max-age=86400')

    def do_POST(s):
        app = s.server.app
        try:
            n = int(s.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if not 0 <= n < (60_000_000 if s.path == '/api/catalog.picture' else 4_000_000):
            s.close_connection = True
            return s.send(413, b'{}')
        body = s.rfile.read(n)
        try:
            q = json.loads(body or b'{}')
            assert isinstance(q, dict)
        except (ValueError, AssertionError):
            return s.send(400, b'{}')
        # the farewell of a closing page cannot carry a header, so its key is in the text
        key = s.headers.get('X-Key') or str(q.pop('key', ''))
        page = s.headers.get('X-Page') or str(q.pop('page', ''))
        w = s.path.partition('?')[0]
        w = w[5:] if w.startswith('/api/') else ''
        if not s.mine() or w != 'enter' and not hmac.compare_digest(key.encode(), app.key.encode()):
            return s.send(403, json.dumps(dict(error='This page belongs to an earlier start of the program. Close it and start the program again.')).encode())
        if w == 'bye':
            app.pages.pop(page, None)
            return s.send(200, b'{}')
        if page:
            app.pages[page], app.met = 0, True
        tool, _, name = w.rpartition('.')
        do = getattr(app.tools.get(tool) if tool else app, 'do_' + name, None) if name.isidentifier() else None
        if not do:
            return s.send(404, b'{"error": "Unknown question"}')
        try:
            code, r = 200, do(**q)
        except data.Problem as x:
            code, r = 400, dict(error=str(x))
        except Exception as x:
            app.trouble(w)
            code, r = 500, dict(error=f'Something went wrong: {x}. The details are in errors.log in the data folder.')
        s.send(code, json.dumps(r, ensure_ascii=False).encode())


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(s, request, address):
        pass                    # the page went away before it had its answer


def start(app, port=0):
    s = Server(('127.0.0.1', port), Handler)
    s.app = app
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s
