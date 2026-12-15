"""The installed GUI and CLI share one profile store; the portable ZIP stays local."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import manager
import game_location
from game_location import drive_roots as real_drive_roots
import sdv
from app_version import VERSION


class GameLocationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.c, self.d, self.e = (self.root / letter for letter in 'CDE')
        self.programs = self.c / 'Program Files (x86)'
        env = patch.dict(os.environ, {'SDV_GAME':'', 'ProgramFiles(x86)':str(self.programs)})
        env.start()
        self.addCleanup(env.stop)
        drives = patch('game_location.drive_roots', return_value=[self.c, self.d, self.e])
        self.drives = drives.start()
        self.addCleanup(drives.stop)

    def library(self, drive, smapi=True):
        path = drive / 'SteamLibrary' / 'steamapps' / 'common' / 'Stardew Valley'
        path.mkdir(parents=True)
        (path / 'Stardew Valley.exe').touch()
        if smapi:
            (path / 'StardewModdingAPI.exe').touch()
        return path

    def manager(self):
        return manager.Manager(home=self.root/'data', seed=None, saves_root=self.root/'saves', log=lambda _: None)

    @unittest.skipUnless(os.name == 'nt', 'Windows drive letters')
    def test_windows_drive_mask_is_read_in_letter_order(self):
        mask = sum(1 << i for i in (25, 4, 2, 0))
        with patch('ctypes.windll.kernel32.GetLogicalDrives', return_value=mask):
            self.assertEqual([root.drive for root in real_drive_roots()], ['A:', 'C:', 'E:', 'Z:'])

    def test_skip_empty_then_stop_at_first_installation(self):
        (self.c / game_location.LIBRARY_GAME).mkdir(parents=True)
        first = self.library(self.d)
        self.library(self.e)
        def drives():
            yield self.c
            yield self.d
            self.fail('Scanned another drive after a match')
        self.drives.return_value = drives()
        m = self.manager()
        self.assertEqual(m.game, first)
        self.assertEqual(m.game_exe(), first / 'StardewModdingAPI.exe')
        self.assertEqual(m.game_exe(vanilla=True), first / 'Stardew Valley.exe')

    def test_unreadable_drive_does_not_block_later_library(self):
        later = self.library(self.e)
        is_file = Path.is_file
        def inaccessible(path):
            if path.is_relative_to(self.c):
                raise PermissionError('offline')
            return is_file(path)
        with patch.object(Path, 'is_file', inaccessible):
            self.assertEqual(game_location.find_game(), later)

    def test_first_game_without_smapi_keeps_its_identity(self):
        first = self.library(self.c, smapi=False)
        self.library(self.d)
        m = self.manager()
        self.assertEqual(m.game_exe(vanilla=True), first / 'Stardew Valley.exe')
        with self.assertRaisesRegex(manager.Problem, '未找到 SMAPI') as exc:
            m.game_exe()
        self.assertIn(str(first), str(exc.exception))

    def test_explicit_override_stops_detection_even_if_offline(self):
        self.library(self.c)
        custom = self.root / 'Custom'
        os.environ['SDV_GAME'] = str(custom)
        self.assertEqual(self.manager().game, custom)
        self.drives.assert_not_called()

    def test_steam_builtin_library_is_fallback_only(self):
        built_in = self.programs / 'Steam' / 'steamapps' / 'common' / 'Stardew Valley'
        built_in.mkdir(parents=True)
        (built_in / 'Stardew Valley.exe').touch()
        self.assertEqual(game_location.find_game(), built_in)
        self.assertEqual(self.library(self.e), game_location.find_game())

    def test_no_game_allows_profiles_and_explains_failed_launch(self):
        m = self.manager()
        self.assertIsNone(m.game)
        m.create('Demo')
        with self.assertRaisesRegex(manager.Problem, '未找到星露谷物语'):
            m.launch('Demo', dry=True)
        with patch('sdv.Manager', return_value=m):
            for args in (['path','--default'], ['launch','--vanilla','--dry-run'], ['list','--default']):
                with self.assertRaisesRegex(manager.Problem, 'SDV_GAME'):
                    sdv.run(args)
            out = io.StringIO()
            with redirect_stdout(out), patch('manager.seven_status', return_value='7-Zip'):
                sdv.run(['doctor'])
            self.assertIn('未自动找到', out.getvalue())


class RuntimePathsTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows extended paths')
    def test_extended_paths_and_revision_validation(self):
        normal = self.root / '中文路径' / '[CP] Mod'
        extended = manager.io_path(normal)
        self.assertEqual(str(extended), '\\\\?\\' + str(normal))
        self.assertEqual(manager.io_path(extended), extended)
        unc = Path(r'\\fileserver\share\Mods')
        self.assertEqual(manager.io_path(unc), Path(r'\\?\UNC\fileserver\share\Mods'))
        for length in (12, 32):
            self.assertTrue(manager.REVISION.fullmatch('a'*length))
        for bad in ('', 'a'*11, 'a'*31, 'x'*12, '../'+'b'*12, 'a'*12+'/Mods'):
            self.assertIsNone(manager.REVISION.fullmatch(bad))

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
