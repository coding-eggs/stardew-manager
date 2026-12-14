"""Offline checks for the production signing boundary. No keys or API calls."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree as ET

from app_version import VERSION

ROOT = Path(__file__).resolve().parents[1]


class SigningTests(unittest.TestCase):
    def test_signpath_policies_match_only_the_first_party_files(self):
        ns = '{http://signpath.io/artifact-configuration/v1}'
        expected = {
            'plugin': ['FarmMods.SaveLink.dll'],
            'programs': ['FarmMods.exe', 'sdv.exe'],
            'installer': ['FarmMods-Setup.exe'],
        }
        for stage, names in expected.items():
            root = ET.parse(ROOT / f'.github/signpath/farmmods-{stage}.xml').getroot()
            self.assertEqual(root.tag, ns + 'artifact-configuration')
            params, archive = root
            self.assertEqual(params[0].attrib, {'name': 'version', 'required': 'true'})
            self.assertEqual(archive.tag, ns + 'zip-file')
            self.assertEqual([pe.get('path') for pe in archive], names)
            for pe in archive:
                self.assertEqual(pe.tag, ns + 'pe-file')
                self.assertEqual(pe.get('product-name'), 'FarmMods')
                self.assertEqual(pe.get('product-version'), '${version}')
                self.assertEqual([a.tag for a in pe], [ns + 'authenticode-sign'])

    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'Requires Windows PowerShell Core')
    def test_unsigned_plugin_cannot_be_accepted(self):
        src = ROOT / 'src/SaveLink/FarmMods.SaveLink.dll'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            script = folder / 'scripts/verify_signing.ps1'
            script.parent.mkdir()
            shutil.copyfile(ROOT / 'scripts/verify_signing.ps1', script)
            fake = folder / 'local/signed/plugin' / src.name
            fake.parent.mkdir(parents=True)
            shutil.copyfile(src, fake)
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script), '-Stage', 'plugin',
                                     '-Mode', 'accept', '-Version', VERSION], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((folder / 'src/SaveLink' / src.name).exists())
            self.assertIn(b'signature', result.stderr.lower())
