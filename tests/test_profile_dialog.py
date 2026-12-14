import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop import Window, create_root
from manager import Manager, Problem


class ProfileDialogTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.m=Manager(home=base/'local',game=base/'game',seed=None,
                       saves_root=base/'Saves',log=lambda _:None)
        # Distinguish a real clone from a new blank profile without fetching mods.
        self.m.create('原配置',chinese=False)
        self.before=self.m.state('原配置')
        self.root=create_root()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ui=Window(self.root,self.m)
        self.root.update()
        popup=patch('tkinter.messagebox.showerror')
        self.popup=popup.start()
        self.addCleanup(popup.stop)

    def open_dialog(self,clone=False):
        dialog=self.ui.create(clone)
        self.root.update()
        self.assertTrue(dialog.win.winfo_exists())
        return dialog

    def submit(self,dialog,name):
        dialog.name.set(name)
        self.root.update()
        dialog.submit_btn.invoke()
        deadline=time.monotonic()+8
        self.root.update()
        while self.ui.busy and time.monotonic()<deadline:
            time.sleep(.01)
            self.root.update()
        self.assertFalse(self.ui.busy)
        self.popup.assert_not_called()

    def assert_unchanged(self):
        self.assertEqual(self.m.names(),['原配置'])
        self.assertEqual(self.m.state('原配置'),self.before)
        self.assertEqual(self.m.default(),'原配置')
        self.assertEqual(self.ui.active,'原配置')

    def test_invalid_names_stay_in_dialog(self):
        dialog=self.open_dialog()
        with patch.object(self.m,'create',wraps=self.m.create) as create:
            for name in ('','   ','原配置','../越界','农场:测试','农'*49):
                with self.subTest(name=name):
                    self.submit(dialog,name)
                    self.assertTrue(dialog.win.winfo_exists())
                    if name.strip():
                        self.assertTrue(dialog.error.get().strip())
                    else:
                        self.assertTrue(dialog.error.get() or dialog.submit_btn.instate(['disabled']))
                    self.assert_unchanged()
            create.assert_not_called()
        dialog.close()

    def test_create_and_switch(self):
        dialog=self.open_dialog()
        self.submit(dialog,'春日农场')
        self.assertFalse(dialog.win.winfo_exists())
        self.assertEqual(self.ui.active,'春日农场')
        self.assertEqual(self.m.default(),'春日农场')
        self.assertEqual(self.m.current('春日农场')['roots'],[])
        self.assertTrue(self.m.current('春日农场')['chinese'])
        self.assertEqual(self.m.state('原配置'),self.before)
        self.assertFalse(self.ui.dirty())
        self.assertFalse(self.m.saves.root.exists())

    def test_clone_uses_source_and_own_release(self):
        dialog=self.open_dialog(clone=True)
        self.submit(dialog,'农场副本')
        self.assertFalse(dialog.win.winfo_exists())
        self.assertEqual(self.ui.active,'农场副本')
        self.assertEqual(self.m.default(),'农场副本')
        self.assertFalse(self.m.current('农场副本')['chinese'])
        self.assertNotEqual(self.m.release('原配置'),self.m.release('农场副本'))
        self.assertEqual(self.m.state('原配置'),self.before)
        self.assertFalse(self.m.saves.root.exists())

    def test_cancel_leaves_selection_untouched(self):
        for clone in (False,True):
            with self.subTest(clone=clone):
                dialog=self.open_dialog(clone)
                dialog.name.set('不保存')
                dialog.cancel_btn.invoke()
                self.root.update()
                self.assertFalse(dialog.win.winfo_exists())
                self.assert_unchanged()

    def test_failed_creation_can_retry_in_same_dialog(self):
        dialog=self.open_dialog()
        with patch('saves.deploy',side_effect=Problem('测试失败')):
            self.submit(dialog,'再试一次')
        self.assertTrue(dialog.win.winfo_exists())
        self.assertTrue(dialog.error.get().strip())
        self.assertEqual(dialog.entry.get(),'再试一次')
        self.assertFalse(self.m.profile('再试一次').exists())
        self.assert_unchanged()
        self.submit(dialog,'再试一次')
        self.assertFalse(dialog.win.winfo_exists())
        self.assertEqual(self.ui.active,'再试一次')

    def test_suggested_copy_name_and_preset_handoff(self):
        self.m.create('原配置 - 副本')
        dialog=self.open_dialog(True)
        self.assertEqual(dialog.name.get(),'原配置 - 副本 2')
        self.assertTrue(dialog.entry.selection_present())
        dialog.close()
        dialog=self.open_dialog()
        dialog.name.set('春季联机')
        with patch.object(self.ui,'presets') as show:
            dialog.presets.invoke()
            show.assert_called_once()
            show.return_value.name.set.assert_called_once_with('春季联机')
        self.assertFalse(dialog.win.winfo_exists())
        self.assertEqual(self.m.default(),'原配置')


if __name__=='__main__':unittest.main()
