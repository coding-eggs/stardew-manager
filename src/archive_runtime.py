"""Unmodified official Windows x64 7-Zip console runtime and redistribution files."""
import hashlib
from pathlib import Path

VERSION = '26.06'
BINARIES = {
    '7z.exe': 'dc0493429fe28136fcb177a0e77c9875cbb3b0bff5f2f8eeba4df302e98cef76',
    '7z.dll': '500db9eb17f3c21b729ba41dd02ecfe1823da05028c7e4ba129084cc74cc364e',
}
NOTICES = {
    'License.txt': '519ac0a4bded9c18ea02e0afb71f663d8c47373bd9facd3ac96a79f51d77765d',
    'Copying.txt': '1e7e6bae5a5bde32f1ae5a7c37a082d1ab03cf89354f7f936ac40be9e39a6531',
    '7z2606-src.tar.xz': 'a4e374c8f864f51df48c2cfd0e1413ec3b2ea030deae852d6a655402ebb61ac4',
}


def verify(folder, *, distribution=False):
    files = {**BINARIES, **NOTICES} if distribution else BINARIES
    for name, expected in files.items():
        path = folder / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('7-Zip checksum mismatch: ' + name)
    return folder / '7z.exe'


if __name__ == '__main__':
    verify(Path(__file__).resolve().parents[1] / 'resources/7zip', distribution=True)
