"""Stable FarmMods releases. Only an explicit user action starts a download."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import uuid
import zipfile

from app_version import VERSION
from archive_runtime import NOTICES
from compatibility import file_version
from manager import APP, BASE, FROZEN, HOME, INSTALLED, Problem, digest, locked
from update_sources import Redirect, request

REPO = 'coding-eggs/stardew-manager'
LATEST = f'https://api.github.com/repos/{REPO}/releases/latest'
RELEASES = f'https://github.com/{REPO}/releases'


def _latest_tag():
    try:
        release = request(LATEST, ('api.github.com',), limit=1024*1024)
    except Problem:
        # GitHub's unauthenticated API quota is shared by users behind one IP.
        # Read the official latest-release redirect without parsing HTML.
        opener = urllib.request.build_opener(Redirect(('github.com',)))
        req = urllib.request.Request(RELEASES + '/latest', headers={'User-Agent': 'FarmMods/' + VERSION})
        with opener.open(req, timeout=8) as response:
            url = response.geturl()
        if not url.startswith(RELEASES + '/tag/'):
            raise ValueError('Unexpected release page')
        return url.removeprefix(RELEASES + '/tag/')
    if (not isinstance(release, dict) or release.get('draft') is not False
            or release.get('prerelease') is not False):
        raise ValueError('Expected a public stable release')
    return release.get('tag_name')


def _newer(tag):
    if not isinstance(tag, str) or not re.fullmatch(r'v?[0-9]{1,6}(?:\.[0-9]{1,6}){2}', tag):
        raise ValueError('Unexpected release tag')
    remote = tuple(map(int, tag.removeprefix('v').split('.')))
    current = tuple(map(int, VERSION.split('.')))
    return tag if remote > current else None


def newer_tag():
    return _newer(_latest_tag())


def start_check(events, ticket):
    """The worker retains only the event queue and ticket, never Tk widgets."""
    def run():
        try:
            tag, error = newer_tag(), ''
        except ValueError:
            tag, error = None, '无法识别 GitHub 版本'
        except Exception:
            tag, error = None, 'GitHub 检查失败，请重试'
        events.put(('app-release', (ticket, tag, error)))
    threading.Thread(target=run, name='FarmMods release check', daemon=True).start()


SETUP = 'FarmMods-Setup.exe'
PORTABLE = 'FarmMods-Portable.zip'
MAX_BYTES = 160 * 1024**2
HOSTS = ('github.com', 'release-assets.githubusercontent.com',
         'objects.githubusercontent.com', 'github-releases.githubusercontent.com')
FILES = ('FarmMods.exe', 'sdv.exe', 'sdv.cmd', 'README.md', '00-首次使用指南.html',
         'index.html', 'LICENSE', 'relationships.json', *('ThirdParty/7-Zip/'+n for n in NOTICES))


def supported():
    # A development or private build must never be replaced by the public release.
    return (os.name == 'nt' and FROZEN and Path(sys.executable) == BASE/'FarmMods.exe'
            and not (APP/'private-zh.zip').exists() and not (BASE/'src/desktop.py').exists()
            and (INSTALLED or (BASE/'sdv.exe').is_file()))


def _check_target():
    if not supported() or file_version(BASE/'FarmMods.exe') != VERSION:
        raise Problem('当前程序不支持原地更新，或已被其他进程更新。请重新打开管理器。')
    if INSTALLED and (BASE/'farmmods.install').read_text(encoding='ascii').strip() != VERSION:
        raise Problem('安装记录与当前版本不符，请使用完整安装包修复。')


class _ReleaseRedirect(Redirect):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc.lower() not in HOSTS:
            raise Problem('已拒绝非 GitHub 下载地址。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(tag, dest, report, cancelled):
    if not _newer(tag):
        raise Problem('只能更新到更高版本。')
    # Confirm the exact release again after the click. Never execute an HTML
    # fallback, a URL supplied by release notes, or an unverified mirror.
    release = request(LATEST, ('api.github.com',), limit=1024**2)
    if (not isinstance(release, dict) or release.get('tag_name') != tag or
            release.get('draft') is not False or release.get('prerelease') is not False):
        raise Problem('正式版信息已变化，请重新检查更新。')
    url = f'{RELEASES}/download/{tag}/{dest.name}'
    assets = [a for a in release.get('assets', []) if a.get('name') == dest.name]
    if len(assets) != 1 or assets[0].get('browser_download_url') != url:
        raise Problem('此正式版缺少对应的官方更新包。')
    size, sha = assets[0].get('size'), assets[0].get('digest')
    if (type(size) is not int or not 0 < size <= MAX_BYTES or
            not isinstance(sha, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', sha)):
        raise Problem('GitHub 未提供有效的大小或 SHA-256，已停止更新。')
    req = urllib.request.Request(url, headers={'User-Agent': 'FarmMods/'+VERSION})
    opener = urllib.request.build_opener(_ReleaseRedirect(HOSTS))
    with opener.open(req, timeout=30) as response, dest.open('xb') as out:
        while True:
            if cancelled():
                raise Problem('已取消管理器更新。')
            chunk = response.read(256*1024)
            if not chunk:
                break
            if out.tell()+len(chunk) > size:
                raise Problem('下载大小超出发布记录。')
            out.write(chunk)
            report(f'正在下载 {tag}　{out.tell()*100//size}%　共 {size/1024**2:.1f} MB')
    report('正在校验更新包…')
    if dest.stat().st_size != size or 'sha256:'+digest(dest) != sha:
        raise Problem('更新包大小或 SHA-256 校验失败，已停止更新。')


def _mark_download(path):
    if os.name == 'nt':
        Path(str(path)+':Zone.Identifier').write_bytes(b'[ZoneTransfer]\r\nZoneId=3\r\n')


def _unpack(archive, stage, version):
    with zipfile.ZipFile(archive) as z:
        if (sorted(z.namelist()) != sorted('FarmMods/'+name for name in FILES) or
                sum(item.file_size for item in z.infolist()) > MAX_BYTES*2):
            raise Problem('便携包的文件清单异常，请查看发布说明。')
        for name in FILES:
            target = stage/name
            target.parent.mkdir(exist_ok=True, parents=True)
            with z.open('FarmMods/'+name) as src, target.open('xb') as output:
                shutil.copyfileobj(src, output)
            if target.suffix in ('.cmd', '.exe'):
                if target.suffix == '.exe' and file_version(target) != version:
                    raise Problem('便携程序版本与发布版本不符。')
                _mark_download(target)


def _launch(path, args=()):
    # The replacement onefile program must not reuse the outgoing PyInstaller
    # directory, even when Inno starts it at the same path.
    key = 'PYINSTALLER_RESET_ENVIRONMENT'
    previous = os.environ.get(key)
    os.environ[key] = '1'
    try:
        os.startfile(str(path), arguments=subprocess.list2cmdline(args), cwd=str(path.parent))
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def _portable(work):
    # Same-volume renames let Windows keep the old mapped image until exit.
    # Roll back the whole set if any file is locked or restart is declined.
    old, stage = work/'old', work/'new'
    old.mkdir()
    changed = []
    try:
        for name in FILES:
            target = BASE/name
            if target.resolve() != BASE.resolve()/name or (target.exists() and not target.is_file()):
                raise Problem('便携目录包含链接或异常路径，已停止更新。')
            if name == 'relationships.json' and target.exists() and digest(target) != digest(APP/name):
                continue  # user-edited override
            target.parent.mkdir(exist_ok=True, parents=True)
            backup = old/name
            if target.exists():
                backup.parent.mkdir(exist_ok=True, parents=True)
                target.rename(backup)
            changed.append(name)
            (stage/name).rename(target)
        _launch(BASE/'FarmMods.exe')
    except Exception:
        try:
            for name in reversed(changed):
                if not (stage/name).exists():
                    (BASE/name).rename(stage/name)
                if (old/name).exists():
                    (old/name).rename(BASE/name)
        except OSError:
            raise Problem(f'恢复未完成，已保留备份，请检查 {old}') from None
        raise


def cleanup():
    # Only the running installer or the outgoing mapped EXE can survive
    # handoff. Never recursively remove a directory discovered on disk.
    for work in BASE.glob('.farmmods-update-*'):
        try:
            if (not re.fullmatch(r'\.farmmods-update-[0-9a-f]{32}', work.name)
                    or work.resolve() != BASE.resolve()/work.name or not (work/'finished').is_file()):
                continue
            if (work/'old').resolve() != work.resolve()/'old':
                continue
            (work/SETUP).unlink(missing_ok=True)
            (work/'old/FarmMods.exe').unlink(missing_ok=True)
            if (work/'old').is_dir():
                (work/'old').rmdir()
            (work/'finished').unlink()
            work.rmdir()
        except OSError:
            pass


def install(tag, report, cancelled, before_install=None):
    """Run in the GUI worker. Return only after a successful handoff."""
    work = BASE/('.farmmods-update-'+uuid.uuid4().hex)
    _check_target()
    work.mkdir()
    package = work/(SETUP if INSTALLED else PORTABLE)
    try:
        _download(tag, package, report, cancelled)
        version = tag.removeprefix('v')
        if INSTALLED:
            if file_version(package) != version:
                raise Problem('安装包版本与发布版本不符。')
            _mark_download(package)
        else:
            _unpack(package, work/'new', version)
        if before_install and not cancelled():
            before_install()
        if cancelled():
            raise Problem('已取消管理器更新。')
        with locked(HOME):
            _check_target()
            report('校验通过，正在更新并重启 FarmMods…')
            if INSTALLED:
                _launch(package, ['/SILENT', '/NORESTART', '/NOCLOSEAPPLICATIONS',
                                  '/FARMMODSUPDATE='+VERSION, '/DIR='+str(BASE)])
            else:
                _portable(work)
    except Exception:
        if not (work/'old').exists() or not any(p.is_file() for p in (work/'old').rglob('*')):
            shutil.rmtree(work, ignore_errors=True)
        raise
    # Inno and the running GUI may still hold an open image until they exit.
    try:
        if not INSTALLED:
            shutil.rmtree(work, ignore_errors=True)
        if work.exists():
            (work/'finished').touch()
    except OSError:
        pass
