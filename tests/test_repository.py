"""Exercise real local storage, bundle validation, Nexus fixtures and isolated S3."""
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
from tkinter import ttk
import io,json,time,unittest,zipfile
from minio.error import S3Error

import nexus_add as nx
import repository as repo
import packs
from manager import Manager,Problem,SEED,PREFIX,digest,read,token
from desktop import Window,create_root,INK

class Stream(io.BytesIO):
    def release_conn(self):pass
    def stream(self,size):
        yield from iter(lambda:self.read(size),b'')

class FakeS3:
    def __init__(self):
        self.objects={}
        self.writes=[]
        self.clash=False
        self.block=False
    def error(self,code):
        # The position of response differs between supported MinIO 7.2 releases.
        raise S3Error(code=code,message='fixture',resource=None,request_id=None,host_id=None,response=None)
    def get_object(self,bucket,key):
        if key not in self.objects:self.error('NoSuchKey')
        payload,meta=self.objects[key]
        result=Stream(payload)
        result.headers={'ETag':str(len(payload))}
        return result
    def stat_object(self,bucket,key):
        if key not in self.objects:self.error('NoSuchKey')
        data,meta=self.objects[key]
        return SimpleNamespace(size=len(data),metadata=meta)
    def fput_object(self,bucket,key,path,metadata):
        if self.block:self.error('AccessDenied')
        self.writes.append(key)
        self.objects[key]=(Path(path).read_bytes(),{'x-amz-meta-sha256':metadata['sha256']})
    def _put_object(self,bucket,key,data,headers):
        if self.clash:
            self.clash=False
            self.error('PreconditionFailed')
        if key in self.objects:
            assert headers.get('If-Match')==str(len(self.objects[key][0]))
        else:assert headers.get('If-None-Match')=='*'
        self.writes.append(key)
        self.objects[key]=(data,{})

class Repository(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)
        self.m=self.manager('a')
        self.m.create('默认')
        self.patch=patch('compatibility.file_version',side_effect=lambda p:'4.5.2' if 'Modding' in p.name else '1.6.15')
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.arc=self.root/'Fresh.zip'
        self.url=nx.webpage(8765432,9876543)
        self.make()
        self.nonet=patch('update_sources.request',side_effect=AssertionError('unexpected network'))
        self.nonet.start()
        self.addCleanup(self.nonet.stop)

    def manager(self,who,seed=None):
        return Manager(home=self.root/who,game=self.root/'game',saves_root=self.root/'saves',seed=seed,log=lambda _:None)

    def make(self,uid='Example.Fresh',deps=(),nexus=8765432):
        mf=dict(UniqueID=uid,Name='Fresh',Version='1.2',EntryDll='Fresh.dll',
                Dependencies=[dict(UniqueID=d) for d in deps],UpdateKeys=['Nexus:'+str(nexus)])
        with zipfile.ZipFile(self.arc,'w') as z:
            z.writestr('Fresh/manifest.json',json.dumps(mf))
            z.writestr('Fresh/Fresh.dll',b'test')
            z.writestr('Fresh/i18n/zh.json',b'{}')

    def add(self,m=None):
        return nx.ingest(m or self.m,self.url,nx.offline_entry(self.url,self.arc),self.arc)

    def s3(self,m,fake):
        repo.configure(m,repo.Storage('s3',str(m.home/'repository'),'https://s3.example.com','test-bucket'))
        m.cache.remote=fake

    def test_parse_and_authorization(self):
        self.assertEqual(nx.parse_link('2736'),(2736,None,{}))
        self.assertEqual(nx.parse_link(self.url),(8765432,9876543,{}))
        for value in ('https://evil.com/stardewvalley/mods/3','nxm://skyrim/mods/3/files/4',
                      'nxm://stardewvalley/mods/1/files/2?key=secret&expires=1','../7'):
            with self.assertRaises(Problem):nx.parse_link(value)
        link='nxm://stardewvalley/mods/8765432/files/9876543?key=secret&expires=4102444800'
        with patch('nexus_add.fetch_upstream',side_effect=lambda e,p,auth:p.write_bytes(self.arc.read_bytes())) as fetch:
            nx.ingest(self.m,link,nx.offline_entry(link,self.arc))
            self.assertEqual(fetch.call_args.args[2]['key'],'secret')
        self.assertNotIn('secret',(self.m.home/'added-mods.json').read_text(encoding='utf8'))

    def test_manual_download_without_account_key_or_file_id(self):
        record=nx.offline_entry('8765432',self.arc)
        self.assertEqual(nx.ingest(self.m,'8765432',record,self.arc),'8765432')
        with patch('nexus_add.metadata',side_effect=AssertionError('should be offline')):
            m=self.manager('a')
            archived=nx.discover(m,'8765432')[0]
            self.assertIsNone(archived['fileId'])
            self.assertNotIn('None',archived['url'])
            self.assertEqual(nx.ingest(m,'8765432',archived),'8765432')

    def test_bundle_with_pinned_update_preserves_version(self):
        k=self.add()
        self.make()
        with zipfile.ZipFile(self.arc,'a') as z:z.writestr('Fresh/notice.txt','v2')
        e=dict(self.m.lib.items[k],fileName='Extra.zip',sha256=digest(self.arc),bytes=self.arc.stat().st_size)
        repo.put_archive(self.m.cache,e,self.arc)
        pin=dict(updateSource='Nexus',version='2.0',updateFileId=1234567,key='updates/Extra.zip',
                 fileName=e['fileName'],sha256=e['sha256'],bytes=e['bytes'])
        self.m.apply('默认',self.m.lib.plan([k]).pinned({k:pin}),offline=True)
        path=self.root/'pinned.fmpack'
        packs.export_pack(self.m,path,'profile','默认')
        m=self.manager('new')
        packs.import_pack(m,path,'new')
        self.assertEqual(m.current('new')['packages'][k],'2.0')
        self.assertTrue((m.release('new')/'Mods'/k/'Fresh'/'notice.txt').exists())

    def test_full_and_delta_share_an_archive_without_rewriting(self):
        m=self.manager('source',SEED)
        src=self.root/'light.fmpack'
        count=packs.export_pack(m,src,'preset','light')
        ui=self.ui()
        panel=ui.warehouse()
        panel.preview(src)
        self.pump(ui)
        ui.profile_dialog.name.set('新副本')
        ui.profile_dialog.go.invoke()
        self.pump(ui)
        self.assertIsNone(ui.profile_dialog)
        self.assertEqual(ui.active,'默认')
        self.assertIn('新副本',self.m.names())
        self.assertEqual(len(self.m.current('新副本')['hashes']),count)

    def test_live_metadata_shape_and_reuse(self):
        file=dict(name='Fresh main',file_id=9876543,category_name='MAIN',file_name='Fresh.zip',version='1.2',
                  size_in_bytes=self.arc.stat().st_size,is_primary=True)
        with patch('nexus_add.metadata',side_effect=[dict(name='Fresh'),dict(files=[file])]):
            choice=nx.discover(self.m,'8765432')[0]
        nx.ingest(self.m,'8765432',choice,self.arc)
        m=self.manager('a')
        with patch('nexus_add.metadata',side_effect=AssertionError('network')):
            record=nx.discover(m,'8765432')[0]
            self.assertEqual(record['zhStatus'],'embedded')
            self.assertEqual(nx.ingest(m,'8765432',record),'8765432')
        self.assertEqual(m.lib.search('Example.Fresh'),['8765432'])
        self.assertEqual(len(m.lib.rows),184)
        for name in ['甲','乙']:
            m.create(name)
            m.apply(name,m.lib.plan(['8765432']),offline=True)
            self.assertEqual(m.current(name)['packages'],{'8765432':'1.2'})
        self.assertEqual(len(list((m.home/'repository').rglob('*.zip'))),1)

    def test_unknown_dependency_later_supplied(self):
        self.make(deps=['Example.Base'])
        k=self.add()
        self.assertEqual(self.m.lib.items[k]['missing'],['Example.Base'])
        with self.assertRaisesRegex(Problem,'Example.Base'):self.m.apply('默认',self.m.lib.plan([k]))
        self.make('Example.Base',nexus=8765433)
        link=nx.webpage(8765433,9876544)
        nx.ingest(self.m,link,nx.offline_entry(link,self.arc),self.arc)
        self.assertEqual([token(x) for x in self.m.lib.plan([k]).packages],['8765433',k])
        self.m.apply('默认',self.m.lib.plan([k]),offline=True)

    def test_known_prerequisite_and_invalid_inputs(self):
        self.make('bcmpinc.MovementSpeed')
        with self.assertRaisesRegex(Problem,'组件'):self.add()
        self.make(nexus=1234)
        with self.assertRaisesRegex(Problem,'编号'):self.add()
        self.make(deps=['bcmpinc.MovementSpeed'])
        key=self.add()
        self.assertIn(2736,self.m.lib.items[key]['requiresModIds'])
        self.assertFalse(self.m.current('默认')['roots'])
        with zipfile.ZipFile(self.arc,'w') as z:z.writestr('../file','bad')
        other=self.manager('b')
        with self.assertRaises(Problem):self.add(other)
        self.assertFalse((other.home/'added-mods.json').exists())

    def test_s3_conditional_append_and_second_client(self):
        fake=FakeS3()
        self.s3(self.m,fake)
        fake.clash=True
        self.add()
        self.assertEqual(len(fake.writes),2)
        self.assertEqual(fake.writes[-1],PREFIX+'custom-index.json')
        self.assertNotIn(PREFIX+'index.json',fake.writes)
        m=self.manager('b')
        self.s3(m,fake)
        repo.refresh(m)
        self.assertEqual(m.lib.items['8765432']['name'],'Fresh')
        self.make('Example.More',nexus=8765433)
        link=nx.webpage(8765433,9876544)
        nx.ingest(m,link,nx.offline_entry(link,self.arc),self.arc)
        self.assertEqual(len(repo.read_remote(m.cache)[0]),2)
        e=nx.discover(m,'8765432')[0]
        self.assertEqual(nx.ingest(m,'8765432',e),'8765432')
        self.assertEqual(len(fake.writes),4)
        self.assertFalse(m.cache.path(e).exists())
        with m.cache.archive(e) as (src,origin):
            self.assertEqual(origin,m.cache.storage.label)
            self.assertTrue(m.cache.valid(src,e))
        self.assertFalse(src.exists())

    def test_s3_failure_does_not_publish(self):
        fake=FakeS3()
        self.s3(self.m,fake)
        fake.block=True
        with self.assertRaisesRegex(Problem,'S3'):self.add()
        self.assertFalse(fake.writes)
        self.assertNotIn('8765432',self.m.lib.items)

    def test_s3_install_export_and_failure_cleanup_never_leave_archives(self):
        m=self.m
        fake=FakeS3()
        self.s3(m,fake)
        key=self.add()
        entry=m.lib.items[key]
        self.assertFalse(m.cache.path(entry).exists())
        temporary=[]
        read=m.cache.download
        def track(key,dest,size):
            read(key,dest,size)
            temporary.append(dest)
        plan=m.lib.plan([key])
        with patch.object(m.cache,'download',side_effect=track):
            m.apply('默认',plan)
            self.assertTrue(temporary and not temporary[-1].exists())
            m.create('副本','默认')
            self.assertEqual(len(temporary),1)
            m.fetch(plan)
            m.export([entry])
            packs.export_pack(m,self.root/'direct.fmpack','profile','默认')
            state=m.state('默认')
            (m.release('默认')/'Mods'/key/'Fresh'/'Fresh.dll').rename(self.root/'missing.dll')
            with patch('manager.unpack',side_effect=Problem('解压失败')):
                with self.assertRaisesRegex(Problem,'解压失败'):m.apply('默认',plan)
            self.assertEqual(m.state('默认'),state)
        self.assertEqual(len(temporary),5)
        self.assertFalse(any(p.exists() for p in temporary))
        self.assertFalse(m.cache.path(entry).exists())
        self.assertEqual(digest(m.home/'exports'/key/entry['fileName']),entry['sha256'])
        self.assertIn(PREFIX+repo.blob_key(entry),fake.objects)

    def test_legacy_s3_archive_without_digest_metadata_is_not_duplicated(self):
        fake=FakeS3()
        self.s3(self.m,fake)
        entry=self.m.lib.items['2736']
        path=SEED/entry['key']
        fake.objects[PREFIX+entry['key']]=(path.read_bytes(),{})
        self.assertFalse(repo.put_archive(self.m.cache,entry,path))
        self.assertFalse(fake.writes)
        fake.objects[PREFIX+entry['key']]=(bytes(entry['bytes']),{})
        with self.assertRaisesRegex(Problem,'校验失败'):repo.put_archive(self.m.cache,entry,path)
        self.assertFalse(fake.writes)
        self.assertFalse((self.m.home/'added-mods.json').exists())

    def test_location_and_overlap(self):
        for path in [self.m.folder,self.m.cache.folder,self.m.saves.root,self.m.game]:
            with self.assertRaises(Problem):repo.configure(self.m,repo.Storage('local',str(path),'',''))
        loc=self.root/'custom'
        repo.configure(self.m,repo.Storage('local',str(loc),'',''))
        self.add()
        self.assertEqual(self.manager('a').cache.storage.folder,str(loc))
        other=self.manager('b')
        repo.configure(other,repo.Storage('local',str(loc),'',''))
        self.assertEqual(other.lib.items['8765432']['sha256'],digest(self.arc))

    def test_profile_roundtrip_without_private_data(self):
        k=self.add()
        self.m.apply('默认',self.m.lib.plan([k]),offline=True)
        (self.m.release('默认')/'Mods'/k/'Fresh'/'config.json').write_text('private-data')
        path=self.root/'test.fmpack'
        self.assertEqual(packs.export_pack(self.m,path,'profile','默认'),1)
        self.assertNotIn(b'private-data',path.read_bytes())
        clone=self.manager('b')
        clone.create('原配置')
        self.assertEqual(packs.import_pack(clone,path,'副本'),1)
        self.assertEqual(clone.default(),'原配置')
        self.assertEqual(clone.current('副本')['roots'],[k])
        self.assertEqual(packs.import_pack(clone,path),0)
        self.assertTrue(packs.audit(clone).startswith('已校验 1 个包'))

    def test_delta_requires_verified_base_and_excludes_duplicates(self):
        src=self.manager('source',SEED)
        base=self.root/'base.fmpack'
        delta=self.root/'delta.fmpack'
        n=packs.export_pack(src,base,'preset','light')
        src.create('farm',preset='light')
        k=self.add(src)
        src.apply('farm',src.lib.plan(src.current('farm')['roots']+[k]),offline=True)
        self.assertEqual(packs.export_pack(src,delta,'profile','farm',base),1)
        self.assertEqual(len(packs.inspect_pack(delta)['reuse']),n)
        with self.assertRaisesRegex(Problem,'基包'):packs.import_pack(self.m,delta)
        self.assertNotIn(k,self.m.lib.items)
        packs.import_pack(self.m,base)
        self.assertEqual(packs.import_pack(self.m,delta,'升级版'),1)
        self.assertIn(k,self.m.current('升级版')['packages'])

    def test_corrupt_and_extra_payload_rejected_before_publication(self):
        self.add()
        self.m.apply('默认',self.m.lib.plan(['8765432']),offline=True)
        p=self.root/'src.fmpack'
        packs.export_pack(self.m,p,'profile','默认')
        other=self.manager('b')
        for corrupt in ['extra','hash','custom']:
            bad=self.root/'bad.fmpack'
            with zipfile.ZipFile(p) as z,zipfile.ZipFile(bad,'w') as out:
                for name in z.namelist():
                    data=z.read(name)
                    if name=='manifest.json' and corrupt=='custom':
                        obj=json.loads(data)
                        obj['custom'][0]['fileName']='../evil.zip'
                        data=json.dumps(obj).encode()
                    if name!='manifest.json' and corrupt=='hash':data=bytes(len(data))
                    out.writestr(name,data)
                if corrupt=='extra':out.writestr('../secret',b'bad')
            with self.assertRaises(Problem):packs.import_pack(other,bad)
        self.assertFalse((other.home/'repository').exists())

    def ui(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        return Window(root,self.m)

    def pump(self,ui):
        until=time.monotonic()+10
        while ui.busy and time.monotonic()<until:
            ui.root.update()
            time.sleep(.01)
        ui.root.update()
        self.assertFalse(ui.busy)

    def test_dropdown_cancel_and_focus_contrast(self):
        self.m.create('双城开拓')
        ui=self.ui()
        combo=ui.profiles
        ui.root.attributes('-alpha',0)
        ui.root.deiconify()
        ui.root.update()
        combo.focus_force()
        ui.root.update()
        combo.tk.call('ttk::combobox::Post',str(combo))
        ui.root.update()
        combo.tk.call('ttk::combobox::Unpost',str(combo))
        ui.root.update()
        style=ttk.Style(ui.root)
        for state in [('readonly','focus'),('readonly',)]:
            self.assertEqual(style.lookup('TCombobox','foreground',state),INK)
            self.assertNotEqual(style.lookup('TCombobox','selectforeground',state),style.lookup('TCombobox','selectbackground',state))
        self.assertEqual(combo.get(),self.m.default())
        combo.set('双城开拓')
        ui.switch(None)
        self.assertEqual(self.m.default(),'双城开拓')
        combo.set('')
        ui.switch(None)
        self.assertEqual(combo.get(),'双城开拓')

    def test_direct_game_targets(self):
        from game_view import DEFAULT, VANILLA
        self.m.game.mkdir(exist_ok=True)
        (self.m.game/'StardewModdingAPI.exe').touch()
        key=self.add()
        ui=self.ui()
        before=self.m.state('默认')
        with patch('desktop.messagebox.showerror',side_effect=AssertionError('unexpected dialog')), \
             patch('game_directory.launch') as launch:
            self.assertIn(DEFAULT,ui.profiles['values'])
            ui.name.set(DEFAULT)
            ui.switch(None)
            self.assertTrue(ui.updates_btn.instate(['disabled']))
            self.assertFalse(ui.main.winfo_manager())
            view=ui.game_view
            view.tab.set('从仓库安装')
            view.change_tab()
            self.assertTrue(view.tree.exists(key))
            view.tree.selection_set(key)
            view.install()
            self.pump(ui)
            self.assertTrue(view.tree.exists('example.fresh'))
            ui.launch()
            launch.assert_called_with(self.m,vanilla=False)
            ui.name.set(VANILLA)
            ui.switch(None)
            ui.launch()
            launch.assert_called_with(self.m,vanilla=True)
            self.assertEqual(self.m.state('默认'),before)
            self.assertEqual(self.m.names(),['默认'])
            ui.name.set('默认')
            ui.switch(None)
            self.assertIsNone(ui.mode)
            self.assertEqual(ui.main.winfo_manager(),'pack')
            self.assertTrue(ui.updates_btn.instate(['!disabled']))

    def test_manual_add_panel_and_settings(self):
        ui=self.ui()
        ui.settings_dialog().warehouse_btn.invoke()
        panel=ui.profile_dialog
        panel.folder.set(str(self.root/'store'))
        panel.save_btn.invoke()
        self.pump(ui)
        self.assertEqual(ui.m.cache.storage.folder,str(self.root/'store'))
        panel.close()
        add=ui.add_mod()
        add.value.set(self.url)
        with patch('tkinter.filedialog.askopenfilename',return_value=str(self.arc)):add.attach()
        add.submit_btn.invoke()
        self.pump(ui)
        self.assertIsNone(ui.profile_dialog)
        self.assertIn('8765432',ui.selected)
        self.assertTrue(ui.tree.exists('8765432'))
        self.assertEqual(ui.saved['roots'],[])

if __name__=='__main__':unittest.main()

