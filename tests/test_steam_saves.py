"""Steam switching and cache browsing, limited to temporary game directories."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from desktop import Window, create_root
from manager import Manager, Problem
from sdv import run
from steam_saves import AUTOCLOUD, Inventory, UNKNOWN, account

SLOT='farm_123'
ONE='10203040'
TWO='50607080'
DATA=b'<SaveGame><uniqueIDForThisGame>123</uniqueIDForThisGame></SaveGame>'


def summary(year):
    return (f'<Farmer><name>Sunny</name><farmName>Orchard</farmName><yearForSaveGame>{year}</yearForSaveGame>'
            '<seasonForSaveGame>0</seasonForSaveGame><dayOfMonthForSaveGame>23</dayOfMonthForSaveGame></Farmer>').encode()


class SteamSaves(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.m=Manager(home=base/'manager',saves_root=base/'Saves',game=base/'game',log=lambda _:None)
        self.m.create('甲')
        self.m.create('乙')
        self.store=self.m.saves
        self.store.steam=base/'steam'
        self.marker=self.store.root/'steam_autocloud.vdf'
        self.live=self.store.root/SLOT
        self.live.mkdir(parents=True)
        (self.live/SLOT).write_bytes(DATA)
        (self.live/'SaveGameInfo').write_bytes(summary(4))
        self.switch(ONE)

    def switch(self,uid):
        self.marker.write_text('"steam_autocloud.vdf"\n{\n\t"accountid"\t\t"'+uid+'"\n}\n',encoding='utf-8')

    def caches(self):
        (self.live/SLOT).rename(self.live/(SLOT+'_old'))
        (self.live/SLOT).mkdir()
        a=self.store.steam/'userdata'/ONE/AUTOCLOUD/SLOT
        b=self.store.steam/'userdata'/TWO/AUTOCLOUD/SLOT/SLOT
        for d in (a,b):
            d.mkdir(parents=True)
            (d/SLOT).write_bytes(DATA)
        (b/'SaveGameInfo').write_bytes(summary(7))
        login=self.store.steam/'config'/'loginusers.vdf'
        login.parent.mkdir()
        login.write_text('"users"\n{\n' + ''.join(
            f'"{76561197960265728+int(uid)}"\n{{\n"AccountName" "not-for-display"\n"PersonaName" "{name}"\n}}\n'
            for uid,name in [(ONE,'星光'),(TWO,'远山')])+'}',encoding='utf-8')
        return a,b

    def test_live_switch_same_slot_separate_bindings_and_backup(self):
        s=self.store
        s.assign(SLOT,'甲')
        one=s.key(SLOT)
        self.switch(TWO)
        self.assertFalse(s.get(SLOT).profile)
        s.assign(SLOT,'乙')
        two=s.key(SLOT)
        self.assertNotEqual(one,two)
        self.assertEqual(s.get(SLOT).profile,'乙')
        with zipfile.ZipFile(s.backup(SLOT)) as z:
            self.assertIn('save-links/'+two.name,z.namelist())
            self.assertNotIn('save-links/'+one.name,z.namelist())
        self.switch(ONE)
        self.assertEqual(s.get(SLOT).profile,'甲')
        self.assertEqual((self.live/SLOT).read_bytes(),DATA)

    def test_stale_selection_refuses_writes(self):
        self.switch(TWO)
        for f,args in [(self.store.assign,('甲',)),(self.store.clone,('甲',)),(self.store.backup,())]:
            with self.assertRaisesRegex(Problem,'账号已变化'):
                f(SLOT,*args,expected=ONE)
        self.assertFalse(self.store.links.exists())
        self.assertFalse(self.store.backups.exists())

    def test_legacy_association_needs_confirmation_only_with_marker(self):
        self.marker.unlink()
        self.store.assign(SLOT,'甲')
        legacy=self.store.key(SLOT)
        self.switch(ONE)
        row=Inventory(self.store).rows[0]
        self.assertEqual(row.status,'旧关联待确认')
        self.assertFalse(row.live.profile)
        self.store.assign(SLOT,'乙')
        self.assertEqual(self.store.get(SLOT).profile,'乙')
        self.assertTrue(legacy.exists())
        self.marker.unlink()
        self.assertEqual(self.store.get(SLOT).profile,'甲')

    def test_malformed_marker_cannot_inherit_or_write(self):
        self.store.assign(SLOT,'甲')
        for uid in ('0','4294967296','abc','..',''):
            self.switch(uid)
            self.assertEqual(account(self.store.root),UNKNOWN)
            self.assertFalse(self.store.get(SLOT).profile)
            with self.assertRaises(Problem):self.store.assign(SLOT,'乙')

    def test_different_accounts_and_nested_cache(self):
        a,b=self.caches()
        inv=Inventory(self.store)
        self.assertEqual(len(inv.rows),2)
        live,cache=inv.rows
        self.assertEqual(live.cached.folder,a)
        self.assertEqual(live.status,'主档在缓存')
        self.assertIn('同名文件夹',live.hint)
        self.assertEqual(cache.folder,b)
        self.assertTrue(cache.cached.nested)
        self.assertIsNone(cache.live)
        self.assertIn('星光',inv.label(ONE))
        self.assertIn('远山',inv.label(TWO))
        self.assertNotIn('not-for-display',inv.label(TWO))
        self.assertNotEqual(cache.key,live.key)
        with self.assertRaises(Problem):self.store.assign(cache.key,'甲')
        with self.assertRaises(Problem):self.store.assign(SLOT,'甲')
        self.assertFalse(self.store.links.exists())

    def test_cli_cache_is_opt_in(self):
        self.caches()
        with patch('sdv.Manager',return_value=self.m):
            for args,expected in [([],1),(['--all-steam'],2)]:
                out=io.StringIO()
                with redirect_stdout(out):run(['saves',*args])
                self.assertEqual(out.getvalue().count(SLOT),expected)
                self.assertIn('主档在缓存',out.getvalue())
                self.assertEqual('远山' in out.getvalue(),expected==2)

    def test_filter_and_cache_actions_read_only(self):
        self.caches()
        root=create_root()
        root.withdraw()
        self.addCleanup(root.destroy)
        ui=Window(root,self.m)
        dialog=ui.manage_saves()
        root.update()
        keys=dialog.tree.get_children()
        self.assertEqual(len(keys),2)
        for year,k in zip([4,7],keys):
            dialog.tree.selection_set(k)
            root.update()
            self.assertTrue(dialog.tree.set(k,'date').startswith(str(year)))
            self.assertTrue(all(b.instate(['disabled']) for b in dialog.actions.values()))
            dialog.run('bind')
            self.assertFalse(ui.busy)
        dialog.filter.current(dialog.scopes.index(TWO))
        dialog.filter.event_generate('<<ComboboxSelected>>')
        root.update()
        self.assertEqual(dialog.tree.get_children(),(keys[1],))
        self.assertIn('嵌套',dialog.detail.get())
        self.assertFalse(self.store.links.exists())
        dialog.close()


if __name__=='__main__':unittest.main()
