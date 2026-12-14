"""The installed GUI and CLI share one profile store; the portable ZIP stays local."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import manager
import sdv
from app_version import VERSION


class RuntimePathsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = {'LOCALAPPDATA': str(self.root / '用户目录')}
        self.app = self.root / 'Programs' / 'Farm Mods'
        (self.app / 'bin').mkdir(parents=True)
        (self.app / 'farmmods.install').write_text(VERSION)

    def test_installed_cli_and_gui_share_base_and_data(self):
        for name in ('bin/sdv.exe', 'FarmMods.exe'):
            base, home, installed = manager.runtime_paths(self.app / name, self.env)
            self.assertTrue(installed)
            self.assertEqual(base, self.app)
            self.assertEqual(home, self.root / '用户目录' / 'FarmMods')
            self.assertFalse(home.exists())

    def test_portable_app_and_source_do_not_use_user_store(self):
        for name in ('sdv.exe', 'FarmMods.exe'):
            self.assertEqual(manager.runtime_paths(self.root / name, self.env),
                             (self.root, self.root / 'local', False))
        self.assertEqual(manager.runtime_paths(None, self.env),
                         (manager.SRC.parent, manager.SRC.parent / 'local', False))

    def test_explicit_data_root_wins_for_both_editions(self):
        home = self.root / 'custom'
        self.env['SDV_HOME'] = str(home)
        for path in (self.root / 'sdv.exe', self.app / 'bin/sdv.exe', self.app / 'FarmMods.exe'):
            self.assertEqual(manager.runtime_paths(path, self.env)[1], home)


class UtilityCommandsTests(unittest.TestCase):
    def setUp(self):
        guard = patch('sdv.Manager', side_effect=AssertionError('unexpected profile access'))
        guard.start()
        self.addCleanup(guard.stop)

    def test_version(self):
        stream = io.StringIO()
        with redirect_stdout(stream), self.assertRaises(SystemExit) as stop:
            sdv.run(['--version'])
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(stream.getvalue().strip(), 'FarmMods ' + VERSION)

    def test_check_manager_update(self):
        for tag in (None, 'v12.1.0'):
            stream = io.StringIO()
            with patch('app_updates.newer_tag', return_value=tag), redirect_stdout(stream):
                sdv.run(['check-update'])
            self.assertIn('/releases/tag/' + tag if tag else '最新正式版', stream.getvalue())
        with patch('app_updates.newer_tag', side_effect=OSError), self.assertRaises(manager.Problem):
            sdv.run(['check-update'])

    def test_migration_precedes_manager_initialization(self):
        with patch('portable_import.import_portable') as migrate, redirect_stdout(io.StringIO()):
            sdv.run(['migrate-portable', '旧版 路径'])
        migrate.assert_called_once_with(Path('旧版 路径'), manager.HOME)
