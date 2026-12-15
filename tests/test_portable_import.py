import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from manager import Manager, Problem, io_path, locked, read, write
from portable_import import import_portable


class PortableImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / '旧 FarmMods'
        self.local = self.source / 'local'
        self.home = self.root / 'installed'
        self.local.mkdir(parents=True)
        write(self.local / 'selection.json', {'profile': '冬日'})

    def repository(self, path, mode='local'):
        write(self.local / 'repository.json', dict(mode=mode, folder=str(path),
              endpoint='https://storage.example.test', bucket='farm-test', sealed='test-sealed'))

    def test_default_paths_offline_history_bindings_and_repository_are_independent(self):
        repo = self.local / 'repository'
        self.repository(repo)
        old = Manager(home=self.local, game=self.root / 'game', saves_root=self.root / 'saves', seed=None,
                      log=lambda _: None)
        old.create('冬日', offline=True)
        write(self.local / 'paths.json', {'profiles': None})
        write(self.source / 'relationships.json', {'extra': {}})
        write(self.local / 'save-links' / 'slot.json', {'profile': '冬日'})
        write(self.local / 'update-settings.json', {'enabled': False})
        write(repo / 'versions.json', {'format': 1, 'packages': {}})
        write(self.local / 'added-mods.json', [])
        for key in ('backups/farm.zip', 'exports/export.zip', 'repository/archives/mod.zip',
                    'cache/downloads/old.zip', 'build-deps/tool.exe', 'release/FarmMods.exe',
                    'savelink.running'):
            path = self.local / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'original')
        self.home.mkdir()
        import_portable(self.source, self.home)
        new = Manager(home=self.home, game=self.root / 'game', saves_root=self.root / 'saves', seed=None)
        self.assertEqual(new.names(), ['冬日'])
        self.assertEqual(new.state('冬日'), old.state('冬日'))
        self.assertEqual(new.current('冬日'), old.current('冬日'))
        self.assertIsNone(read(self.home / 'paths.json')['profiles'])
        self.assertEqual(new.folder, self.home / 'profiles')
        self.assertEqual(Path(new.cache.storage.folder), self.home / 'repository')
        self.assertEqual(read(self.local / 'repository.json')['folder'], str(repo))
        for key in ('save-links/slot.json', 'update-settings.json', 'repository/versions.json',
                    'backups/farm.zip', 'exports/export.zip', 'added-mods.json'):
            self.assertEqual((self.home / key).read_bytes(), (self.local / key).read_bytes())
        self.assertEqual(read(self.home / 'relationships.json'), {'extra': {}})
        for name in ('cache', 'build-deps', 'release', 'savelink.running', 'manager.lock'):
            self.assertFalse((self.home / name).exists())
        (self.home / 'repository/archives/mod.zip').write_bytes(b'changed')
        self.assertEqual((repo / 'archives/mod.zip').read_bytes(), b'original')

    def test_s3_metadata_retained_without_download_cache_or_network(self):
        self.repository(self.local / 'repository', 's3')
        for directory in ['catalog', 'versions']:
            write(self.local / f'cache/{directory}/scope.json', {'items': []})
        (self.local / 'cache/catalog/old.zip').write_bytes(b'skip')
        import_portable(self.source, self.home)
        settings = read(self.home / 'repository.json')
        self.assertEqual(settings['sealed'], 'test-sealed')
        self.assertEqual(settings['folder'], str(self.home / 'repository'))
        self.assertTrue((self.home / 'cache/versions/scope.json').is_file())
        self.assertTrue((self.home / 'cache/catalog/scope.json').is_file())
        self.assertFalse((self.home / 'cache/catalog/old.zip').exists())
        self.assertFalse((self.local / 'manager.lock').exists())

    def test_internal_custom_locations_are_remapped_and_survive_removal_of_old_install(self):
        profiles = self.local / 'moved' / 'fields'
        repository = self.source / 'mod repo'
        write(self.local / 'paths.json', {'profiles': str(profiles)})
        self.repository(repository)
        write(profiles / '冬日/state.json', {'current': 'rev'})
        (profiles / 'empty').mkdir()
        write(repository / 'custom-index.json', [])
        import_portable(self.source, self.home)
        self.source.rename(self.root / 'old copy')
        new_profiles = Path(read(self.home / 'paths.json')['profiles'])
        new_repository = Path(read(self.home / 'repository.json')['folder'])
        self.assertEqual(new_profiles, self.home / 'moved/fields')
        self.assertTrue((new_profiles / '冬日/state.json').is_file())
        self.assertTrue((new_profiles / 'empty').is_dir())
        self.assertTrue(new_repository.is_relative_to(self.home))
        self.assertTrue((new_repository / 'custom-index.json').is_file())

    def test_empty_scoped_catalog_remains_separate_from_legacy_metadata(self):
        self.repository(self.local / 'repository', 's3')
        (self.local / 'cache/catalog').mkdir(parents=True)
        write(self.local / 'added-mods.json', [])
        import_portable(self.source, self.home)
        self.assertTrue((self.home / 'cache/catalog').is_dir())

    def test_conflicting_custom_paths_or_malformed_selection_are_rejected(self):
        profiles = self.source / 'orchards'
        profiles.mkdir()
        write(self.local / 'paths.json', {'profiles': str(profiles)})
        self.repository(self.local / 'portable-profiles/archive')
        with self.assertRaisesRegex(Problem, '重叠'):
            import_portable(self.source, self.home)
        self.repository(self.local / 'repository')
        write(self.local / 'selection.json', {'profile': 'bad/name'})
        with self.assertRaises(Problem):
            import_portable(self.source, self.home)
        self.assertFalse(self.home.exists())

    def test_external_directories_remain_references(self):
        profiles, repo = self.root / 'outside', self.root / 'warehouse'
        write(profiles / '冬日/state.json', {})
        write(repo / 'custom-index.json', [])
        write(self.local / 'paths.json', {'profiles': str(profiles)})
        self.repository(repo)
        import_portable(self.source, self.home)
        self.assertEqual(read(self.home / 'paths.json')['profiles'], str(profiles))
        self.assertEqual(read(self.home / 'repository.json')['folder'], str(repo))
        self.assertEqual(list(self.home.rglob('state.json')), [])
        self.assertEqual(list(self.home.rglob('custom-index.json')), [])

    def test_rejects_existing_data_overlap_and_bad_source(self):
        write(self.home / 'selection.json', {'profile': '原有'})
        for target in (self.home, self.source, self.root, self.local / 'nested'):
            with self.subTest(target=target), self.assertRaises(Problem):
                import_portable(self.source, target)
        self.assertEqual(read(self.home / 'selection.json'), {'profile': '原有'})
        with self.assertRaises(Problem):
            import_portable(self.local, self.root / 'other')
        write(self.local / 'paths.json', {'profiles': 'relative'})
        with self.assertRaises(Problem):
            import_portable(self.source, self.root / 'other')

    def test_rejects_links_and_busy_source(self):
        folder = self.local / 'profiles' / 'link'
        folder.mkdir(parents=True)
        original = Path.is_symlink
        with patch.object(Path, 'is_symlink', lambda path: path in (folder, io_path(folder)) or original(path)):
            with self.assertRaises(Problem):
                import_portable(self.source, self.home)
        with locked(self.local), self.assertRaises(Problem):
            import_portable(self.source, self.home)
        self.assertFalse(self.home.exists())

    def test_space_copy_and_publish_failures_leave_no_partial_data(self):
        self.home.mkdir()
        original = read(self.local / 'selection.json')
        for failure in (
            patch('portable_import.shutil.disk_usage', return_value=SimpleNamespace(free=0)),
            patch('portable_import.shutil.copy2', side_effect=lambda src, dest: dest.write_bytes(b'bad')),
            patch.object(Path, 'rename', side_effect=PermissionError('busy')),
        ):
            with failure, self.assertRaises(Problem):
                import_portable(self.source, self.home)
            self.assertEqual(read(self.local / 'selection.json'), original)
            self.assertEqual(list(self.home.iterdir()), [])
            self.assertFalse(list(self.root.glob('.farmmods-import-*')))
        import_portable(self.source, self.home)
        self.assertEqual(read(self.home / 'selection.json'), original)

    def test_concurrent_destination_or_source_change_is_never_overwritten(self):
        copy = shutil.copy2
        for target in (self.local, self.home):
            def changed(src, dest):
                copy(src, dest)
                write(target / 'added-mods.json', [])
            with patch('portable_import.shutil.copy2', side_effect=changed), self.assertRaises(Problem):
                import_portable(self.source, self.home)
            self.assertEqual(read(target / 'added-mods.json'), [])
            self.assertFalse((self.home / 'selection.json').exists())


if __name__ == '__main__':
    unittest.main()
