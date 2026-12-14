"""Verify the published desktop build and create an allowlisted portable package."""
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
FILES = (
    '00-首次使用指南.html', 'FarmMods.exe', 'FarmMods.manifest', 'README.md', 'index.html',
    'catalog.json', 'catalog_files.json.gz', 'guide.txt', 'relationships.json', 'relationships.py',
    'manager.py', 'desktop.py', 'mod_tree.py', 'profile_dialog.py', 'start.pyw', 'sdv.py', 'sdv.cmd',
    'incremental.py', 'index_catalog.py', 'test_incremental.py',
    'test_flow_integrity.py', 'test_version_planning.py', 'test_update_review.py', 'test_packs_versions.py',
    'settings_window.py', 'profile_location.py', 'startup.py',
    'repository.py','versions.py','version_window.py','packs.py','nexus_add.py','repository_window.py','test_repository.py',
    's3_credentials.py','test_s3_credentials.py',
    'steam_saves.py', 'test_steam_saves.py',
    'compatibility.py', 'update_sources.py', 'updates.py', 'update_window.py', 'test_updates.py',
    'requirements.txt', 'save_window.py', 'saves.py', 'presets.py', 'preset_window.py',
    'SaveLink/manifest.json', 'SaveLink/FarmMods.SaveLink.dll',
    'SaveLink/ModEntry.cs', 'SaveLink/SaveLink.csproj',
    'build.ps1', 'publish.ps1', 'package_release.py',
    'test_manager.py', 'test_desktop.py', 'test_profile_dialog.py', 'test_saves.py',
    'test_profile_location.py', 'test_startup.py', 'test_settings_window.py',
    'test_relationships.py', 'test_presets.py', 'test_preset_cli.py', 'check_archive.py',
)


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
    for name in ('catalog.json', 'catalog_files.json.gz', 'guide.txt', 'relationships.json'):
        if archive.extract(name) != (ROOT / name).read_bytes():
            raise RuntimeError(f'Embedded {name} differs from the release copy. Rebuild first.')


def main():
    verify_exe()
    target = ROOT / 'FarmMods-Portable.zip'
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.portable-') as work:
        temp = Path(work) / target.name
        with zipfile.ZipFile(temp, 'x', zipfile.ZIP_DEFLATED) as output:
            for name in FILES:
                output.write(ROOT / name, 'FarmMods/' + name)
        with zipfile.ZipFile(temp) as bundle:
            if bundle.namelist() != ['FarmMods/' + name for name in FILES]:
                raise RuntimeError('Unexpected portable archive contents.')
            for name in FILES:
                if bundle.read('FarmMods/' + name) != (ROOT / name).read_bytes():
                    raise RuntimeError(f'Portable copy verification failed for {name}.')
        temp.replace(target)
    print(f'Verified {len(FILES)} files in {target}')


if __name__ == '__main__':
    main()
