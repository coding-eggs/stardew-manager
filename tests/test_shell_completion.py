"""Run the actual native completion callback without installing a shell profile."""
from pathlib import Path
from unittest.mock import patch
import codecs
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from manager import Manager, Problem
import completion_install as hooks
import sdv
from sdv import parser
from shell_completion import powershell


class ShellCompletion(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / "测试 O'Brien [FarmMods]"
        self.docs = self.root / 'Documents'
        self.ps5 = self.docs / 'WindowsPowerShell/profile.ps1'
        self.ps7 = self.docs / 'PowerShell/profile.ps1'
        self.script = self.app / 'resources/sdv-completion.ps1'

    def test_preserve_profiles_byte_for_byte(self):
        self.ps5.parent.mkdir(parents=True)
        for prior in (b'', b'# personal\n', '# 原有设置'.encode('gbk'), '# 个人'.encode('utf-8-sig'),
                      '# my settings'.encode('utf-16'), codecs.BOM_UTF16_BE + '# settings'.encode('utf-16-be')):
            with self.subTest(prior=prior):
                self.ps5.write_bytes(prior)
                hooks.configure(self.app, self.docs, 'v1')
                after = self.ps5.read_bytes()
                self.assertTrue(after.startswith(prior))
                hooks.configure(self.app, self.docs, 'v2')
                self.assertEqual(after, self.ps5.read_bytes())
                self.assertIn(b'v2', self.script.read_bytes())
                self.assertTrue(self.ps7.exists())
                hooks.configure(self.app, self.docs, None)
                hooks.configure(self.app, self.docs, None)
                self.assertEqual(prior, self.ps5.read_bytes())
                self.assertFalse(self.ps7.exists())
                self.assertFalse(self.script.exists())

    def test_uninstall_preserves_later_user_edits(self):
        hooks.configure(self.app, self.docs, 'example')
        self.ps7.write_bytes(self.ps7.read_bytes() + b'# added after installation')
        hooks.configure(self.app, self.docs, None)
        self.assertEqual(self.ps7.read_bytes(), b'# added after installation')

    def test_signed_and_edited_profiles_remain_intact(self):
        self.ps7.parent.mkdir(parents=True)
        self.ps7.write_bytes(b'# SIG # Begin signature block')
        with self.assertRaises(Problem):
            hooks.configure(self.app, self.docs, 'test')
        self.assertFalse(self.ps5.exists())
        self.assertFalse(self.script.exists())
        self.ps7.write_bytes(b'# before')
        hooks.configure(self.app, self.docs, 'test')
        user = self.ps7.read_bytes().replace(b'if (Test-Path', b'if (Get-Item')
        self.ps7.write_bytes(user)
        with self.assertRaises(Problem):
            hooks.configure(self.app, self.docs, None)
        self.assertEqual(self.ps7.read_bytes(), user)

    def test_rollback_when_second_profile_not_writable(self):
        write = hooks._write
        def fail(path, before, after):
            if path == self.ps7:
                raise PermissionError('read only')
            write(path, before, after)
        with patch.object(hooks, '_write', side_effect=fail), self.assertRaises(PermissionError):
            hooks.configure(self.app, self.docs, 'test')
        self.assertFalse(self.ps5.exists())
        self.assertFalse(self.script.exists())

    def test_uninstall_does_not_need_working_repository(self):
        hooks.configure(self.app, self.docs, 'test')
        with patch('sdv.INSTALLED', True), patch('manager.BASE', self.app), \
             patch('sdv.Manager', side_effect=AssertionError('repository access')), patch('builtins.print'):
            sdv.run(['completion','powershell','--uninstall','--documents',str(self.docs)])
        self.assertFalse(self.ps7.exists())

    @unittest.skipUnless(shutil.which('pwsh'), 'PowerShell required')
    def test_installed_script_registers_without_cli_or_path(self):
        manager = Manager(home=self.root/'data', game=self.root/'game', seed=None, saves_root=self.root/'saves')
        hooks.configure(self.app, self.docs, powershell(parser(), manager))
        result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command',
                                 "$ErrorActionPreference='Stop'; . $env:SDV_TEST_PROFILE; "
                                 "(TabExpansion2 'sdv launch --v' 14).CompletionMatches[0].CompletionText"],
                                env=dict(os.environ, SDV_TEST_PROFILE=str(self.ps7)),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), b'--vanilla')

    @unittest.skipUnless(shutil.which('pwsh') or shutil.which('powershell'), 'PowerShell required')
    def test_tab_completion(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = Manager(home=root/'home', game=root/'game', seed=None, saves_root=root/'saves', log=lambda _: None)
            source = powershell(parser(), manager)
            self.assertTrue(source.isascii())
            # Creating a Profile after registration should not need a reload.
            manager.create('Test Farm')
            checks = r"""
function Check-TabResult([string]$line, [string]$expected, [bool]$include=$true) {
    $found = @((TabExpansion2 $line $line.Length).CompletionMatches | ForEach-Object { $_.CompletionText })
    if (($found -contains $expected) -ne $include) { throw "Failed $line -> $expected ($found)" }
}
$ErrorActionPreference = 'Stop'
Check-TabResult 'sdv la' 'launch'
Check-TabResult 'sdv launch --v' '--vanilla'
Check-TabResult 'sdv install 541 --d' '--default'
Check-TabResult 'sdv install 万物' '541'
Check-TabResult 'sdv install sv' 'sve'
Check-TabResult 'sdv launch -p Te' "'Test Farm'"
Check-TabResult 'sdv launch --vanilla --' '--default' $false
Check-TabResult 'sdv install --default --' '--profile' $false
Check-TabResult 'sdv repository re' 'refresh'
"""
            for exe in ('pwsh', 'powershell'):
                if shutil.which(exe):
                    with self.subTest(exe=exe):
                        subprocess.run([exe, '-NoProfile', '-NonInteractive', '-Command',
                                        '[Console]::In.ReadToEnd() | Invoke-Expression\n' + checks],
                                       input=source.encode('ascii'), check=True, timeout=30)
