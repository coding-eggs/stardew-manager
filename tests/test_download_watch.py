from hashlib import sha256
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import download_watch as watch
from manager import Problem
from nexus_add import webpage


class ArchiveNameTests(unittest.TestCase):
    def test_modern_nexus_names(self):
        filename = 'Fishing Assistant 3 5815 3.4.1 2026-09-08T16-31Z OtbsrfoL6 (2).rar'
        self.assertTrue(watch.matches_mod_id(filename, 5815))
        self.assertFalse(watch.matches_mod_id(filename, 3))
        self.assertFalse(watch.matches_mod_id(filename, 9))
        filename = 'Distant Lands - Witch Swamp Overhaul 18109 2.3.0 2026-09-23T18-20Z GpzvK76KT.zip'
        self.assertTrue(watch.matches_mod_id(filename, 18109))
        self.assertFalse(watch.matches_mod_id(filename, 8109))
        self.assertFalse(watch.matches_mod_id('Mod 2026-11-15T18-20Z GpzvK76KT.zip', 11))

    def test_legacy_nexus_names(self):
        filename = '-Stardew Valley Expanded--3753-1-15-11-1751325459.zip'
        self.assertTrue(watch.matches_mod_id(filename, 3753))
        self.assertFalse(watch.matches_mod_id(filename, 15))
        self.assertFalse(watch.matches_mod_id('Mod-3753-1.zip.crdownload', 3753))
        self.assertFalse(watch.matches_mod_id('Anything 3753.zip', 3753))


class BrowserDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.url = webpage(42, 123)
        self.file = self.folder / 'Mod-42-1-1.zip'
        self.data = b'example contents'
        self.record = dict(modId=42, fileId=123, fileName=self.file.name,
                           bytes=len(self.data), sha256=sha256(self.data).hexdigest())
        self.clock = self.mock('download_watch.time')
        self.browser = self.mock('download_watch.webbrowser.open')
        self.messages = []
        self.elapsed = 0
        self.clock.monotonic.side_effect = lambda: self.elapsed
        self.clock.sleep.side_effect = self.sleep

    def mock(self, name):
        target = patch(name)
        self.addCleanup(target.stop)
        return target.start()

    def sleep(self, seconds):
        self.elapsed += seconds

    def receive(self, **kwargs):
        return watch.wait_for_download(kwargs.pop('url', self.url),
                                       kwargs.pop('record', self.record),
                                       directory=self.folder, timeout=3,
                                       log=self.messages.append, **kwargs)

    def test_download_after_browser_launch_gets_isolated_copy(self):
        self.file.write_bytes(b'previous download')
        duplicate = self.folder / 'Mod-42-1-1 (1).ZIP'
        self.browser.side_effect = lambda url: duplicate.write_bytes(self.data)
        with self.receive() as package:
            self.browser.assert_called_once_with(self.url)
            self.assertNotEqual(package, duplicate)
            self.assertEqual(package.name, duplicate.name)
            self.assertGreaterEqual(self.elapsed, 1)
            self.assertEqual(package.read_bytes(), self.data)
            duplicate.write_bytes(b'changed after validation')
            self.assertEqual(package.read_bytes(), self.data)
        self.assertFalse(package.exists())
        self.assertEqual(duplicate.read_bytes(), b'changed after validation')
        self.assertEqual(self.file.read_bytes(), b'previous download')

    def test_replacement_in_redirected_downloads_directory(self):
        self.file.write_bytes(b'previous')
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        with patch.object(watch, 'downloads_directory', return_value=self.folder):
            with watch.wait_for_download(self.url, self.record, log=self.messages.append) as p:
                self.assertEqual(p.read_bytes(), self.data)
        self.assertEqual(self.file.read_bytes(), self.data)

    def test_ignore_old_partial_unrelated_nested_and_wrong_mod_id(self):
        self.file.write_bytes(self.data)

        def download(url):
            for name in ('other-421-1.zip', 'other-451-42-1.zip', 'name-42-1.exe',
                         'new-42-1.zip.part', 'new-42-1.part.zip', 'custom.zip'):
                (self.folder / name).write_bytes(self.data)
            nested = self.folder / 'other'
            nested.mkdir()
            (nested / self.file.name).write_bytes(self.data)
            return True

        self.browser.side_effect = download
        with self.assertRaisesRegex(Problem, '超时.*--archive'):
            with self.receive(record=dict(modId=42, fileId=None), url=webpage(42)):
                self.fail('no matching download expected')

    def test_wait_until_companion_partial_file_disappears(self):
        partial = self.folder / (self.file.name + '.part')

        def download(url):
            self.file.write_bytes(self.data)
            partial.write_bytes(b'still downloading')
            return True

        def complete(seconds):
            self.sleep(seconds)
            if self.elapsed == 1.5:
                partial.unlink()

        self.browser.side_effect = download
        self.clock.sleep.side_effect = complete
        with self.receive() as p:
            self.assertFalse(partial.exists())
            self.assertEqual(p.read_bytes(), self.data)

    def test_disappearing_partial_does_not_revive_old_file(self):
        self.file.write_bytes(self.data)
        partial = self.folder / (self.file.name + '.part')
        partial.write_bytes(b'incomplete')
        self.browser.side_effect = lambda url: partial.unlink()
        with self.assertRaisesRegex(Problem, '超时'):
            with self.receive():
                self.fail('unchanged previous download')

    def test_file_replaced_during_copy_is_rechecked(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        copy_data = watch.shutil.copyfileobj

        def replace(src, dst):
            copy_data(src, dst)
            self.file.write_bytes(b'changed after snapshot')

        with patch.object(watch.shutil, 'copyfileobj', replace), self.assertRaises(Problem):
            with self.receive():
                self.fail('source changed')

    def test_unknown_filename_accepts_nexus_name_and_recovers_browser_error(self):
        self.browser.side_effect = watch.webbrowser.Error('no browser')

        def manually_saved(seconds):
            self.sleep(seconds)
            if self.elapsed == 0.5:
                (self.folder / '中文 Mod-42-1-5 (2).7z').write_bytes(self.data)

        self.clock.sleep.side_effect = manually_saved
        with self.receive(record=dict(modId=42, fileId=None), url=webpage(42)) as p:
            self.assertEqual(p.read_bytes(), self.data)
        self.assertTrue(any('手动打开' in line and webpage(42) in line for line in self.messages))

    def test_multiple_matching_downloads_require_explicit_archive(self):
        def download(url):
            self.file.write_bytes(self.data)
            (self.folder / 'Mod-42-1-1 (2).zip').write_bytes(self.data)
            return True

        self.browser.side_effect = download
        with self.assertRaisesRegex(Problem, '多个.*--archive'):
            with self.receive():
                self.fail('ambiguous download')

    def test_wrong_name_or_size_or_hash_is_not_imported(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        for values, error in [({'fileName': 'Other-42-1.zip'}, '超时'),
                              ({'bytes': 100}, '大小'),
                              ({'sha256': '0' * 64}, 'SHA-256')]:
            with self.subTest(values=values), self.assertRaisesRegex(Problem, error):
                self.file.unlink(missing_ok=True)
                with self.receive(record={**self.record, **values}):
                    self.fail('mismatched file')

    def test_invalid_page_is_never_opened(self):
        for url in ('https://example.com/stardewvalley/mods/42', webpage(43),
                    webpage(42, 124), 'nxm://stardewvalley/mods/42/files/123'):
            with self.subTest(url=url), self.assertRaises(Problem):
                with self.receive(url=url):
                    self.fail('invalid page')
        self.browser.assert_not_called()

    def test_only_canonical_page_is_printed_or_opened(self):
        self.browser.return_value = False
        with self.assertRaisesRegex(Problem, '超时'):
            with self.receive(url=self.url + '&key=secret'):
                self.fail('no download expected')
        self.browser.assert_called_once_with(self.url)
        self.assertNotIn('secret', ''.join(self.messages))
        self.assertIn(self.url, ''.join(self.messages))

    def test_receiver_failure_does_not_hide_downstream_exception(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        with self.assertRaisesRegex(OSError, 'example error'):
            with self.receive() as package:
                raise OSError('example error')
        self.assertFalse(package.exists())
        self.assertEqual(self.file.read_bytes(), self.data)

    def test_reparse_point_is_never_imported(self):
        # Simulate a Windows link even on machines without symlink privileges.
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        lstat = Path.lstat

        def linked(path):
            info = lstat(path)
            if path == self.file:
                return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
            return info

        with patch.object(Path, 'lstat', linked), self.assertRaisesRegex(Problem, '超时'):
            with self.receive():
                self.fail('link must not be followed')

    def test_bad_downloads_folder_does_not_open_browser(self):
        self.folder = self.folder / 'missing'
        with self.assertRaisesRegex(Problem, '下载目录'):
            with self.receive():
                self.fail('missing download directory')
        self.browser.assert_not_called()


if __name__ == '__main__':
    unittest.main()
