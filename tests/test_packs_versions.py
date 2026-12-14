"""Portable version indexes, using only synthetic local archives and a fake S3."""
import json
import os
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import packs
import repository
from tests import test_repository as fixtures
import versions
from manager import PREFIX,Problem,digest


class PackVersions(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,LIVE_S3='0')
        env.start()
        self.addCleanup(env.stop)
        self.f=fixtures.Repository('test_parse_and_authorization')
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.m=self.f.m
        self.k=self.f.add()
        self.base=self.m.lib.items[self.k]
        self.plan=self.m.lib.plan([self.k])
        self.path=self.f.root/'collection.fmpack'

    def update(self,value):
        with ZipFile(self.f.arc) as z:
            data={name:z.read(name) for name in z.namelist()}
        mf='Fresh/manifest.json'
        data[mf]=json.dumps(dict(json.loads(data[mf]),Version=value))
        with ZipFile(self.f.arc,'w') as z:
            for name,payload in data.items():z.writestr(name,payload)
        pin=dict(updateSource='Nexus',version=value,updateFileId=1234567,
                 key='updates/Fresh.zip',fileName='Fresh.zip',sha256=digest(self.f.arc),
                 bytes=self.f.arc.stat().st_size)
        new=self.m.lib.plan([self.k]).pinned({self.k:pin})
        versions.publish(self.m,self.plan,new,{self.k:self.f.arc},{self.k})
        self.plan=new
        return pin

    def export_profile(self):
        self.m.apply('默认',self.plan,offline=True)
        packs.export_pack(self.m,self.path,'profile','默认')

    def export_all(self,base=None):
        # Limit the catalog to the test fixture. No user seed directory is used.
        with patch.object(self.m.lib,'rows',[self.base]):
            return packs.export_pack(self.m,self.path,'all',base=base)

    def install(self,m,name='new'):
        m.create(name,offline=True)
        m.apply(name,m.lib.plan([self.k]),offline=True)
        return m.current(name)['packages'][self.k]

    def test_full_history_is_portable_and_delta_reuses_all_previous_archives(self):
        old=self.update('2.0')
        self.assertEqual(self.export_all(),2)
        first=self.path
        self.update('3.0')
        self.path=self.f.root/'delta.fmpack'
        self.assertEqual(self.export_all(first),1)
        info=packs.inspect_pack(self.path)
        self.assertCountEqual(info['reuse'],[old['sha256'],self.base['sha256']])
        target=self.f.manager('target')
        with self.assertRaisesRegex(Problem,'基包'):packs.import_pack(target,self.path)
        self.assertNotIn(self.k,target.lib.items)
        self.assertEqual(packs.import_pack(target,first),2)
        self.assertEqual(packs.import_pack(target,self.path),1)
        self.assertEqual(packs.import_pack(target,self.path),0)
        self.assertEqual(self.install(target),'2.0')
        for v in ('3.0','2.0','1.2'):
            target.install_version('new',self.k,v,offline=True)
            self.assertEqual(target.current('new')['packages'][self.k],v)
        with patch.object(target.lib,'rows',[target.lib.items[self.k]]):
            packs.export_pack(target,self.path)
        fresh=self.f.manager('second')
        self.assertEqual(packs.import_pack(fresh,self.path),3)
        self.assertEqual(self.install(fresh),'2.0')

    def test_recipe_only_bundle_is_offline_installable_with_or_without_create(self):
        self.update('2.0')
        self.export_profile()
        self.assertNotIn('history',packs.inspect_pack(self.path))
        for name in ('restored',None):
            target=self.f.manager(str(name))
            self.assertEqual(packs.import_pack(target,self.path,name),1)
            if name:self.assertEqual(target.current(name)['packages'][self.k],'2.0')
            self.assertEqual(self.install(self.f.manager(str(name))),'2.0')

    def test_full_export_from_recipe_only_store_keeps_all_available_versions(self):
        self.update('2.0')
        self.export_profile()
        source=self.f.manager('recipe')
        packs.import_pack(source,self.path)
        moved=self.f.root/'second.fmpack'
        with patch.object(source.lib,'rows',[source.lib.items[self.k],dict(self.base,modId=999,unavailable=True)]):
            self.assertEqual(packs.export_pack(source,moved),1)
        target=self.f.manager('target')
        self.assertEqual(packs.import_pack(target,moved),1)
        self.assertEqual(self.install(target),'2.0')

    def test_full_export_requires_a_usable_archive_for_every_entry(self):
        target=self.f.manager('empty')
        repository.commit_catalog(target,[self.base])
        with patch.object(target.lib,'rows',[self.base]):
            with self.assertRaisesRegex(Problem,'Fresh'):packs.export_pack(target,self.path)
        self.assertFalse(self.path.exists())

    def test_import_to_base_only_repository_keeps_base_as_default(self):
        target=self.f.manager('target')
        self.f.add(target)
        self.update('2.0')
        self.export_profile()
        packs.import_pack(target,self.path,'restored')
        self.assertEqual(target.current('restored')['packages'][self.k],'2.0')
        self.assertEqual(self.install(target),'1.2')
        target.install_version('new',self.k,'2.0',offline=True)
        self.assertEqual(target.current('new')['packages'][self.k],'2.0')

    def test_s3_history_is_shared_and_import_does_not_promote_new_pin(self):
        self.update('2.0')
        self.export_all()
        fake=fixtures.FakeS3()
        target=self.f.manager('cloud')
        self.f.s3(target,fake)
        packs.import_pack(target,self.path)
        self.update('3.0')
        self.export_profile()
        fake.clash=True
        packs.import_pack(target,self.path,'recipe')
        self.assertEqual(target.current('recipe')['packages'][self.k],'3.0')
        peer=self.f.manager('peer')
        self.f.s3(peer,fake)
        repository.refresh(peer)
        self.assertEqual(peer.install_plan(peer.lib.plan([self.k])).packages[0]['version'],'2.0')
        peer.create('custom')
        peer.install_version('custom',self.k,'3.0')
        self.assertEqual(peer.current('custom')['packages'][self.k],'3.0')
        self.assertIn(PREFIX+versions.INDEX,fake.objects)
        with patch.object(peer.cache,'connect',side_effect=AssertionError('UI touched S3')):
            packs.contents(peer,'all')
            packs.contents(peer,'preset','light')

    def test_legacy_s3_history_paths_are_replaced_by_portable_content_addresses(self):
        self.update('2.0')
        self.export_all()
        fake=fixtures.FakeS3()
        cloud=self.f.manager('cloud')
        self.f.s3(cloud,fake)
        packs.import_pack(cloud,self.path)
        raw,_=fake.objects[PREFIX+versions.INDEX]
        data=json.loads(raw)
        pin=data['packages'][self.k]['versions'][0]
        legacy='archives/legacy/Fresh.zip'
        fake.objects[PREFIX+legacy]=fake.objects.pop(PREFIX+pin['key'])
        pin['key']=legacy
        fake.objects[PREFIX+versions.INDEX]=json.dumps(data).encode(),{}
        peer=self.f.manager('peer')
        self.f.s3(peer,fake)
        with patch.object(peer.lib,'rows',[]):
            packs.export_pack(peer,self.path)
        portable=packs.inspect_pack(self.path)['history']['packages'][self.k]['versions'][0]
        self.assertEqual(portable['key'],repository.blob_key(portable))
        delta=self.f.root/'delta.fmpack'
        with patch.object(peer.lib,'rows',[]):
            self.assertEqual(packs.export_pack(peer,delta,base=self.path),0)
        self.assertEqual(packs.import_pack(cloud,delta),0)
        target=self.f.manager('target')
        packs.import_pack(target,self.path)
        self.assertEqual(self.install(target),'2.0')

    def test_same_version_different_digest_fails_before_catalog_or_blob_writes(self):
        self.update('2.0')
        self.export_profile()
        cloud=self.f.manager('cloud')
        fake=fixtures.FakeS3()
        self.f.s3(cloud,fake)
        packs.import_pack(cloud,self.path)
        fake.writes.clear()
        conflict=self.f.root/'conflict.fmpack'
        info=packs.inspect_pack(self.path)
        with ZipFile(self.f.arc,'a') as z:z.writestr('Fresh/new.txt','different content')
        item=info['recipe']['overrides'][self.k]
        item.update(sha256=digest(self.f.arc),bytes=self.f.arc.stat().st_size)
        item['key']=repository.blob_key(item)
        info['files'][self.k]=item['sha256']
        with ZipFile(conflict,'w') as z:
            z.writestr('manifest.json',json.dumps(info))
            z.write(self.f.arc,'files/'+item['sha256'])
        with self.assertRaisesRegex(Problem,'同一版本'):packs.import_pack(cloud,conflict)
        self.assertEqual(fake.writes,[])

    def test_history_and_payload_are_validated_before_any_publication(self):
        pin=self.update('2.0')
        self.export_all()
        target=self.f.manager('target')
        fake=fixtures.FakeS3()
        self.f.s3(target,fake)
        for case in ('key','base','digest','missing','payload','default'):
            with self.subTest(case=case):
                bad=self.f.root/'bad.fmpack'
                with ZipFile(self.path) as src,ZipFile(bad,'w') as dst:
                    info=json.loads(src.read('manifest.json'))
                    record=info['history']['packages'][self.k]
                    item=record['versions'][0]
                    if case=='key':item['key']='archives/other.zip'
                    if case=='base':record['base']='a'*64
                    if case=='digest':item['sha256']='b'*64
                    if case=='default':record['defaultSha256']='c'*64
                    dst.writestr('manifest.json',json.dumps(info))
                    for key in src.namelist():
                        if key=='manifest.json':continue
                        data=src.read(key)
                        if key=='files/'+pin['sha256']:
                            if case=='missing':continue
                            if case=='payload':data=bytes(len(data))
                        dst.writestr(key,data)
                with self.assertRaises(Problem):packs.import_pack(target,bad)
                self.assertEqual(fake.writes,[])
