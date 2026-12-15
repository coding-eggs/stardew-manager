"""Import a portable installation into a fresh data directory, without merging."""
from contextlib import nullcontext
from pathlib import Path
import shutil
import tempfile

from manager import Problem, digest, io_path, is_link, locked, read, safe_name, write
from profile_location import _inventory, _overlap, configured
from repository import Storage


def _plain(path):
    if path.resolve() != path or path.is_symlink() or (path.exists() and is_link(path)):
        raise Problem(f'导入路径不能包含链接或跳转到其他目录。\n{path}')
    return path.exists()


def _empty(home):
    if _plain(home) and (not home.is_dir() or any(home.iterdir())):
        raise Problem('安装版已有数据，不能覆盖或合并。请在首次启动前导入到空目录。')


def _plan(source, home):
    """Inventory only durable data. External folders stay in place and are not scanned."""
    local = source / 'local'
    entries, rewrites = {}, {}

    def add_file(path, key):
        if not _plain(path):
            return
        if not path.is_file():
            raise Problem(f'缺少普通文件。\n{path}')
        info = path.stat()
        entries[key] = (path, (info.st_size, info.st_mtime_ns))

    def add_tree(path, key):
        if not _plain(path):
            return
        if not path.is_dir():
            raise Problem(f'找不到数据文件夹。\n{path}')
        entries[key] = (path, None)
        for sub, info in _inventory(path).items():
            entries[key / sub] = (path / sub, info)

    for name in ('selection.json', 'paths.json', 'repository.json', 'added-mods.json',
                 'update-settings.json'):
        add_file(local / name, Path(name))
    for name in ('profiles', 'repository', 'backups', 'save-links', 'exports'):
        add_tree(local / name, Path(name))
    # Even an empty catalog directory disables the legacy unscoped S3 fallback.
    for name in ('catalog', 'versions'):
        folder = local / 'cache' / name
        if _plain(folder):
            if not folder.is_dir():
                raise Problem('便携版仓库清单缓存目录无效。')
            entries[folder.relative_to(local)] = (folder, None)
            for item in folder.glob('*.json'):
                add_file(item, item.relative_to(local))
    if not entries:
        raise Problem('没有找到可导入的便携版数据，请选择包含 local 的 FarmMods 程序目录。')
    add_file(source / 'relationships.json', Path('relationships.json'))
    if Path('selection.json') in entries:
        selected = read(local / 'selection.json')
        if not isinstance(selected, dict) or not isinstance(selected.get('profile'), str):
            raise Problem('便携版的 selection.json 无效，请先检查当前 Profile。')
        safe_name(selected['profile'])

    def relocate(path, name):
        exists = _plain(path)
        if _overlap(home, path) or source.is_relative_to(path) or path == local:
            raise Problem('Profile 或仓库位置与程序目录或安装版数据目录重叠。')
        if name == 'profiles' and not exists and path != local / name:
            raise Problem(f'请连接保存 Profile 的磁盘后重试。\n{path}')
        if not path.is_relative_to(source):
            return path
        if path.is_relative_to(local):
            key = path.relative_to(local)
            if key.parts[0].casefold() in ('build', 'build-deps', 'release', 'pyinstaller', 'cache', 'tmp'):
                raise Problem('请先将 Profile 或仓库移动到独立的数据目录。')
        else:
            # A custom folder beside local/ must also survive removal of the portable app.
            key = Path('portable-' + name)
        if key in entries:
            if entries[key] != (path, None):
                raise Problem('便携版的自定义目录存在冲突，请先调整目录。')
        else:
            add_tree(path, key)
        return home / key

    profiles, folder = configured(local), local / 'repository'
    if Path('repository.json') in entries:
        folder = Path(Storage(**read(local / 'repository.json')).validate().folder)
    if _overlap(profiles, folder):
        raise Problem('Profile 和仓库目录不能相互包含。')
    relocated_profiles, relocated_folder = home / 'profiles', home / 'repository'
    if Path('paths.json') in entries and read(local / 'paths.json')['profiles'] is not None:
        relocated_profiles = relocate(profiles, 'profiles')
        rewrites['paths.json'] = ('profiles', relocated_profiles)
    if Path('repository.json') in entries:
        relocated_folder = relocate(folder, 'repository')
        rewrites['repository.json'] = ('folder', relocated_folder)
    if _overlap(relocated_profiles, relocated_folder):
        raise Problem('导入后的 Profile 和仓库目录重叠，请先调整位置。')
    return entries, rewrites


def _copy(entries, stage):
    size = sum(info[0] for _, info in entries.values() if info)
    if shutil.disk_usage(stage).free < size:
        raise Problem(f'导入所需空间不足，请至少留出 {size / 1024**3:.2f} GB。')
    for key, (src, info) in entries.items():
        src = io_path(src)
        dest = stage / key
        if info is None:
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if is_link(src):
            raise Problem('复制过程中源文件变成链接，请检查便携版数据。')
        shutil.copy2(src, dest)
        if digest(src) != digest(dest):
            raise Problem(f'导入文件校验失败。\n{key}')


def import_portable(source: Path, home: Path) -> None:
    """Copy and verify first, then publish the entire data tree in one rename."""
    source, home = Path(source).absolute(), Path(home).absolute()
    local = source / 'local'
    try:
        if _overlap(source, home):
            raise Problem('便携版程序目录和安装版数据目录不能相同或相互包含。')
        if not _plain(source) or not _plain(local) or not local.is_dir():
            raise Problem('请选择包含 local 的便携版 FarmMods 程序目录。')
        _empty(home)
        # Avoid creating lock files in older portable installations. SaveLink holds
        # its lease without sharing while the game runs.
        lease = local / 'savelink.running'
        if _plain(lease):
            try:
                with lease.open('rb'):
                    pass
            except OSError as exc:
                raise Problem('请先退出游戏，再导入便携版数据。') from exc
        guard = locked(local) if _plain(local / 'manager.lock') else nullcontext()
        with guard:
            entries, rewrites = _plan(source, home)
            home.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=io_path(home.parent), prefix='.farmmods-import-') as tmp:
                stage = Path(tmp) / 'data'
                stage.mkdir()
                _copy(entries, stage)
                if _plan(source, home) != (entries, rewrites):
                    raise Problem('导入期间便携版数据发生变化，请关闭旧程序后重试。')
                for name, (field, new_path) in rewrites.items():
                    data = read(stage / name)
                    data[field] = str(new_path)
                    write(stage / name, data)
                _empty(home)
                # Windows cannot rename a directory over an existing empty one.
                existed = home.exists()
                if existed:
                    home.rmdir()
                try:
                    stage.rename(home)
                except OSError:
                    if existed:
                        home.mkdir(exist_ok=True)
                    raise
    except OSError as exc:
        raise Problem(f'无法导入便携版数据，请关闭游戏和旧程序，并检查磁盘和读写权限。\n{exc}') from exc
    except (TypeError, ValueError, RuntimeError) as exc:
        raise Problem('便携版设置或目录无效，请检查 paths.json 和 repository.json。') from exc
