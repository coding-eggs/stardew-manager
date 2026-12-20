import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import zipfile
import os
import manager as sd

class Profiles(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.logs=[]
        self.m=sd.Manager(home=self.temp.name,log=self.logs.append,seed=None if os.getenv('LIVE_S3') else sd.SEED,
                          saves_root=Path(self.temp.name)/'Saves')
        self.m.create('甲')
        self.lib=self.m.lib

    def test_poly_flowers_only_change_chinese_display_fields(self):
        folder=Path(self.temp.name)/'flowers'
        path=folder/sd.POLY_CONTENT
        path.parent.mkdir(parents=True)
        original=b'{"Changes":[{"Action":"EditData","Target":"Data/Objects"}]}//end'
        path.write_bytes(original)
        entry=self.lib.items['20599']
        hashes={}
        self.assertFalse(sd.fix_poly_flowers(entry,folder,hashes,True))
        with patch.object(sd,'POLY_ORIGINAL',sd.digest(path)):
            self.assertFalse(sd.fix_poly_flowers(dict(entry,fileId=0),folder,hashes,True))
            self.assertTrue(sd.fix_poly_flowers(entry,folder,hashes,True))
            self.assertFalse(sd.fix_poly_flowers(entry,folder,hashes,True))
            self.assertEqual(hashes[sd.POLY_CONTENT],sd.digest(path))
            changes=sd.manifest(path)['changes']
            self.assertEqual(len(changes),2)
            overlay=changes[-1]
            self.assertEqual(overlay['When'],{'Language':'zh'})
            self.assertEqual(overlay['Target'],'Data/Objects')
            self.assertEqual(overlay['Action'],'EditData')
            self.assertEqual({f['DisplayName'] for f in overlay['Fields'].values()},
                             {'安雅花','安雅花种子','阿芙洛狄忒花','阿芙洛狄忒花种子'})
            for fields in overlay['Fields'].values():
                self.assertEqual(set(fields),{'DisplayName','Description'})
                self.assertTrue(fields['Description'])
            self.assertTrue(sd.fix_poly_flowers(entry,folder,hashes,False))
            self.assertEqual(path.read_bytes(),original)
            self.assertEqual(hashes[sd.POLY_CONTENT],sd.digest(path))

    def test_poly_flower_shop_incremental_upgrade(self):
        import incremental
        plan=self.lib.plan(['20599'])
        if not all((sd.SEED/e['key']).is_file() for e in plan.files):
            self.skipTest('requires local PolyamorySweet archives')
        with patch.object(sd,'fix_poly_flowers',return_value=False):
            self.m.apply('甲',plan,offline=True)
        original=self.m.release('甲')/'Mods/20599'/sd.POLY_CONTENT
        self.assertEqual(sd.digest(original),sd.POLY_ORIGINAL)
        changes=sd.manifest(original)['changes']
        shop={v['ItemId'] for c in changes if c.get('TargetField')==['SeedShop','Items']
              for v in c['Entries'].values()}
        with patch.object(sd,'unpack',side_effect=AssertionError('unnecessary download')):
            for _ in range(2):
                self.m.apply('甲',plan,offline=True)
                mods=self.m.release('甲')/'Mods'
                path=mods/'20599'/sd.POLY_CONTENT
                updated=sd.manifest(path)['changes']
                self.assertEqual(updated[:-1],changes)
                self.assertEqual(set(updated[-1]['Fields']),shop)
                files=sd.read(mods/incremental.INDEX)['packages']['20599']['files']
                self.assertEqual(files[sd.POLY_CONTENT],sd.digest(path))

    def test_nora_world_map_modes_and_incremental_upgrade(self):
        import incremental
        plan=self.lib.plan(['18176'])
        if not all((sd.SEED/e['key']).is_file() for e in plan.files):
            self.skipTest('requires the local East Scarp and Nora archives')
        def check_labels(profile):
            mods=self.m.release(profile)/'Mods'
            path=mods/'18176'/sd.NORA_MAP
            houses={c['LogName']:c['Entries']['NoraandToriHouse']
                    for c in sd.manifest(path)['changes'] if c.get('Target')=='Data/WorldMap'
                    and 'NoraandToriHouse' in c.get('Entries',{})}
            self.assertEqual(set(houses),{'NO SVE','YES SVE'})
            for house in houses.values():
                self.assertEqual(house['Tooltips'][0]['Text'],'{{i18n:MiniMap.House.Name}}')
                self.assertEqual(house['WorldPositions'][0]['ScrollText'],'{{i18n:MiniMap.House.Name}}')
            self.assertEqual(sd.manifest(path.parent/'i18n/zh.json')['minimap.house.name'],'多莉和诺拉的房子')
            index=sd.read(mods/incremental.INDEX)
            self.assertEqual(index['packages']['18176']['files'][sd.NORA_MAP],sd.digest(path))
        self.m.apply('甲',plan,offline=True)
        check_labels('甲')
        with patch.object(sd,'fix_nora_map',return_value=False):
            self.m.create('乙')
            self.m.apply('乙',plan,offline=True)
        before=self.m.release('乙')/'Mods/18176'/sd.NORA_MAP
        self.assertEqual(sd.digest(before),sd.NORA_ORIGINAL)
        with patch.object(sd,'unpack',side_effect=AssertionError('unexpected archive access')):
            self.m.apply('乙',plan,offline=True)
            check_labels('乙')
            self.m.apply('乙',plan,offline=True)
            check_labels('乙')

    def test_direct_repository_and_isolation(self):
        self.m.create('乙')
        plan=self.lib.plan(['speed'])
        one=self.m.apply('甲',plan)
        source=self.m.release('甲')/'Mods'
        cfg=source/'2736/MovementSpeed/config.json'
        cfg.write_text('{"Speed":3}')
        self.assertTrue((cfg.parent/'i18n/zh.json').is_file())
        if os.getenv('LIVE_S3'):
            self.assertEqual(4,sum(s.startswith('S3 ') for s in self.logs))
        self.logs.clear()
        with patch.object(self.m.cache,'download',side_effect=AssertionError('network')):
            if not self.m.cache.storage.s3:self.assertEqual(self.m.apply('乙',plan,True),one)
        if self.m.cache.storage.s3:self.assertEqual(self.m.apply('乙',plan),one)
        self.assertFalse(any(self.m.cache.path(e).exists() for e in plan.files))
        second=self.m.release('乙')/'Mods'
        self.assertNotEqual(source,second)
        self.assertFalse((second/cfg.relative_to(source)).exists())
        self.m.apply('甲',self.lib.plan(['speed'],False),not self.m.cache.storage.s3)
        changed=self.m.release('甲')/'Mods'
        self.assertEqual((changed/cfg.relative_to(source)).read_text(),'{"Speed":3}')
        self.assertFalse(source.exists())
        self.assertEqual([p.name for p in source.parent.iterdir()],['profile.json'])
        self.assertFalse((changed/'2736/MovementSpeed/i18n/zh.json').exists())
        self.m.rollback('甲')
        self.assertEqual(source,self.m.release('甲')/'Mods')
        self.assertFalse(changed.exists())
        self.assertFalse(cfg.exists())
        self.assertTrue((cfg.parent/'i18n/zh.json').is_file())
        cfg.write_text('{"Speed":5}')
        self.m.create('丙','甲')
        self.assertEqual((self.m.release('丙')/'Mods'/cfg.relative_to(source)).read_bytes(),cfg.read_bytes())
        self.m.apply('甲',self.lib.plan([]),True)
        self.assertEqual({},self.m.current('甲')['packages'])
        self.assertIn('2736',self.m.current('乙')['packages'])

    def test_only_one_live_install_and_repeated_rollback_reuses_manifests(self):
        m=self.m
        for roots in (['speed'],['speed','5098'],['5098']):
            m.apply('甲',self.lib.plan(roots,False),offline=True)
        releases=m.release('甲').parent
        manifests={p:p.read_bytes() for p in releases.glob('*/profile.json')}
        self.assertEqual(len(manifests),4)
        for _ in range(3):
            self.assertEqual(list(releases.glob('*/Mods')),[m.release('甲')/'Mods'])
            m.rollback('甲')
            self.assertEqual({p:p.read_bytes() for p in releases.glob('*/profile.json')},manifests)
        self.assertEqual(list(releases.glob('*/Mods')),[m.release('甲')/'Mods'])

    def test_legacy_cleanup_only_removes_known_inactive_payloads(self):
        m=self.m
        old=m.release('甲')
        with patch.object(m,'_prune_history'):
            m.apply('甲',self.lib.plan(['speed'],False),offline=True)
        extra=old/'notes.txt'
        extra.write_text('keep')
        foreign=old.parent/('a'*32)/'Mods'
        foreign.mkdir(parents=True)
        (foreign/'test.txt').write_text('keep')
        active=m.release('甲')
        self.assertEqual(m.compact_history('甲'),1)
        self.assertEqual(m.compact_history('甲'),0)
        self.assertEqual(m.release('甲'),active)
        self.assertTrue((active/'Mods/2736').is_dir())
        self.assertFalse((old/'Mods').exists())
        self.assertTrue((old/'profile.json').is_file())
        self.assertTrue(extra.is_file())
        self.assertTrue((foreign/'test.txt').is_file())

    def test_switch_failure_preserves_live_mods_and_previous_manifest(self):
        m=self.m
        m.apply('甲',self.lib.plan(['speed'],False),offline=True)
        live=m.release('甲')
        state=m.state('甲')
        prev=m.release('甲',state['previous'])
        original=(prev/'profile.json').read_bytes()
        with patch('manager.write',side_effect=OSError('busy')):
            with self.assertRaises(OSError):m.rollback('甲')
        self.assertEqual(m.state('甲'),state)
        self.assertTrue((live/'Mods/2736').is_dir())
        self.assertFalse((prev/'Mods').exists())
        self.assertEqual((prev/'profile.json').read_bytes(),original)

    def test_locked_history_is_retried_after_next_successful_switch(self):
        m=self.m
        first=m.release('甲')
        remove=sd.shutil.rmtree
        def simulate_lock(target,*args,**kwargs):
            if Path(target)==sd.io_path(first/'Mods'):raise PermissionError('in use')
            return remove(target,*args,**kwargs)
        with patch.object(sd.shutil,'rmtree',side_effect=simulate_lock):
            m.apply('甲',self.lib.plan(['speed'],False),offline=True)
        self.assertTrue((first/'Mods').is_dir())
        self.assertIn('2736',m.current('甲')['packages'])
        m.apply('甲',self.lib.plan([],False),offline=True)
        self.assertFalse((first/'Mods').exists())
        self.assertTrue((first/'profile.json').is_file())
        self.assertEqual(list(first.parent.glob('*/Mods')),[m.release('甲')/'Mods'])

    def test_legacy_revision_rebuild_and_long_files(self):
        m=self.m
        entry=self.lib.items['29995']
        archive=m.cache.seed/sd.relative(entry['key']) if m.cache.seed else None
        if not archive or not archive.is_file():self.skipTest('needs the local 29995 archive')
        m.set_profile_folder(Path(self.temp.name)/('nested-profiles-'+'x'*42))
        m.create('allfarm')
        plan=self.lib.plan(['29995'])
        m.apply('allfarm',plan,offline=True)
        active=m.release('allfarm')
        self.assertEqual(len(active.name),12)
        with zipfile.ZipFile(archive) as z:
            filename=next(k for k in z.namelist() if k.endswith('NinTheCactus/fall_Otter.Cambria.png'))
            expected=z.read(filename)
        portrait=Path('Mods/29995')/filename
        self.assertGreaterEqual(len(str(active/portrait)),260)
        self.assertEqual(sd.io_path(active/portrait).read_bytes(),expected)
        # Simulate a pre-upgrade installation, then reuse it and roll back to
        # the old manifest after its payload has been pruned.
        legacy=active.with_name('d60b2209db84425f956cf75eee365bdb')
        active.rename(legacy)
        state=m.state('allfarm')
        sd.write(m.profile('allfarm')/'state.json',dict(state,current=legacy.name))
        m.apply('allfarm',self.lib.plan(['29995','541']),offline=True)
        self.assertFalse((legacy/'Mods').exists())
        self.assertEqual(sd.io_path(m.release('allfarm')/portrait).read_bytes(),expected)
        m.rollback('allfarm')
        self.assertEqual(m.release('allfarm'),legacy)
        self.assertEqual(sd.io_path(legacy/portrait).read_bytes(),expected)
        self.assertNotIn('\\\\?\\',str(m.release('allfarm')))

    def test_corrupt_download_never_applied(self):
        plan=self.lib.plan(['speed'])
        self.m.cache.seed=None
        before=self.m.state('甲')
        from repository import Storage,configure
        configure(self.m,Storage('s3',str(self.m.home/'repository'),'https://s3.example.com','test-bucket'))
        with patch('versions.read_remote_json',return_value=({'format':1,'packages':{}},None)), \
             patch.object(self.m.cache,'download',side_effect=lambda k,f,size:f.write_bytes(b'broken')):
            with self.assertRaises(sd.Problem):self.m.apply('甲',plan)
        self.assertEqual(before,self.m.state('甲'))
        self.assertFalse(list(self.m.cache.folder.glob('*.zip')))

    def test_invalid_build_and_racing_changes(self):
        old=self.m.state('甲')
        with patch('manager.validate',side_effect=sd.Problem('fault')):
            with self.assertRaises(sd.Problem):self.m.apply('甲',self.lib.plan([]))
        self.assertEqual(self.m.state('甲'),old)
        with self.assertRaises(sd.Problem):self.m.apply('甲',self.lib.plan([]),expected='stale')

    def test_unsafe(self):
        for bad in ('../bad','..','con','NUL.txt','D:bad','a/b','a\\b','bad.'):
            with self.assertRaises(sd.Problem):sd.safe_name(bad)
        for bad in ('../x','/path','X:/name','x:y',r'..\..\x'):
            f=Path(self.temp.name)/'bad.zip'
            with zipfile.ZipFile(f,'w') as z:z.writestr(bad,'x')
            with self.assertRaises(sd.Problem):sd.unpack(f,Path(self.temp.name)/sd.uuid.uuid4().hex)

    def test_plan(self):
        plan=self.lib.plan(['sve','es','speed','3753'])
        self.assertEqual(len(plan.packages),11)
        self.assertEqual(len(plan.patches),6)
        self.assertEqual([x['fileId'] for x in plan.patches if x['target']==5787],[169581,-169442])
        self.assertNotIn(29832,[e['modId'] for e in self.lib.plan(['8897']).files])
        self.assertEqual(self.lib.plan(['f136000']).packages[-1]['fileId'],136000)
        for group in sd.CONFLICTS:
            with self.assertRaises(sd.Problem):self.lib.plan(group)
        for k in self.lib.items:
            if k not in sd.NO_INSTALL:self.lib.plan([k])

    def test_incremental_shared_dictionary_removes_only_unused_translations(self):
        self.m.apply('甲',self.lib.plan(['963','2697']),True)
        root=Path('Mods/55734/ConfigMenuChineseBridge/dictionary/mods')
        first=root/'SkullCavernElevator.json'
        second=root/'DewMods.StardewValleyMods.SkipFishingMinigame.json'
        self.assertTrue((self.m.release('甲')/second).exists())
        with patch.object(self.m.cache,'obtain',side_effect=AssertionError('unexpected archive')):
            self.m.apply('甲',self.lib.plan(['963']),True)
        self.assertFalse((self.m.release('甲')/second).exists())
        self.assertTrue((self.m.release('甲')/first).exists())

    def test_removing_translation_reinstates_overwritten_desert_content(self):
        content=Path('Mods/21264/BusLocations/[BL] Desert/content.json')
        self.m.apply('甲',self.lib.plan(['21264','3109']),True)
        self.assertEqual(sd.read(self.m.release('甲')/content)['locations'][0]['displayname'],'卡利科沙漠')
        with patch.object(self.m.cache,'obtain',wraps=self.m.cache.obtain) as get:
            self.m.apply('甲',self.lib.plan(['21264','3109'],False),True)
        self.assertEqual([sd.token(c.args[0]) for c in get.call_args_list],['21264'])
        self.assertNotEqual(sd.read(self.m.release('甲')/content)['locations'][0]['displayname'],'卡利科沙漠')

    def test_legacy_install_checks_against_catalog_until_first_incremental_apply(self):
        from incremental import INDEX
        self.m.apply('甲',self.lib.plan(['speed','3109']),True)
        live=self.m.release('甲')/'Mods'
        (live/INDEX).rename(Path(self.temp.name)/'removed-index.json')
        translation=Path('2736/MovementSpeed/i18n/zh.json')
        original=(live/translation).read_bytes()
        (live/translation).write_bytes(b'x'*len(original))
        with patch.object(self.m.cache,'obtain',wraps=self.m.cache.obtain) as get:
            self.m.apply('甲',self.lib.plan(['speed']),True)
        self.assertEqual(['z107561'],[sd.token(c.args[0]) for c in get.call_args_list])
        self.assertEqual((self.m.release('甲')/'Mods'/translation).read_bytes(),original)
        self.assertTrue((self.m.release('甲')/'Mods'/INDEX).is_file())

    def test_launch_routing(self):
        self.m.create('另一个')
        self.m.use('另一个')
        self.assertEqual('另一个',self.m.default())
        self.m.game=Path(self.temp.name)
        (self.m.game/'StardewModdingAPI.exe').touch()
        with patch('manager.subprocess.Popen') as start:
            args=self.m.launch('甲',True)
            start.assert_not_called()
            self.assertEqual(args[1:],['--mods-path',str(self.m.release('甲')/'Mods')])
            self.m.launch('另一个')
            self.assertEqual(start.call_args.args[0][-1],str(self.m.release('另一个')/'Mods'))

if __name__=='__main__':unittest.main()

