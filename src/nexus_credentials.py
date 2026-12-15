"""One user-scoped credential for FarmMods, sdv and the optional sync tool."""
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import tempfile

from manager import Problem
from windows_secrets import protect

SCOPE = b'FarmMods/Nexus/v1/api.nexusmods.com'
SAVED = 'Windows 加密保存'
ENV = '环境变量 NEXUS_API_KEY'
LEGACY = '旧版密钥文件'


def path():
    # Independent of Profile location, repository, portable folder and SDV_HOME.
    root = Path(os.getenv('LOCALAPPDATA') or Path.home()/'AppData/Local')
    return root/'FarmMods.Credentials'/'nexus.key'


def legacy_path():
    return Path(os.getenv('SDV_CREDENTIALS', Path.home()/'Desktop'/'Nexus'))


def source():
    if path().is_file():
        return SAVED
    if os.getenv('NEXUS_API_KEY', '').strip():
        return ENV
    if legacy_path().is_file():
        return LEGACY
    return None


def checked(value):
    value = value.strip()
    if not value or len(value) > 4096 or not value.isascii() or not value.isprintable() or ' ' in value:
        raise Problem('请检查 Nexus API Key 是否完整，不能包含空格或换行。')
    return value


def api_key():
    selected = source()
    if selected == SAVED:
        try:
            return checked(protect(path().read_bytes(), SCOPE, True).decode('ascii'))
        except (OSError, ValueError, Problem):
            raise Problem('无法读取已保存的 Nexus 密钥，请在设置中重新填写或清除。') from None
    if selected == ENV:
        return checked(os.environ.get('NEXUS_API_KEY', ''))
    if selected == LEGACY:
        try:
            with legacy_path().open(encoding='utf-8-sig') as f:
                return checked(next(line for line in f if line.strip()))
        except (OSError, ValueError, StopIteration):
            raise Problem('无法读取旧版 Nexus 密钥文件，请在设置中填写密钥。') from None
    raise Problem('未配置 Nexus 密钥，请打开「设置 → Nexus 账号」或运行 sdv nexus set。')


def _store(key):
    target = path()
    encrypted = protect(checked(key).encode('ascii'), SCOPE)
    tmp = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(encrypted)
        os.replace(tmp, target)
    except OSError:
        raise Problem('无法保存 Nexus 密钥，请检查本机用户目录的写入权限。') from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def clear():
    try:
        path().unlink(missing_ok=True)
    except OSError:
        raise Problem('无法清除已保存的 Nexus 密钥，请检查本机目录权限。') from None


def _expiry(data):
    for field in ('premium_expiry', 'premium_expires_at', 'premium_expiration'):
        value = data.get(field)
        try:
            if type(value) in (int, float) and value > 0:
                return datetime.fromtimestamp(value).date().isoformat()
            if isinstance(value, str):
                return datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat()
        except (ValueError, OverflowError, OSError):
            continue
    return ''


@dataclass(frozen=True)
class Account:
    name: str
    premium: bool
    expiry: str

    def label(self):
        if not self.premium:
            return self.name+'  ·  普通账号'
        until = '到期日 '+self.expiry if self.expiry else '未提供到期日'
        return self.name+'  ·  Premium  ·  '+until


def validate(key, *, fetch=None):
    from update_sources import VALIDATE, request, PermissionDenied, RateLimited
    key = checked(key)
    try:
        data = (fetch or request)(VALIDATE, ('api.nexusmods.com',), key=key)
    except PermissionDenied:
        raise Problem('Nexus 拒绝了验证请求，请检查密钥是否有效。') from None
    except RateLimited:
        raise Problem('Nexus 接口达到限额，请稍后重试。') from None
    except Exception:
        raise Problem('无法验证 Nexus 账号，请检查网络后重试。') from None
    # The validation response may echo the API key and email. Never persist it.
    if not isinstance(data, dict) or not isinstance(data.get('is_premium'), bool):
        raise Problem('Nexus 未返回有效的账号状态。')
    name = data.get('name')
    if not isinstance(name, str) or not name.strip() or key in name or not name.isprintable():
        name = 'Nexus 用户'
    return Account(name.strip()[:64], data['is_premium'], _expiry(data))


def verify(value='', *, save=False):
    key = checked(value) if value else api_key()
    account = validate(key)
    if save:
        _store(key)
    return account
