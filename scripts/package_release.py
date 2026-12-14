"""Build the portable ZIP and optional per-user installer from known files only."""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from app_version import VERSION

RELEASE = ROOT / 'local/release'
GUI = ROOT / 'FarmMods.exe'
CLI = RELEASE / 'sdv.exe'
RULES = ROOT / 'resources/relationships.json'
COMMON = {name: ROOT / name for name in ('00-首次使用指南.html', 'README.md', 'LICENSE')}
COMMON['index.html'] = RELEASE / 'index.html'
COMMON['FarmMods.exe'] = GUI
PORTABLE = {**COMMON, 'sdv.exe': CLI, 'sdv.cmd': ROOT / 'sdv.cmd', 'relationships.json': RULES}
INSTALLED = {**COMMON, 'bin/sdv.exe': CLI, 'resources/relationships.json': RULES}


def verify_exe(exe, console):
    sys.path.insert(0, str(ROOT / 'local/build-deps'))
    import pefile
    from PyInstaller.archive.readers import CArchiveReader

    with pefile.PE(str(exe)) as image:
        if image.FILE_HEADER.Machine != 0x8664 or image.OPTIONAL_HEADER.Subsystem != (3 if console else 2):
            raise RuntimeError(f'Unexpected Windows executable format: {exe.name}')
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
    resources = ('catalog.json', 'catalog_files.json.gz', 'guide.txt', 'relationships.json')
    embedded = {name: ROOT / 'resources' / name for name in resources}
    for name in ('manifest.json', 'FarmMods.SaveLink.dll'):
        embedded[str(Path('SaveLink') / name)] = ROOT / 'src/SaveLink' / name
    for name, path in embedded.items():
        data = archive.extract(name)
        if data != path.read_bytes():
            raise RuntimeError(f'Embedded {name} differs from the release copy. Rebuild first.')
        if name.endswith('.dll') and b'.pdb' in data.lower():
            raise RuntimeError('Build SaveLink in Release mode without debug paths.')
    modules = archive.open_embedded_archive('PYZ.pyz')
    if VERSION not in modules.extract('app_version').co_consts:
        raise RuntimeError(f'{exe.name} version differs from source. Rebuild first.')


def checksum(path):
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    (RELEASE / (path.name + '.sha256')).write_bytes(f'{sha}  {path.name}\n'.encode('ascii'))
    print(f'{path.name}  {sha}')


def portable():
    target = ROOT / 'FarmMods-Portable.zip'
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.portable-') as work:
        temp = Path(work) / target.name
        with zipfile.ZipFile(temp, 'x', zipfile.ZIP_DEFLATED) as output:
            for name, path in PORTABLE.items():
                output.write(path, 'FarmMods/' + name)
        with zipfile.ZipFile(temp) as bundle:
            if bundle.namelist() != ['FarmMods/' + name for name in PORTABLE]:
                raise RuntimeError('Unexpected portable archive contents.')
            for name, path in PORTABLE.items():
                if bundle.read('FarmMods/' + name) != path.read_bytes():
                    raise RuntimeError(f'Portable copy verification failed for {name}.')
        temp.replace(target)
    checksum(target)


def installer(args):
    # A fresh stage prevents old installers, private local/ files or stray artifacts
    # from being picked up by Inno Setup's recursive [Files] entry.
    with tempfile.TemporaryDirectory(dir=ROOT / 'local', prefix='installer-stage-') as temp:
        stage = Path(temp)
        for name, path in INSTALLED.items():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        (stage / 'farmmods.install').write_text(VERSION + '\n', encoding='ascii')
        command = [args.iscc, '/Qp', f'/DAppVersion={VERSION}', f'/DStageDir={stage}']
        if args.language:
            command.append(f'/DChineseMessages={args.language.resolve(strict=True)}')
        if args.test_root:
            test_root = args.test_root.resolve()
            if test_root.parent != (ROOT / 'local').resolve() or not test_root.name.startswith('test-install-'):
                raise ValueError('Use a new local/test-install-<id> directory for installer tests')
            test_root.mkdir()
            command.append(f'/DTestRoot={test_root}')
        subprocess.run([*command, str(ROOT / 'scripts/FarmMods.iss')], check=True)
    if not args.test_root:
        checksum(RELEASE / 'FarmMods-Setup.exe')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iscc', help='Path to Inno Setup 6 ISCC.exe')
    parser.add_argument('--language', type=Path, help='Inno Setup ChineseSimplified.isl')
    parser.add_argument('--test-root', type=Path, help='Build an isolated test installer only')
    args = parser.parse_args()
    if (args.test_root or args.language) and not args.iscc:
        parser.error('--iscc is required to build an installer')
    verify_exe(GUI, False)
    verify_exe(CLI, True)
    from generate_guide import generate
    generate(COMMON['index.html'])
    if not args.test_root:
        portable()
    if args.iscc:
        installer(args)


if __name__ == '__main__':
    main()
