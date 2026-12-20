"""Offline update verification. All new archives, settings and profiles are temporary."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
import json
import unittest
import zipfile
import time

from manager import Manager,Problem,digest,token,PREFIX
import repository as repo
from versions import INDEX,load_history
from compatibility import Runtime,version
from updates import Preferences,inspect_profile,apply_report,check
from update_window import UpdateChecks
from update_sources import Sources,nexus_candidate,github_candidate,allowed
from desktop import Window,create_root


class Versions(unittest.TestCase):
    def test_scheduled_checks_defer_when_busy_and_can_be_disabled(self):
        ui=Mock(busy=False)
        with TemporaryDirectory() as d:
            ui.m.home=Path(d)
            c=UpdateChecks(ui,automatic=True)
            ui.root.after.assert_called_with(2500,c.tick)
            c.start=Mock()
            ui.busy=True
            c.tick()
            ui.root.after.assert_called_with(60000,c.tick)
            c.start.assert_not_called()
            ui.busy=False
            c.tick()
            c.start.assert_called_once_with()
            c.schedule()
            ui.root.after.assert_called_with(12*3600000,c.tick)
            c.options=Preferences(startup=False,hours=0)
            c.schedule(True)
            self.assertIsNone(c.timer)

    def test_stable_versions_only(self):
        self.assertEqual(version('v1.3'),version('1.3.0'))
        self.assertGreater(version('1.10'),version('1.9.12'))
        self.assertIsNone(version('1.12-alpha'))
        self.assertIsNone(version('beta'))

    def test_successor_chooses_specific_map_branch(self):
        old=dict(version='1.0',fileId=5,group='optional',name='Map')
        def file(i,name):
            return dict(file_id=i,category_name='OPTIONAL',version='2.0',file_name='Map.zip',
                        size_in_bytes=5,name=name)
        data=dict(files=[file(7,'Renamed'),file(8,'Another map')],
                  file_updates=[dict(old_file_id=6,new_file_id=7),dict(old_file_id=5,new_file_id=6)])
        self.assertEqual(nexus_candidate(old,data)['updateFileId'],7)
        data['file_updates']=[]
        self.assertIsNone(nexus_candidate(old,data))
        data['files'][0]['name']='Map beta'
        self.assertIsNone(nexus_candidate(old,data))

    def test_github_and_redirect_restrictions(self):
        old={'version':'1.2.3'}
        data=dict(tag_name='v1.3.0',assets=[dict(name='release.zip',size=123,id=45,browser_download_url='https://github.com/project/file')])
        self.assertEqual(github_candidate(old,data)['updateSource'],'GitHub')
        data['prerelease']=True
        self.assertIsNone(github_candidate(old,data))
        for url in ['http://github.com/x','https://github.com.other.site/a','https://github.com@evil.invalid/z']:
            with self.assertRaises(Problem):allowed(url,('github.com',))

    def test_api_game_dependency_and_blacklist(self):
        with TemporaryDirectory() as d:rt=Runtime(Path(d))
        rt.game='1.6.15'
        rt.api='4.5.2'
        mods={'base':{'version':'2.0'},'child':{'minimumapiversion':'4.5.0','minimumgameversion':'1.6.14',
              'contentpackfor':{'UniqueID':'Base','MinimumVersion':'1.9'}}}
        rt.check(mods)
        mods['child']['dependencies']=[{'UniqueID':'Absent','IsRequired':False}]
        rt.check(mods)
        for field,value in [('minimumgameversion','1.6.16'),('minimumapiversion','4.5.3'),
                            ('dependencies',[{'UniqueID':'Absent'}]),('contentpackfor',{'UniqueID':'base','MinimumVersion':'2.1'})]:
            with self.subTest(field=field),patch.dict(mods['child'],{field:value}),self.assertRaises(Problem):rt.check(mods)
        rt.metadata={'base':{'~2.0 | Status':'AssumeBroken'}}
        with self.assertRaises(Problem):rt.check(mods)
        rt.metadata={}
        rt.blocked={'child'}
        with self.assertRaises(Problem):rt.check(mods)


class Updating(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.home=self.base/'local'
        self.m=m=Manager(home=self.home,game=self.base/'game',saves_root=self.base/'Saves',log=lambda _:None)
        mock=patch('compatibility.file_version',side_effect=lambda p:'4.5.2' if 'Modding' in p.name else '1.6.15')
        mock.start()
        self.addCleanup(mock.stop)
        m.create('一个')
        m.apply('一个',m.lib.plan(['speed'],False),offline=True)
        self.old=m.release('一个')
        (self.old/'Mods/2736/MovementSpeed/config.json').write_text('{"Speed":4}')
        self.archive=self.base/'update.zip'
        self.make_package()

    def make_package(self,uid='bcmpinc.MovementSpeed',api='4.1',minimum='7.2',ver='7.10'):
        metadata=dict(UniqueID=uid,Version=ver,MinimumApiVersion=api,
                      EntryDll='MovementSpeed.dll',Dependencies=[dict(UniqueID='bcmpinc.StardewHack',MinimumVersion=minimum)])
        with zipfile.ZipFile(self.archive,'w') as z:
            z.writestr('MovementSpeed/manifest.json',json.dumps(metadata))
            z.writestr('MovementSpeed/MovementSpeed.dll',b'test-only')
        old=self.m.lib.items['2736']
        self.new={**old,'version':ver,'bytes':self.archive.stat().st_size,'sha256':digest(self.archive),
                  'fileName':self.archive.name,'fileId':999999,'key':'archives/2736/999999/'+ver+'/update.zip'}

    def scan(self,prepare=True,online=False,name='一个'):
        def download(key,dest,size):
            if key=='index.json':dest.write_text(json.dumps([self.new]))
            else:
                self.assertEqual(key,self.new['key'])
                dest.write_bytes(self.archive.read_bytes())
        with patch.object(self.m.cache,'download',side_effect=download):
            return inspect_profile(self.m,name,Sources(self.m.cache,online),prepare)

    def add_dependency(self,fake):
        e=self.m.lib.items['3213']
        fake.objects[PREFIX+repo.blob_key(e)]=((self.m.cache.seed/e['key']).read_bytes(),{'x-amz-meta-sha256':e['sha256']})

    def register_revision(self,revision='7.3.0.1+zh',file_id=None,**component):
        self.make_package(**{'ver':'7.3',**component})
        old=self.m.lib.items['2736']
        pin=dict(version=revision,updateFileId=old['fileId'] if file_id is None else file_id,
                 updateSource='S3',key=repo.blob_key(self.new),fileName=self.archive.name,
                 bytes=self.new['bytes'],sha256=self.new['sha256'])
        folder=Path(self.m.cache.storage.folder)
        repo.put_archive(self.m.cache,{**old,**pin},self.archive)
        record=dict(base=old['sha256'],versions=[pin])
        (folder/INDEX).write_text(json.dumps(dict(format=1,packages={'2736':record})))
        return pin

    def test_registered_zh_revision_can_apply_and_roll_back(self):
        pin=self.register_revision()
        m=self.m
        report=inspect_profile(m,'一个',Sources(m.cache,False))
        self.assertEqual([x.key for x in report.ready],['2736'])
        self.assertIn('汉化修订',report.ready[0].reason)
        self.assertEqual(m.release('一个'),self.old)
        apply_report(m,report)
        self.assertEqual(m.current('一个')['hashes']['2736'],pin['sha256'])
        self.assertFalse(inspect_profile(m,'一个',Sources(m.cache,False)).changes)
        self.assertEqual((m.release('一个')/'Mods/2736/MovementSpeed/config.json').read_text(),'{"Speed":4}')
        m.rollback('一个')
        self.assertEqual(m.current('一个')['packages']['2736'],'7.3')

    def test_zh_revision_requires_approval_and_same_upstream(self):
        self.make_package(ver='7.3')
        self.new.update(fileId=self.m.lib.items['2736']['fileId'],version='7.3.0.1+zh')
        self.assertIn('组件版本均未提升',self.scan().changes[0].reason)
        for opts in [dict(revision='7.3.0.1'),dict(revision='7.4.0.1+zh'),dict(file_id=123456)]:
            with self.subTest(**opts):
                self.register_revision(**opts)
                report=inspect_profile(self.m,'一个',Sources(self.m.cache,False))
                self.assertFalse(report.ready)
                self.assertIn('组件版本均未提升',report.changes[0].reason)

    def test_s3_zh_revision_reuses_published_default_without_changing_history(self):
        from tests.test_repository import FakeS3
        m=self.m
        pin=self.register_revision()
        history=load_history(m.cache)
        fake=FakeS3()
        self.add_dependency(fake)
        base=m.lib.items['2736']
        fake.objects[PREFIX+base['key']]=((m.cache.seed/base['key']).read_bytes(),{'x-amz-meta-sha256':base['sha256']})
        fake.objects[PREFIX+INDEX]=(json.dumps(history).encode(),{})
        fake.objects[PREFIX+pin['key']]=(self.archive.read_bytes(),{'x-amz-meta-sha256':pin['sha256']})
        repo.configure(m,repo.Storage('s3',str(self.home/'repository'),'https://s3.example.com','test-bucket'))
        m.cache.remote=fake
        m.cache.seed=None
        sources=Sources(m.cache,False)
        report=inspect_profile(m,'一个',sources)
        self.assertEqual(len(report.ready),1)
        self.assertEqual(sources.history,history)
        apply_report(m,report)
        self.assertEqual(m.current('一个')['packages']['2736'],pin['version'])
        self.assertEqual(load_history(m.cache,refresh=True),history)
        self.assertFalse(fake.writes)

    def test_zh_revision_keeps_integrity_and_compatibility_checks(self):
        for opts,error in [({'ver':'7.2'},'降级'),({'uid':'wrong'},'UniqueID'),
                           ({'api':'9.0'},'SMAPI'),({'minimum':'9.0'},'stardewhack')]:
            with self.subTest(**opts):
                self.register_revision(**opts)
                report=inspect_profile(self.m,'一个',Sources(self.m.cache,False))
                self.assertEqual(report.changes[0].status,'已拦截')
                self.assertIn(error,report.changes[0].reason)
        pin=self.register_revision()
        (Path(self.m.cache.storage.folder)/pin['key']).write_bytes(b'x'*pin['bytes'])
        report=inspect_profile(self.m,'一个',Sources(self.m.cache,False))
        self.assertIn('SHA-256',report.changes[0].reason)
        self.assertFalse(report.ready)

    def test_withdrawn_zh_revision_cannot_be_republished_by_confirmation(self):
        self.register_revision()
        report=inspect_profile(self.m,'一个',Sources(self.m.cache,False))
        self.assertTrue(report.ready)
        index=Path(self.m.cache.storage.folder)/INDEX
        index.write_text('{"format":1,"packages":{}}')
        with self.assertRaisesRegex(Problem,'汉化修订'):apply_report(self.m,report)
        self.assertEqual(self.m.release('一个'),self.old)
        self.assertFalse(load_history(self.m.cache)['packages'])

    def test_prepare_never_changes_profile_and_apply_persists_with_rollback(self):
        m=self.m
        report=self.scan()
        self.assertEqual(m.release('一个'),self.old)
        self.assertEqual([x.key for x in report.ready],['2736'])
        m.create('另一个','一个')
        apply_report(m,report)
        self.assertEqual(m.current('一个')['packages']['2736'],'7.10')
        self.assertEqual(m.current('另一个')['packages']['2736'],'7.3')
        self.assertEqual((m.release('一个')/'Mods/2736/MovementSpeed/config.json').read_text(),'{"Speed":4}')
        m.create('新副本','一个',offline=True)
        m.apply('新副本',m.lib.plan(['speed','5098'],False),offline=True)
        self.assertEqual(m.current('新副本')['packages']['2736'],'7.10')
        self.assertFalse(self.scan().changes)
        m.rollback('一个')
        self.assertEqual(m.release('一个'),self.old)
        self.assertEqual(m.current('一个')['packages']['2736'],'7.3')

    def other_client(self,storage,fake=None):
        client=Manager(home=self.base/'other',game=self.m.game,saves_root=self.base/'other-saves',log=lambda _:None)
        repo.configure(client,storage)
        client.cache.remote=fake
        return client

    def test_confirm_publishes_local_default_and_preserves_rollback_and_clone(self):
        import packs
        m=self.m
        folder=Path(m.cache.storage.folder)
        report=self.scan()
        self.assertFalse((folder/INDEX).exists())
        self.assertFalse((folder/repo.blob_key(self.new)).exists())
        m.create('旧配置','一个')
        apply_report(m,report)
        for e in (m.lib.items['2736'],self.new):
            self.assertEqual(digest(folder/repo.blob_key(e)),e['sha256'])
        self.assertTrue(packs.audit(m).startswith('已校验 2 个包'))
        m.rollback('一个')
        m.create('复制','一个',offline=True)
        m.apply('一个',m.lib.plan(['speed','5098'],False),offline=True)
        for name in ('一个','旧配置','复制'):
            self.assertEqual(m.current(name)['packages']['2736'],'7.3')
        client=self.other_client(m.cache.storage)
        self.assertFalse(client.cache.path(self.new).exists())
        client.create('新预设',preset='light',chinese=False,offline=True)
        client.create('空白')
        client.apply('空白',client.lib.plan(['speed'],False),offline=True)
        for name in ('新预设','空白'):
            self.assertEqual(client.current(name)['packages']['2736'],'7.10')
            self.assertEqual(client.current(name)['hashes']['2736'],self.new['sha256'])
        older=inspect_profile(m,'旧配置',Sources(m.cache,False))
        self.assertEqual([item.new for item in older.ready],['7.10'])
        self.assertEqual(m.current('旧配置')['packages']['2736'],'7.3')

    def test_multiple_approvals_retain_both_and_reject_stale_promotion(self):
        m=self.m
        m.create('旧配置','一个')
        first=self.scan()
        stale=self.scan(name='旧配置')
        self.assertTrue(stale.ready)
        first_file=self.new
        apply_report(m,first)
        self.make_package(ver='7.11')
        apply_report(m,self.scan())
        with self.assertRaisesRegex(Problem,'已有更新版本'):apply_report(m,stale)
        self.assertEqual(m.current('旧配置')['packages']['2736'],'7.3')
        versions=load_history(m.cache)['packages']['2736']['versions']
        self.assertEqual([p['version'] for p in versions],['7.10','7.11'])
        for e in (first_file,self.new):
            self.assertEqual(digest(Path(m.cache.storage.folder)/repo.blob_key(e)),e['sha256'])
        m.rollback('一个')
        self.assertEqual(m.current('一个')['packages']['2736'],'7.10')
        self.assertEqual(m.install_plan(m.lib.plan(['speed'],False)).packages[-1]['version'],'7.11')

    def test_switched_store_rejects_earlier_confirmation(self):
        report=self.scan()
        storage=repo.Storage('local',str(self.base/'elsewhere'),'','')
        repo.configure(self.m,storage)
        with self.assertRaisesRegex(Problem,'仓库已切换'):apply_report(self.m,report)
        self.assertEqual(self.m.release('一个'),self.old)
        self.assertFalse((Path(storage.folder)/INDEX).exists())

    def test_pick_intermediate_and_initial_version_without_changing_default(self):
        m=self.m
        apply_report(m,self.scan())
        self.make_package(ver='7.11')
        apply_report(m,self.scan())
        m.create('B','一个',offline=True)
        history=load_history(m.cache)
        m.install_version('一个','2736','7.10',offline=True)
        self.assertEqual(m.current('一个')['packages']['2736'],'7.10')
        m.install_version('一个','2736','7.3',offline=True)
        self.assertNotIn('2736',m.current('一个').get('overrides',{}))
        self.assertEqual(m.current('一个')['packages']['2736'],'7.3')
        self.assertEqual((m.release('一个')/'Mods/2736/MovementSpeed/config.json').read_text(),'{"Speed":4}')
        self.assertEqual(m.current('B')['packages']['2736'],'7.11')
        m.create('C',chinese=False)
        m.install_version('C','2736','7.3',offline=True)
        self.assertEqual(m.current('C')['packages']['2736'],'7.3')
        self.assertIn('3213',m.current('C')['packages'])
        m.create('D',preset='light',chinese=False,offline=True)
        self.assertEqual(m.current('D')['packages']['2736'],'7.11')
        self.assertEqual(load_history(m.cache),history)
        m.rollback('一个')
        self.assertEqual(m.current('一个')['packages']['2736'],'7.10')

    def test_picking_version_checks_compatibility_revision_and_hash_before_switch(self):
        m=self.m
        rev=m.state('一个')['current']
        apply_report(m,self.scan())
        state=m.state('一个')
        with self.assertRaisesRegex(Problem,'配置已经变化'):m.install_version('一个','2736','7.3',expected=rev)
        with self.assertRaisesRegex(Problem,'所选版本'):m.install_version('一个','2736','7.3',sha256='0'*64)
        with self.assertRaisesRegex(Problem,'所选版本'):m.install_version('一个','2736','7.8')
        with patch.object(Runtime,'check',side_effect=Problem('版本不兼容')):
            with self.assertRaisesRegex(Problem,'版本不兼容'):m.install_version('一个','2736','7.3')
        self.assertEqual(m.state('一个'),state)

    def test_s3_profile_edit_and_missing_release_rebuild_use_exact_old_archive(self):
        from tests.test_repository import FakeS3
        m=self.m
        m.create('A','一个',offline=True)
        fake=FakeS3()
        self.add_dependency(fake)
        repo.configure(m,repo.Storage('s3',str(self.home/'repository'),'https://s3.example.com','test-bucket'))
        m.cache.remote=fake
        apply_report(m,self.scan())
        plan=m.lib.plan(['speed','5098'],False)
        for e in plan.packages:
            if token(e)!='2736':repo.put_archive(m.cache,e,m.cache.obtain(e,offline=True)[0])
        m.cache.seed=None
        old=m.lib.items['2736']
        cached=m.cache.path(old)
        self.assertFalse(cached.exists())
        written=list(fake.writes)
        with patch('update_sources.fetch_upstream',side_effect=AssertionError('不应访问上游')):
            m.apply('A',plan)
            self.assertFalse(cached.exists())
            self.assertEqual(m.current('A')['hashes']['2736'],old['sha256'])
            self.assertEqual(m.current('A')['packages']['2736'],'7.3')
            self.assertEqual(m.current('一个')['packages']['2736'],'7.10')
            prev=m.release('A',m.state('A')['previous'])
            self.assertFalse((prev/'Mods').exists())
            with patch.object(fake,'get_object',wraps=fake.get_object) as get:
                self.assertTrue(m.rollback('A'))
                get.assert_not_called()
            self.assertTrue(m.rollback('A'))
            self.assertTrue(m.rollback('A'))
            self.assertFalse(cached.exists())
            self.assertEqual(m.current('A')['packages']['2736'],'7.3')
            self.assertNotIn('5098',m.current('A')['packages'])
            self.assertEqual(written,fake.writes)
            # A missing historical package must not silently select the newest version.
            state=m.state('A')
            previous=m.release('A',state['previous'])
            old_key=PREFIX+repo.blob_key(m.lib.items['5098'])
            payload,headers=fake.objects[old_key]
            fake.objects[old_key]=(b'X'*len(payload),headers)
            with self.assertRaisesRegex(Problem,'SHA-256'):m.rollback('A')
            self.assertEqual(m.state('A'),state)
            self.assertFalse((previous/'Mods').exists())
            fake.objects.pop(old_key)
            with self.assertRaises(Problem):m.rollback('A')
            self.assertEqual(m.state('A'),state)
            self.assertFalse((previous/'Mods').exists())
            self.assertTrue((m.release('A')/'Mods/2736').is_dir())

    def test_missing_previous_profile_metadata_cannot_guess_rollback(self):
        m=self.m
        apply_report(m,self.scan())
        state=m.state('一个')
        (self.old/'profile.json').rename(self.old/'missing.json')
        with self.assertRaisesRegex(Problem,'profile.json'):m.rollback('一个')
        self.assertEqual(m.state('一个'),state)

    def test_s3_picker_loads_and_reinstalls_archived_update_without_republishing(self):
        from tests.test_repository import FakeS3
        m=self.m
        fake=FakeS3()
        self.add_dependency(fake)
        repo.configure(m,repo.Storage('s3',str(self.home/'repository'),'https://s3.example.com','test-bucket'))
        m.cache.remote=fake
        apply_report(m,self.scan())
        intermediate=self.new
        self.make_package(ver='7.11')
        apply_report(m,self.scan())
        self.assertFalse(m.cache.path(intermediate).exists())
        written=list(fake.writes)
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,m)
        ui.tabs['已选择'].invoke()
        ui.tree.selection_set('2736')
        ui.show()
        panel=ui.history_dialog()
        self.pump(ui)
        self.assertEqual([panel.tree.set(i,'version') for i in panel.tree.get_children()],['7.11','7.10','7.3'])
        panel.tree.selection_set('1')
        root.update()
        with patch('update_sources.fetch_upstream',side_effect=AssertionError('历史版本不应请求上游')):
            panel.install_btn.invoke()
            self.pump(ui)
        self.assertIsNone(ui.profile_dialog)
        self.assertEqual(ui.saved['packages']['2736'],'7.10')
        self.assertEqual(ui.saved['hashes']['2736'],intermediate['sha256'])
        self.assertFalse(m.cache.path(intermediate).exists())
        self.assertEqual(fake.writes,written)
        self.assertEqual(load_history(m.cache)['packages']['2736']['versions'][-1]['version'],'7.11')

    def pump(self,ui):
        deadline=time.monotonic()+10
        while ui.busy and time.monotonic()<deadline:
            ui.root.update()
            time.sleep(.01)
        self.assertFalse(ui.busy)

    def test_detail_version_picker_and_dirty_guard(self):
        m=self.m
        apply_report(m,self.scan())
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,m)
        ui.tree.selection_set('2736')
        ui.show()
        ui.history_btn.invoke()
        root.update()
        panel=ui.profile_dialog
        self.assertEqual(ui.current_key,'2736')
        self.assertIn('7.10',ui.version_label['text'])
        self.assertLessEqual(panel.win.winfo_reqheight(),root.minsize()[1])
        self.assertLessEqual(panel.win.winfo_reqwidth(),root.minsize()[0])
        self.assertEqual([panel.tree.set(i,'version') for i in panel.tree.get_children()],['7.10','7.3'])
        self.assertIn('默认',panel.tree.set('0','state'))
        self.assertIn('已安装',panel.tree.set('0','state'))
        self.assertIn('初始版',panel.tree.set('1','state'))
        self.assertTrue(panel.install_btn.instate(['disabled']))
        panel.tree.selection_set('1')
        root.update()
        self.assertFalse(panel.install_btn.instate(['disabled']))
        panel.install_btn.invoke()
        self.pump(ui)
        self.assertIsNone(ui.profile_dialog)
        self.assertEqual(ui.tree.set('2736','version'),'7.3')
        self.assertIn('7.3',ui.version_label['text'])
        self.assertEqual(ui.saved['packages']['2736'],'7.3')
        ui.selected.append('5098')
        ui.replan()
        panel=ui.history_dialog()
        panel.tree.selection_set('0')
        root.update()
        self.assertTrue(panel.install_btn.instate(['disabled']))
        self.assertIn('撤销',panel.note['text'])
        panel.close()

    def nexus_metadata(self,url,*args,**kwargs):
        if '/2736/' not in url:return dict(files=[])
        return dict(files=[dict(name='Movement Speed',category_name='MAIN',file_id=999999,
            file_name='update.zip',version='7.10',size_in_bytes=self.archive.stat().st_size)])

    def nexus_download(self,e,path):path.write_bytes(self.archive.read_bytes())

    def test_s3_sync_is_conditional_and_available_without_upstream(self):
        from tests.test_repository import FakeS3
        m=self.m
        fake=FakeS3()
        self.add_dependency(fake)
        storage=repo.Storage('s3',str(self.home/'repository'),'https://s3.example.com','test-bucket')
        repo.configure(m,storage)
        m.cache.remote=fake
        with patch('update_sources.request',side_effect=self.nexus_metadata),patch('update_sources.fetch_upstream',side_effect=self.nexus_download):
            report=check(m,['一个'],Preferences())['一个']
        self.assertEqual(report.ready[0].source,'Nexus')
        pending=report.ready[0].prepared.path
        self.assertTrue(pending.is_file())
        self.assertFalse(fake.writes)
        fake.block=True
        with self.assertRaisesRegex(Problem,'同步仓库失败'):apply_report(m,report)
        self.assertEqual(m.release('一个'),self.old)
        self.assertNotIn(PREFIX+INDEX,fake.objects)
        fake.block=False
        self.assertTrue(pending.is_file())
        with patch.object(fake,'_put_object',side_effect=lambda *a:fake.error('AccessDenied')):
            with self.assertRaisesRegex(Problem,'同步仓库失败'):apply_report(m,report)
        self.assertEqual(m.release('一个'),self.old)
        self.assertNotIn(PREFIX+INDEX,fake.objects)
        fake.clash=True
        apply_report(m,report)
        self.assertFalse(pending.exists())
        self.assertEqual(fake.writes[-1],PREFIX+INDEX)
        self.assertNotIn(PREFIX+'index.json',fake.writes)
        self.assertEqual(fake.writes.count(PREFIX+repo.blob_key(self.new)),1)
        self.assertFalse((Path(storage.folder)/INDEX).exists())
        dep=m.lib.items['3213']
        repo.put_archive(m.cache,dep,m.cache.obtain(dep,offline=True)[0])
        client=self.other_client(storage,fake)
        client.cache.seed=None
        client.create('新建')
        with patch('update_sources.fetch_upstream',side_effect=AssertionError('不应访问上游')):
            client.apply('新建',client.lib.plan(['speed'],False))
        self.assertEqual(client.current('新建')['packages']['2736'],'7.10')
        self.assertEqual(client.current('新建')['hashes']['2736'],self.new['sha256'])
        self.assertFalse(client.cache.path(self.new).exists())
        repo.configure(client,repo.Storage('s3',storage.folder,storage.endpoint,'another-bucket'))
        self.assertFalse(load_history(client.cache)['packages'])

    def test_corrupt_local_history_cannot_be_overwritten_or_switch_profile(self):
        m=self.m
        report=self.scan()
        index=Path(m.cache.storage.folder)/INDEX
        index.parent.mkdir(exist_ok=True)
        index.write_bytes(b'{"format":1,"packages":{"2736":null}}')
        original=index.read_bytes()
        with self.assertRaisesRegex(Problem,'版本清单损坏'):apply_report(m,report)
        self.assertEqual(m.release('一个'),self.old)
        self.assertEqual(index.read_bytes(),original)

    def test_notify_only_and_s3_first(self):
        with patch('update_sources.request',return_value={'files':[]}) as get:
            report=self.scan(False,True)
            self.assertTrue(get.called)
        self.assertEqual(report.changes[0].source,'S3')
        self.assertFalse(report.ready)
        self.assertFalse(self.m.cache.path(self.new).exists())

    def test_unavailable_upstream_does_not_hide_s3_update(self):
        with patch('update_sources.request',side_effect=Problem('超时')) as get:
            report=self.scan(True,True)
        self.assertEqual(get.call_count,1)
        self.assertEqual(report.ready[0].source,'S3')
        self.assertIn('Nexus · 超时',report.issues)

    def test_s3_additional_requirements_block_before_downloading(self):
        self.new['requiresModIds']=[2400,3213,123456]
        report=self.scan()
        self.assertFalse(report.ready)
        self.assertIn('123456',report.changes[0].reason)
        self.assertFalse(self.m.cache.path(self.new).exists())

    def test_pending_updates_shared_until_last_confirmation(self):
        self.m.create('另一个','一个')
        with patch.object(self.m.cache,'download',side_effect=Problem('未连接')), \
             patch('update_sources.request',side_effect=self.nexus_metadata) as get, \
             patch('update_sources.fetch_upstream',side_effect=self.nexus_download) as fetch:
            result=check(self.m,self.m.names(),Preferences())
            self.assertEqual(get.call_count,2)
            self.assertEqual(fetch.call_count,1)
            for report in result.values():
                self.assertEqual(report.ready[0].pin['sha256'],digest(self.archive))
                self.assertIn('本地仓库 · 未连接',report.issues)
            pending=result['一个'].ready[0].prepared.path
            self.assertEqual(result['另一个'].ready[0].prepared.path,pending)
            self.assertTrue(pending.is_file())
            apply_report(self.m,result['一个'])
            self.assertTrue(pending.is_file())
            pin=self.m.current('一个')['overrides']['2736']
            self.assertEqual(pin['key'],repo.blob_key(self.new))
            self.assertEqual(pin['updateSource'],'S3')
            self.assertEqual(digest(Path(self.m.cache.storage.folder)/pin['key']),self.new['sha256'])
            self.assertEqual(self.m.current('另一个')['packages']['2736'],'7.3')
            self.assertEqual(self.m.current('一个')['packages']['2736'],'7.10')
            apply_report(self.m,result['另一个'])
            self.assertFalse(pending.exists())
            self.assertFalse(self.m.cache.path(self.new).exists())
            self.assertEqual(fetch.call_count,1)

    def test_translation_update_targets_correct_archive_and_valid_json(self):
        self.m.apply('一个',self.m.lib.plan(['speed'],True),offline=True)
        old=self.m.lib.by_file[107561]
        def update(target,content):
            with zipfile.ZipFile(self.archive,'w') as z:z.writestr('MovementSpeed/i18n/zh.json',content)
            self.new={**old,'version':'1.1','bytes':self.archive.stat().st_size,'sha256':digest(self.archive),
                      'fileName':'new.zip','fileId':123456,'key':'archives/26296/new.zip','targetFileId':target}
            return self.scan()
        self.assertFalse(update(44444,'{}').ready)
        self.assertFalse(update(old['targetFileId'],'{').ready)
        report=update(old['targetFileId'],'{"title":"移速"}')
        self.assertEqual([item.key for item in report.ready],['z107561'])
        apply_report(self.m,report)
        self.assertEqual(self.m.current('一个')['overrides']['z107561']['version'],'1.1')
        plan=self.m.install_plan(self.m.lib.plan(['speed'],True))
        self.assertEqual(plan.overrides['z107561']['version'],'1.1')
        self.assertIn('移速',(self.m.release('一个')/'Mods/2736/MovementSpeed/i18n/zh.json').read_text(encoding='utf8'))
        self.m.install_version('一个','z107561','1.0',offline=True)
        self.assertEqual(self.m.current('一个')['hashes']['z107561'],old['sha256'])
        self.assertEqual(self.m.current('一个')['packages']['2736'],'7.3')

    def test_cancelling_discards_partial_report(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        c=ui.updates
        c.running=True
        panel=ui.update_dialog()
        panel.check_btn.invoke()
        self.assertTrue(c.cancel.is_set())
        report=self.scan()
        pending=report.ready[0].prepared.path
        c.receive('update-result',('一个',{'一个':report},''))
        self.assertFalse(pending.exists())
        self.assertFalse(c.running)
        self.assertIsNone(c.report())
        self.assertTrue(panel.apply_btn.instate(['disabled']))
        panel.close()
        c.shutdown()

    def test_components_dependencies_and_runtime_are_checked_before_apply(self):
        for opts in [dict(uid='wrong'),dict(api='5.0'),dict(minimum='8.0')]:
            self.make_package(**opts)
            report=self.scan()
            self.assertFalse(report.ready)
            self.assertEqual(report.changes[0].status,'已拦截')
            self.assertEqual(self.m.release('一个'),self.old)

    def test_corrupt_archive_and_stale_review(self):
        self.new['sha256']='0'*64
        r=self.scan()
        self.assertFalse(r.ready)
        self.assertIn('SHA-256',r.changes[0].reason)
        self.make_package()
        r=self.scan()
        self.m.apply('一个',self.m.lib.plan([],False))
        with self.assertRaisesRegex(Problem,'已变化'):apply_report(self.m,r)

    def test_shutdown_drops_pending_download_but_keeps_local_repository(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        root.update_idletasks()
        r=self.scan()
        pending=r.ready[0].prepared.path
        self.assertTrue(pending.is_file())
        ui.updates.reports['一个']=r
        ui.updates.shutdown()
        self.assertFalse(pending.exists())
        self.assertFalse(r.ready)
        self.assertFalse(self.m.cache.path(self.new).exists())
        self.m.create('副本','一个',offline=True)
        apply_report(self.m,self.scan())
        local=Path(self.m.cache.storage.folder)/repo.blob_key(self.new)
        existing=inspect_profile(self.m,'副本',Sources(self.m.cache,False))
        self.assertEqual(existing.ready[0].prepared.path,local)
        existing.discard()
        self.assertEqual(digest(local),self.new['sha256'])

    def test_tampered_pending_download_fails_closed(self):
        report=self.scan()
        pending=report.ready[0].prepared.path
        pending.write_bytes(b'changed')
        with self.assertRaisesRegex(Problem,'待确认更新包已变化'):apply_report(self.m,report)
        self.assertEqual(self.m.release('一个'),self.old)
        self.assertFalse((Path(self.m.cache.storage.folder)/INDEX).exists())
        report.discard()
        self.assertFalse(pending.exists())

    def test_staging_failure_and_running_game_do_not_publish(self):
        r=self.scan()
        with patch.object(self.m.saves,'check_idle',side_effect=Problem('busy')):
            with self.assertRaises(Problem):apply_report(self.m,r)
        with patch.object(self.m.saves,'warnings',return_value=['地图变化']):
            with self.assertRaisesRegex(Problem,'地图变化'):apply_report(self.m,r)
        with patch('compatibility.file_version',return_value=None):
            with self.assertRaisesRegex(Problem,'SMAPI'):apply_report(self.m,r)
        with patch('manager.validate',side_effect=Problem('invalid')):
            with self.assertRaises(Problem):apply_report(self.m,r)
        self.assertEqual(self.m.release('一个'),self.old)

    def test_switching_sources_discards_previous_review(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        ui.updates.reports['一个']=self.scan()
        panel=ui.update_dialog()
        panel.flags['upstream'].set(False)
        panel.configure_options()
        root.update()
        self.assertTrue(panel.apply_btn.instate(['disabled']))
        self.assertIsNone(ui.updates.report())
        self.assertFalse(Preferences.load(self.home).upstream)
        panel.close()
        ui.updates.shutdown()

    def test_preferences_scheduling_review_and_click(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        c=ui.updates
        self.assertIsNone(c.timer)
        c.schedule(startup=True)
        self.assertIsNotNone(c.timer)
        c.reports['一个']=self.scan()
        panel=ui.update_dialog()
        root.update()
        self.assertEqual(panel.tree.set('2736','new'),'7.10')
        panel.interval.current(0)
        panel.configure_options()
        self.assertEqual(Preferences.load(self.home).hours,0)
        self.assertIsNone(c.timer)
        panel.apply_btn.invoke()
        deadline=time.monotonic()+10
        while ui.busy and time.monotonic()<deadline:
            root.update()
            time.sleep(.01)
        self.assertFalse(ui.busy)
        self.assertFalse(panel.win.winfo_exists())
        self.assertEqual(ui.saved['packages']['2736'],'7.10')
        self.assertEqual(ui.tree.set('2736','version'),'7.10')
        self.assertFalse(ui.dirty())
        self.m.create('新配置')
        ui.load('新配置')
        self.assertEqual(ui.tree.set('2736','version'),'7.10')
        self.assertFalse(ui.saved['packages'])
        self.m.rollback('一个')
        ui.load('一个')
        self.assertEqual(ui.tree.set('2736','version'),'7.3')


if __name__=='__main__':unittest.main()
