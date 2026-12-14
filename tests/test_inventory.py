import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

from desktop import Window,create_root
from manager import Manager,PREFIX,write
from repository import Storage,available_packages,blob_key,configure


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        self.m=Manager(home=base/'local',game=base/'game',seed=None,saves_root=base/'Saves')
        self.folder=Path(self.m.cache.storage.folder)
        self.speed=self.m.lib.items['2736']

    def put(self,entry,legacy=False):
        path=self.folder/(entry['key'] if legacy else blob_key(entry))
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('wb') as f:f.truncate(entry['bytes'])
        return path

    def window(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        root.update()
        return ui

    def test_empty_then_partial_then_switch_and_keep_profile_draft(self):
        ui=self.window()
        self.assertFalse(ui.tree.get_children())
        self.assertIsNone(ui.current_key)
        self.assertEqual(ui.repo_btn['text'],'本地仓库')
        self.assertEqual(ui.empty.winfo_manager(),'place')
        self.assertFalse(ui.right.winfo_manager())
        ui.term.set('3753')
        self.assertFalse(ui.tree.get_children())
        ui.term.set('')
        presets=ui.presets()
        self.assertFalse(presets.tree.get_children())
        self.assertTrue(presets.create_btn.instate(['disabled']))
        presets.close()
        panel=ui.warehouse()
        self.assertNotIn('183',panel.size['text'])
        self.assertTrue(panel.export_btn.instate(['disabled']))
        panel.close()
        self.put(self.speed)
        self.put(self.m.lib.items['1915'],legacy=True)
        self.put(self.m.lib.items['3753']).write_bytes(b'broken')
        ui.refresh_library()
        self.assertEqual(ui.tree.get_children(),('2736',))
        self.assertEqual(ui.repo_btn['text'],'本地仓库 · 2')
        self.assertEqual(ui.tree.set('2736','zh'),'未入库')
        self.assertEqual(ui.right.winfo_manager(),'pack')
        ui.toggle()
        configure(self.m,Storage('local',str(self.folder.parent/'empty'),'',''))
        ui.refresh_library()
        self.assertFalse(ui.tree.get_children())
        self.assertEqual(ui.selected,['2736'])
        ui.tabs['已选择'].invoke()
        self.assertEqual(ui.tree.get_children(),('2736',))
        ui.toggle()
        self.assertFalse(ui.selected)

    def test_search_does_not_unhide_missing_siblings(self):
        self.put(self.m.lib.items['3753'])
        self.put(self.m.lib.items['f136000'])
        ui=self.window()
        self.assertTrue(ui.tree.exists('f136000'))
        self.assertFalse(ui.tree.exists('f135999'))
        self.assertIn('1 项',ui.tree.item('3753','text'))
        ui.term.set('f135999')
        self.assertFalse(ui.tree.get_children())

    def test_default_update_without_initial_package(self):
        pin=dict(version='7.9',sha256='d'*64,bytes=123,fileName='speed.zip',updateSource='S3',updateFileId=123)
        pin['key']=blob_key(pin)
        self.put(pin)
        write(self.folder/'versions.json',dict(format=1,packages={'2736':dict(base=self.speed['sha256'],versions=[pin])}))
        self.assertEqual(available_packages(self.m.cache,self.m.lib.rows),{'2736'})

    def test_s3_listing_and_empty_result_do_not_download_archives(self):
        cache=self.m.cache
        cache.storage=Storage('s3',str(self.folder),'https://example.com','test-bucket')
        cache.remote=Mock()
        cache.remote.list_objects.return_value=[]
        self.assertFalse(available_packages(cache,self.m.lib.rows))
        cache.remote.list_objects.return_value=[
            SimpleNamespace(object_name=PREFIX+key,size=self.speed['bytes'])
            for key in (self.speed['key'],blob_key(self.speed))]
        self.assertEqual(available_packages(cache,self.m.lib.rows),{'2736'})
        cache.remote.get_object.assert_not_called()

    def test_old_remote_result_cannot_repopulate_new_empty_store(self):
        ui=self.window()
        local=self.m.cache.storage
        self.m.cache.storage=Storage('s3',local.folder,'https://example.com','test-bucket')
        with patch('desktop.available_packages',return_value={'2736'}):
            ui.refresh_stock()
            event=ui.events.get(timeout=3)
        self.m.cache.storage=local
        ui.refresh_library()
        ui.events.put(event)
        ui.root.after_cancel(ui.poll_job)
        ui.poll()
        self.assertFalse(ui.stock)
        self.assertFalse(ui.tree.get_children())
