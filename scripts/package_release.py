"""Build the portable ZIP and optional per-user installer from known files only."""
import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from app_version import VERSION
import archive_runtime

RELEASE = ROOT / 'local/release'
PRIVATE = ROOT / 'local/private'
GUI = ROOT / 'FarmMods.exe'
CLI = RELEASE / 'sdv.exe'
RULES = ROOT / 'resources/relationships.json'
COMMON = {name: ROOT / name for name in ('00-首次使用指南.html', 'README.md', 'LICENSE')}
COMMON['index.html'] = RELEASE / 'index.html'
COMMON['FarmMods.exe'] = GUI
SEVEN = ROOT / 'resources/7zip'
for name in archive_runtime.NOTICES:
    COMMON['ThirdParty/7-Zip/' + name] = SEVEN / name
PORTABLE = {**COMMON, 'sdv.exe': CLI, 'sdv.cmd': ROOT / 'sdv.cmd', 'relationships.json': RULES}
INSTALLED = {**COMMON, 'bin/sdv.exe': CLI, 'resources/relationships.json': RULES}


def verify_icon(image):
    """Check the Windows shell icon group and its actual image payloads."""
    ico = (ROOT / 'resources/FarmMods.ico').read_bytes()
    count = struct.unpack_from('<H', ico, 4)[0]
    expected = {}
    for i in range(count):
        w, h, length, offset = struct.unpack_from('<BB6xII', ico, 6 + i * 16)
        expected[w or 256, h or 256] = ico[offset:offset + length]
    if not all((n, n) in expected for n in (16, 24, 32, 48, 256)):
        raise RuntimeError('FarmMods.ico lacks required Windows icon sizes.')

    def data(entry):
        info = entry.directory.entries[0].data.struct
        return image.get_data(info.OffsetToData, info.Size)

    # RT_GROUP_ICON stores resource IDs in place of the ICO file offsets.
    resources = {e.id: e.directory.entries for e in image.DIRECTORY_ENTRY_RESOURCE.entries}
    groups = resources.get(14, [])
    if not groups:
        raise RuntimeError('Missing Windows icon group.')
    icons = {entry.id: data(entry) for entry in resources.get(3, [])}
    group = data(groups[0])
    actual = {}
    for i in range(struct.unpack_from('<H', group, 4)[0]):
        w, h, icon_id = struct.unpack_from('<BB10xH', group, 6 + i * 14)
        actual[w or 256, h or 256] = icons.get(icon_id)
    if actual != expected:
        raise RuntimeError('Embedded Windows icon differs from FarmMods.ico.')


def verify_exe(exe, console, private=False):
    sys.path.insert(0, str(ROOT / 'local/build-deps'))
    import pefile
    from PyInstaller.archive.readers import CArchiveReader

    with pefile.PE(str(exe)) as image:
        verify_icon(image)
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
    if ('private-zh.zip' in archive.toc) != private:
        raise RuntimeError('Wrong build type. Check private translations before packaging.')
    if private:
        from private_translations import verify_bundle
        verify_bundle(archive.extract('private-zh.zip'))
    resources = ('catalog.json', 'catalog_files.json.gz', 'guide.txt', 'relationships.json')
    embedded = {name: ROOT / 'resources' / name for name in resources}
    archive_runtime.verify(SEVEN, distribution=True)
    for name in (*archive_runtime.BINARIES, 'License.txt', 'Copying.txt'):
        embedded[str(Path('7zip') / name)] = SEVEN / name
    if not console:
        embedded['FarmMods.ico'] = ROOT / 'resources/FarmMods.ico'
        rules = ROOT / 'resources/zh-deltas.json'
        if rules.is_file():
            from translation_delta import RULES_HASH
            if hashlib.sha256(rules.read_bytes()).hexdigest() != RULES_HASH:
                raise RuntimeError('Translation rules differ from the verified set.')
            embedded[rules.name] = rules
        elif rules.name in archive.toc:
            raise RuntimeError('Unexpected translation rules. Rebuild the application.')
    for name in ('manifest.json', 'FarmMods.SaveLink.dll'):
        embedded[str(Path('SaveLink') / name)] = ROOT / 'src/SaveLink' / name
    for name, path in embedded.items():
        data = archive.extract(name)
        if data != path.read_bytes():
            raise RuntimeError(f'Embedded {name} differs from the release copy. Rebuild first.')
        if name.endswith('FarmMods.SaveLink.dll') and b'.pdb' in data.lower():
            raise RuntimeError('Build SaveLink in Release mode without debug paths.')
    modules = archive.open_embedded_archive('PYZ.pyz')
    if VERSION not in modules.extract('app_version').co_consts:
        raise RuntimeError(f'{exe.name} version differs from source. Rebuild first.')


def checksum(path):
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = PRIVATE if path.parent == PRIVATE else RELEASE
    (folder / (path.name + '.sha256')).write_bytes(f'{sha}  {path.name}\n'.encode('ascii'))
    print(f'{path.name}  {sha}')


def portable(private=False):
    target = PRIVATE / 'FarmMods-Private-Portable.zip' if private else ROOT / 'FarmMods-Portable.zip'
    files = {**PORTABLE, 'FarmMods.exe': PRIVATE / 'FarmMods.exe'} if private else PORTABLE
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.portable-') as work:
        temp = Path(work) / target.name
        with zipfile.ZipFile(temp, 'x', zipfile.ZIP_DEFLATED) as output:
            for name, path in files.items():
                output.write(path, 'FarmMods/' + name)
        with zipfile.ZipFile(temp) as bundle:
            if bundle.namelist() != ['FarmMods/' + name for name in files]:
                raise RuntimeError('Unexpected portable archive contents.')
            for name, path in files.items():
                if bundle.read('FarmMods/' + name) != path.read_bytes():
                    raise RuntimeError(f'Portable copy verification failed for {name}.')
        temp.replace(target)
    checksum(target)


def installer(args):
    # A fresh stage prevents old installers, private local/ files or stray artifacts
    # from being picked up by Inno Setup's recursive [Files] entry.
    with tempfile.TemporaryDirectory(dir=ROOT / 'local', prefix='installer-stage-') as temp:
        stage = Path(temp)
        files = {**INSTALLED, 'FarmMods.exe': PRIVATE / 'FarmMods.exe'} if args.private else INSTALLED
        for name, path in files.items():
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        (stage / 'farmmods.install').write_text(VERSION + '\n', encoding='ascii')
        command = [args.iscc, '/Qp', f'/DAppVersion={VERSION}', f'/DStageDir={stage}']
        if args.private:
            command.extend([f'/O{PRIVATE}', '/FFarmMods-Private-Setup'])
        if args.language:
            command.append(f'/DChineseMessages={args.language.resolve(strict=True)}')
        if args.test_root:
            test_root = args.test_root.resolve()
            if test_root.parent != (ROOT / 'local').resolve() or not test_root.name.startswith('test-install-'):
                raise ValueError('Use a new local/test-install-<id> directory for installer tests')
            test_root.mkdir()
            command.append(f'/DTestRoot={test_root}')
        subprocess.run([*command, str(ROOT / 'scripts/FarmMods.iss')], check=True)
    import pefile
    output = (test_root / 'FarmMods-Setup-Test.exe' if args.test_root
              else PRIVATE / 'FarmMods-Private-Setup.exe' if args.private
              else RELEASE / 'FarmMods-Setup.exe')
    with pefile.PE(str(output)) as image:
        verify_icon(image)
    if not args.test_root:
        checksum(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iscc', help='Path to Inno Setup 6 ISCC.exe')
    parser.add_argument('--language', type=Path, help='Inno Setup ChineseSimplified.isl')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--test-root', type=Path, help='Build an isolated test installer only')
    mode.add_argument('--private', action='store_true', help='Package private GUI only under local/private')
    args = parser.parse_args()
    if (args.test_root or args.language) and not args.iscc:
        parser.error('--iscc is required to build an installer')
    verify_exe(PRIVATE / 'FarmMods.exe' if args.private else GUI, False, args.private)
    verify_exe(CLI, True)
    from generate_guide import generate
    generate(COMMON['index.html'])
    if not args.test_root:
        portable(args.private)
    if args.iscc:
        installer(args)


if __name__ == '__main__':
    main()
