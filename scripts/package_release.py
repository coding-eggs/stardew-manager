"""Verify the published desktop build and create an allowlisted portable package."""
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ('catalog.json', 'catalog_files.json.gz', 'guide.txt', 'relationships.json')
PLUGIN = ('manifest.json', 'FarmMods.SaveLink.dll')
MODULES = (
    'compatibility.py', 'desktop.py', 'incremental.py', 'manager.py', 'mod_tree.py',
    'nexus_add.py', 'packs.py', 'preset_window.py', 'presets.py', 'profile_dialog.py',
    'profile_location.py', 'relationships.py', 'repository.py', 'repository_window.py',
    's3_credentials.py', 'save_window.py', 'saves.py', 'sdv.py', 'settings_window.py',
    'start.pyw', 'startup.py', 'steam_saves.py', 'update_sources.py', 'update_window.py',
    'updates.py', 'version_window.py', 'versions.py',
)
# Ship the desktop app and Python CLI, never local settings, backups or build outputs.
FILES = (
    '00-首次使用指南.html', 'FarmMods.exe', 'README.md', 'index.html', 'sdv.cmd', 'requirements.txt',
    *('src/' + name for name in MODULES),
    *('src/SaveLink/' + name for name in PLUGIN),
    *('resources/' + name for name in RESOURCES),
)
SOURCES = {name: ROOT / name for name in FILES}
# The editable override always starts with the default rules, even on a customized PC.
SOURCES['relationships.json'] = ROOT / 'resources/relationships.json'


def verify_exe():
    sys.path.insert(0, str(ROOT / 'local/build-deps'))
    import pefile
    from PyInstaller.archive.readers import CArchiveReader

    exe = ROOT / 'FarmMods.exe'
    with pefile.PE(str(exe)) as image:
        resource = next(
            item.data.struct
            for entry in image.DIRECTORY_ENTRY_RESOURCE.entries if entry.id == 24
            for group in entry.directory.entries for item in group.directory.entries
        )
        tree = ET.fromstring(image.get_data(resource.OffsetToData, resource.Size))
        if (not tree.findtext('.//{*}dpiAwareness', '').startswith('PerMonitorV2')
                or tree.findtext('.//{*}longPathAware') != 'true'
                or tree.find('.//{*}requestedExecutionLevel').get('level') != 'asInvoker'):
            raise RuntimeError('Unexpected Windows application manifest.')
    archive = CArchiveReader(str(exe))
    embedded = {name: ROOT / 'resources' / name for name in RESOURCES}
    embedded.update({str(Path('SaveLink') / name): ROOT / 'src/SaveLink' / name for name in PLUGIN})
    for name, path in embedded.items():
        data = archive.extract(name)
        if data != path.read_bytes():
            raise RuntimeError(f'Embedded {name} differs from the release copy. Rebuild first.')
        if name.endswith('.dll') and b'.pdb' in data.lower():
            raise RuntimeError('Build SaveLink in Release mode without debug paths.')


def main():
    verify_exe()
    target = ROOT / 'FarmMods-Portable.zip'
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.portable-') as work:
        temp = Path(work) / target.name
        with zipfile.ZipFile(temp, 'x', zipfile.ZIP_DEFLATED) as output:
            for name, path in SOURCES.items():
                output.write(path, 'FarmMods/' + name)
        with zipfile.ZipFile(temp) as bundle:
            if bundle.namelist() != ['FarmMods/' + name for name in SOURCES]:
                raise RuntimeError('Unexpected portable archive contents.')
            for name, path in SOURCES.items():
                if bundle.read('FarmMods/' + name) != path.read_bytes():
                    raise RuntimeError(f'Portable copy verification failed for {name}.')
        temp.replace(target)
    print(f'Verified {len(SOURCES)} files in {target}')


if __name__ == '__main__':
    main()
