"""Started by "cgLib Manager.cmd" (Windows) or cglib-manager.sh (Linux). By hand: python app/start.pyw --help"""
import os
import sys

if sys.version_info < (3, 9):
    text = 'cgLib Manager needs Python 3.9 or newer. This is Python ' + sys.version.split()[0] + '.'
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, 'cgLib Manager', 0x30)
    sys.exit(text)
here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [os.path.dirname(here)] + [p for p in sys.path if os.path.abspath(p or '.') != here]          # with a Python of its own the first place is the standard library, not this folder
from app.main import main

if __name__ == '__main__':
    main()
