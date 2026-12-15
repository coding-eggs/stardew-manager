from contextlib import redirect_stdout
from hashlib import sha256
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

from manager import Cache, Library, Problem, PREFIX, write
from repository import available_packages, blob_key
from tests.test_repository import FakeS3
import update_sources
import member_sync
import translation_delta

path = Path(__file__).resolve().parents[1] / 'scripts/sync_mods.py'
spec = importlib.util.spec_from_file_location('sync_mods', path)
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / 'data'
        self.cache = Cache(self.home, seed=None)
        self.lib = Library()
        self.payload = b'controlled test content'
        self.entry = dict(self.lib.items['2736'], bytes=len(self.payload),
                          sha256=sha256(self.payload).hexdigest())
        self.output = io.StringIO()
        hide = redirect_stdout(self.output)
        hide.__enter__()
        self.addCleanup(hide.__exit__, None, None, None)
        env = patch.dict(os.environ, NEXUS_API_KEY='not-a-real-key', LOCALAPPDATA=str(self.home.parent/'appdata'))
        env.start()
        self.addCleanup(env.stop)
        block = patch('update_sources._metadata', side_effect=AssertionError('unexpected API request'))
        block.start()
        self.addCleanup(block.stop)

    def run_sync(self, rows, **kw):
        return sync.sync(self.home, self.cache, rows, yes=True, **kw)

    def test_preview_has_no_side_effects(self):
        rows = sync.selection(self.lib, None)
        self.assertEqual(len(rows), 183)
        self.assertEqual(len(sync.selection(self.lib, 'triple')), 23)
        self.assertEqual(self.run_sync(rows, dry_run=True), 0)
        self.assertFalse(self.home.exists())
        log = self.output.getvalue()
        for s in ('Nexus 166', 'GitHub 2', '15 个本地汉化'):
            self.assertIn(s, log)

    def test_private_translations_only_require_verified_bytes(self):
        rows = member_sync.selection(self.lib, 'translations')
        self.assertEqual(len(rows), 15)
        entry = dict(rows[0], bytes=len(self.payload), sha256=sha256(self.payload).hexdigest())
        bundle = self.home.parent / 'private-zh.zip'
        with patch.object(member_sync, 'BUNDLE', bundle), patch.object(member_sync, 'membership') as auth, \
                patch.object(member_sync, 'fetch_upstream') as download:
            self.assertEqual(member_sync.scan(self.cache, rows, standalone=True).missing, rows)
            for data in (b'x' * len(self.payload), self.payload):
                with zipfile.ZipFile(bundle, 'w') as out:
                    out.writestr(entry['sha256'], data)
                batch = member_sync.scan(self.cache, [entry], standalone=True)
                result = member_sync.execute(self.home, self.cache, batch, '')
                self.assertEqual(result.added, int(data == self.payload))
                self.assertEqual(len(result.errors), int(data != self.payload))
            self.assertEqual(member_sync.scan(self.cache, [entry]).existing, 1)
            auth.assert_not_called()
            download.assert_not_called()

    def test_cancel_during_scan_skips_downloads(self):
        stop = threading.Event()
        batch = member_sync.scan(self.cache, self.lib.rows, stop, lambda *args:stop.set())
        self.assertEqual(batch.skipped, len(self.lib.rows))
        self.assertFalse(batch.pending)
        self.assertFalse(self.home.exists())

    def test_merge_after_download_and_retry_with_only_local_inputs(self):
        entry, patch_entry, recipe, original = self.fixture()
        with patch.object(translation_delta, 'rules', return_value={patch_entry['fileId']:recipe}), \
                patch.object(member_sync, 'membership', return_value='test') as auth, \
                patch.object(member_sync, 'fetch_upstream', side_effect=lambda e,p,**kw:p.write_bytes(original)) as fetch:
            rows = [patch_entry, entry]
            batch = member_sync.scan(self.cache, rows)
            result = member_sync.execute(self.home, self.cache, batch, 'test')
            self.assertEqual((result.added,result.generated,result.errors),(2,1,[]))
            self.assertEqual((Path(self.cache.storage.folder)/blob_key(entry)).read_bytes(), original)
            batch = member_sync.scan(self.cache, rows)
            self.assertEqual((batch.existing,batch.pending),(2,[]))
            auth.assert_called_once()
            fetch.assert_called_once()

    def fixture(self):
        name = 'PassableCrops/i18n/zh.json'
        def archive(text):
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w') as z:
                info = zipfile.ZipInfo(name)
                info.create_system = 0
                z.writestr(info, text.encode(), compress_type=8, compresslevel=6)
            return output.getvalue()
        original = archive('{/*comment*/"old": "原译文",}')
        expected = archive('{\n  "old": "原译文",\n  "new": "补译"\n}\n')
        entry = dict(self.lib.by_file[192485],bytes=len(original),sha256=sha256(original).hexdigest())
        patch_entry = dict(self.lib.by_file[-192485],bytes=len(expected),sha256=sha256(expected).hexdigest(),
                           targetSha256=entry['sha256'])
        recipe = dict(inputs={'192485':entry['sha256']},
                      files=[{'from':192485,'path':name,'add':{'new':'补译'}}])
        return entry, patch_entry, recipe, original

    def test_bad_patch_and_missing_inputs_never_written_to_s3(self):
        write(self.home/'repository.json',dict(mode='s3',folder=str(self.home/'store'),
              endpoint='https://s3.example.test',bucket='test-bucket'))
        cache = Cache(self.home,seed=None)
        remote = cache.remote = FakeS3()
        entry, patch_entry, recipe, original = self.fixture()
        with patch.object(translation_delta,'rules',return_value={patch_entry['fileId']:recipe}), \
                patch.object(member_sync,'membership') as auth, patch.object(member_sync,'fetch_upstream') as fetch:
            def attempt(rows):
                return member_sync.execute(self.home,cache,member_sync.scan(cache,rows),'')
            self.assertEqual(len(attempt([patch_entry]).errors),1)
            remote.objects[PREFIX+blob_key(entry)] = (original, {'x-amz-meta-sha256':entry['sha256']})
            recipe['files'][0]['add']['new'] = '错误内容'
            self.assertEqual(len(attempt([entry,patch_entry]).errors),1)
            self.assertFalse(remote.writes)
            recipe['files'][0]['add']['new'] = '补译'
            self.assertEqual(attempt([entry,patch_entry]).generated,1)
            self.assertEqual(attempt([entry,patch_entry]).existing,2)
            self.assertEqual(remote.writes,[PREFIX+blob_key(patch_entry)])
            auth.assert_not_called()
            fetch.assert_not_called()

    def test_opt_out_and_cancellation_between_phases(self):
        rows = member_sync.selection(self.lib, complete=False)
        self.assertEqual(len(rows),168)
        self.assertFalse(any(e['source']=='local' for e in rows))
        entry, patch_entry, recipe, original = self.fixture()
        stop = threading.Event()
        def interrupt(e,p,**kw):
            p.write_bytes(original)
            stop.set()
        with patch.object(translation_delta,'rules',return_value={patch_entry['fileId']:recipe}), \
                patch.object(member_sync,'membership',return_value='test'), \
                patch.object(member_sync,'fetch_upstream',side_effect=interrupt):
            batch=member_sync.scan(self.cache,[entry,patch_entry])
            result=member_sync.execute(self.home,self.cache,batch,'test',stop=stop)
            self.assertEqual((result.added,result.skipped,result.generated),(1,1,0))
            batch=member_sync.scan(self.cache,[entry,patch_entry])
            result=member_sync.execute(self.home,self.cache,batch,'')
            self.assertEqual((result.existing,result.generated),(1,1))

    def test_window_targets_saved_repository_and_clears_input(self):
        from desktop import create_root, Window
        from manager import Manager
        root = create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui = Window(root, Manager(home=self.home, seed=None, game=self.home.parent/'game',
                                  saves_root=self.home.parent/'saves'))
        panel = ui.warehouse()
        folder = panel.folder.get()
        panel.folder.set(str(self.home.parent/'other'))
        self.assertTrue(panel.member_btn.instate(['disabled']))
        panel.folder.set(folder)
        panel.member_btn.invoke()
        dialog = ui.profile_dialog
        self.assertTrue(dialog.key_entry.cget('show'))
        self.assertEqual(len(dialog.rows), 183)
        dialog.scope.current(dialog.keys.index('triple'))
        dialog.preview()
        self.assertEqual(len(dialog.rows), 23)
        dialog.key.set('fake-key')
        dialog.rows = [self.entry]
        with patch.object(member_sync, 'request', return_value={'is_premium':True}) as auth, \
                patch.object(member_sync, 'fetch_upstream', side_effect=lambda e,p,**kw:p.write_bytes(self.payload)):
            dialog.go.invoke()
            self.assertFalse(dialog.key.get())
            self.assertTrue(dialog.stop_btn.instate(['!disabled']))
            limit = time.monotonic() + 8
            while ui.busy and time.monotonic() < limit:
                root.update()
                time.sleep(.01)
            self.assertFalse(ui.busy)
            self.assertEqual(auth.call_args.kwargs['key'], 'fake-key')
            self.assertIn('新增 1', dialog.feedback.cget('text'))
            self.assertTrue(dialog.stop_btn.instate(['disabled']))
            self.assertEqual(available_packages(self.cache,[self.entry]), {'2736'})
            dialog.back_btn.invoke()
            self.assertIsInstance(ui.profile_dialog, type(panel))
            ui.profile_dialog.close()

    def test_premium_only_verified_file_and_reuse(self):
        key = 'not-a-real-key'
        def api(url, headers, limit):
            self.assertEqual(headers['apikey'], key)
            if url == update_sources.VALIDATE:
                return {'is_premium': True}
            self.assertIn('/2736/files/'+str(self.entry['fileId'])+'/download_link.json', url)
            return [{'URI': 'https://cdn.nexusmods.com/file?secret=hidden'}]
        class Response(io.BytesIO):
            pass
        with patch('update_sources._metadata', side_effect=api) as metadata, \
                patch('urllib.request.build_opener') as opener:
            opener.return_value.open.return_value = Response(self.payload)
            for _ in range(2):
                self.assertEqual(self.run_sync([self.entry]), 0)
            self.assertEqual(metadata.call_count, 2)
            opener.return_value.open.assert_called_once()
            self.assertFalse(opener.return_value.open.call_args.args[0].has_header('Apikey'))
        self.assertEqual(available_packages(self.cache,[self.entry]), {'2736'})
        self.assertFalse((self.home/'profiles').exists())
        self.assertNotIn(key, self.output.getvalue())
        self.assertNotIn('hidden', self.output.getvalue())

    def test_nonmember_and_wrong_digest(self):
        with patch.object(member_sync, 'request', return_value={'is_premium': False}), \
                patch.object(member_sync, 'fetch_upstream') as get:
            with self.assertRaisesRegex(Problem, 'Premium'):
                self.run_sync([self.entry])
            get.assert_not_called()
        with patch.object(member_sync, 'membership', return_value='key'), \
                patch.object(member_sync, 'fetch_upstream', side_effect=lambda e,p,**kw:p.write_bytes(b'x'*e['bytes'])):
            self.assertEqual(self.run_sync([self.entry]), 1)
        self.assertFalse((Path(self.cache.storage.folder)/blob_key(self.entry)).exists())

    def test_429_stops_queue_and_error_is_sanitized(self):
        with patch.object(member_sync, 'membership', return_value='key'), \
                patch.object(member_sync, 'fetch_upstream', side_effect=member_sync.RateLimited('限额')) as get:
            self.assertEqual(self.run_sync([self.entry,self.lib.items['541']], jobs=1), 1)
            get.assert_called_once()
        with patch.object(member_sync, 'membership', return_value='key'), \
                patch.object(member_sync, 'fetch_upstream', side_effect=ValueError('signed-secret')):
            self.assertEqual(self.run_sync([self.entry]), 1)
        self.assertNotIn('signed-secret',self.output.getvalue())

    def test_s3_retry_and_idempotent_sync(self):
        write(self.home/'repository.json',dict(mode='s3',folder=str(self.home/'store'),
              endpoint='https://s3.example.test',bucket='test-bucket'))
        self.cache = Cache(self.home, seed=None)
        remote = self.cache.remote = FakeS3()
        def fetch(e, path, **kw):
            if not remote.writes:
                remote.writes.append('retry')
                path.write_bytes(b'partial')
                raise Problem('connection reset')
            self.assertFalse(path.exists())
            path.write_bytes(self.payload)
        with patch.object(member_sync, 'membership', return_value='key') as check, \
                patch.object(member_sync,'fetch_upstream',side_effect=fetch) as get:
            for _ in range(2):
                self.assertEqual(self.run_sync([self.entry]), 0)
            self.assertEqual(get.call_count, 2)
            check.assert_called_once()
        self.assertEqual(remote.writes, ['retry',PREFIX+blob_key(self.entry)])
