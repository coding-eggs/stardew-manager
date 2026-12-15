"""Direct game targets. Never make the game's Mods folder a Profile release."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from compatibility import Runtime, components
from manager import (CONFLICTS, Problem, apply_translation, is_link, locked,
                     manifest, relative, token, unpack)
from repository import check_storage


def launch(m, vanilla=False, dry=False):
    exe = m.game / ('Stardew Valley.exe' if vanilla else 'StardewModdingAPI.exe')
    if not exe.is_file():
        raise Problem(f'找不到 {exe}，请核对 SDV_GAME。')
    args = [str(exe)]
    m.log(subprocess.list2cmdline(args))
    m.log('使用游戏原有存档，不按 Profile 筛选。请勿在缺少必要模组时覆盖旧存档。')
    if not dry:
        with locked(m.home):
            m.saves.check_idle(external=True)
            env = os.environ.copy()
            for key in ('FARMMODS_HOME', 'FARMMODS_PROFILES', 'SMAPI_MODS_PATH'):
                env.pop(key, None)
            subprocess.Popen(args, cwd=m.game, env=env)
    return args


def scan(game):
    """Read enabled components, stopping at each mod root as SMAPI does."""
    root = game / 'Mods'
    found = {}
    if not os.path.lexists(root):
        return found

    def fail(exc):
        raise exc

    def check_folder(path):
        if is_link(path) or not path.is_dir():
            raise Problem('无法安全扫描链接或无效目录 ' + str(path))

    check_folder(root)
    for folder, dirs, files in os.walk(root, onerror=fail):
        path = Path(folder)
        filename = next((f for f in files if f.casefold() == 'manifest.json'), None)
        if not filename:
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for child in dirs:
                check_folder(path / child)
            continue
        dirs.clear()
        file = path / filename
        if path == root or is_link(file):
            raise Problem('请检查异常清单 ' + str(file))
        data = manifest(file)
        uid = str(data.get('uniqueid') or '').strip().casefold()
        if not uid or uid in found:
            raise Problem(f'组件 ID 缺失或重复 {uid}，请检查 {path}')
        found[uid] = (path, data)
    return found


def ids(entry):
    return {c['uniqueId'].strip().casefold() for c in entry['components']}


def installed(lib, inventory):
    return {k for k, e in lib.items.items() if ids(e) and ids(e) <= inventory.keys()}


def additions(m, plan, inventory):
    """Reuse whole packages. Never patch, replace or delete user-managed files."""
    existing = installed(m.lib, inventory)
    packages = []
    for e in plan.packages:
        key = token(e)
        overlap = ids(e) & inventory.keys()
        if key in existing:
            for uid in overlap:
                path, data = inventory[uid]
                dll = data.get('entrydll')
                if dll and not (path / relative(dll)).is_file():
                    raise Problem('已有组件缺少文件，请先修复 ' + uid)
            m.log('沿用游戏目录已有模组  ' + e['name'])
            continue
        if overlap:
            raise Problem('已有部分同名组件，为避免覆盖已停止安装 ' + ', '.join(sorted(overlap)))
        missing = [uid for uid in e.get('missing', []) if uid.casefold() not in inventory]
        if missing:
            raise Problem('缺少前置 ' + ', '.join(missing))
        packages.append(e)
    keys = {token(e) for e in packages}
    for group in m.lib.relations.conflicts + CONFLICTS:
        if keys & group and existing & group:
            raise Problem('与游戏目录中的模组冲突 ' + '、'.join(m.lib.info[k][0] for k in sorted(existing & group)))
    patches = [z for z in plan.patches if token(m.lib.by_file[z['targetFileId']]) in keys]
    return replace(plan, packages=packages, patches=patches)


def check_snapshot(m, inventory):
    if scan(m.game) != inventory:
        raise Problem('游戏 Mods 目录已经变化，请刷新后重试。')


def install(m, plan, inventory, offline=False):
    if not plan.packages:
        return None
    if not (m.game / 'StardewModdingAPI.exe').is_file():
        raise Problem('游戏目录未找到 SMAPI，请先安装 SMAPI 或检查 SDV_GAME。')
    m.saves.check_idle(external=True)
    check_storage(m)
    check_snapshot(m, inventory)
    root = m.game / 'Mods'

    def extract(entry, dest):
        with m.cache.archive(entry, offline) as (archive, origin):
            m.log(f'{origin}  {entry["name"]}')
            unpack(archive, dest)

    # Stage on the same volume but outside SMAPI's search path. Only publish
    # the newly extracted batch, with a single rename after all checks pass.
    with TemporaryDirectory(dir=m.game, prefix='.farmmods-') as folder:
        stage = Path(folder) / 'batch'
        stage.mkdir()
        for e in plan.packages:
            extract(e, stage / token(e))
        staged_keys = {token(e) for e in plan.packages}
        for z in plan.patches:
            src = Path(folder) / token(z)
            extract(z, src)
            base = stage / token(m.lib.by_file[z['targetFileId']])
            paths = [p.parent for p in base.rglob('manifest.json')]
            outputs = []
            if not apply_translation(z, src, base, paths, stage, outputs):
                raise Problem('无法安全应用汉化，请检查版本或关闭自动汉化。' + z['name'])
            if any(dst.relative_to(stage).parts[0] not in staged_keys for _, dst, _ in outputs):
                raise Problem('汉化需要修改已有模组，已停止安装。请关闭自动汉化后重试。')
        new = components(stage)
        duplicate = new.keys() & inventory.keys()
        if duplicate:
            raise Problem('已有相同组件，安装已取消 ' + ', '.join(sorted(duplicate)))
        for e in plan.packages:
            if not ids(e) or not ids(e) <= new.keys():
                raise Problem('归档组件不完整 ' + e['name'])
        runtime = Runtime(m.game)
        if not runtime.api or not runtime.game:
            raise Problem('无法验证游戏或 SMAPI 版本，安装已取消。')
        runtime.check({**{uid: data for uid, (_, data) in inventory.items()}, **new}, only=new)
        dest = root / f'FarmMods-{token(plan.packages[-1])}-{uuid4().hex[:8]}'
        with locked(m.home):
            check_storage(m)
            m.saves.check_idle(external=True)
            check_snapshot(m, inventory)
            root.mkdir(exist_ok=True)
            if is_link(root) or os.path.lexists(dest):
                raise Problem('目标目录已变化，请重新检查。')
            stage.rename(dest)
        return dest
