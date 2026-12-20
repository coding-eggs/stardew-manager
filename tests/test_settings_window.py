"""Exercise real Tk callbacks with an isolated profile and a mocked login preference."""
from pathlib import Path
import ctypes
import os
import tempfile
import tkinter as tk
import time
import unittest
from unittest.mock import patch

from desktop import Window, create_root
from manager import Manager
from startup import StartupError


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name).resolve()
        self.target=base/'我的配置'
        self.m=Manager(home=base/'local',game=base/'game',seed=None,saves_root=base/'Saves')
        self.original=self.m.folder
        self.root=create_root()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ui=Window(self.root,self.m)
        self.root.update()
        self.read=self.mock('startup.get_enabled',return_value=False)
        self.write=self.mock('startup.set_enabled')
        self.popup=self.mock('tkinter.messagebox.showerror')

    def mock(self,name,**kwargs):
        p=patch(name,**kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def save(self,dialog):
        self.assertTrue(dialog.submit_btn.instate(['!disabled']))
        dialog.submit_btn.invoke()
        deadline=time.monotonic()+7
        while self.ui.busy and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.ui.busy)
        self.popup.assert_not_called()

    @unittest.skipUnless(os.name=='nt','Requires Windows DPAPI')
    def test_nexus_account_panel(self):
        import nexus_credentials as nexus
        def click(button):
            button.invoke()
            deadline=time.monotonic()+6
            while self.ui.busy and time.monotonic()<deadline:
                self.root.update()
                time.sleep(.01)
            self.assertFalse(self.ui.busy)
        with patch.dict(os.environ,LOCALAPPDATA=str(self.m.home),NEXUS_API_KEY='',
                        SDV_CREDENTIALS=str(self.m.home/'no-file')), \
                patch('update_sources._metadata',return_value={'name':'Farmer','is_premium':False}) as api:
            self.ui.settings_dialog().nexus_btn.invoke()
            dialog=self.ui.profile_dialog
            self.assertTrue(dialog.entry.cget('show'))
            self.assertTrue(dialog.save_btn.instate(['disabled']))
            dialog.key.set('placeholder-key')
            click(dialog.verify_btn)
            self.assertFalse(nexus.path().exists())
            self.assertIn('普通账号',dialog.account.cget('text'))
            click(dialog.save_btn)
            self.assertEqual(dialog.key.get(),'')
            self.assertEqual(nexus.api_key(),'placeholder-key')
            dialog.back_btn.invoke()
            self.ui.profile_dialog.nexus_btn.invoke()
            dialog=self.ui.profile_dialog
            self.assertFalse(dialog.key.get())
            self.assertIn('加密',dialog.origin.cget('text'))
            api.return_value={'name':'Farmer','is_premium':True}
            click(dialog.verify_btn)
            self.assertIn('Premium',dialog.account.cget('text'))
            with patch('tkinter.messagebox.askyesno',side_effect=[False,True]):
                click(dialog.clear_btn)
                self.assertTrue(nexus.path().exists())
                click(dialog.clear_btn)
                self.assertFalse(nexus.path().exists())
            dialog.close()
            self.assertIsNone(self.ui.profile_dialog)

    def test_cancel_writes_nothing(self):
        dialog=self.ui.settings_dialog()
        self.assertEqual(Path(dialog.folder.get()),self.original)
        self.assertTrue(dialog.submit_btn.instate(['disabled']))
        with patch('tkinter.filedialog.askdirectory',return_value=str(self.target)):
            dialog.browse_btn.invoke()
        dialog.switch.invoke()
        self.assertEqual(Path(dialog.folder.get()),self.target)
        self.assertTrue(dialog.autostart.get())
        dialog.cancel_btn.invoke()
        self.assertIsNone(self.ui.profile_dialog)
        self.assertFalse(self.target.exists())
        self.write.assert_not_called()

    def wait_release(self,dialog):
        deadline=time.monotonic()+3
        while dialog.release_ticket is not None and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.01)
        self.assertIsNone(dialog.release_ticket)

    def test_release_check_is_explicit_and_does_not_block_edits(self):
        request=self.mock('app_updates.request',return_value=dict(
            tag_name='v10.0.0',prerelease=False,draft=False,html_url='https://example.invalid'))
        browser=self.mock('webbrowser.open',return_value=True)
        dialog=self.ui.settings_dialog()
        request.assert_not_called()
        dialog.release_btn.invoke()
        dialog.release_btn.invoke()
        self.assertFalse(self.ui.busy)
        dialog.switch.invoke()
        self.wait_release(dialog)
        request.assert_called_once()
        browser.assert_not_called()
        self.assertIn('v10.0.0',dialog.release_note.cget('text'))
        self.assertTrue(dialog.submit_btn.instate(['!disabled']))
        dialog.release_btn.invoke()
        browser.assert_called_once_with('https://github.com/coding-eggs/stardew-manager/releases/tag/v10.0.0')
        dialog.cancel_btn.invoke()
        self.write.assert_not_called()

    def test_release_check_can_retry_and_ignores_closed_dialogs(self):
        self.mock('app_updates.newer_tag',side_effect=[OSError('offline'),None])
        with patch('app_updates.start_check') as start:
            old=self.ui.settings_dialog()
            old.release_btn.invoke()
            ticket=old.release_ticket
            start.assert_called_once()
            old.cancel_btn.invoke()
        dialog=self.ui.settings_dialog()
        self.ui.events.put(('app-release',(ticket,'v10.0.0','')))
        dialog.release_btn.invoke()
        self.wait_release(dialog)
        self.assertIn('失败',dialog.release_note.cget('text'))
        dialog.release_btn.invoke()
        self.wait_release(dialog)
        self.assertIn('已是最新',dialog.release_note.cget('text'))
        self.assertTrue(dialog.submit_btn.instate(['disabled']))
        dialog.cancel_btn.invoke()

    def test_startup_check_shared_with_settings_and_deferred_install(self):
        self.mock('app_updates.supported',return_value=True)
        check=self.mock('app_updates.start_check')
        install=self.mock('app_updates.install',side_effect=OSError('network'))
        self.ui.app_ticket=object()
        dialog=self.ui.settings_dialog()
        check.assert_not_called()
        self.ui.events.put(('app-release',(self.ui.app_ticket,'v99.0.0','')))
        self.wait_release(dialog)
        self.assertEqual(dialog.release_btn.cget('text'),'立即更新')
        self.assertEqual(self.ui.app_banner.winfo_manager(),'pack')
        dialog.switch.invoke()
        dialog.release_btn.invoke()
        self.assertIs(self.ui.profile_dialog,dialog)
        dialog.close()
        self.ui.hide_app_update()
        self.assertFalse(self.ui.app_banner.winfo_manager())
        install.assert_not_called()
        dialog=self.ui.settings_dialog()
        dialog.release_btn.invoke()
        deadline=time.monotonic()+4
        while self.ui.busy and time.monotonic()<deadline:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.ui.busy)
        self.assertIsNone(self.ui.profile_dialog)
        self.popup.assert_called_once()
        install.assert_called_once()
        self.assertEqual(install.call_args.args[0],'v99.0.0')
        self.write.assert_not_called()

    def test_banner_protects_unapplied_profile_edits(self):
        install=self.mock('app_updates.install')
        info=self.mock('tkinter.messagebox.showinfo')
        self.ui.show_app_update('v99.0.0')
        self.ui.zh.set(not self.ui.zh.get())
        self.ui.app_install_btn.invoke()
        info.assert_called_once()
        install.assert_not_called()

    def test_banner_restarts_only_after_install_handoff(self):
        def handoff(tag,report,cancelled,before_install):
            report('正在校验更新包…')
            before_install()
            self.assertFalse(cancelled())
        self.mock('app_updates.install',side_effect=handoff)
        self.ui.show_app_update('v99.0.0')
        with patch.object(self.root,'destroy') as close:
            self.ui.app_install_btn.invoke()
            dialog=self.ui.profile_dialog
            self.assertTrue(self.ui.busy)
            close.assert_not_called()
            deadline=time.monotonic()+4
            while not close.called and time.monotonic()<deadline:
                self.root.update()
                time.sleep(.01)
            close.assert_called_once()
            self.assertTrue(dialog.installing)
            self.assertTrue(dialog.cancel_btn.instate(['disabled']))
        self.popup.assert_not_called()

    def test_change_login_without_profile_operations(self):
        with patch.object(self.m,'set_profile_folder') as move:
            for initial in (False,True):
                self.read.return_value=initial
                dialog=self.ui.settings_dialog()
                self.assertEqual(dialog.autostart.get(),initial)
                dialog.switch.invoke()
                self.save(dialog)
                self.assertFalse(dialog.win.winfo_exists())
                self.write.assert_called_once_with(not initial)
                self.write.reset_mock()
            move.assert_not_called()

    def test_change_and_restore_path_keep_draft(self):
        self.ui.set_stock({'2736'})
        self.ui.term.set('speed')
        self.ui.tree.selection_set('2736')
        self.root.update()
        self.ui.toggle_btn.invoke()
        self.assertTrue(self.ui.edited())
        dialog=self.ui.settings_dialog()
        dialog.choose(self.target)
        self.save(dialog)
        self.assertFalse(dialog.win.winfo_exists())
        self.assertEqual(self.m.folder,self.target)
        self.assertEqual(self.ui.term.get(),'speed')
        self.assertEqual(self.ui.selected,['2736'])
        self.assertTrue(self.ui.edited())
        dialog=self.ui.settings_dialog()
        dialog.reset_btn.invoke()
        self.save(dialog)
        self.assertEqual(self.m.folder,self.original)
        self.write.assert_not_called()

    def test_retry_blocked_move_and_activation(self):
        self.target.mkdir()
        (self.target/'existing').touch()
        dialog=self.ui.settings_dialog()
        dialog.switch.invoke()
        dialog.choose(self.target)
        self.save(dialog)
        self.assertTrue(dialog.win.winfo_exists())
        self.assertIn('空文件夹',dialog.feedback.cget('text'))
        self.assertEqual(self.m.folder,self.original)
        self.write.assert_not_called()
        new=self.target.parent/'新位置'
        dialog.choose(new)
        self.write.side_effect=StartupError('无法保存启动项')
        self.save(dialog)
        self.assertEqual(self.m.folder,new)
        self.assertIn('位置已切换',dialog.feedback.cget('text'))
        self.write.side_effect=None
        with patch.object(self.m,'set_profile_folder') as move:
            self.save(dialog)
            move.assert_not_called()
        self.assertFalse(dialog.win.winfo_exists())

    def test_unavailable_login_does_not_block_path_change(self):
        self.read.side_effect=StartupError('无权限')
        dialog=self.ui.settings_dialog()
        self.assertEqual(str(dialog.switch['state']),'disabled')
        self.assertIn('无权限',dialog.feedback.cget('text'))
        dialog.choose(self.target)
        self.save(dialog)
        self.assertEqual(self.m.folder,self.target)
        self.write.assert_not_called()

    def map_main_window(self):
        # A withdrawn Tk root doesn't exercise focus, stacking or input grabs.
        self.root.attributes('-alpha',0)
        self.root.deiconify()
        self.root.update()

    def test_mapped_dialog_stays_in_main_window_on_return(self):
        self.map_main_window()
        root=self.root
        with patch('os.startfile',create=True) as start:
            for action in (self.ui.settings_dialog,self.ui.create,lambda:self.ui.create(True)):
                dialog=action()
                root.update()
                if hasattr(dialog,'open_btn'):
                    dialog.switch.invoke()
                    dialog.open_btn.invoke()
                root.iconify()
                root.update()
                root.deiconify()
                root.update()
                self.assertIs(dialog.win.winfo_toplevel(),root)
                self.assertIs(dialog.shade.winfo_toplevel(),root)
                self.assertTrue(dialog.win.winfo_viewable())
                self.assertIs(root.grab_current(),dialog.win)
                self.assertEqual(root.winfo_children()[-1],dialog.win)
                if hasattr(dialog,'open_btn'):
                    self.assertTrue(dialog.autostart.get())
                    start.assert_called_once_with(self.original)
                dialog.cancel_btn.invoke()
                root.update()
                self.assertIsNone(root.grab_current())
                self.assertIsNone(self.ui.profile_dialog)
                self.assertFalse(dialog.shade.winfo_exists())
        self.write.assert_not_called()

    @unittest.skipUnless(os.name=='nt','Windows activation')
    def test_closing_settings_keeps_window_in_front_and_restores_focus(self):
        self.map_main_window()
        root=self.root
        other=tk.Toplevel(root)
        other.attributes('-alpha',0)
        other.update()
        user=ctypes.windll.user32
        # The test runner need not own the desktop foreground. Verify which
        # window is active on this UI thread and its order against the other.
        user.GetAncestor.restype=user.GetActiveWindow.restype=ctypes.c_void_p
        main=user.GetAncestor(ctypes.c_void_p(root.winfo_id()),2)
        other.lift()
        other.focus_force()
        root.update()
        root.lift()
        self.ui.search.focus_force()
        root.update()
        self.assertEqual(user.GetActiveWindow(),main)
        for action in ('close','cancel','escape','save'):
            with self.subTest(action=action):
                dialog=self.ui.settings_dialog()
                root.update()
                self.assertEqual(user.GetActiveWindow(),main)
                if action=='escape':root.focus_get().event_generate('<Escape>')
                elif action=='close':dialog.dismiss.invoke()
                elif action=='cancel':dialog.cancel_btn.invoke()
                else:
                    dialog.switch.invoke()
                    self.save(dialog)
                root.update()
                self.assertIsNone(self.ui.profile_dialog)
                self.assertEqual(user.GetActiveWindow(),main)
                self.assertTrue(root.tk.getboolean(root.tk.call('wm','stackorder',root,'isabove',other)))
                self.assertIs(root.focus_get(),self.ui.search)
                self.assertIsNone(root.grab_current())
        self.write.assert_called_once_with(True)

    def test_keyboard_stays_in_panel_until_dismissed(self):
        self.map_main_window()
        root=self.root
        self.ui.search.focus_force()
        root.update()
        dialog=self.ui.settings_dialog()
        root.update()
        for key in ['<Control-f>']+['<Tab>']*9+['<Shift-Tab>']*9:
            root.focus_get().event_generate(key)
            root.update()
            self.assertTrue(str(root.focus_get()).startswith(str(dialog.win)+'.'))
        self.ui.close()
        root.update()
        self.assertTrue(root.winfo_viewable())
        self.assertIs(root.focus_get(),self.ui.search)
        new=self.ui.create()
        root.update()
        self.assertIs(root.focus_get(),new.entry)
        new.entry.event_generate('<Escape>')
        root.update()
        self.assertIsNone(self.ui.profile_dialog)
        self.assertIs(root.focus_get(),self.ui.search)


if __name__=='__main__':unittest.main()
