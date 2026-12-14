"""Read-only checks for the FarmMods application, independent of installed mods."""
import re
import threading
import urllib.request

from app_version import VERSION
from manager import Problem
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


def newer_tag():
    tag = _latest_tag()
    if not isinstance(tag, str) or not re.fullmatch(r'v?[0-9]{1,6}(?:\.[0-9]{1,6}){2}', tag):
        raise ValueError('Unexpected release tag')
    remote = tuple(map(int, tag.removeprefix('v').split('.')))
    current = tuple(map(int, VERSION.split('.')))
    return tag if remote > current else None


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
