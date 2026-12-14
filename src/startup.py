"""User-controlled Windows sign-in launch for the FarmMods desktop app."""
from pathlib import Path
import sys

try:
    import winreg
except ImportError:
    winreg=None


RUN_KEY=r'Software\Microsoft\Windows\CurrentVersion\Run'
VALUE_NAME='FarmMods'


class StartupError(RuntimeError):
    """The current user's FarmMods sign-in setting cannot be read or changed."""


def _targets():
    exe=Path(sys.executable).absolute()
    if getattr(sys,'frozen',False):
        return (exe,)
    # Keep the current interpreter's environment, including any virtualenv.
    return exe.with_name('pythonw.exe'),Path(__file__).absolute().with_name('start.pyw')


def _command():
    return ' '.join(f'"{path}"' for path in _targets())


def _registered(key):
    try:
        value,kind=winreg.QueryValueEx(key,VALUE_NAME)
    except FileNotFoundError:
        return False
    # Don't adopt a different installation, command line or registry data type.
    if kind!=winreg.REG_SZ or value!=_command():
        raise StartupError('已有同名启动项，内容与当前 FarmMods 不符。为避免误改，请先核对原启动项。')
    return True


def get_enabled() -> bool:
    """Read the Run registration without creating a key or changing OS policy."""
    if winreg is None:
        raise StartupError('仅 Windows 支持登录时自动启动。')
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN_KEY,0,winreg.KEY_QUERY_VALUE) as key:
            return _registered(key)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise StartupError('无法读取当前用户的 Windows 启动项。请检查注册表访问权限。') from exc


def set_enabled(enabled: bool) -> None:
    """Register or remove only this exact installation's sign-in command."""
    if not isinstance(enabled,bool):
        raise TypeError('启动开关必须是布尔值。')
    if get_enabled()==enabled:
        return
    if enabled and not all(path.is_file() for path in _targets()):
        raise StartupError('找不到 FarmMods 的启动文件，请检查程序安装位置。')
    access=winreg.KEY_QUERY_VALUE|winreg.KEY_SET_VALUE
    open_key=winreg.CreateKeyEx if enabled else winreg.OpenKey
    try:
        with open_key(winreg.HKEY_CURRENT_USER,RUN_KEY,0,access) as key:
            # Recheck the value on the writable handle in case another app changed it.
            if _registered(key)!=enabled:
                if enabled:
                    winreg.SetValueEx(key,VALUE_NAME,0,winreg.REG_SZ,_command())
                else:
                    winreg.DeleteValue(key,VALUE_NAME)
    except OSError as exc:
        raise StartupError('无法修改当前用户的 Windows 启动项。请检查注册表访问权限。') from exc
    if get_enabled()!=enabled:
        raise StartupError('Windows 启动项未保存，请重新检查设置。')
