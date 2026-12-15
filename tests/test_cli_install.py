"""Exercise the full install command against disposable Profiles and browser/S3 fixtures."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from manager import Manager, PREFIX, Problem, locked, write
from nexus_add import webpage
import repository
import sdv
from tests.test_repository import FakeS3
from update_sources import PermissionDenied


MID = 8765432
FID = 7654321
KEY = str(MID)
FILENAME = f'Fresh-{MID}-1-2.zip'


def archive(mid=MID, uid='Example.Fresh', deps=(), minimum=None):
    payload = BytesIO()
    manifest = dict(Name='Fresh', UniqueID=uid, Version='1.2', UpdateKeys=['Nexus:' + str(mid)],
                    Dependencies=[dict(UniqueID=dep) for dep in deps], MinimumApiVersion=minimum)
    with ZipFile(payload, 'w') as z:
        z.writestr('Fresh/manifest.json', json.dumps(manifest))
        z.writestr('Fresh/i18n/zh.json', '{}')
    return payload.getvalue()


class InstallCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root/'downloads'
        self.folder.mkdir()
        self.file = self.folder/FILENAME
        env = patch.dict(os.environ, LIVE_S3='0', NEXUS_API_KEY='', SDV_CREDENTIALS=str(self.root/'no-key'),
                         LOCALAPPDATA=str(self.root/'appdata'))
        env.start()
        self.addCleanup(env.stop)
        self.m = self.manager('a')
        self.m.create('A')
        self.m.create('B')
        self.before = self.m.state('A')
        self.mock('sdv.Manager', return_value=self.m)
        self.mock('compatibility.file_version', side_effect=lambda p: '4.5.2' if 'Modding' in p.name else '1.6.15')
        self.mock('download_watch.downloads_directory', return_value=self.folder)
        self.mock('s3_credentials.client', side_effect=AssertionError('unexpected S3 connection'))
        self.mock('update_sources._metadata', side_effect=AssertionError('unexpected API call'))
        self.fetch = self.mock('update_sources.fetch_upstream', side_effect=AssertionError('unexpected download'))
        self.browser = self.mock('download_watch.webbrowser.open', side_effect=AssertionError('unexpected browser'))
        clock = self.mock('download_watch.time')
        clock.monotonic.side_effect = (n/10 for n in range(100))
        self.data = archive()

    def manager(self, name):
        return Manager(home=self.root/name, game=self.root/'game', saves_root=self.root/'saves',
                       seed=None, log=lambda _: None)

    def mock(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def cli(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            sdv.run(['install', *args])
        return output.getvalue()

    def metadata(self, *others):
        os.environ['NEXUS_API_KEY'] = 'fixture'
        row = dict(file_id=FID, name='Fresh main', file_name=FILENAME, version='1.2', category_name='MAIN',
                   size_in_bytes=len(self.data), is_primary=True)
        return self.mock('nexus_add.metadata', side_effect=[dict(name='Fresh'),
                        dict(files=[row, *(dict(row, **other) for other in others)])])

    def test_free_confirm_on_file_page_then_reuse_for_another_profile(self):
        self.metadata(dict(file_id=FID+1, category_name='OPTIONAL', is_primary=False))
        self.fetch.side_effect = PermissionDenied('no automatic download')
        def save(url):
            # A download prompt must never leave a manager lock held.
            with locked(self.m.home):
                return self.file.write_bytes(self.data)
        self.browser.side_effect = save
        self.cli(KEY, '-p', 'B', '--downloads', str(self.folder))
        self.browser.assert_called_once_with(webpage(MID, FID))
        self.assertEqual(self.file.read_bytes(), self.data)
        self.assertEqual(self.m.default(), 'A')
        self.assertEqual(self.m.state('A'), self.before)
        self.assertEqual(self.m.current('B')['packages'], {KEY: '1.2'})
        self.assertTrue(self.m.cache.local_archive(self.m.lib.items[KEY]))
        self.cli(webpage(MID, FID))
        self.assertTrue((self.m.release('A')/'Mods'/KEY/'Fresh'/'manifest.json').exists())
        revision = self.m.state('A')
        self.cli(KEY)
        self.assertEqual(self.m.state('A'), revision)
        self.assertEqual(self.browser.call_count, 1)
        self.assertEqual(self.fetch.call_count, 1)

    def test_no_api_key_web_url_with_new_style_filename(self):
        path = self.folder/f'Fresh {KEY} 1.2 2026-10-11T12-36Z xyz.zip'
        self.browser.side_effect = lambda url: path.write_bytes(self.data)
        self.cli(f'https://nexusmods.com/games/stardewvalley/mods/{MID}/?tab=files&ref=abc')
        self.browser.assert_called_once_with(webpage(MID))
        self.assertEqual(self.m.current('A')['roots'], [KEY])
        self.assertIsNone(self.m.lib.items[KEY]['fileId'])

    def test_no_key_file_page_is_a_hint_not_a_verified_file_id(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        self.cli(webpage(MID, FID))
        self.browser.assert_called_once_with(webpage(MID, FID))
        self.assertIsNone(self.m.lib.items[KEY]['fileId'])
        self.cli(KEY, '-p', 'B')
        self.assertEqual(self.browser.call_count, 1)

    def test_invalid_api_key_still_allows_official_page(self):
        os.environ['NEXUS_API_KEY'] = 'fixture'
        self.mock('nexus_add.metadata', side_effect=PermissionDenied('expired key'))
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        self.cli(KEY)
        self.browser.assert_called_once_with(webpage(MID))
        self.assertEqual(self.m.current('A')['roots'], [KEY])

    def test_premium_download_does_not_open_browser(self):
        self.metadata()
        self.fetch.side_effect = lambda e, p, auth: p.write_bytes(self.data)
        self.cli(KEY, '--file-id', str(FID))
        self.assertEqual(self.fetch.call_args.args[0]['updateFileId'], FID)
        self.assertEqual(self.m.current('A')['roots'], [KEY])
        self.browser.assert_not_called()

    def test_ambiguous_main_files_stop_before_download(self):
        self.metadata(dict(file_id=FID+1, file_name='Another.zip'))
        with self.assertRaisesRegex(Problem, '--file-id'):
            self.cli(KEY)
        self.assertEqual(self.before, self.m.state('A'))
        self.assertNotIn(KEY, self.m.lib.items)

    def test_no_key_supplied_archive_works_offline(self):
        self.file.write_bytes(self.data)
        self.cli(KEY, '--archive', str(self.file), '--offline')
        self.assertEqual(self.m.current('A')['roots'], [KEY])
        self.assertEqual(len(list((self.m.home/'repository').rglob('*.zip'))), 1)

    def game_folder(self):
        folder = self.m.game / 'Mods' / 'Manual'
        folder.mkdir(parents=True)
        (self.m.game / 'StardewModdingAPI.exe').touch()
        (self.m.game / 'Stardew Valley.exe').touch()
        write(folder / 'manifest.json', dict(UniqueID='Someone.Manual', Name='Manual', Version='1.0'))
        (folder / 'config.json').write_bytes(b'keep')
        return folder

    def test_direct_install_keeps_external_dependency_and_never_uses_profile(self):
        manual = self.game_folder()
        self.file.write_bytes(archive(deps=['Someone.Manual']))
        self.mock('manager.Manager.state', side_effect=AssertionError('profile lookup'))
        self.cli(KEY, '--default', '--archive', str(self.file), '--offline')
        self.assertIn('未覆盖', self.cli(KEY, '--default', '--offline'))
        self.assertEqual((manual/'config.json').read_bytes(), b'keep')
        self.assertEqual(len(list(manual.parent.rglob('manifest.json'))), 2)
        self.assertFalse(list(manual.parent.rglob('*SaveLink*')))
        out = StringIO()
        with redirect_stdout(out):
            sdv.run(['list','--default'])
            sdv.run(['path','--default'])
            sdv.run(['plan',KEY,'--default','--offline'])
        self.assertIn(str(manual.parent),out.getvalue())
        self.assertIn('Someone.Manual',out.getvalue())
        self.assertIn('新增 0',out.getvalue())

    def test_direct_browser_install_and_changed_directory(self):
        manual = self.game_folder()
        def download(url):
            self.file.write_bytes(self.data)
            write(manual/'manifest.json', dict(UniqueID='Someone.New', Version='2.0'))
            return True
        self.browser.side_effect = download
        with self.assertRaisesRegex(Problem,'目录已经变化'):
            self.cli(KEY,'--default')
        self.assertEqual(list(manual.parent.iterdir()), [manual])
        self.file.unlink()
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        self.cli(webpage(MID),'--default')
        self.assertEqual(len(list(manual.parent.rglob('manifest.json'))), 2)
        self.assertEqual(self.m.state('A'), self.before)

    def test_direct_incompatible_never_publishes(self):
        manual = self.game_folder()
        self.file.write_bytes(archive(minimum='99.0'))
        with self.assertRaisesRegex(Problem,'99.0'):
            self.cli(KEY, '--default', '--archive', str(self.file), '--offline')
        self.assertEqual(list(manual.parent.iterdir()), [manual])
        self.assertFalse(list(self.m.game.glob('.farmmods-*')))

    def test_direct_launch_has_no_redirect_or_profile(self):
        self.game_folder()
        process = self.mock('game_directory.subprocess.Popen')
        self.mock('manager.Manager.state', side_effect=AssertionError('profile lookup'))
        with patch.dict(os.environ, FARMMODS_HOME='bad', FARMMODS_PROFILES='bad', SMAPI_MODS_PATH='bad'):
            for flag, exe in [('--default','StardewModdingAPI.exe'),('--vanilla','Stardew Valley.exe')]:
                process.reset_mock()
                sdv.run(['launch', flag, '--dry-run'])
                process.assert_not_called()
                sdv.run(['launch', flag])
                args, kwargs = process.call_args
                self.assertEqual(args, ([str(self.m.game / exe)],))
                self.assertEqual(kwargs['cwd'], self.m.game)
                self.assertFalse({'FARMMODS_HOME','FARMMODS_PROFILES','SMAPI_MODS_PATH'} & kwargs['env'].keys())

    def test_direct_flags_reject_profile_combinations(self):
        from contextlib import redirect_stderr
        for raw in ['launch --default --vanilla','install --default -p A 541','remove 541 --default',
                    'install 541 --vanilla','list --default -p A','launch --vanilla --allow-missing']:
            with self.subTest(raw=raw), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                sdv.run(raw.split())

    def test_wrong_mod_rejected_before_publishing(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(archive(mid=MID+1))
        with self.assertRaisesRegex(Problem, '编号'):
            self.cli(webpage(MID, FID))
        self.assertFalse((self.m.home/'repository').exists())
        self.assertEqual(self.m.state('A'), self.before)

    def test_missing_dependency_retains_archive_and_original_profile(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(archive(deps=['Example.Other']))
        with self.assertRaisesRegex(Problem, 'Example.Other'):
            self.cli(KEY)
        self.assertEqual(self.m.state('A'), self.before)
        self.assertTrue(self.m.cache.local_archive(self.m.lib.items[KEY]))
        other = self.folder/f'Other-{MID+1}-1-2.zip'
        self.browser.side_effect = lambda url: other.write_bytes(archive(MID+1, 'Example.Other'))
        self.cli(KEY, str(MID+1))
        self.assertEqual(self.browser.call_count, 2)
        self.assertEqual(set(self.m.current('A')['packages']), {KEY, str(MID+1)})

    def test_incompatible_does_not_replace_live_mods(self):
        self.browser.side_effect = lambda url: self.file.write_bytes(archive(minimum='99.9'))
        with self.assertRaisesRegex(Problem, 'SMAPI'):
            self.cli(KEY)
        self.assertEqual(self.m.state('A'), self.before)
        self.assertTrue((self.m.release('A')/'Mods').is_dir())

    def test_profile_changed_during_download(self):
        def switch(url):
            write(self.m.profile('A')/'state.json', dict(current='e'*32))
            return self.file.write_bytes(self.data)
        self.browser.side_effect = switch
        with self.assertRaisesRegex(Problem, '配置已经变化'):
            self.cli(KEY)
        self.assertEqual(self.m.state('A')['current'], 'e'*32)
        self.assertNotIn(KEY, self.m.lib.items)

    def test_storage_changed_during_download(self):
        other = self.manager('a')
        def switch(url):
            repository.configure(other, repository.Storage('local', str(self.root/'new'), '', ''))
            return self.file.write_bytes(self.data)
        self.browser.side_effect = switch
        with self.assertRaisesRegex(Problem, '仓库设置已变化'):
            self.cli(KEY)
        self.assertNotIn(KEY, self.m.lib.items)
        self.assertEqual(self.m.state('A'), self.before)

    def test_invalid_input_offline_and_timeout(self):
        for args in [('https://evil.example/mods/10',), ('badalias',), ('2400',),
                     (KEY, '--offline'), ('541', '--offline'), (KEY, '--timeout', '0'),
                     (KEY, '541', '--file-id', str(FID)), (webpage(MID, FID), '--file-id', '88')]:
            with self.subTest(args=args), self.assertRaises(Problem):
                self.cli(*args)
        self.browser.assert_not_called()
        self.file.write_bytes(self.data)
        self.browser.side_effect = lambda url: True
        with self.assertRaisesRegex(Problem, '超时'):
            self.cli(KEY, '--timeout', '1')
        self.assertEqual(self.m.state('A'), self.before)

    def curated(self, key):
        e = self.m.lib.items[key]
        data = archive(e['modId'], e['components'][0]['uniqueId'])
        e.update(sha256=sha256(data).hexdigest(), bytes=len(data))
        return e, data

    def test_collect_multiple_missing_curated_archives_once(self):
        files = {}
        for key in ('541', '1915'):
            e, data = self.curated(key)
            files[webpage(e['modId'], e['fileId'])] = (self.folder/e['fileName'], data)
        def save(url):
            path, payload = files[url]
            with locked(self.m.home):
                return path.write_bytes(payload)
        self.browser.side_effect = save
        self.cli('cp', '541')
        self.assertEqual(self.browser.call_count, 2)
        self.assertEqual(len(list((self.m.home/'repository').rglob('*.zip'))), 2)
        self.cli('541', '1915', '-p', 'B', '--offline')
        self.assertEqual(self.browser.call_count, 2)
        self.assertEqual(set(self.m.current('B')['packages']), {'541', '1915'})

    def test_curated_wrong_hash_stops_before_publish(self):
        e, data = self.curated('541')
        self.browser.side_effect = lambda url: (self.folder/e['fileName']).write_bytes(bytes(len(data)))
        with self.assertRaisesRegex(Problem, 'SHA-256'):
            self.cli(webpage(541))
        self.assertFalse((self.m.home/'repository').exists())
        self.assertEqual(self.m.state('A'), self.before)

    def test_file_id_checked_against_published_default_and_profile_pin(self):
        e, data = self.curated('541')
        self.file.write_bytes(data)
        self.cli('541', '--archive', str(self.file), '--offline')
        repo = Path(self.m.cache.storage.folder)
        payload = data + b'new'
        pin = dict(version='2.0', sha256=sha256(payload).hexdigest(), bytes=len(payload),
                   fileName='Lookup-541-2.zip', updateSource='S3', updateFileId=FID)
        pin['key'] = repository.blob_key(pin)
        (repo/pin['key']).write_bytes(payload)
        write(repo/'versions.json', dict(format=1, packages={'541': dict(base=e['sha256'], versions=[pin])}))
        self.cli(webpage(541, FID), '-p', 'B')
        self.assertEqual(self.m.current('B')['hashes']['541'], pin['sha256'])
        with self.assertRaisesRegex(Problem, '历史版本'):
            self.cli(webpage(541, FID))
        self.assertEqual(self.m.current('A')['hashes']['541'], e['sha256'])

    def test_interrupt_during_extract_discards_stage(self):
        e, data = self.curated('541')
        self.file.write_bytes(data)
        releases = self.m.release('A').parent
        saved = set(releases.iterdir())
        with patch('manager.unpack', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.cli('541', '--archive', str(self.file))
        self.assertEqual(set(releases.iterdir()), saved)
        self.assertEqual(self.m.state('A'), self.before)

    def s3(self, m, client):
        storage = repository.Storage('s3', str(m.home/'repository'), 'https://s3.example.com', 'test-bucket')
        repository.configure(m, storage)
        m.cache.remote = client

    def test_manual_download_publishes_to_s3_then_another_client_reuses(self):
        remote = FakeS3()
        self.s3(self.m, remote)
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        self.cli(webpage(MID, FID))
        e = self.m.lib.items[KEY]
        self.assertEqual(remote.writes, [PREFIX+repository.blob_key(e), PREFIX+repository.CUSTOM])
        second = self.manager('second')
        self.s3(second, remote)
        with patch('sdv.Manager', return_value=second):
            self.cli(KEY)
        self.assertEqual(second.current('默认')['packages'], {KEY: '1.2'})
        self.assertEqual(len(remote.writes), 2)
        self.browser.assert_called_once()

    def test_s3_error_is_not_an_invitation_to_download(self):
        remote = FakeS3()
        self.s3(self.m, remote)
        with patch.object(remote, 'get_object', side_effect=OSError('unavailable')), self.assertRaises(Problem):
            self.cli(KEY)
        self.browser.assert_not_called()
        self.assertEqual(remote.writes, [])

    def test_s3_catalog_hit_but_missing_archive_is_backfilled(self):
        remote = FakeS3()
        self.s3(self.m, remote)
        e, data = self.curated('541')
        self.browser.side_effect = lambda url: (self.folder/e['fileName']).write_bytes(data)
        self.cli('541')
        self.assertEqual(remote.writes, [PREFIX + repository.blob_key(e)])
        self.cli(webpage(541), '-p', 'B')
        self.browser.assert_called_once_with(webpage(541, e['fileId']))
        self.assertEqual(self.m.current('B')['roots'], ['541'])

    def test_failed_s3_publication_never_activates_profile(self):
        remote = FakeS3()
        self.s3(self.m, remote)
        remote.block = True
        self.browser.side_effect = lambda url: self.file.write_bytes(self.data)
        with self.assertRaisesRegex(Problem, 'S3'):
            self.cli(KEY)
        self.assertEqual(self.m.state('A'), self.before)
        self.assertNotIn(KEY, self.m.lib.items)
        self.assertEqual(remote.writes, [])


if __name__ == '__main__':
    unittest.main()
