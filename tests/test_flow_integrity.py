"""End-to-end regressions with private temporary homes and an in-memory object store."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

import repository as repo
from tests import test_incremental as fx
from tests.test_incremental import FIRST, SECOND, STANDALONE, FRAMEWORK
from incremental import INDEX
from manager import Manager, Problem, IncompleteInstall, PREFIX, read
from updates import check, apply_report, Preferences


class FlowIntegrity(unittest.TestCase):
    def setUp(self):
        self.t=t=fx.IncrementalInstall()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.m=t.m

    def test_missing_old_archive_stops_removal_or_promotion_before_mutation(self):
        t,m=self.t,self.m
        t.apply(FIRST)
        t.s3.downloads.clear()
        report,_=t.prepare_first_update()
        before=m.state('A')
        old=t.s3.objects.pop(PREFIX+t.rows[FIRST]['key'])
        writes=t.s3.writes.copy()
        with self.assertRaisesRegex(Problem,'回滚'):apply_report(m,report)
        with self.assertRaisesRegex(Problem,'回滚'):t.apply()
        self.assertEqual(m.state('A'),before)
        self.assertEqual(t.s3.writes,writes)
        self.assertTrue(report.ready[0].prepared.path.exists())
        self.assertTrue((t.mods()/FIRST/'Test/Test.dll').is_file())
        t.s3.objects[PREFIX+t.rows[FIRST]['key']]=old
        apply_report(m,report)
        m.rollback('A')
        self.assertEqual(m.current('A')['packages'][FIRST],'1.0')

    def test_startup_checks_directory_and_dll_without_repository_reads(self):
        t,m=self.t,self.m
        t.apply(FIRST)
        m.game.mkdir(exist_ok=True)
        (m.game/'StardewModdingAPI.exe').touch()
        with patch('manager.subprocess.Popen') as proc, patch.object(m.cache,'connect',side_effect=AssertionError):
            m.launch('A',dry=True)
            root=t.mods()/FIRST
            root.rename(t.root/'missing')
            with self.assertRaises(IncompleteInstall):m.launch('A')
            (t.root/'missing').rename(root)
            (root/'Test/Test.dll').rename(t.root/'lost.dll')
            with self.assertRaises(IncompleteInstall):m.launch('A')
            proc.assert_not_called()
        t.apply(FIRST)
        self.assertTrue((t.mods()/FIRST/'Test/Test.dll').is_file())

    def test_unmanaged_data_survives_unrelated_edits_without_extra_executable(self):
        t,m=self.t,self.m
        t.apply(FIRST)
        folder=Path(FIRST)/'Test'
        (t.mods()/folder/'runtime.json').write_text('{"ok":true}')
        (t.mods()/folder/'manual.dll').write_bytes(b'test')
        t.apply(FIRST,SECOND)
        self.assertFalse((t.mods()/folder/'manual.dll').exists())
        self.assertEqual(read(t.mods()/folder/'runtime.json'),{'ok':True})
        t.apply(SECOND)
        archives=list((m.saves.backups/'A'/'mod-data').glob('*.zip'))
        self.assertEqual(len(archives),2)
        names=set()
        for path in archives:
            with zipfile.ZipFile(path) as z:names.update(z.namelist())
        self.assertEqual(names,{FIRST+'/Test/manual.dll',FIRST+'/Test/runtime.json'})

    def test_unknown_legacy_package_requires_a_verified_baseline(self):
        t,m=self.t,self.m
        t.apply(STANDALONE)
        (t.mods()/INDEX).rename(t.root/'saved-index')
        path=Path(STANDALONE)/'Test/Test.dll'
        expected=(t.mods()/path).read_bytes()
        (t.mods()/path).write_bytes(b'!'*len(expected))
        t.s3.downloads.clear()
        t.apply(STANDALONE,FIRST)
        t.downloaded(STANDALONE,FIRST,FRAMEWORK)
        self.assertEqual((t.mods()/path).read_bytes(),expected)
        t.apply(STANDALONE,FIRST,SECOND)
        t.downloaded(SECOND)


    def test_old_client_cannot_install_create_or_export_from_retired_bucket(self):
        t,m=self.t,self.m
        t.apply(FIRST)
        client=Manager(home=m.home,game=m.game,seed=None,saves_root=m.saves.root,log=lambda _:None)
        client.cache.remote=t.s3
        repo.configure(m,repo.Storage('local',str(t.root/'new-folder'),'',''))
        for op in (lambda:client.apply('A',client.lib.plan([FIRST,SECOND],False)),
                   lambda:client.create('B','A'),lambda:client.export([client.lib.items[FIRST]])):
            with self.assertRaisesRegex(Problem,'仓库设置已变化'):op()
        self.assertNotIn(SECOND,m.current('A')['packages'])
        self.assertNotIn('B',m.names())

    def test_repository_switch_preserves_only_installed_metadata_as_missing(self):
        t,m=self.t,self.m
        t.apply(STANDALONE)
        original=m.cache.storage
        repo.configure(m,repo.Storage('s3',original.folder,original.endpoint,'empty-bucket'))
        m.cache.remote=fx.CountingS3()
        repo.refresh(m)
        self.assertFalse(repo.extra_rows(m.home,m.cache.storage))
        self.assertTrue(m.lib.items[STANDALONE]['unavailable'])
        self.assertNotIn(FIRST,m.lib.items)
        m.check_profile('A')
        m.create('B')
        with self.assertRaisesRegex(Problem,'当前仓库缺少'):
            m.apply('B',m.lib.plan([STANDALONE],False))
        repo.configure(m,original)
        self.assertIn(FIRST,m.lib.items)
        self.assertFalse(m.lib.items[STANDALONE].get('unavailable'))

    def test_switch_to_different_custom_base_does_not_replace_active_install(self):
        t,m=self.t,self.m
        t.apply(STANDALONE)
        old=m.current('A')
        folder=t.root/'different'
        folder.mkdir()
        other=t.package(STANDALONE,'3.0')
        (folder/repo.CUSTOM).write_text(json.dumps([other]))
        repo.configure(m,repo.Storage('local',str(folder),'',''))
        self.assertEqual(m.lib.items[STANDALONE]['version'],'3.0')
        with self.assertRaisesRegex(Problem,'原包不同'):m.check_profile('A')
        with self.assertRaisesRegex(Problem,'原包不同'):m.apply('A',m.lib.plan([STANDALONE],False))
        self.assertEqual(m.current('A'),old)

    def test_local_index_update_is_serialized_across_clients(self):
        t,m=self.t,self.m
        directory=t.root/'common'
        repo.configure(m,repo.Storage('local',str(directory),'',''))
        from manager import locked
        with locked(directory):
            with self.assertRaises(Problem):repo.publish_index(m.cache,[t.rows[FIRST]])
        repo.publish_index(m.cache,[t.rows[FIRST]])
        repo.publish_index(m.cache,[t.rows[SECOND]])
        self.assertEqual({str(x['modId']) for x in read(directory/repo.CUSTOM)},{FIRST,SECOND})
