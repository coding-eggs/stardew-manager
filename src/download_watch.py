"""Receive one browser download during an interactive Nexus install."""
from contextlib import contextmanager
from pathlib import Path
import ctypes
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
import webbrowser

from manager import Problem, digest
from update_sources import MAX_PACKAGE


_FORMATS = {'.zip', '.7z', '.rar'}
_PARTIAL = {'.crdownload', '.part', '.partial', '.download', '.tmp'}
_MANUAL = '可用 --archive 指定已下载的压缩包。'


def downloads_directory():
    """Ask Windows for FOLDERID_Downloads, including folders moved by the user."""
    if os.name == 'nt':
        folder = uuid.UUID('374DE290-123F-4565-9164-39C4925E467B')
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(folder.bytes_le)
        result = ctypes.c_wchar_p()
        try:
            status = ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(result))
            if status == 0 and result.value:
                return Path(result.value)
        except (AttributeError, OSError):
            pass
        finally:
            if result:
                ctypes.windll.ole32.CoTaskMemFree(result)
    return Path.home() / 'Downloads'


def matches_mod_id(filename, mid):
    """Recognize Nexus archive names without treating version numbers as mod IDs."""
    path = Path(filename)
    if path.suffix.lower() not in _FORMATS:
        return False
    stem = re.sub(r' \([0-9]+\)$', '', path.stem)
    if Path(stem).suffix.lower() in _PARTIAL:
        return False
    # New names end in "modId version timestamp identifier". Prefer this
    # format so a dash in the mod title or date cannot select another mod.
    stamp = re.search(r'\s+\d{4}-\d\d-\d\dT\d\d-\d\dZ\s+\S+$', stem)
    if stamp:
        match = re.search(r'\s([0-9]+)\s+\S+$', stem[:stamp.start()])
    else:
        match = re.search(r'-([0-9]+)-(?=.)', stem)
    return bool(match and match.start() > 0 and match[1] == str(mid))


def _name_matches(path, record):
    if path.suffix.lower() not in _FORMATS:
        return False
    if not record.get('fileName'):
        return matches_mod_id(path, record['modId'])
    expected = Path(record['fileName'])
    return (path.suffix.lower() == expected.suffix.lower()
            and re.fullmatch(re.escape(expected.stem) + r'(?: \([0-9]+\))?', path.stem, re.I))


def _signature(path):
    info = path.lstat()
    if (stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400
            and info.st_nlink <= 1):
        return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size


def _snapshot(directory, record, *, initial=False):
    try:
        files = list(directory.iterdir())
        partial = {p.stem.casefold() for p in files if p.suffix.lower() in _PARTIAL}
        result = {}
        for path in files:
            if (not initial and path.name.casefold() in partial) or not _name_matches(path, record):
                continue
            try:
                signature = _signature(path)
            except FileNotFoundError:
                continue
            if signature and signature[-1]:
                result[path] = signature
        return result
    except OSError as exc:
        raise Problem(f'无法读取下载目录 {directory}。{_MANUAL}') from exc


def _copy_stable(path, signature, target):
    """Confirm the browser did not replace the file while it was being copied."""
    with path.open('rb') as src:
        info = os.fstat(src.fileno())
        if (not os.path.samestat(info, path.lstat()) or
                info.st_size != signature[-1] or _signature(path) != signature):
            return False
        with target.open('wb') as dst:
            shutil.copyfileobj(src, dst)
    return _signature(path) == signature and target.stat().st_size == signature[-1]


def _receive(directory, record, before, tmp, timeout):
    deadline = time.monotonic() + timeout
    previous, stable = {}, 0
    reason = '未检测到符合条件的新压缩包'
    while time.monotonic() < deadline:
        changed = {p: sig for p, sig in _snapshot(directory, record).items()
                   if before.get(p) != sig}
        if len(changed) > 1:
            raise Problem(f'检测到多个匹配的下载文件，无法确定要安装哪一个。{_MANUAL}')
        stable = stable + 1 if changed and changed == previous else 0
        previous = changed
        if stable >= 2:
            path, signature = next(iter(changed.items()))
            size = signature[-1]
            if size > MAX_PACKAGE:
                raise Problem('下载文件过大，超出允许的压缩包大小。')
            if record.get('bytes') and size != record['bytes']:
                reason = '下载文件大小与原站记录不符'
                if stable >= 10 or size > record['bytes']:
                    raise Problem(f'{reason}。{_MANUAL}')
            else:
                copy = tmp / path.name
                try:
                    ready = _copy_stable(path, signature, copy)
                except (FileNotFoundError, PermissionError):
                    ready = False
                    reason = '下载文件正被占用或已被移动'
                if ready:
                    if record.get('sha256') and digest(copy) != record['sha256'].lower():
                        raise Problem(f'下载文件 SHA-256 与仓库记录不符。{_MANUAL}')
                    return copy
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    raise Problem(f'等待下载超时，{reason}。{_MANUAL}')


@contextmanager
def wait_for_download(url, record, *, directory=None, timeout=600, log=print):
    """Yield an isolated copy. The browser's original always belongs to the user."""
    from nexus_add import parse_link, webpage

    mid, fid, _ = parse_link(url)
    if (not url.lower().startswith('https://') or mid != record['modId'] or
            (fid and record.get('fileId') and fid != record['fileId'])):
        raise Problem('下载页与指定的 Nexus 模组或文件编号不符。')
    # Never open or print arbitrary query parameters, including NXM credentials.
    url = webpage(mid, fid or record.get('fileId'))
    directory = Path(directory).expanduser() if directory is not None else downloads_directory()
    before = _snapshot(directory, record, initial=True)
    log(f'请在 Nexus 网页手动确认下载，并保留原文件名保存到 {directory}。下载完成后会自动继续。')
    try:
        opened = webbrowser.open(url)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        log(f'无法启动浏览器，请手动打开 {url}')
    try:
        staging = tempfile.TemporaryDirectory(prefix='farmmods-download-')
    except OSError as exc:
        raise Problem('无法创建下载临时目录，请检查磁盘空间和权限。') from exc
    with staging as tmp:
        try:
            package = _receive(directory, record, before, Path(tmp), timeout)
        except OSError as exc:
            raise Problem(f'读取下载文件或创建临时副本失败。{_MANUAL}') from exc
        yield package
