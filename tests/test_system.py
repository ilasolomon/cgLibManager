"""The parts that differ by system. The Linux ones are acted out, so they run on Windows too; Real runs with what this computer has."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import libraries, programs, system


class Linux(unittest.TestCase):
    def setUp(s):
        t = tempfile.TemporaryDirectory()
        s.addCleanup(t.cleanup)
        s.home = t.name.replace('\\', '/')
        s.here = {}
        for p in (mock.patch.object(system, 'WINDOWS', False), mock.patch.dict(os.environ, {'HOME': s.home, 'USERPROFILE': s.home, 'DISPLAY': ':0', 'XDG_DATA_HOME': '', 'XDG_CURRENT_DESKTOP': 'GNOME'}),
                  mock.patch.object(system.shutil, 'which', lambda n: s.here.get(n))):
            p.start()
            s.addCleanup(p.stop)

    def test_data_home(s):
        s.assertEqual(os.path.normpath(system.data_home()), os.path.normpath(s.home + '/.local/share/cglib-manager'))
        with mock.patch.dict(os.environ, {'XDG_DATA_HOME': s.home}):
            s.assertEqual(os.path.normpath(system.data_home()), os.path.normpath(s.home + '/cglib-manager'))

    def test_finds_blender_and_7zip(s):
        for d in ('blender-4.5.3-linux-x64', 'Applications/blender-5.1.1-linux-x64'):
            os.makedirs(os.path.join(s.home, d))
            f = os.path.join(s.home, d, 'blender')
            open(f, 'w').close()
            os.chmod(f, 0o755)
        s.here = {'7zz': __file__ if os.name == 'nt' else '/bin/sh'}
        V = lambda f: (5, 1, 1) if '5.1.1' in f else (4, 5, 3) if '4.5.3' in f else None
        with mock.patch.object(programs, 'version', V):
            R = programs.found({'blender': '', 'blender_for_dae': '', 'seven_zip': ''})
        s.assertEqual((R['blender']['version'], R['blender_for_dae']['version']), ('5.1.1', '4.5.3'))
        s.assertTrue(R['seven_zip']['path'])

    def run_pick(s, *answers):
        with mock.patch.object(system.subprocess, 'run', side_effect=[subprocess.CompletedProcess([], c, o) for c, o in answers]) as r:
            try:
                return system.pick('folder', 'Where?', s.home), [c[0][0][0] for c in r.call_args_list]
            except system.NoWindow:
                return None, [c[0][0][0] for c in r.call_args_list]

    def test_pick(s):
        s.here = {'zenity': 'z', 'kdialog': 'k'}
        s.assertEqual(s.run_pick((0, '/mnt/größe lib\n'.encode())), (os.path.normpath('/mnt/größe lib'), ['zenity']))
        s.assertEqual(s.run_pick((1, b'')), ('', ['zenity']))
        with mock.patch.dict(os.environ, {'XDG_CURRENT_DESKTOP': 'KDE'}):
            s.assertEqual(s.run_pick((0, b'/a\n'))[1], ['kdialog'])
        s.here = {}
        s.assertEqual(s.run_pick((3, b'')), (None, [sys.executable]))
        with mock.patch.dict(os.environ):
            os.environ.pop('DISPLAY')
            os.environ.pop('WAYLAND_DISPLAY', None)
            s.assertEqual(s.run_pick(), (None, []))

    def test_no_screen(s):
        with mock.patch.dict(os.environ), mock.patch.object(system.webbrowser, 'open') as o, mock.patch.object(system.sys, 'platform', 'linux'):
            os.environ.pop('DISPLAY')
            os.environ.pop('WAYLAND_DISPLAY', None)
            s.assertFalse(system.open_page('http://127.0.0.1:1/'))
            s.assertFalse(o.called)
            s.assertFalse(system.open_folder(s.home))


class Names(unittest.TestCase):
    def test_no_user_name_in_a_path_that_is_shown(s):
        with tempfile.TemporaryDirectory() as t:
            home = os.path.join(os.path.realpath(t), 'Ann')
            local = os.path.join(home, 'AppData', 'Local')
            with mock.patch.dict(os.environ, {'LOCALAPPDATA': local, 'USERPROFILE': home, 'HOME': home}):
                j, n = os.path.join, system.nameless
                with mock.patch.object(system, 'WINDOWS', True):
                    s.assertEqual(n(j(local, 'cgLibManager')), j('%LOCALAPPDATA%', 'cgLibManager'))
                    s.assertEqual(n(j(home, 'Desktop', 'x', 'data')), j('%USERPROFILE%', 'Desktop', 'x', 'data'))
                    s.assertEqual(n(home), '%USERPROFILE%')
                    if os.name == 'nt':
                        s.assertEqual(n(j(local, 'cgLibManager').upper()), j('%LOCALAPPDATA%', 'CGLIBMANAGER'))
                with mock.patch.object(system, 'WINDOWS', False):
                    s.assertEqual(n(j(home, '.local', 'share', 'cglib-manager')), j('~', '.local', 'share', 'cglib-manager'))
                for other in (home + 'ika', j(os.path.dirname(home), 'Bob', 'data')):
                    s.assertEqual(n(other), other)


class Packages(unittest.TestCase):
    def test_command_for_this_system(s):
        v = 'python%d%d' % sys.version_info[:2]
        for names, line in ((['ubuntu', 'debian'], 'sudo apt install python3-pil python3-numpy'), (['linuxmint', 'ubuntu', 'debian'], 'sudo apt install python3-pil python3-numpy'), (['debian'], 'sudo apt install python3-pil python3-numpy'),
                            (['fedora'], 'sudo dnf install python3-pillow python3-numpy'), (['rocky', 'rhel', 'centos', 'fedora'], 'sudo dnf install python3-pillow python3-numpy'), (['manjaro', 'arch'], 'sudo pacman -S python-pillow python-numpy'),
                            (['opensuse-leap', 'suse', 'opensuse'], f'sudo zypper install {v}-Pillow {v}-numpy'), (['nixos'], '/usr/bin/python3 -m pip install pillow numpy')):
            with mock.patch.object(system, 'linux_names', return_value=names), mock.patch.object(sys, 'platform', 'linux'), mock.patch.object(sys, 'prefix', '/usr'), mock.patch.object(sys, 'executable', '/usr/bin/python3'):
                s.assertEqual(system.install_command(['Pillow', 'NumPy']), line)
        with mock.patch.object(system, 'linux_names', return_value=['ubuntu']), mock.patch.object(sys, 'platform', 'linux'), mock.patch.object(sys, 'prefix', '/home/a/mini conda'), mock.patch.object(sys, 'executable', '/home/a/mini conda/bin/python3'):
            s.assertEqual(system.install_command(['NumPy']), '"/home/a/mini conda/bin/python3" -m pip install numpy')      # another Python than that of the system

    def test_only_what_is_missing(s):
        with mock.patch.object(programs.importlib.util, 'find_spec', lambda m: m != 'numpy'), mock.patch.object(system, 'install_command', ' '.join):
            s.assertEqual(programs.packages(), {'missing': ['NumPy'], 'command': 'NumPy'})
        with mock.patch.object(programs.importlib.util, 'find_spec', lambda m: True):
            s.assertEqual(programs.packages(), {'missing': [], 'command': ''})


class Real(unittest.TestCase):
    def test_window_for_choosing(s):
        """the small program behind it runs, up to the window itself"""
        t = system.TK
        for what in ('askopenfilenames', 'askopenfilename', 'askdirectory'):
            t = t.replace('f.' + what, 'fake_' + what)
        t = t.replace("w,t,d=sys.argv[1:4]", "w,t,d=sys.argv[1:4]\nfake_askopenfilenames=lambda **k:('C:/a b','C:/é')\nfake_askopenfilename=fake_askdirectory=lambda **k:'C:/ü'")
        if not system.has_screen():
            s.skipTest('no screen')
        for what, answer in (('files', 'C:/a b\nC:/é'), ('folder', 'C:/ü'), ('program', 'C:/ü')):
            r = subprocess.run([sys.executable, '-I', '-c', t, what, 'title', ''], capture_output=True)
            if r.returncode == 3:
                s.skipTest('tkinter is not installed')
            s.assertEqual((r.returncode, r.stdout.decode(), r.stderr), (0, answer, b''))

    def test_programs(s):
        for v, f in programs.blenders():
            s.assertTrue(os.path.isfile(f) and v[0] > 1, f)

    def test_data_from_before_the_new_name(s):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(system, 'WINDOWS', True), mock.patch.dict(os.environ, {'LOCALAPPDATA': t}):
            new, old = os.path.join(t, 'cgLibManager'), os.path.join(t, 'LibraryManager')
            s.assertEqual(system.data_home(), new)
            os.mkdir(old)
            s.assertEqual(system.data_home(), new)
            open(os.path.join(old, 'settings.json'), 'w').close()
            s.assertEqual(system.data_home(), old)
            os.mkdir(new)
            s.assertEqual(system.data_home(), new)

    def test_link_that_leads_back(s):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, 'Props', 'Books', 'atlas', 'source'))
            try:
                os.symlink(t, os.path.join(t, 'Props', 'again'), target_is_directory=True)
            except OSError:
                s.skipTest('links are not allowed for this user')
            s.assertEqual(len(list(libraries.assets(t, {'source'}))), 1)


if __name__ == '__main__':
    unittest.main()
