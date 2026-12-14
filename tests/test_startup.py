"""Tests use an in-memory registry and never modify computer startup settings."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import startup


class FakeRegistry:
    HKEY_CURRENT_USER=object()
    KEY_QUERY_VALUE=1
    KEY_SET_VALUE=2
    REG_SZ=1

    def __init__(self):
        self.exists=False
        self.values={}
        self.writes=[]

    def OpenKey(self,hive,path,reserved,access):
        assert hive is self.HKEY_CURRENT_USER
        assert path==r'Software\Microsoft\Windows\CurrentVersion\Run'
        assert reserved==0 and access in (1,3)
        if not self.exists:raise FileNotFoundError()
        return nullcontext(access)

    def CreateKeyEx(self,*args):
        self.exists=True
        return self.OpenKey(*args)

    def QueryValueEx(self,access,name):
        assert access & self.KEY_QUERY_VALUE
        if name not in self.values:raise FileNotFoundError()
        return self.values[name]

    def SetValueEx(self,access,name,reserved,kind,value):
        assert access & self.KEY_SET_VALUE
        self.writes.append(name)
        self.values[name]=(value,kind)

    def DeleteValue(self,access,name):
        assert access & self.KEY_SET_VALUE
        self.writes.append(name)
        del self.values[name]


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.reg=FakeRegistry()
        mock=patch.object(startup,'winreg',self.reg)
        mock.start()
        self.addCleanup(mock.stop)

    def test_absent_read_and_disable_do_not_create_key(self):
        self.assertFalse(startup.get_enabled())
        startup.set_enabled(False)
        self.assertFalse(self.reg.exists)
        self.assertFalse(self.reg.writes)

    def test_frozen_idempotent_and_current_user_only(self):
        path=Path.cwd()/'测试 目录'/'FarmMods.exe'
        self.reg.values['OtherApp']=('other',1)
        with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',str(path)), \
             patch.object(Path,'is_file',return_value=True):
            startup.set_enabled(True)
            self.assertEqual(self.reg.values['FarmMods'],(f'"{path}"',1))
            self.assertTrue(startup.get_enabled())
            startup.set_enabled(True)
            startup.set_enabled(False)
            startup.set_enabled(False)
            self.assertFalse(startup.get_enabled())
        self.assertEqual(self.reg.writes,['FarmMods','FarmMods'])
        self.assertEqual(self.reg.values,{'OtherApp':('other',1)})

    def test_source_uses_pythonw_and_absolute_script(self):
        folder=Path.cwd()/'Python 空格'
        pythonw=folder/'pythonw.exe'
        script=Path(startup.__file__).absolute().with_name('start.pyw')
        with patch.object(sys,'frozen',False,create=True),patch.object(sys,'executable',str(folder/'python.exe')), \
             patch.object(Path,'is_file',return_value=True):
            startup.set_enabled(True)
            self.assertEqual(self.reg.values['FarmMods'],(f'"{pythonw}" "{script}"',1))
            startup.set_enabled(False)

    def test_other_installation_or_type_never_overwritten(self):
        self.reg.exists=True
        for entry in [('other',1),(startup._command()+' --anything',1),(startup._command(),2)]:
            with self.subTest(entry=entry):
                self.reg.values['FarmMods']=entry
                with self.assertRaises(startup.StartupError):startup.get_enabled()
                for enabled in (False,True):
                    with self.assertRaises(startup.StartupError):startup.set_enabled(enabled)
                self.assertEqual(self.reg.values['FarmMods'],entry)
        self.assertFalse(self.reg.writes)

    def test_changed_while_opening_does_not_delete_other_value(self):
        self.reg.exists=True
        with patch.object(self.reg,'QueryValueEx',side_effect=[(startup._command(),1),('stale',1)]):
            with self.assertRaises(startup.StartupError):startup.set_enabled(False)
        self.assertFalse(self.reg.writes)

    def test_permission_errors_and_missing_launcher(self):
        with patch.object(self.reg,'OpenKey',side_effect=PermissionError()):
            with self.assertRaises(startup.StartupError):startup.get_enabled()
        with patch.object(self.reg,'CreateKeyEx',side_effect=PermissionError()), \
             patch.object(Path,'is_file',return_value=True):
            with self.assertRaises(startup.StartupError):startup.set_enabled(True)
        with patch.object(Path,'is_file',return_value=False):
            with self.assertRaises(startup.StartupError):startup.set_enabled(True)
        self.assertFalse(self.reg.writes)


if __name__=='__main__':unittest.main()
