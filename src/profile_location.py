"""Copy an intact Profile tree before switching the desktop and CLI to its new root."""
from pathlib import Path
import shutil
import tempfile

from manager import Problem, digest, io_path, is_link, locked, read, write


def configured(home):
    config=home/'paths.json'
    try:
        data=read(config)
    except FileNotFoundError:
        return home/'profiles'
    except ValueError as exc:
        raise Problem(f'无法读取 Profile 位置，请检查 {config}') from exc
    if isinstance(data,dict) and 'profiles' in data:
        value=data['profiles']
        if value is None:return home/'profiles'
        if isinstance(value,str) and Path(value).is_absolute():return Path(value)
    raise Problem(f'Profile 位置无效，请检查 {config}')


def _check_root(root):
    if root.resolve()!=root or root.is_symlink() or (root.exists() and is_link(root)):
        raise Problem('Profile 位置不能使用目录链接。')
    if root.exists() and not root.is_dir():
        raise Problem('请选择文件夹作为 Profile 位置。')


def check_current(m):
    if configured(m.home)!=m.folder:
        raise Problem('另一窗口已更改 Profile 位置，请重新打开管理器。')
    _check_root(m.folder)
    if m.folder!=m.home/'profiles' and not m.folder.is_dir():
        raise Problem(f'无法访问 Profile 目录，请连接磁盘或恢复原目录后重试。\n{m.folder}')


def _overlap(first,second):
    return first.is_relative_to(second) or second.is_relative_to(first)


def _inventory(root):
    """Track empty directories and detect changes during large transfers."""
    root=io_path(root)
    entries={}
    def scan(folder):
        for child in folder.iterdir():
            if is_link(child):
                raise Problem(f'无法安全复制目录链接或文件链接。\n{child}')
            key=child.relative_to(root)
            if child.is_dir():
                entries[key]=None
                scan(child)
            elif child.is_file():
                info=child.stat()
                entries[key]=(info.st_size,info.st_mtime_ns)
            else:raise Problem(f'无法复制特殊文件。\n{child}')
    scan(root)
    return entries


def _verify(source,target,entries,log):
    source,target=io_path(source),io_path(target)
    if {p.name for p in source.iterdir()}!={p.name for p in target.iterdir()}:return False
    copied=_inventory(target)
    if entries.keys()!=copied.keys():return False
    for i,(key,info) in enumerate(entries.items()):
        if i%200==0:log(f'正在校验 Profile  ·  {i} / {len(entries)}')
        if info is None:
            if copied[key] is not None:return False
        elif copied[key] is None or info[0]!=copied[key][0] or digest(source/key)!=digest(target/key):
            return False
    return True


def _copy(m,target,entries):
    source=m.folder
    size=sum(info[0] for info in entries.values() if info)
    if shutil.disk_usage(target).free<size:
        raise Problem(f'目标磁盘空间不足，至少需要 {size/1024**3:.2f} GB 可用空间。')
    # Only a private staging directory is removed on failure. Never replace user files.
    with tempfile.TemporaryDirectory(dir=io_path(target),prefix='.farmmods-') as tmp:
        stage=Path(tmp)
        for i,(key,info) in enumerate(entries.items()):
            if i%200==0:m.log(f'正在复制 Profile  ·  {i} / {len(entries)}')
            if info is None:(stage/key).mkdir()
            else:shutil.copy2(io_path(source/key),stage/key)
        m.log('正在校验全部 Profile 文件…')
        if not _verify(source,stage,entries,m.log):
            raise Problem('文件校验未通过，原有配置仍在使用。')
        if any(io_path(item)!=stage for item in target.iterdir()):
            raise Problem('目标目录出现其他文件，请选择空目录重试。')
        # A Windows file lock may interrupt publication after the first profile.
        # Only take back copies we published and that still match the source.
        published=[]
        try:
            for item in list(stage.iterdir()):
                published.append(item.rename(target/item.name))
        except OSError as exc:
            for item in reversed(published):
                try:
                    original=source/item.name
                    if is_link(item):continue
                    if item.is_dir():
                        subset={p.relative_to(item.name):info for p,info in entries.items()
                                if len(p.parts)>1 and p.parts[0]==item.name}
                        if not _verify(original,item,subset,m.log):continue
                    elif not item.is_file() or digest(original)!=digest(item):continue
                    item.rename(stage/item.name)
                except (OSError,Problem):
                    continue
            if any(item.exists() for item in published):
                raise Problem('复制中断，部分副本被占用或已变化，已保留。请检查目标目录后重试。') from exc
            raise


def relocate(m,folder):
    target=Path(folder)
    if not target.is_absolute() or not target.name:raise Problem('请选择完整的 Profile 文件夹路径。')
    with locked(m.home):
        check_current(m)
        source=m.folder
        if target==source:return
        _check_root(target)
        if _overlap(target,source):
            raise Problem('新旧 Profile 目录不能相互包含。')
        protected=[m.cache.folder,m.saves.root,m.saves.links,m.saves.backups,m.home/'exports',m.game]
        protected.append(Path(m.cache.storage.folder))
        protected.extend(m.home/name for name in ('paths.json','selection.json','manager.lock','savelink.running'))
        if m.home.is_relative_to(target) or any(_overlap(target,p.resolve()) for p in protected if p is not None):
            raise Problem('请为 Profile 选择独立的文件夹，避开游戏、存档、缓存和备份目录。')
        m.saves.check_idle(external=True)
        if not m.names():raise Problem('当前没有可复制的 Profile。')
        entries=_inventory(source)
        target.mkdir(parents=True,exist_ok=True)
        if any(target.iterdir()):
            # Allow switching back to an unchanged previous location, never merge two trees.
            m.log('正在核对已有目录…')
            if not _verify(source,target,entries,m.log):
                if target==m.home/'profiles':
                    raise Problem('默认目录内保留着其他版本。请先给旧目录改名，再恢复默认位置。')
                raise Problem('目标目录已有不同的文件。请选择空文件夹，原有内容不会被覆盖。')
        else:
            _copy(m,target,entries)
        if _inventory(source)!=entries:
            raise Problem('复制期间原目录发生变化，请退出游戏并重新选择空目录。')
        m.saves.check_idle()
        check_current(m)
        write(m.home/'paths.json',{'profiles':None if target==m.home/'profiles' else str(target)})
        m.folder=target
