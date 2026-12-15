"""Build catalog-compatible translation ZIPs from verified upstream archives."""
import hashlib
import io
import json
import re
import zipfile

from manager import APP, PIN, Problem, relative, seven

RULES = APP / 'zh-deltas.json'
RULES_HASH = 'defe6d62bde1ab6ad4ef992ef2dc0ee4eb4e1b38afe7dcaa97ee72573278bbd2'


def rules():
    if not RULES.is_file():
        return {}
    try:
        payload = RULES.read_bytes()
        if hashlib.sha256(payload).hexdigest() != RULES_HASH:
            raise Problem('汉化规则校验失败，未生成汉化。请恢复程序文件或取消自动补全。')
        data = json.loads(payload)
        if data['catalog'] == PIN and data['format'] == 1:
            return {int(k): v for k, v in data['patches'].items()}
    except (OSError, AttributeError, ValueError, KeyError, TypeError):
        pass
    raise Problem('汉化规则与当前清单不匹配，请恢复程序文件或取消自动补全。')


def language(path, name):
    """Read just one known member. SMAPI accepts comments and trailing commas."""
    relative(name)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo(name)
            if info.file_size > 2**21:
                raise Problem('语言文件超过限制。')
            data = archive.read(info)
    else:
        data = seven(['x', '-so', '-spd', '-p-', str(path.resolve()), '--', name])
    text = data.decode('utf-8-sig')
    for pattern in (r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/',
                    r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])'):
        text = re.sub(pattern, lambda m: m[0] if m[0].startswith('"') else '', text, flags=re.S)
    return json.loads(text, strict=False)


def merge(base, change):
    if 'desertName' in change:
        # Retain the actual bus route, including map coordinates and ticket price.
        base['locations'][0]['displayname'] = change['desertName']
        return base
    original = list(base.values())
    for key, index in change.get('aliases', {}).items():
        base[key] = original[index]
    base.update(change.get('add', {}))
    if 'order' in change:
        items = list(base.items())
        return dict(items[i] for i in change['order'])
    return base


def render(entry, rule, read):
    """Use deterministic JSON and ZIP encoding to preserve existing rollback pins."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for change in rule['files']:
            name = change['path']
            relative(name)
            base = read(change['from'], name) if 'from' in change else {}
            data = json.dumps(merge(base, change), ensure_ascii=False, indent=2) + '\n'
            info = zipfile.ZipInfo(name)
            info.create_system = 0
            archive.writestr(info, data.encode('utf-8'), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    payload = output.getvalue()
    if len(payload) != entry['bytes'] or hashlib.sha256(payload).hexdigest() != entry['sha256']:
        raise Problem('生成的汉化与清单不匹配，未写入仓库。')
    return payload


def generate(cache, entry, rule, verified):
    for fid, sha in rule['inputs'].items():
        source = verified.get(int(fid))
        if not source or source['sha256'] != sha:
            raise Problem(f'缺少匹配的原包或原汉化（文件 {fid}），请重试同步。')
    if rule['inputs'].get(str(entry['targetFileId'])) != entry['targetSha256']:
        raise Problem('本体版本与汉化规则不一致。')

    def read(fid, name):
        if str(fid) not in rule['inputs']:
            raise Problem('未声明的汉化来源。')
        with cache.archive(verified[fid], allow_upstream=False) as (path, _):
            return language(path, name)

    return render(entry, rule, read)
