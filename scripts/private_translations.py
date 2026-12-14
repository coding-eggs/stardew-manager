"""Extract only the known local Chinese patches from a user's own FarmMods pack."""
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def expected():
    catalog = json.loads((ROOT / 'resources/catalog.json').read_text(encoding='utf-8'))
    files = {e['sha256']: e['bytes'] for e in catalog
             if e['source'] == 'local' and e['group'] == 'zh-CN'}
    if len(files) != 15:
        raise ValueError('Review the private package list before building.')
    return files


def checked(archive, prefix, digest, size):
    item = archive.getinfo(prefix + digest)
    if item.file_size != size:
        raise ValueError('Unexpected translation size')
    data = archive.read(item)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Unexpected translation checksum')
    return data


def verify_bundle(data):
    files = expected()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sorted(archive.namelist()) != sorted(files):
            raise ValueError('Unexpected private bundle contents')
        for digest, size in files.items():
            checked(archive, '', digest, size)


def build(pack):
    output = io.BytesIO()
    with zipfile.ZipFile(pack) as src, zipfile.ZipFile(output, 'w') as dest:
        for digest, size in expected().items():
            dest.writestr(digest, checked(src, 'files/', digest, size))
    verify_bundle(output.getvalue())
    path = ROOT / 'local/build/private-zh.zip'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(output.getvalue())
    print('Verified private translations:', len(expected()))


if __name__ == '__main__':
    build(sys.argv[1])
