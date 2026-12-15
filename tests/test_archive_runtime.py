"""The Windows runtime must also work on a machine with no installed archiver."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import archive_runtime
import manager
from translation_delta import language


class ArchiveRuntimeTests(unittest.TestCase):
    def test_pinned_binaries_and_distribution_files(self):
        archive_runtime.verify(manager.APP / '7zip', distribution=True)

    @unittest.skipUnless(os.name == 'nt', 'Windows x64 runtime')
    def test_bundled_decoder_without_system_tools(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'PATH':'', 'ProgramFiles':tmp}):
            base = Path(tmp) / '独立 工具'
            target = base / '7zip'
            target.mkdir(parents=True)
            for name in archive_runtime.BINARIES:
                shutil.copyfile(manager.APP / '7zip' / name, target / name)
            with patch.object(manager, 'APP', base), patch('shutil.which', side_effect=AssertionError):
                self.assertIn('RAR5', manager.seven_status())
                src = base / '示例 中文.json'
                src.write_bytes('{"key":"汉化"}'.encode())
                archive = base / '模组 归档.7z'
                manager.seven(['a','-t7z',str(archive),str(src)])
                out = base / 'result'
                manager.unpack(archive, out)
                self.assertEqual((out / src.name).read_bytes(), src.read_bytes())
                self.assertEqual(language(archive,src.name), {'key':'汉化'})

    @unittest.skipUnless(os.name == 'nt', 'Windows x64 runtime')
    def test_damaged_components_do_not_fall_back_to_path(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(manager, 'APP', Path(tmp)), \
                patch('subprocess.run') as run:
            with self.assertRaisesRegex(manager.Problem, '组件缺失'):
                manager.seven_status()
            folder = Path(tmp) / '7zip'
            folder.mkdir()
            (folder / '7z.exe').write_bytes(b'broken')
            with self.assertRaisesRegex(manager.Problem, '校验失败'):
                manager.seven_status()
            run.assert_not_called()
