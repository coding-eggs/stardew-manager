import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop import Window, create_root
from manager import Manager, Problem, token
from presets import PRESETS


class PresetTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.m=Manager(home=base/'local',saves_root=base/'Saves',log=lambda _:None)
        self.m.create('默认')
        self.before=self.m.state('默认')

    def dialog(self):
        self.root=create_root()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch('desktop.available_packages',return_value={token(e) for e in self.m.lib.rows}):
            self.ui=Window(self.root,self.m)
        dialog=self.ui.presets()
        self.root.update()
        return dialog

    def wait_for_work(self):
        end=time.monotonic()+15
        while self.ui.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertFalse(self.ui.busy)

    def test_plans(self):
        lib=self.m.lib
        self.assertEqual(len({p.key for p in PRESETS}),len(PRESETS))
        self.assertEqual(len({p.name for p in PRESETS}),len(PRESETS))
        for p in PRESETS:
            with self.subTest(preset=p.key):
                plan=lib.preset_plan(p.key)
                self.assertEqual(plan,lib.preset_plan(p.name))
                self.assertEqual(plan.roots,list(p.roots))
                self.assertFalse(set(p.roots)&lib.relations.hidden)
                for k in p.roots:
                    if k in lib.relations.parent:self.assertIn(lib.relations.parent[k],p.roots)
                self.assertFalse(lib.preset_plan(p.key,False).patches)
                manual=[w for w in plan.warnings if '手动处理' in w]
                if p.key=='triple':
                    self.assertEqual(len(manual),1)
                    self.assertIn(lib.by_file[94538]['name'],manual[0])
                else:self.assertFalse(manual)
        with self.assertRaises(Problem):self.m.create('无效','默认',preset='auto')
        with self.assertRaises(Problem):self.m.create('默认',preset='light')
        self.assertEqual(self.m.names(),['默认'])
        self.assertEqual(self.m.state('默认'),self.before)

    def test_triple_preset(self):
        dialog=self.dialog()
        dialog.tree.selection_set('triple')
        self.root.update()
        self.assertEqual(dialog.name.get(),'三村大合集')
        plan=dialog.plan
        self.assertTrue({'3753','5787','7286'}<=set(plan.roots))
        self.assertFalse(self.m.lib.relations.risky.intersection(plan.roots))
        self.assertIn('图片汉化需手动处理',dialog.detail.get('1.0','end'))
        ids=[p['fileId'] for p in plan.patches]
        self.assertTrue({136325,169581,-169442,117495}<=set(ids))
        self.assertNotIn(94538,ids)
        dialog.check.invoke()
        self.assertFalse(dialog.plan.patches)
        self.assertEqual(dialog.plan.roots,plan.roots)
        dialog.close()

    def test_read_only_preview_and_name(self):
        self.m.create('轻松日常')
        dialog=self.dialog()
        self.assertEqual(dialog.name.get(),'轻松日常 2')
        dialog.tree.selection_set('grandpa')
        self.root.update()
        self.assertEqual(dialog.name.get(),'爷爷的农场')
        self.assertIn('标准农场',dialog.detail.get('1.0','end'))
        dialog.name.set('我的农场')
        dialog.tree.selection_set('frontier')
        self.root.update()
        self.assertEqual(dialog.name.get(),'我的农场')
        self.assertTrue(dialog.plan.patches)
        dialog.check.invoke()
        self.assertFalse(dialog.plan.patches)
        self.assertIn('汉化包 0 个',dialog.status.get())
        self.assertIn('f135999',dialog.plan.roots)
        dialog.name.set('默认')
        with patch('preset_window.messagebox.showerror') as error:
            dialog.create_btn.invoke()
            error.assert_called_once()
        dialog.close()
        self.assertEqual(self.m.names(),['轻松日常','默认'])
        self.assertEqual(self.m.default(),'默认')

    def test_create_switch_and_isolation(self):
        dialog=self.dialog()
        dialog.name.set('独立新档')
        with patch.object(self.m.cache,'download',side_effect=AssertionError('network')), \
             patch('preset_window.messagebox.showerror') as error:
            dialog.create_btn.invoke()
            self.wait_for_work()
            error.assert_not_called()
        self.assertEqual(self.m.default(),'独立新档')
        self.assertEqual(self.ui.active,'独立新档')
        self.assertEqual(self.ui.group.get(),'已选择')
        self.assertFalse(self.ui.dirty())
        self.assertEqual(self.m.current('独立新档')['roots'],list(PRESETS[0].roots))
        self.assertEqual(len(self.m.current('独立新档')['translations']),2)
        self.assertEqual(self.m.state('默认'),self.before)
        self.assertFalse(self.m.saves.root.exists())

    def test_failure_keeps_edits_and_allows_retry(self):
        dialog=self.dialog()
        self.ui.selected=['2736']
        self.ui.replan()
        with patch('preset_window.messagebox.askokcancel',return_value=False):
            dialog.create_btn.invoke()
            self.assertFalse(self.ui.busy)
        with patch('preset_window.messagebox.askokcancel',return_value=True), \
             patch('preset_window.messagebox.showerror') as error, \
             patch.object(self.m.cache,'obtain',side_effect=Problem('无法取包')):
            dialog.create_btn.invoke()
            self.wait_for_work()
            error.assert_called_once()
        self.assertEqual(self.ui.selected,['2736'])
        self.assertEqual(self.m.names(),['默认'])
        self.assertEqual(self.m.default(),'默认')
        self.assertFalse(self.m.profile('轻松日常').exists())
        self.assertTrue(dialog.create_btn.instate(['!disabled']))
        dialog.close()


if __name__=='__main__':unittest.main()
