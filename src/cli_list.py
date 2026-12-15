"""Read-only views of warehouse inventory and applied Profile manifests."""
import sys
import unicodedata

from manager import LABEL, Problem, token, translation_source
from repository import InvalidCatalog, available_packages, catalog_library, read_remote
from versions import choices, load_history


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1
               for c in text if not unicodedata.combining(c))


def _table(headers, rows):
    if not rows:
        return
    # Long prerelease numbers and custom mod names should not push every
    # other row off screen. Let an oversized cell extend on its own line.
    table = [headers, *rows]
    columns = [min(10 if header == '仓库版本' else 26, max(_width(row[i]) for row in table))
               for i, header in enumerate(headers[:-1])]
    for row in table:
        cells = [v + ' ' * (w - _width(v)) for v, w in zip(row, columns)]
        print('  '.join([*cells, row[-1]]))


def _inventory(m):
    """Use one snapshot of the default versions for both presence and display."""
    lib, cache = m.lib, m.cache
    if cache.storage.s3:
        try:
            extra, _ = read_remote(cache)
            lib = catalog_library(m, extra)
        except InvalidCatalog:
            raise
        except Problem:
            print('未能读取 S3 新增模组清单，使用本机记录。', file=sys.stderr)
    try:
        history = load_history(cache, refresh=cache.storage.s3, mirror=False)
    except InvalidCatalog:
        raise
    except Problem:
        if not cache.storage.s3:
            raise
        print('未能刷新 S3 版本清单，使用本机记录。', file=sys.stderr)
        history = load_history(cache)
    try:
        stock = available_packages(cache, lib.rows, history=history)
    except Problem:
        raise
    except Exception as exc:
        if not cache.storage.s3:
            raise
        raise Problem('无法读取 S3 库存，请检查连接和仓库权限。可用 sdv list --installed 离线查看已安装模组。') from exc
    return lib, stock, choices(history, lib.rows)


def _installed(lib, name, saved):
    if not saved:
        print('尚未创建 Profile。')
        return
    print('Profile', name)
    if not saved['packages']:
        print('当前配置尚未安装模组。用 sdv list 查看仓库中可用的模组。')
    for k, version in saved['packages'].items():
        label = lib.info[k][0] if k in lib.info else '未收录模组'
        print(k, label, version, '已选择' if k in saved['roots'] else '依赖')
    if saved['translations']:
        print('汉化文件 ID', *saved['translations'])
    for warning in saved['warnings']:
        print('提示', warning)


def _missing(label, lib, stock, pins):
    groups = {**LABEL, 'zh-CN': '汉化', 'loader': '加载器'}
    rows = []
    for entry in lib.rows:
        k = token(entry)
        if k in stock or entry.get('unavailable'):
            continue
        name = lib.info[k][0] if k in lib.info else entry['name']
        rows.append((k, groups[entry['group']], pins.get(k, entry)['version'], name))
    print(f'{label}  ·  缺失或大小不符 {len(rows)} 个资源包')
    _table(('编号', '类型', '仓库版本', '资源名称'), rows)


def _visible(lib, stock):
    rules = lib.relations
    for k in lib.guide_order:
        if k in rules.hidden or k not in stock or rules.parent.get(k) in stock:
            continue
        yield k, ''
        children = [child for group in rules.groups.get(k, []) for child in group['items']
                    if child in stock]
        for child in children:
            yield child, '  └ ' if child == children[-1] else '  ├ '


def show_list(m, args):
    if args.missing:
        if args.profile is not None:
            raise Problem('--missing 查看整个仓库，请去掉 -p。')
        _missing(m.cache.storage.label, *_inventory(m))
        return
    name = args.profile if args.profile is not None else m.default()
    saved = m.current(name) if args.profile is not None or m.names() else None
    if args.installed or (args.profile is not None and not args.all):
        _installed(m.lib, name, saved)
        return
    lib, stock, pins = _inventory(m)
    packages = saved['packages'] if saved else {}
    rows = []
    children = installed = 0
    for k, indent in _visible(lib, stock):
        entry = lib.items[k]
        cn, original = lib.info[k][0], entry['name']
        if k in lib.relations.parent:
            children += 1
            cn = indent + cn if indent else cn + '（主模组未入库）'
        version = pins.get(k, entry)['version']
        if k in packages:
            installed += 1
            if packages[k] != version:
                original += f'（已安装版本 {packages[k]}）'
        rows.append(('已安装' if k in packages else '未安装', k, cn,
                     translation_source(lib, entry, stock), version, original))
    print(f'{m.cache.storage.label}  ·  {len(stock)} 个资源包（含前置和汉化）')
    profile = f'Profile {name}' if saved else '尚未创建 Profile'
    print(f'{profile}  ·  {len(rows)-children} 个主模组，{children} 个子模组，列表中已安装 {installed} 个')
    if not rows:
        print('仓库中暂无可显示的模组。可导入资源包或使用会员同步。')
    _table(('安装状态', 'ID', '中文名称', '汉化来源', '仓库版本', 'Mod 原名'), rows)
