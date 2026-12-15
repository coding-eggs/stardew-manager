import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
from desktop import Window, create_root, window_dpi
from manager import Cache, Manager, Problem, write, token


class ProfileSwitch(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        offline=patch.object(Cache,'connect',side_effect=AssertionError('unexpected S3 access'))
        offline.start()
        self.addCleanup(offline.stop)
        self.m=Manager(home=tmp.name,game=tmp.name+'/game',seed=None,saves_root=tmp.name+'/Saves',log=lambda _:None)
        self.m.create('甲',offline=True)
        self.root=create_root()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.root.update_idletasks)

    def break_profile(self,name):
        path=self.m.release(name)/'profile.json'
        write(path,dict(self.m.current(name),roots=['893231242']))
        return path

    def test_invalid_profile_does_not_change_default_or_discard_edits(self):
        self.m.create('乙',offline=True)
        self.break_profile('乙')
        ui=Window(self.root,self.m)
        ui.selected=['2736']
        ui.replan()
        plan=ui.plan
        ui.name.set('乙')
        with patch('desktop.messagebox.askyesno',return_value=True),patch('desktop.messagebox.showerror') as error:
            ui.switch(None)
        error.assert_called_once()
        self.assertEqual((self.m.default(),ui.active,ui.name.get()),('甲',)*3)
        self.assertIs(ui.plan,plan)
        self.assertEqual(ui.selected,['2736'])
        with self.assertRaises(Problem):self.m.use('乙')
        self.assertEqual(self.m.default(),'甲')

    def test_selection_write_failure_restores_previous_ui(self):
        self.m.create('乙',chinese=False,offline=True)
        ui=Window(self.root,self.m)
        ui.selected=['2736']
        ui.replan()
        ui.name.set('乙')
        with patch('desktop.messagebox.askyesno',return_value=True),patch('desktop.messagebox.showerror'), \
                patch.object(self.m,'use',side_effect=PermissionError('busy')):
            ui.switch(None)
        self.assertEqual((self.m.default(),ui.active,ui.name.get()),('甲',)*3)
        self.assertEqual(ui.rev,self.m.state('甲')['current'])
        self.assertEqual(ui.saved,self.m.current('甲'))
        self.assertTrue(ui.zh.get())
        self.assertEqual(ui.selected,['2736'])
        self.assertIn('2736',ui.included)

    def test_startup_falls_back_to_working_profile(self):
        self.m.create('乙',offline=True)
        path=self.break_profile('甲')
        original=path.read_bytes()
        ui=Window(self.root,self.m)
        self.assertEqual((ui.active,self.m.default()),('乙','乙'))
        self.assertEqual(path.read_bytes(),original)
        self.assertIn('无法打开',ui.status.get())

    def test_startup_keeps_only_broken_profile_for_catalog_recovery(self):
        path=self.break_profile('甲')
        original=path.read_bytes()
        ui=Window(self.root,self.m)
        self.assertNotEqual(ui.active,'甲')
        self.assertEqual(ui.active,self.m.default())
        self.assertEqual(ui.selected,[])
        self.assertEqual(path.read_bytes(),original)
        self.assertCountEqual(self.m.names(),['甲',ui.active])

class Smoke(unittest.TestCase):
    def setUp(self):
        # These interaction tests exercise a completely populated repository.
        inventory=patch('desktop.available_packages',side_effect=lambda cache,rows:{token(e) for e in rows})
        inventory.start()
        self.addCleanup(inventory.stop)

    def test_reinstall_controls_only_use_applied_profile_and_require_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Manager(home=tmp,log=lambda _:None,saves_root=tmp+'/Saves')
            m.create('甲')
            root=create_root()
            root.withdraw()
            try:
                ui=Window(root,m)
                ui.term.set('speed')
                root.update()
                self.assertFalse(ui.reinstall_btn.winfo_manager())
                self.assertTrue(ui.reinstall_all_btn.instate(['disabled']))
                plan=m.lib.plan(['2736'])
                write(m.release('甲')/'profile.json',dict(roots=plan.roots,chinese=True,
                    packages={token(e):e['version'] for e in plan.packages},
                    translations=[z['fileId'] for z in plan.patches],hashes={token(e):e['sha256'] for e in plan.files}))
                ui.load('甲')
                root.update()
                self.assertEqual(ui.reinstall_btn.winfo_manager(),'pack')
                self.assertTrue(ui.reinstall_all_btn.instate(['!disabled']))
                with patch('desktop.messagebox.askokcancel',side_effect=[False,True,True]), \
                        patch.object(ui,'work',side_effect=lambda job,done:job()),patch.object(m,'reinstall') as reinstall:
                    ui.reinstall_btn.invoke()
                    reinstall.assert_not_called()
                    ui.reinstall_btn.invoke()
                    reinstall.assert_called_once_with('甲',['2736'],expected=ui.rev,storage=m.cache.storage)
                    ui.reinstall_all_btn.invoke()
                    reinstall.assert_called_with('甲',None,expected=ui.rev,storage=m.cache.storage)
                ui.check.invoke()
                self.assertTrue(ui.reinstall_btn.instate(['disabled']))
                self.assertTrue(ui.reinstall_all_btn.instate(['disabled']))
            finally:root.destroy()

    def test_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Manager(home=tmp,log=lambda _:None,saves_root=tmp+'/Saves')
            root=create_root()
            root.withdraw()
            try:
                win=Window(root,m)
                root.update()
                self.assertEqual(len(win.tree.get_children()),66)
                self.assertEqual(win.tree.heading('#0','text'),'中文名称')
                self.assertEqual(win.tree['columns'][0],'original')
                for k in win.tree.get_children():
                    self.assertEqual(win.tree.set(k,'original'),m.lib.items[k]['name'])
                self.assertEqual(win.tree.set('3753','zh'),'独立汉化')
                self.assertEqual(win.tree.set('5787','zh'),'内置＋独立')
                self.assertEqual(win.tree.set('8587','zh'),'手动汉化')
                self.assertEqual(win.tree.set('7286','zh'),'独立汉化')
                win.term.set('Stardew Valley Expanded')
                self.assertIn('3753',win.tree.get_children())
                win.term.set('speed')
                root.update()
                self.assertIn('2736',win.tree.get_children())
                win.tree.selection_set('2736')
                root.update()
                win.toggle_btn.invoke()
                root.update()
                self.assertEqual(win.selected,['2736'])
                self.assertIn('3213',win.included)
                self.assertTrue(win.dirty())
                self.assertEqual(len(win.plan.patches),2)
                win.check.invoke()
                self.assertFalse(win.plan.patches)
                self.assertEqual(win.tree.set('2736','zh'),'独立汉化')
                self.assertIn('已应用 0 个独立汉化包',win.detail.get('1.0','end'))
                win.load('默认')
                win.term.set('东斯卡普')
                self.assertIn('5787',win.tree.get_children())
                with patch.object(m,'launch') as start:
                    win.launch()
                    start.assert_called_once_with('默认')
                win.term.set('xyz012xyz')
                self.assertEqual(len(win.tree.get_children()),0)
            finally:root.destroy()

    def test_single_click_rightmost_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.attributes('-alpha',0.0)
            try:
                win=Window(root,Manager(home=tmp,log=lambda _:None,saves_root=tmp+'/Saves'))
                tree=win.tree
                root.update()
                self.assertEqual(tree['columns'][-1],'state')
                def click(key,column):
                    tree.see(key)
                    tree.xview_moveto(1 if column=='state' else 0)
                    root.update()
                    x,y,w,h=tree.bbox(key,column)
                    for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
                        tree.event_generate(event,x=x+w//2,y=y+h//2)
                    root.update()
                click('3753','#0')
                self.assertEqual(win.current_key,'3753')
                self.assertEqual(win.selected,[])
                click('2736','state')
                self.assertEqual(win.selected,['2736'])
                self.assertEqual(tree.set('2736','state'),'已选')
                self.assertIn('3213',win.included)
                click('2736','state')
                self.assertFalse(win.selected)
                self.assertEqual(tree.set('2736','state'),'＋')
                click('20236','state')
                self.assertFalse(win.selected)
                click('5787','state')
                win.tabs['已选择'].invoke()
                root.update()
                click('5787','state')
                self.assertFalse(tree.get_children())
                self.assertFalse(win.selected)
            finally:root.destroy()

    def test_dependencies_hidden_but_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.withdraw()
            try:
                m=Manager(home=tmp,log=lambda _:None,saves_root=tmp+'/Saves')
                win=Window(root,m)
                root.update()
                self.assertNotIn('前置框架',win.tabs)
                self.assertTrue(all(m.lib.items[k]['group']!='dependency' for k in win.tree.get_children()))
                win.term.set('1915')
                self.assertFalse(win.tree.exists('1915'))
                win.term.set('')
                win.selected=['3753','5787','2736']
                win.replan()
                win.tabs['已选择'].invoke()
                self.assertEqual(set(win.tree.get_children()),set(win.selected))
                self.assertEqual(len(win.included),11)
                self.assertIn('自动前置 8 个',win.stats.get())
                win.toggle_deps()
                self.assertIn(m.lib.info['1915'][0],win.detail.get('1.0','end'))
                win.tabs['全部模组'].invoke()
                win.selected=['f136000']
                win.replan()
                self.assertIn('3753',win.included)
                self.assertTrue(win.tree.exists('3753'))
                self.assertEqual(win.tree.set('3753','state'),'已选')
                self.assertEqual(win.selected,['f136000'])
                win.selected=['5098','3623']
                win.replan()
                self.assertFalse(win.tree.exists('5098'))
                win.pin_menu.invoke(0)
                self.assertEqual(win.selected,['3623'])
                self.assertIn('5098',win.included)
                win.selected=[]
                win.replan()
                root.update()
                self.assertTrue(win.tree.exists('3753'))
            finally:root.destroy()

    def test_hierarchy_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.withdraw()
            try:
                win=Window(root,Manager(home=tmp,log=lambda _:None,saves_root=tmp+'/Saves'))
                tree=win.tree
                root.update()
                self.assertFalse(tree.item('3753','open'))
                for k in ('5098','55734','-42080','1915'):self.assertFalse(tree.exists(k))
                for k in ('f135999','f136000','f136001','f127365','5969','7000','9372'):
                    self.assertEqual(tree.parent(tree.parent(k)),'3753')
                    self.assertNotIn(k,tree.get_children())
                win.term.set('爷爷的农场')
                self.assertEqual(tree.get_children(),('3753',))
                self.assertTrue(tree.item('3753','open'))
                self.assertEqual(win.current_key,'f136000')
                win.toggle()
                self.assertEqual(win.selected,['3753','f136000'])
                self.assertIn('1 个子模组',win.stats.get())
                win.term.set('SVE 爷爷')
                self.assertEqual(win.current_key,'f136000')
                win.term.set('IF2R')
                self.assertEqual(win.current_key,'f136001')
                win.toggle()
                self.assertEqual(win.selected,['3753','f136001'])
                self.assertEqual(win.included.intersection(win.rules.risky),{'f136001'})
                win.term.set('')
                win.tabs['已选择'].invoke()
                self.assertEqual(tree.get_children(),('3753',))
                self.assertTrue(tree.exists('f136001'))
                self.assertFalse(tree.exists('f136000'))
                win.tabs['剧情人物'].invoke()
                self.assertTrue(tree.item('5787','open'))
                self.assertTrue(tree.exists('12369'))
                win.term.set('剑与魔法')
                self.assertEqual(win.current_key,'12369')
                win.toggle()
                self.assertEqual(set(win.listed),{'3753','f136001','5787','12369'})
                win.term.set('')
                win.tabs['全部模组'].invoke()
                tree.focus('5787')
                tree.selection_set('5787')
                win.show()
                with patch('desktop.messagebox.askokcancel',return_value=False) as confirm:
                    win.toggle()
                    self.assertIn('剑与魔法',confirm.call_args.args[1])
                    self.assertIn('12369',win.selected)
                with patch('desktop.messagebox.askokcancel',return_value=True):
                    win.toggle()
                self.assertEqual(win.selected,['3753','f136001'])
                root.update()
            finally:root.destroy()

    def test_hidden_nora_patch_and_old_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.withdraw()
            try:
                win=Window(root,Manager(home=tmp,saves_root=tmp+'/Saves',log=lambda _:None))
                win.term.set('诺拉')
                self.assertEqual(win.current_key,'18176')
                self.assertFalse(win.tree.exists('f153588'))
                win.toggle_deps()
                self.assertIn('东斯卡普兼容修正',win.detail.get('1.0','end'))
                win.toggle()
                self.assertEqual(win.selected,['5787','18176'])
                self.assertIn('f153588',win.included)
                win.saved['roots']=list(win.selected)
                win.saved['packages']=dict.fromkeys(win.included-{'f153588'},'1')
                win.replan()
                self.assertTrue(win.dirty())
                self.assertTrue(win.discard())
                self.assertTrue(win.apply_btn.instate(['!disabled']))
                win.saved['packages']['f153588']='3.0.6'
                self.assertFalse(win.dirty())
                win.toggle()
                self.assertEqual(win.selected,['5787'])
                self.assertNotIn('f153588',win.included)
                root.update()
            finally:root.destroy()

    def test_click_arrow_and_radio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.attributes('-alpha',0.0)
            try:
                win=Window(root,Manager(home=tmp,saves_root=tmp+'/Saves',log=lambda _:None))
                tree=win.tree
                root.update()
                def click(k,arrow=False):
                    tree.see(k)
                    tree.xview_moveto(0 if arrow else 1)
                    root.update()
                    x,y,w,h=tree.bbox(k,'#0' if arrow else 'state')
                    x+=win.px(12) if arrow else w//2
                    for event in ('<ButtonPress-1>','<ButtonRelease-1>'):
                        tree.event_generate(event,x=x,y=y+h//2)
                    root.update()
                click('3753',True)
                self.assertTrue(tree.item('3753','open'))
                self.assertTrue(tree.bbox('f136000'))
                click('f136000')
                self.assertEqual(tree.set('f136000','state'),'●')
                self.assertTrue(tree.item('3753','open'))
                click('f135999')
                self.assertEqual(tree.set('f136000','state'),'○')
                self.assertEqual(tree.set('f135999','state'),'●')
                click('clear:3753:0')
                self.assertEqual(win.selected,['3753'])
                self.assertEqual(tree.set('clear:3753:0','state'),'●')
                click('f127365')
                click('f136001')
                self.assertIn('f127365',win.listed)
                tree.collapse()
                root.update()
                self.assertFalse(tree.item('3753','open'))
                self.assertEqual(win.current_key,'3753')
            finally:root.destroy()

    def test_dpi_change_keeps_edits_and_scales_text(self):
        from tkinter import font, ttk
        with tempfile.TemporaryDirectory() as tmp:
            root=create_root()
            root.withdraw()
            try:
                win=Window(root,Manager(home=tmp,saves_root=tmp+'/Saves'))
                self.assertEqual(win.dpi,window_dpi(root))
                win.term.set('2736')
                win.toggle()
                for dpi in (96,120,144,192,96):
                    with patch('desktop.window_dpi',return_value=dpi):
                        win.refresh_dpi()
                        root.update()
                        self.assertEqual(win.term.get(),'2736')
                        self.assertEqual(win.selected,['2736'])
                        self.assertEqual(win.current_key,'2736')
                        self.assertTrue(win.dirty())
                        self.assertEqual(win.font(15)[1],-round(15*dpi/96))
                        rowheight=int(ttk.Style(root).lookup('Treeview','rowheight'))
                        self.assertGreater(rowheight,font.Font(root=root,font=win.detail.cget('font')).metrics('linespace'))
                        self.assertEqual(win.tree.column('id','width'),round(86*dpi/96))
                        self.assertEqual(win.tree.column('original','minwidth'),round(225*dpi/96))
            finally:root.destroy()

if __name__=='__main__':unittest.main()
