"""Build the public offline catalog using only versioned, local inputs."""
from collections import Counter
from html import escape
import json
from pathlib import Path
import re

TEMPLATE = Path(__file__).with_name('guide_template.html')
RESOURCES = TEMPLATE.resolve().parents[1] / 'resources'
GROUPS = {
    'expansion': '内容扩展', 'utility': '实用功能', 'visual': '外观美化',
    'dependency': '前置框架', 'optional': '可选组件', 'zh-CN': '汉化补丁', 'loader': '加载器',
}


def _anchor(row):
    return '#m' + str(int(row['fileId'])) if 'fileId' in row else '#mod' + str(int(row['modId']))


def _download(row):
    if row['source'] == 'local':
        return '<p>本地制作的汉化补丁，无单独的原下载页。</p>'
    url = row['url']
    if row['source'] == 'nexus':
        expected = f"https://www.nexusmods.com/stardewvalley/mods/{row['modId']}?tab=files&file_id={row['fileId']}"
        if url != expected:
            raise ValueError('Unexpected Nexus download URL')
        label = 'Nexus 原下载页'
    elif row['source'] == 'github' and re.fullmatch(
            r'https://github\.com/[\w.-]+/[\w.-]+/releases/download/[\w.-]+/[\w.-]+', url):
        label = 'GitHub 原安装包'
    else:
        raise ValueError('Unknown download source')
    return f'<a class="src" href="{escape(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>'


def _language(row, translations):
    if row['group'] == 'zh-CN':
        local = row['source'] == 'local'
        return ('ext local check' if local else 'ext check',
                '<span class="tag patch">本地汉化</span>' if local else '<span class="tag warn">汉化需核对</span>')
    flags, tags = [], []
    if row['zhStatus'].startswith('embedded'):
        flags.append('built')
        tags.append('<span class="tag ok">内置中文</span>')
    if translations:
        flags.append('ext')
        tags.append('<span class="tag ok">另有汉化</span>')
        if any(t['source'] == 'local' for t in translations):
            flags.append('local')
    return ' '.join(flags) or 'other', ''.join(tags) or '<span class="tag">未检出中文</span>'


def _render(rows, guide):
    # Optional files share their parent's MOD ID. A translation can itself be a prerequisite.
    mods = {r['modId']: r for r in rows if r['group'] != 'optional'}
    files = {r['fileId']: r for r in rows if 'fileId' in r}

    def info(row):
        if row['group'] == 'zh-CN':
            target = info(files[row['targetFileId']])[0]
            version = row['targetVersion']
            return (target + ' · 简中汉化', row['name'], f'适用于{target} {version}。',
                    '先安装对应版本的本体及前置，再核对汉化包内的文件和作者说明。')
        key = f"f{row['fileId']}" if row['group'] == 'optional' else str(row['modId'])
        return guide[key]

    def link(row, prefix=''):
        title = info(row)[0]
        if row['group'] == 'zh-CN':
            title = f"{row['name']} · {row['version']}"
        return f'<a class="chip" href="{_anchor(row)}">{prefix}{escape(title)} ↗</a>'

    def entry(row):
        group = row['group']
        category = GROUPS[group]
        cn, en, about, usage = map(escape, info(row))
        mid, fid = int(row['modId']), int(row['fileId']) if 'fileId' in row else ''
        size = int(row['bytes'])
        version = escape(row['version'])
        deps = [mods[k] for k in row['requiresModIds']] + [files[k] for k in row.get('requiresFileIds', [])]
        if 'targetFileId' in row:
            deps.insert(0, files[row['targetFileId']])
        related = ''.join(dict.fromkeys(link(d) for d in deps))
        details = f'<h3>所需前置与关联包</h3>{related}' if related else ''
        order = row.get('translationInstallOrder')
        translations = [files[k] for k in (order or row.get('translationFileIds', []))]
        language, badges = _language(row, translations)
        if translations:
            details += '<h3>汉化安装顺序</h3>' if order else '<h3>配套汉化</h3>'
            for n, patch in enumerate(translations, 1):
                preferred = patch['fileId'] == row.get('preferredTranslationFileId')
                prefix = '优先使用 · ' if preferred else ''
                details += link(patch, f'{n}. ' if order else prefix)
        extras = [r for r in rows if r['group'] == 'optional' and r['targetFileId'] == fid]
        if extras:
            details += '<h3>可选组件</h3>' + ''.join(link(r) for r in extras)
        if row.get('note'):
            details += f'<div class="note">{escape(row["note"])}</div>'
        ids = ' · '.join(escape(c['uniqueId']) for c in row['components'])
        unique = f'<h3>SMAPI UniqueID</h3><div class="ids">{ids}</div>' if ids else ''
        file_id = f'　文件 ID {fid}' if fid else ''
        return f"""<details class="item" id="{_anchor(row)[1:]}" data-group="{group}" data-language="{language}"
 data-mid="{mid}" data-fid="{fid}" data-name="{en}" data-size="{size}">
<summary class="grid"><span class="name"><span class="tile" title="{category}"><svg aria-hidden="true"><use href="#icon-{group}"/></svg></span>
<span><b>{cn}</b><span class="en">{en}</span></span></span><span class="id">{mid}<small>{version}</small></span>
<span class="desc">{about}</span><span class="lang">{badges}</span><span class="arr" aria-hidden="true">⌄</span></summary>
<div class="body"><div class="cols"><section><h3>如何使用</h3><p>{usage}</p>{details}</section>
<section class="metadata"><h3>{category}　·　{size / 1e6:.2f} MB</h3><p>MOD ID {mid}{file_id}</p><p>{escape(row['name'])}</p>
{_download(row)}<div class="en">{escape(row['fileName'])}</div>{unique}</section></div>
<div class="storage">SHA-256　<code>{escape(row['sha256'])}</code> <button class="copy">复制</button></div></div></details>"""

    counts = Counter(r['group'] for r in rows)
    tabs = f'<button data-key="" aria-pressed="true">全部<small>{len(rows)}</small></button>'
    for key, label in GROUPS.items():
        tabs += f'<button data-key="{key}" aria-pressed="false">{label}<small>{counts[key]}</small></button>'
    featured = (3753, 5787, 7286, 2736, 2400)
    priority = {_anchor(mods[k]): n for n, k in enumerate(featured) if k in mods}
    ordered = sorted(rows, key=lambda r: priority.get(_anchor(r), len(featured)))
    fields = dict(count=str(len(rows)), translations=str(counts['zh-CN']), tabs=tabs,
                  megabytes=f"{sum(r['bytes'] for r in rows) / 1e6:.1f}", smapi=_anchor(mods[2400]),
                  rows='\n'.join(entry(row) for row in ordered))
    return re.sub(r'\{\{(\w+)\}\}', lambda m: fields[m[1]], TEMPLATE.read_text(encoding='utf-8'))


def generate(target: Path) -> None:
    rows = json.loads((RESOURCES / 'catalog.json').read_text(encoding='utf-8-sig'))
    lines = (RESOURCES / 'guide.txt').read_text(encoding='utf-8-sig').splitlines()
    guide = {key: data for key, *data in (line.split('|', 4) for line in lines if line)}
    page = _render(rows, guide)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(page.encode('utf-8'))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    generate(parser.parse_args().target)
