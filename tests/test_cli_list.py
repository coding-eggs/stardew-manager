"""CLI inventory and applied Profile views, without a live repository or game."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from manager import Manager, PREFIX, Problem, write
from repository import Storage, blob_key
from sdv import run
from tests.test_repository import FakeS3


class InventoryS3(FakeS3):
    """Serve metadata from the in-memory S3 fixture, never download archives."""
    def list_objects(self, bucket, prefix, recursive):
        for name, (data, _) in self.objects.items():
            if name.startswith(prefix):
                yield SimpleNamespace(object_name=name, size=len(data))

    def get_object(self, bucket, key):
        if key.startswith(PREFIX + 'archives/'):
            raise AssertionError('Inventory must not download mod files')
        return super().get_object(bucket, key)


class ListCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        with patch.dict(os.environ, LIVE_S3='0'):
            self.m = Manager(home=base/'data', game=base/'game', seed=None,
                             saves_root=base/'saves', log=lambda _: None)
        self.repo = Path(self.m.cache.storage.folder)
        self.lib = self.m.lib
        for guard in (patch('sdv.Manager', return_value=self.m),
                      patch('s3_credentials.client', side_effect=AssertionError('Unexpected network')),
                      patch.object(self.m.cache, 'download', side_effect=AssertionError('Unexpected download'))):
            guard.start()
            self.addCleanup(guard.stop)

    def listing(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            run(['list', *args])
        return output.getvalue()

    def put(self, entry, legacy=False):
        # Inventory checks the object key and length, not contents.
        path = self.repo / (entry['key'] if legacy else blob_key(entry))
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('wb') as stream:
            stream.truncate(entry['bytes'])
        return path

    def row(self, output, name):
        rows = [line for line in output.splitlines() if name in line]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def test_empty_list_does_not_create_profile(self):
        text = self.listing()
        self.assertNotIn('移动加速', text)
        self.assertNotIn('汉化文件 ID', text)
        self.assertRegex(text, '空|暂无|没有|0 个')
        self.assertFalse(self.m.folder.exists())
        self.assertFalse(self.m.settings.exists())

    def test_local_stock_includes_children_but_not_missing_siblings_or_frameworks(self):
        self.put(self.lib.items['3753'], legacy=True)
        self.put(self.lib.items['f136000'])
        self.put(self.lib.items['1915'])
        self.put(self.lib.items['239']).write_bytes(b'wrong size')
        text = self.listing()
        self.assertEqual(text, self.listing('--all'))
        parent = self.row(text, '星露谷物语扩展')
        for field in ('3753', 'Stardew Valley Expanded', self.lib.items['3753']['version'], '未安装'):
            self.assertIn(field, parent)
        self.assertIn('136000', self.row(text, '爷爷的农场'))
        for name in ('边境农场', '内容补丁框架', '地图显示村民'):
            self.assertNotIn(name, text)
        self.assertFalse(self.m.folder.exists())

    def test_s3_with_empty_profile_reads_inventory_and_translation_availability(self):
        self.m.create('默认')
        cache = self.m.cache
        cache.storage = Storage('s3', str(self.repo), 'https://s3.example.test', 'test-bucket')
        remote = cache.remote = InventoryS3()
        speed = self.lib.items['2736']
        for item in (speed, self.lib.items['239']):
            remote.objects[PREFIX + blob_key(item)] = (bytes(item['bytes']), {})
        remote.objects[PREFIX + speed['key']] = (bytes(speed['bytes']), {})
        text = self.listing()
        self.assertIn('未安装', self.row(text, '移动加速'))
        self.assertIn('未入库', self.row(text, '移动加速'))
        self.assertIn('内置', self.row(text, '地图显示村民'))
        self.assertNotIn('星露谷物语扩展', text)
        zh = self.lib.by_file[speed['translationFileIds'][0]]
        remote.objects[PREFIX + blob_key(zh)] = (bytes(zh['bytes']), {})
        self.assertIn('独立', self.row(self.listing(), '移动加速'))
        self.assertFalse(remote.writes)
        self.assertFalse(self.m.current('默认')['packages'])

    def test_status_follows_applied_profile_and_installed_mode_stays_offline(self):
        self.m.create('甲')
        self.m.create('乙')
        saved = self.m.current('乙')
        plan = self.lib.plan(['2736'])
        saved.update(roots=plan.roots, packages={str(e['modId']):e['version'] for e in plan.packages},
                     translations=[e['fileId'] for e in plan.patches])
        write(self.m.release('乙')/'profile.json', saved)
        self.put(self.lib.items['2736'])
        self.put(self.lib.items['239'])
        self.assertIn('未安装', self.row(self.listing(), '移动加速'))
        self.m.use('乙')
        text = self.listing()
        self.assertIn('已安装', self.row(text, '移动加速'))
        self.assertIn('未安装', self.row(text, '地图显示村民'))
        alternate = self.listing('--all', '-p', '甲')
        self.assertIn('未安装', self.row(alternate, '移动加速'))
        self.assertEqual(self.m.default(), '乙')
        self.m.cache.storage = Storage('s3', str(self.repo), 'https://s3.example.test', 'offline')
        with patch.object(self.m.cache, 'connect', side_effect=AssertionError('Unexpected S3 request')):
            installed = self.listing('--installed')
            self.assertIn('移动加速', installed)
            self.assertIn('通用功能前置', installed)
            self.assertIn('107561', installed)
            self.assertNotIn('地图显示村民', installed)
            empty = self.listing('-p', '甲')
            self.assertIn('甲', empty)
            self.assertNotIn('移动加速', empty)
            self.assertNotIn('汉化文件 ID', empty)
            self.assertRegex(empty, '未安装|没有|暂无|尚未|0 个|为空')
        self.assertEqual(self.m.default(), '乙')

    def test_missing_compares_repository_not_profile(self):
        self.put(self.lib.items['239'])
        self.put(self.lib.items['2736']).write_bytes(b'truncated')
        missing = self.listing('--missing')
        self.assertNotIn('地图显示村民', missing)
        self.assertRegex(missing, '2736|移动加速|Movement Speed')
        self.assertFalse(self.m.folder.exists())

    def test_stock_version_matches_repository_default(self):
        speed = self.lib.items['2736']
        pin = dict(version='7.9', sha256='d'*64, bytes=123, fileName='speed.zip',
                   updateSource='S3', updateFileId=123)
        pin['key'] = blob_key(pin)
        self.put(pin)
        write(self.repo/'versions.json',
              dict(format=1, packages={'2736':dict(base=speed['sha256'], versions=[pin])}))
        self.assertIn('7.9', self.row(self.listing(), '移动加速'))

    def test_s3_new_custom_mod_and_versions_are_read_without_refresh_writes(self):
        self.m.create('默认')
        saved = self.m.current('默认')
        saved['packages'] = {'2736':'7.3'}
        write(self.m.release('默认')/'profile.json', saved)
        cache = self.m.cache
        cache.storage = Storage('s3', str(self.repo), 'https://s3.example.test', 'test-bucket')
        remote = cache.remote = InventoryS3()
        custom = dict(modId=987654, fileId=9987654, name='Shared Mod', version='1.0',
                      sha256='a'*64, bytes=10, fileName='shared.zip', requiredIds=[],
                      components=[dict(uniqueId='Example.Shared', version='1.0')])
        newer = dict(version='8.0', sha256='b'*64, bytes=20, fileName='speed.zip',
                     updateSource='S3', updateFileId=999999)
        newer['key'] = blob_key(newer)
        history = dict(format=1, packages={'2736':dict(base=self.lib.items['2736']['sha256'],
                                                      versions=[newer])})
        remote.objects[PREFIX+'custom-index.json'] = (json.dumps([custom]).encode(), {})
        remote.objects[PREFIX+'versions.json'] = (json.dumps(history).encode(), {})
        for entry in (newer,custom):
            remote.objects[PREFIX+blob_key(entry)] = (bytes(entry['bytes']), {})
        with patch('versions._mirror', side_effect=AssertionError('Unexpected metadata write')):
            text = self.listing()
        self.assertIn('未安装', self.row(text, 'Shared Mod'))
        row = self.row(text, '移动加速')
        for field in ('已安装', '8.0', '7.3'):
            self.assertIn(field, row)
        self.assertFalse(remote.writes)

    def test_s3_error_does_not_report_an_empty_inventory(self):
        self.m.cache.storage = Storage('s3', str(self.repo), 'https://s3.example.test', 'test-bucket')
        remote = self.m.cache.remote = InventoryS3()
        with patch.object(remote, 'list_objects', side_effect=OSError('offline')):
            with self.assertRaisesRegex(Problem, 'S3'):
                self.listing()
