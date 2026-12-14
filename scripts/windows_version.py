"""Generate the PE version resources used by PyInstaller and signing policy checks."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from app_version import VERSION


def resource(name):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', VERSION):
        raise ValueError('Expected a stable three-component version')
    version = (*map(int, VERSION.split('.')), 0)
    fields = {
        'CompanyName': 'coding-eggs',
        'FileDescription': 'FarmMods' if name == 'FarmMods' else 'FarmMods CLI',
        'FileVersion': VERSION,
        'InternalName': name,
        'OriginalFilename': name + '.exe',
        'ProductName': 'FarmMods',
        'ProductVersion': VERSION,
    }
    strings = ',\n'.join(f'StringStruct({key!r}, {value!r})' for key, value in fields.items())
    return f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={version}, prodvers={version}, mask=0x3f,
                      flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable('040904B0', [{strings}])]),
          VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"""


if __name__ == '__main__':
    folder = ROOT / 'local'
    folder.mkdir(exist_ok=True)
    for name in ('FarmMods', 'sdv'):
        (folder / f'{name}.version').write_text(resource(name), encoding='utf-8')
    print(VERSION)
