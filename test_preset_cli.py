import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from manager import Manager, Problem, token
from presets import PRESETS, get_preset
from sdv import run


class PresetCLI(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.m=Manager(home=base/'manager',game=base/'game',saves_root=base/'Saves',seed=None,log=lambda _:None)
        self.enter_patch(patch('sdv.Manager',return_value=self.m))
        self.enter_patch(patch.object(self.m.cache,'download',side_effect=AssertionError('unexpected download')))

    def enter_patch(self,mock):
        mock.start()
        self.addCleanup(mock.stop)

    def cli(self,*args):
        stdout=io.StringIO()
        with redirect_stdout(stdout):run(list(args))
        return stdout.getvalue()

    def test_list_and_preview_are_read_only(self):
        summary=self.cli('presets')
        for p in PRESETS:
            self.assertIn(p.name,summary)
            self.assertIn(p.key,summary)
            plan=self.m.lib.preset_plan(p.key)
            details=self.cli('presets',p.name)
            self.assertEqual(details,self.cli('presets',p.key))
            self.assertIn(p.summary,details)
            if p.note:self.assertIn(p.note,details)
            self.assertIn(f"{sum(e['bytes'] for e in plan.files)/1e6:.2f} MB",details)
            for e in plan.files:self.assertIn(token(e),details)
            for warning in plan.warnings:self.assertIn(warning,details)
        self.assertIn('汉化包 0',self.cli('presets','grandpa','--no-zh'))
        with self.assertRaises(Problem):self.cli('presets','unknown')
        self.assertFalse(self.m.home.exists())

    def test_create_with_preset_does_not_switch_existing_profile(self):
        self.cli('create','已有')
        self.assertEqual(self.m.default(),'已有')
        with patch.object(self.m,'_build') as build:
            self.cli('create','试用','--preset','轻松日常','--no-zh','--offline')
            name,plan,offline=build.call_args.args[:3]
            self.assertEqual(name,'试用')
            self.assertTrue(offline)
            self.assertFalse(plan.chinese)
            self.assertEqual(list(get_preset('light').roots),plan.roots)
            self.assertFalse(plan.patches)
        self.assertEqual(self.m.default(),'已有')

    def test_invalid_create_and_cache_miss_leave_no_profiles(self):
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            self.cli('create','冲突','--preset','light','--clone','默认')
        with self.assertRaises(Problem):self.cli('create','空白','--no-zh')
        with self.assertRaises(Problem):self.cli('create','错误','--preset','unknown')
        with self.assertRaises(Problem):self.cli('create','离线','--preset','light','--offline')
        self.assertEqual(self.m.names(),[])
        self.assertFalse(self.m.settings.exists())


if __name__=='__main__':unittest.main()
