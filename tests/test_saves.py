import io
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import zipfile

from manager import Manager, Problem
from saves import PLUGIN
from desktop import Window, create_root
from sdv import run

SLOT='测试农场_123'
DATA=b'<SaveGame><uniqueIDForThisGame>123</uniqueIDForThisGame><other>123</other></SaveGame>'
INFO=b'<Farmer><name>Test</name><farmName>Orchard</farmName><yearForSaveGame>2</yearForSaveGame><seasonForSaveGame>1</seasonForSaveGame><dayOfMonthForSaveGame>4</dayOfMonthForSaveGame></Farmer>'


class SaveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/'fake'/'Saves'
        self.m=Manager(home=self.base/'manager',saves_root=self.root,log=lambda _:None,game=self.base)
        self.m.create('甲')
        self.m.create('乙')
        self.s=self.m.saves
        self.src=self.root/SLOT
        self.src.mkdir(parents=True)
        (self.src/SLOT).write_bytes(DATA)
        (self.src/(SLOT+'_old')).write_bytes(DATA)
        (self.src/'SaveGameInfo').write_bytes(INFO)
        (self.src/'SaveGameInfo_old').write_bytes(INFO)
        (self.src/'mod').mkdir()
        (self.src/'mod'/'data.json').write_bytes(b'{}')
        (self.root/'Empty_012').mkdir()
        (self.base/'StardewModdingAPI.exe').touch()

    def contents(self):
        return {f.relative_to(self.src):f.read_bytes() for f in self.src.rglob('*') if f.is_file()}

    def test_technical_patch_is_not_a_missing_expansion(self):
        self.s._bind(SLOT,'甲',{'18176':'2.9.2','5787':'3.0.9','f153588':'3.0.6'})
        self.assertEqual(self.s.missing(self.s.get(SLOT),{'5787'}),['爬行动物学家诺拉'])

    def test_map_warnings_for_bound_profile_only(self):
        self.s.assign(SLOT,'甲')
        self.assertFalse(self.s.warnings('乙',{'f136000'}))
        self.assertIn('爷爷的农场',self.s.warnings('甲',{'f136000'})[0])
        self.s._bind(SLOT,'甲',{'f136000':'1.0'})
        self.assertFalse(self.s.warnings('甲',{'f136000'}))
        warnings=self.s.warnings('甲',{'f135999'})
        self.assertEqual(len(warnings),1)
        self.assertIn('边境农场',warnings[0])
        self.assertIn('爷爷的农场',warnings[0])
        self.assertIn('不替换农场',self.s.warnings('甲',{})[0])

    def test_bind_transfer_and_unbind(self):
        orig=self.contents()
        self.assertEqual([s.name for s in self.s.scan()],[SLOT])
        self.assertFalse(self.s.get(SLOT).profile)
        self.s.assign(SLOT,'甲')
        self.assertEqual(self.s.get(SLOT).profile,'甲')
        self.m.create('丙','甲')
        self.assertEqual(self.s.get(SLOT).profile,'甲')
        self.s.assign(SLOT,'乙')
        self.assertEqual(self.s.get(SLOT).profile,'乙')
        self.s.assign(SLOT,'')
        self.assertFalse(self.s.get(SLOT).profile)
        self.assertEqual(self.contents(),orig)
        self.assertEqual(len(list(self.s.backups.rglob('*.zip'))),2)
        for name in ('../abc',SLOT+'/..','Empty_012'):
            with self.assertRaises(Problem):self.s.assign(name,'甲')
        with self.assertRaises(Problem):self.s.assign(SLOT,'未知')

    def test_clone_rewrites_only_world_id(self):
        self.s.assign(SLOT,'甲')
        original=self.contents()
        target=self.s.clone(SLOT,'乙')
        newid=target.split('_')[-1].encode()
        self.assertNotEqual(newid,b'123')
        self.assertEqual(self.s.get(SLOT).profile,'甲')
        self.assertEqual(self.s.get(target).profile,'乙')
        self.assertEqual(self.contents(),original)
        for suffix in ('','_old'):
            self.assertEqual((self.root/target/(target+suffix)).read_bytes(),DATA.replace(b'123',newid,1))
            self.assertEqual((self.root/target/('SaveGameInfo'+suffix)).read_bytes(),INFO)
        self.assertEqual((self.root/target/'mod/data.json').read_bytes(),b'{}')

    def test_clone_fails_closed(self):
        for invalid in (b'bad',DATA.replace(b'123',b'222')):
            (self.src/(SLOT+'_old')).write_bytes(invalid)
            with self.assertRaises(Problem):self.s.clone(SLOT,'乙')
            self.assertEqual(len(self.s.scan()),1)
            self.assertFalse(self.s.links.exists())
        (self.src/SLOT).unlink()
        self.assertTrue(self.s.get(SLOT).status)
        with self.assertRaises(Problem):self.s.clone(SLOT,'乙')

    def test_backup_and_failed_change(self):
        self.s.assign(SLOT,'甲')
        rev=self.m.state('甲')
        with patch('zipfile.ZipFile.testzip',return_value='damaged'):
            with self.assertRaises(Problem):self.m.apply('甲',self.m.lib.plan([]))
        self.assertEqual(self.m.state('甲'),rev)
        self.assertFalse(list(self.s.backups.rglob('*.zip')))
        self.m.apply('乙',self.m.lib.plan([]))
        self.assertFalse(list(self.s.backups.rglob('*.zip')))
        self.m.apply('甲',self.m.lib.plan([]))
        self.m.rollback('甲')
        zips=list(self.s.backups.rglob('*.zip'))
        self.assertEqual(len(zips),2)
        for path in zips:
            with zipfile.ZipFile(path) as z:
                self.assertIn('profile.json',z.namelist())
                self.assertIn('save-links/'+self.s.key(SLOT).name,z.namelist())
                for f,b in self.contents().items():
                    self.assertEqual(z.read('Saves/'+SLOT+'/'+f.as_posix()),b)

    def test_unreadable_steam_marker_prevents_skipped_backup(self):
        marker=self.root/'steam_autocloud.vdf'
        marker.write_text('"accountid" "123"')
        self.s.assign(SLOT,'甲')
        rev=self.m.state('甲')
        marker.write_text('incomplete')
        self.assertFalse(self.s.get(SLOT).profile)  # read-only inventory still works
        with self.assertRaisesRegex(Problem,'账号标记'):self.s.before_change('甲','apply')
        with self.assertRaisesRegex(Problem,'账号标记'):self.s.warnings('甲',{})
        with self.assertRaisesRegex(Problem,'账号标记'):self.m.apply('甲',self.m.lib.plan([]))
        self.assertEqual(self.m.state('甲'),rev)
        self.assertFalse(list(self.s.backups.rglob('*.zip')))
        marker.write_text('"accountid" "123"')
        self.assertEqual(self.s.before_change('甲','apply'),'123')
        self.assertEqual(len(list(self.s.backups.rglob('*.zip'))),1)

    def test_account_change_during_zip_verification_discards_backup(self):
        marker=self.root/'steam_autocloud.vdf'
        marker.write_text('"accountid" "123"')
        self.s.assign(SLOT,'甲')
        def switch_account():
            marker.write_text('"accountid" "456"')
        with patch('zipfile.ZipFile.testzip',side_effect=switch_account):
            with self.assertRaisesRegex(Problem,'账号已变化'):self.s.before_change('甲','rollback')
        self.assertFalse(list(self.s.backups.rglob('*.zip')))
        self.assertFalse(list(self.s.backups.rglob('*.part')))

    def test_account_change_before_scanning_does_not_hide_binding(self):
        with patch('saves.account',side_effect=['123','456','456','456']):
            with self.assertRaisesRegex(Problem,'账号已变化'):self.s.before_change('甲','apply')

    def test_legacy_launch_and_missing_content(self):
        plugin=self.m.release('甲')/'Mods'/PLUGIN/(PLUGIN+'.dll')
        plugin.unlink()
        (self.src/SLOT).write_bytes(DATA.replace(b'<other>',b'<other>FlashShifter.StardewValleyExpandedCP'))
        self.s.assign(SLOT,'甲')
        self.assertTrue(self.s.warnings('甲',{}))
        self.assertFalse(self.s.warnings('甲',{'3753':'1'}))
        self.assertFalse(self.s.warnings('乙',{}))
        with patch('manager.subprocess.Popen') as start:
            self.m.launch('甲',dry=True)
            self.assertFalse(plugin.exists())
            with self.assertRaises(Problem):self.m.launch('甲')
            start.assert_not_called()
            self.m.launch('甲',allow_missing=True)
            self.assertTrue(plugin.is_file())
            start.assert_called_once()
        self.s.assign(SLOT,'')
        self.s.assign(SLOT,'乙')
        self.assertTrue(self.s.warnings('乙',{}))

    def test_cli(self):
        out=io.StringIO()
        with patch('sdv.Manager',return_value=self.m),redirect_stdout(out):
            run(['saves'])
            run(['bind',SLOT,'-p','甲'])
            run(['clone-save',SLOT,'-p','乙'])
            run(['backup',SLOT])
            run(['unbind',SLOT])
        self.assertIn('未分配',out.getvalue())
        self.assertEqual(sorted(s.profile for s in self.s.scan()),['','乙'])

    def test_dialog(self):
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        dialog=ui.manage_saves()
        root.update()
        self.assertEqual(dialog.tree.get_children(),(SLOT,))
        self.assertIn('Orchard',dialog.tree.set(SLOT,'farm'))
        self.assertEqual(dialog.tree.set(SLOT,'date'),'2 年 夏 4 日')
        with patch('save_window.messagebox.askokcancel',return_value=True):
            dialog.actions['bind'].invoke()
            deadline=time.monotonic()+5
            while ui.busy and time.monotonic()<deadline:
                root.update()
                time.sleep(.01)
        self.assertFalse(ui.busy)
        self.assertEqual(dialog.tree.set(SLOT,'owner'),'甲')
        dialog.close()
        self.assertIn('1 个存档',ui.status.get())


if __name__=='__main__':unittest.main()
