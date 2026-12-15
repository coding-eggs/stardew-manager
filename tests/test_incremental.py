"""Incremental deployments using synthetic SMAPI files and an in-memory S3 bucket."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import repository as repo
from manager import Manager, PREFIX, Problem
from tests.test_repository import FakeS3
from updates import Preferences, apply_report, check


FRAMEWORK, FIRST, SECOND, STANDALONE = '890001', '890002', '890003', '890004'


class CountingS3(FakeS3):
    def __init__(self):
        super().__init__()
        self.downloads = []

    def get_object(self, bucket, key):
        if key.startswith(PREFIX + 'archives/'):
            self.downloads.append(key)
        return super().get_object(bucket, key)


class IncrementalInstall(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for guard in (
            patch.dict(os.environ, LIVE_S3='0'),
            patch('s3_credentials.client', side_effect=AssertionError('unexpected S3 connection')),
            patch('update_sources.request', side_effect=AssertionError('unexpected upstream request')),
            patch('compatibility.file_version', side_effect=lambda p: '4.5.2' if 'Modding' in p.name else '1.6.15'),
        ):
            guard.start()
            self.addCleanup(guard.stop)
        self.m = m = Manager(home=self.root/'home', game=self.root/'game', seed=None,
                             saves_root=self.root/'saves', log=lambda _: None)
        repo.configure(m, repo.Storage('s3', str(self.root/'store'), 'https://s3.example.com', 'test-bucket'))
        self.s3 = m.cache.remote = CountingS3()
        self.rows = {key: self.package(key) for key in (FRAMEWORK, FIRST, SECOND, STANDALONE)}
        repo.commit_catalog(m, list(self.rows.values()))
        m.create('A', chinese=False)

    def archive(self, name, files):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            for path, data in files.items():
                z.writestr(path, data)
        payload = buffer.getvalue()
        sha = hashlib.sha256(payload).hexdigest()
        entry = dict(fileName=name+'.zip', bytes=len(payload), sha256=sha)
        entry['key'] = repo.blob_key(entry)
        self.s3.objects[PREFIX+entry['key']] = (payload, {'x-amz-meta-sha256': sha})
        return entry

    def package(self, key, version='1.0'):
        deps = ['Fixture.'+FRAMEWORK] if key in (FIRST, SECOND) else []
        uid = 'Fixture.'+key
        mf = dict(Name=uid, UniqueID=uid, Version=version, EntryDll='Test.dll',
                  Dependencies=[dict(UniqueID=dep) for dep in deps])
        files = {'Test/manifest.json': json.dumps(mf), 'Test/Test.dll': uid+version}
        if key == STANDALONE:
            files['Test/i18n/zh.json'] = '{"title":"original"}'
            files['Test/config.json'] = '{"speed":1,"enabled":true}'
        archive = self.archive(uid, files)
        return repo.check_entry(dict(archive, modId=int(key), fileId=int(key)+100000, name=uid,
                                     version=version, components=[dict(uniqueId=uid, version=version)],
                                     requiredIds=deps))

    def apply(self, *keys, chinese=False):
        self.m.apply('A', self.m.lib.plan(keys, chinese))

    def mods(self):
        return self.m.release('A')/'Mods'

    def downloaded(self, *keys):
        self.assertCountEqual(self.s3.downloads, [PREFIX+self.rows[key]['key'] for key in keys])
        self.s3.downloads.clear()

    def test_add_and_remove_only_transfer_missing_mods_and_dependencies(self):
        self.apply(STANDALONE)
        self.downloaded(STANDALONE)
        cfg = Path(STANDALONE)/'Test/config.json'
        (self.mods()/cfg).write_text('{"enabled":true}')
        self.apply(STANDALONE, FIRST)
        self.downloaded(FRAMEWORK, FIRST)
        self.apply(STANDALONE, FIRST, SECOND)
        self.downloaded(SECOND)
        self.apply(STANDALONE, SECOND)
        self.downloaded()
        self.assertFalse((self.mods()/FIRST).exists())
        self.assertTrue((self.mods()/FRAMEWORK).is_dir())
        self.apply(STANDALONE)
        self.downloaded()
        self.assertFalse((self.mods()/FRAMEWORK).exists())
        self.assertEqual((self.mods()/cfg).read_text(), '{"enabled":true}')
        self.assertEqual(list(self.mods().parent.parent.glob('*/Mods')), [self.mods()])

    def test_rollback_fetches_removed_files_only_then_redo_fetches_nothing(self):
        self.apply(FIRST, SECOND, STANDALONE)
        self.apply(SECOND, STANDALONE)
        self.s3.downloads.clear()
        self.m.rollback('A')
        self.downloaded(FIRST)
        self.assertEqual(set(self.m.current('A')['packages']), {FRAMEWORK, FIRST, SECOND, STANDALONE})
        self.m.rollback('A')
        self.downloaded()
        self.assertFalse((self.mods()/FIRST).exists())

    def test_rollback_ignores_default_formatting_and_only_resets_actual_setting_changes(self):
        self.apply(FIRST, STANDALONE)
        cfg = Path(STANDALONE)/'Test/config.json'
        (self.mods()/cfg).write_text('{ "enabled": true, "speed": 1 }', encoding='utf-8-sig')
        self.apply(FIRST, SECOND, STANDALONE)
        self.s3.downloads.clear()
        self.m.rollback('A')
        self.downloaded()
        (self.mods()/cfg).write_text('{"speed":7}')
        self.apply(FIRST, SECOND, STANDALONE)
        self.downloaded(SECOND)
        self.assertEqual(json.loads((self.mods()/cfg).read_text()), {'speed':7})
        self.m.rollback('A')
        self.downloaded(STANDALONE)
        self.assertEqual(json.loads((self.mods()/cfg).read_text()), {'speed':1,'enabled':True})

    def test_missing_dll_restores_only_its_package_alongside_new_mod(self):
        self.apply(FIRST)
        self.s3.downloads.clear()
        (self.mods()/FRAMEWORK/'Test/Test.dll').rename(self.root/'lost.dll')
        self.apply(FIRST, SECOND)
        self.downloaded(FRAMEWORK, SECOND)
        self.assertTrue((self.mods()/FRAMEWORK/'Test/Test.dll').is_file())

    def test_same_size_dll_tampering_only_refetches_affected_package_with_copy_fallback(self):
        self.apply(FIRST, SECOND, STANDALONE)
        self.s3.downloads.clear()
        damaged = Path(FIRST)/'Test/Test.dll'
        intact = Path(SECOND)/'Test/Test.dll'
        original = (self.mods()/damaged).read_bytes()
        untouched = (self.mods()/intact).read_bytes()
        (self.mods()/damaged).write_bytes(b'!'*len(original))
        with patch('os.link', side_effect=OSError('hard links unavailable')) as link:
            self.apply(FIRST, SECOND)
        self.assertTrue(link.called)
        self.downloaded(FIRST)
        self.assertEqual((self.mods()/damaged).read_bytes(), original)
        self.assertEqual((self.mods()/intact).read_bytes(), untouched)

    def test_clone_reuses_local_bytes_but_never_shares_writable_files(self):
        self.apply(FIRST)
        self.s3.downloads.clear()
        source = self.mods()/FIRST/'Test'
        (source/'config.json').write_text('{"speed":2}')
        self.m.create('B', 'A')
        self.downloaded()
        clone = self.m.release('B')/'Mods'/FIRST/'Test'
        for file in ('config.json', 'Test.dll', 'manifest.json'):
            with self.subTest(file=file):
                original = (source/file).read_bytes()
                self.assertEqual((clone/file).read_bytes(), original)
                self.assertFalse((clone/file).samefile(source/file))
                (clone/file).write_bytes(b'changed in B')
                self.assertEqual((source/file).read_bytes(), original)

    def test_failed_download_or_backup_keeps_active_install_and_config_intact(self):
        self.apply(FIRST, STANDALONE)
        self.s3.downloads.clear()
        live = self.mods()
        (live/FIRST/'Test/config.json').write_text('{"speed":4}')
        before = self.m.state('A')
        def files():
            return {p.relative_to(live): p.read_bytes() for p in live.rglob('*') if p.is_file()}
        expected = files()
        key = PREFIX+self.rows[SECOND]['key']
        original = self.s3.objects[key]
        self.s3.objects[key] = (b'x'*len(original[0]), original[1])
        with self.assertRaises(Problem):
            self.apply(FIRST, SECOND)
        self.downloaded(SECOND)
        self.assertEqual(self.m.state('A'), before)
        self.assertEqual(files(), expected)
        self.s3.objects[key] = original
        with patch.object(self.m.saves, 'before_change', side_effect=Problem('backup failed')):
            with self.assertRaisesRegex(Problem, 'backup failed'):
                self.apply(FIRST, SECOND)
        self.downloaded(SECOND)
        self.assertEqual(self.m.state('A'), before)
        self.assertEqual(files(), expected)
        self.assertEqual(list(live.parent.parent.glob('*/Mods')), [live])

    def prepare_first_update(self):
        new = self.package(FIRST, '2.0')
        new['fileId'] += 10000
        self.s3.objects[PREFIX+'index.json'] = (json.dumps([new]).encode(), {})
        report = check(self.m, ['A'], Preferences(upstream=False))['A']
        self.assertEqual([item.key for item in report.ready], [FIRST])
        self.assertEqual(self.s3.downloads, [PREFIX+new['key']])
        self.s3.downloads.clear()
        return report, new

    def test_prepared_update_is_not_fetched_twice_and_downgrade_fetches_one_package(self):
        self.apply(FIRST, SECOND)
        self.s3.downloads.clear()
        report, new = self.prepare_first_update()
        apply_report(self.m, report)
        self.downloaded()
        self.assertEqual(self.m.current('A')['packages'][FIRST], '2.0')
        self.m.install_version('A', FIRST, '1.0')
        self.downloaded(FIRST)
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')
        self.m.rollback('A')
        self.assertEqual(self.s3.downloads, [PREFIX+new['key']])
        self.assertEqual(self.m.current('A')['packages'][FIRST], '2.0')

    def add_translation(self, key=FIRST):
        base = self.m.lib.items[key]
        patch_id = 9997788
        zh = dict(self.archive('Translation', {'Test/i18n/zh.json': '{"title":"translated"}'}),
                  fileId=patch_id, modId=9997789, group='zh-CN', name='Translation', version='1.0',
                  targetFileId=base['fileId'], target=int(key), requiresModIds=[], versionLabelMatch=True)
        base['translationFileIds'] = [patch_id]
        self.m.lib.by_file[patch_id] = zh
        self.m.lib.rows.append(zh)
        self.rows['zh'] = zh
        return patch_id

    def test_unchanged_merged_translation_survives_unrelated_addition(self):
        patch_id = self.add_translation()
        self.apply(FIRST, chinese=True)
        self.downloaded(FIRST, FRAMEWORK, 'zh')
        self.apply(FIRST, STANDALONE, chinese=True)
        self.downloaded(STANDALONE)
        self.assertEqual(self.m.current('A')['translations'], [patch_id])
        self.assertEqual((self.mods()/FIRST/'Test/i18n/zh.json').read_text(), '{"title":"translated"}')

    def test_reinstall_refetches_only_selected_base_and_even_unchanged_translation(self):
        self.add_translation(STANDALONE)
        self.apply(FIRST, STANDALONE, chinese=True)
        self.m.create('B', 'A')
        self.s3.downloads.clear()
        before = self.m.state('A')['current']
        other = self.m.state('B')
        cfg = Path(STANDALONE)/'Test/config.json'
        (self.mods()/cfg).write_text('{"speed":42}')
        self.m.reinstall('A', [STANDALONE], expected=before)
        self.downloaded(STANDALONE, 'zh')
        self.assertEqual(self.m.state('A')['previous'], before)
        self.assertEqual((self.mods()/cfg).read_text(), '{"speed":42}')
        self.assertEqual(self.m.state('B'), other)
        self.assertEqual((self.m.release('B')/'Mods'/cfg).read_text(), '{"speed":1,"enabled":true}')
        self.assertEqual((self.mods()/STANDALONE/'Test/i18n/zh.json').read_text(), '{"title":"translated"}')
        with self.assertRaises(Problem):
            self.m.reinstall('A', [STANDALONE], expected=before)
        self.downloaded()

    def test_reinstall_selects_repository_default_for_pinned_mod_and_can_rollback(self):
        self.apply(FIRST, SECOND)
        self.s3.downloads.clear()
        report, new = self.prepare_first_update()
        apply_report(self.m, report)
        self.m.install_version('A', FIRST, '1.0')
        self.s3.downloads.clear()
        self.m.reinstall('A', [SECOND])
        self.downloaded(SECOND)
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')
        writes = self.s3.writes.copy()
        self.m.reinstall('A', [FIRST])
        self.assertEqual(self.s3.downloads, [PREFIX+new['key']])
        self.assertEqual(self.m.current('A')['packages'][FIRST], '2.0')
        self.assertEqual(self.s3.writes, writes)
        self.m.rollback('A')
        self.assertEqual(self.m.current('A')['packages'][FIRST], '1.0')

    def test_reinstall_all_cli_rebuilds_dependencies_and_honors_disabled_chinese(self):
        import sdv
        self.add_translation()
        self.apply(FIRST, SECOND)
        self.s3.downloads.clear()
        with patch('sdv.Manager', return_value=self.m), patch('builtins.print'):
            sdv.run(['reinstall', FIRST, SECOND, '-p', 'A'])
            self.downloaded(FIRST, SECOND)
            sdv.run(['reinstall', '--all', '-p', 'A'])
            self.downloaded(FRAMEWORK, FIRST, SECOND)
            for args in ([], [FIRST, '--all']):
                with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
                    sdv.run(['reinstall', *args])
        self.assertEqual(self.m.current('A')['translations'], [])
        self.downloaded()

    def test_reinstall_rejects_uninstalled_or_missing_without_changing_active_release(self):
        self.apply(FIRST)
        state = self.m.state('A')
        self.s3.downloads.clear()
        for keys in ([], [FIRST, STANDALONE]):
            with self.assertRaises(Problem):
                self.m.reinstall('A', keys)
        self.downloaded()
        del self.s3.objects[PREFIX+self.rows[FIRST]['key']]
        with self.assertRaises(Problem):
            self.m.reinstall('A', [FIRST])
        self.assertEqual(self.m.state('A'), state)
        self.assertTrue((self.mods()/FIRST/'Test/Test.dll').exists())

    def test_enabling_then_disabling_additive_translation_fetches_only_the_patch_once(self):
        patch_id = self.add_translation()
        self.apply(FIRST)
        self.s3.downloads.clear()
        self.apply(FIRST, chinese=True)
        self.downloaded('zh')
        self.assertEqual(self.m.current('A')['translations'], [patch_id])
        self.assertTrue((self.mods()/FIRST/'Test/i18n/zh.json').is_file())
        self.apply(FIRST, chinese=False)
        self.downloaded()
        self.assertEqual(self.m.current('A')['translations'], [])
        self.assertFalse((self.mods()/FIRST/'Test/i18n/zh.json').exists())

    def test_base_update_replays_compatible_installed_translation_without_downloading_it(self):
        patch_id = self.add_translation()
        self.apply(FIRST, chinese=True)
        self.s3.downloads.clear()
        report, _ = self.prepare_first_update()
        apply_report(self.m, report)
        self.downloaded()
        current = self.m.current('A')
        self.assertEqual(current['packages'][FIRST], '2.0')
        self.assertEqual(current['translations'], [patch_id])
        self.assertEqual((self.mods()/FIRST/'Test/i18n/zh.json').read_text(), '{"title":"translated"}')

    def test_overwriting_bundled_translation_does_not_modify_live_file_on_failed_backup(self):
        self.add_translation(STANDALONE)
        self.apply(STANDALONE, SECOND)
        self.s3.downloads.clear()
        state = self.m.state('A')
        live_file = self.mods()/STANDALONE/'Test/i18n/zh.json'
        self.assertEqual(live_file.read_text(), '{"title":"original"}')
        with patch.object(self.m.saves, 'before_change', side_effect=Problem('backup failed')):
            with self.assertRaisesRegex(Problem, 'backup failed'):
                self.apply(STANDALONE, SECOND, chinese=True)
        self.downloaded('zh')
        self.assertEqual(self.m.state('A'), state)
        self.assertEqual(live_file.read_text(), '{"title":"original"}')
        self.apply(STANDALONE, SECOND, chinese=True)
        self.downloaded('zh')
        self.assertEqual((self.mods()/STANDALONE/'Test/i18n/zh.json').read_text(), '{"title":"translated"}')


if __name__ == '__main__':
    unittest.main()
