"""Starts the program: a small server, then a page in the default browser. Ends when its last page is closed."""
import argparse
import os
import sys
import time
import urllib.request

from . import NAME, VERSION, bring, data, server, system

FORGOTTEN = 2 * 3600        # seconds: a page that never said goodbye, because the browser crashed


def running(folder, what):
    """ask the program that already uses this data folder something; False when there is none"""
    try:
        r = data.read(os.path.join(folder, 'running.json'), {})
        q = urllib.request.Request(f'http://127.0.0.1:{int(r["port"])}/api/{what}', b'{}', {'X-Key': r['key'], 'Content-Type': 'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(q, timeout=3) as a:
            return a.status == 200
    except (data.Problem, KeyError, ValueError, TypeError, OSError):
        return False


def show(app, port, browser=True):
    """a page in the default browser, or its address where there is no browser"""
    url = f'http://127.0.0.1:{port}/#{app.ticket()}'
    opened = browser and system.open_page(url)
    if sys.stdout and not (opened and system.WINDOWS):          # Linux says it was opened even when there is no browser
        print(('If no page appears, open' if opened else 'Open') + ' this address in a browser on this computer:\n' + url, flush=True)


def wait(app, port, browser=True):
    """until the last page is closed. The seconds are counted while the computer is awake, so sleep mode does not end the program"""
    alone, asked = 0, False         # asked: a new page was sent to the browser, which may take its time to start
    while True:
        time.sleep(1)
        if app.show.is_set():
            app.show.clear()
            alone, asked = 0, True
            show(app, port, browser)
        for p in list(app.pages):
            if p in app.pages:
                app.pages[p] += 1
                if app.pages[p] > FORGOTTEN:
                    app.pages.pop(p, None)
        asked = asked and not app.pages
        alone = 0 if app.pages or app.busy() else alone + 1
        if alone > (900 if not app.met else 90 if asked else 5) and browser:       # a page that is loaded again is away for a moment
            return


def main(args=None):
    a = argparse.ArgumentParser(prog=NAME)
    a.add_argument('--data', help='folder for settings and other personal data')
    a.add_argument('--bring', metavar='FOLDER', help='take the settings and libraries of the first, separate library manager in this folder, then stop')
    a.add_argument('--no-browser', action='store_true', help='only print the address, and run until stopped with Ctrl+C')
    a.add_argument('--port', type=int, default=0)
    a.add_argument('--version', action='version', version=f'{NAME} {VERSION}')
    a = a.parse_args(args)
    me = app = None
    try:
        folder = data.place(a.data)
        if running(folder, 'hello'):
            if a.bring:
                raise data.Problem('Close the program first')
            running(folder, 'show')
            return
        app = server.App(folder)
        if a.bring:
            print(bring.bring(a.bring, app.settings, app.libraries), 'new libraries')
            c = app.tools['catalog']
            c._again.set()
            c._read()
            print('%d notes, %d pictures' % bring.notes(a.bring, c))
            print('picture model copied' if bring.model(a.bring, folder) else 'no picture model copied')
            return
        srv = server.start(app, a.port)
        app.begin()
        me = os.path.join(folder, 'running.json')
        data.write(me, dict(port=srv.server_port, key=app.key), private=True)
        show(app, srv.server_port, not a.no_browser)
        wait(app, srv.server_port, not a.no_browser)
    except (data.Problem, OSError) as x:
        system.message(str(x))
        sys.exit(1)
    except KeyboardInterrupt:
        pass
    finally:
        try:                    # first of all, so that a new start does not ask a program that is about to end
            if me and data.read(me, {}).get('key') == app.key:
                os.remove(me)
        except (OSError, data.Problem):
            pass
        if app:
            app.end()
