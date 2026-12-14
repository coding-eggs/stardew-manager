"""Compare unsigned CI and local SaveLink DLLs on a PC with the actual game and SMAPI."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src' / 'SaveLink'
sys.path.insert(0, str(ROOT / 'src'))
from app_version import VERSION


def compile_plugin(folder: Path, *, contracts: bool) -> bytes:
    # Build fresh copies, so no previous obj/ or bin/ file can mask a mismatch.
    folder.mkdir()
    for path in (SRC / 'SaveLink.csproj', *SRC.glob('*.cs')):
        shutil.copyfile(path, folder / path.name)
    command = [
        'dotnet', 'build', 'SaveLink.csproj', '-c', 'Release', '-m:1', '-v:q',
        '-p:UseSharedCompilation=false', f'-p:Version={VERSION}',
        f'-p:InformationalVersion={VERSION}',
    ]
    if contracts:
        shutil.copytree(SRC / 'Contracts', folder / 'Contracts',
                        ignore=shutil.ignore_patterns('obj', 'bin'))
        command += ['-p:UseReferenceContracts=true', '-p:GamePath=NoInstalledGame']
    else:
        command.append('-p:UseReferenceContracts=false')
    subprocess.run(command, cwd=folder, check=True)
    output = folder / 'bin/Release/net6.0'
    plugin = output / 'FarmMods.SaveLink.dll'
    if set(output.rglob('*.dll')) != {plugin}:
        raise RuntimeError(f'Unexpected runtime DLLs in {output}')
    data = plugin.read_bytes()
    print(folder.name, hashlib.sha256(data).hexdigest(), flush=True)
    return data


def main():
    with tempfile.TemporaryDirectory() as temp:
        actual = compile_plugin(Path(temp) / 'game', contracts=False)
        ci = compile_plugin(Path(temp) / 'ci', contracts=True)
        if actual != ci:
            raise SystemExit('SaveLink mismatch. Check the API signatures, assembly versions and enum values.')
        print('Unsigned SaveLink DLLs are byte-for-byte identical.')


if __name__ == '__main__':
    main()
