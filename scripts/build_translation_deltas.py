"""Derive supplemental strings locally. Never copy entire upstream language files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from manager import PIN, Library
from translation_delta import language, merge, render


def difference(name, desired, base, fid):
    change = {'path': name}
    if base:
        change['from'] = fid
    if name.endswith('/content.json'):
        change['desertName'] = desired['locations'][0]['displayname']
        return change
    original = list(base.values())
    for key, value in desired.items():
        if key in base:
            if base[key] != value:
                raise ValueError('Unexpected change to upstream text: ' + name)
        elif value in original:
            change.setdefault('aliases', {})[key] = original.index(value)
        else:
            change.setdefault('add', {})[key] = value
    positions = {k: i for i, k in enumerate(merge(base.copy(), change))}
    if list(positions) != list(desired):
        change['order'] = [positions[k] for k in desired]
    return change


def build(pack):
    lib = Library()
    patches = {}
    with zipfile.ZipFile(pack) as src, tempfile.TemporaryDirectory() as folder:
        def get(fid):
            e = lib.by_file[fid]
            path = Path(folder) / e['sha256']
            if not path.exists():
                item = src.getinfo('files/' + e['sha256'])
                if item.file_size != e['bytes']:
                    raise ValueError('Unexpected input size')
                data = src.read(item)
                if hashlib.sha256(data).hexdigest() != e['sha256']:
                    raise ValueError('Unexpected input hash')
                path.write_bytes(data)
            return path

        def read(fid, name):
            return language(get(fid), name)

        for e in lib.rows:
            if e['source'] != 'local':
                continue
            target = e['targetFileId']
            other = [i for i in lib.by_file[target]['translationFileIds'] if i > 0]
            base_id = other[0] if other else target
            inputs = {str(i): lib.by_file[i]['sha256'] for i in [target, *other]}
            files = []
            with zipfile.ZipFile(get(e['fileId'])) as archive:
                for name in archive.namelist():
                    desired = json.loads(archive.read(name))
                    base = {}
                    if name.endswith(('/zh.json', '/content.json')):
                        try:
                            base = read(base_id, name)
                        except KeyError:
                            if other:
                                raise
                    files.append(difference(name, desired, base, base_id))
            rule = {'inputs': inputs, 'files': files}
            render(e, rule, read)
            patches[str(e['fileId'])] = rule
    data = {'format': 1, 'catalog': PIN, 'patches': patches}
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
    path = ROOT / 'resources/zh-deltas.json'
    path.write_bytes(payload)
    print('Verified translation recipes:', len(patches), 'bytes:', len(payload),
          'sha256:', hashlib.sha256(payload).hexdigest())


if __name__ == '__main__':
    build(sys.argv[1])
