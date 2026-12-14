"""Local Steam Auto-Cloud metadata and read-only Stardew save cache discovery."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import TYPE_CHECKING

from manager import is_link
if TYPE_CHECKING:
    from saves import Slot

UNKNOWN='?'
AUTOCLOUD=Path('413150/ac/WinAppDataRoaming/StardewValley/Saves')


def _text(path,limit):
    if is_link(path) or not path.is_file() or path.stat().st_size>limit:
        raise ValueError('invalid Steam metadata')
    return path.read_text(encoding='utf-8-sig')


def account(root):
    """Account whose files Steam put in Saves, independent of the online login."""
    try:
        raw=_text(root/'steam_autocloud.vdf',65536)
    except FileNotFoundError:return ''
    except (OSError,ValueError):return UNKNOWN
    ids=re.findall(r'(?i)"accountid"\s*"([1-9][0-9]{0,9})"',raw)
    if len(ids)!=1 or int(ids[0])>4294967295:return UNKNOWN
    return ids[0]


def steam_root():
    if os.name!='nt':return None
    import winreg
    for hive,key,field in ((winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam','SteamPath'),
                           (winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\WOW6432Node\Valve\Steam','InstallPath')):
        try:
            with winreg.OpenKey(hive,key) as handle:
                folder=Path(winreg.QueryValueEx(handle,field)[0])
            if folder.is_absolute() and (folder/'userdata').is_dir():return folder
        except (OSError,TypeError,ValueError):pass
    for base in ('ProgramFiles(x86)','ProgramFiles'):
        if os.getenv(base):
            folder=Path(os.environ[base])/'Steam'
            if (folder/'userdata').is_dir():return folder
    return None


def nicknames(steam):
    """Only the public display name is used, never a Steam login name."""
    names={}
    try:raw=_text(steam/'config'/'loginusers.vdf',2*1024**2)
    except (OSError,ValueError):return names
    uid=None
    for line in raw.splitlines():
        match=re.fullmatch(r'\s*"([0-9]{17})"\s*',line)
        if match:
            uid=str(int(match[1])&0xffffffff)
        elif line.strip()=='}':
            uid=None
        elif uid:
            match=re.match(r'\s*"PersonaName"\s*"((?:[^"\\]|\\.)*)"',line,re.I)
            if match:
                name=re.sub(r'\s+',' ',match[1].replace(r'\"','"')).strip()
                if name:names[uid]=name
    return names


def _dirs(folder):
    try:
        if not folder.is_dir() or is_link(folder):return []
        return sorted(p for p in folder.iterdir() if p.is_dir() and not is_link(p))
    except OSError:return []


def _regular(path):
    return path.is_file() and not is_link(path) and path.stat().st_size>0


@dataclass(frozen=True)
class Cached:
    account:str
    name:str
    folder:Path
    modified:float
    nested:bool


def cached_saves(steam):
    """Read local Auto-Cloud copies, including a repeated slot folder."""
    for user in _dirs(steam/'userdata'):
        if not re.fullmatch('[1-9][0-9]{0,9}',user.name) or int(user.name)>4294967295:continue
        try:
            base=user
            for part in AUTOCLOUD.parts:
                base=base/part
                if not base.is_dir() or is_link(base):break
            else:
                for slot in _dirs(base):
                    if not re.fullmatch(r'.+_[0-9]+',slot.name):continue
                    folder=slot
                    if (slot/slot.name).is_dir() and not is_link(slot/slot.name):
                        folder=slot/slot.name
                    main=folder/slot.name
                    if _regular(main):
                        yield Cached(user.name,slot.name,folder,main.stat().st_mtime,folder!=slot)
        except OSError:continue


@dataclass
class SaveRow:
    key:str
    name:str
    account:str
    folder:Path
    modified:float
    live:'Slot | None'=None
    cached:Cached|None=None

    @property
    def readonly(self):
        return self.cached is not None or self.account==UNKNOWN or self.live is None

    @property
    def status(self):
        if not self.live:return 'Steam 缓存'
        if self.cached and self.live.status=='主档异常':return '主档在缓存'
        if self.account==UNKNOWN:return '账号待确认'
        if self.live.legacy:return self.live.status or '旧关联待确认'
        return self.live.status

    @property
    def hint(self):
        if not self.live:
            extra='检测到同名文件夹嵌套。' if self.cached.nested else ''
            return '此账号的 Steam 本地缓存，仅供查看。'+extra+'请在游戏目录中确认主档后再分配 Profile。'
        if self.cached:
            why='同名文件夹占用了主档位置。' if (self.folder/self.name).is_dir() else '游戏目录没有可用的主档。'
            return why+'该账号的 Steam 缓存中有同名主档。进度来自游戏目录的摘要，尚未恢复。'
        if self.account==UNKNOWN:return '无法读取 Steam 账号标记，已暂停此存档的关联操作。'
        if self.live.status:return self.live.status+'，请先备份并检查原始文件。'
        if self.live.legacy:return '旧关联没有记录 Steam 账号。请确认存档后重新分配 Profile，旧记录会保留。'
        return ''


class Inventory:
    def __init__(self,store):
        slots=store.scan()
        self.current=slots[0].account if slots else account(store.root)
        steam=store.steam
        self.names=nicknames(steam) if steam else {}
        cached={(s.account,s.name.casefold()):s for s in cached_saves(steam)} if steam else {}
        self.rows=[]
        for s in slots:
            cache=cached.pop((s.account,s.name.casefold()),None) if s.status=='主档异常' else None
            self.rows.append(SaveRow(s.name,s.name,s.account,store.root/s.name,s.modified,s,cache))
        for s in sorted(cached.values(),key=lambda v:v.modified,reverse=True):
            self.rows.append(SaveRow(f'cache:{s.account}:{s.name}',s.name,s.account,s.folder,s.modified,None,s))
        self.accounts=list(dict.fromkeys([self.current]+[r.account for r in self.rows]))

    def label(self,uid):
        if uid==UNKNOWN:return '账号待确认'
        if not uid:return '本地 · 无标记'
        name=self.names.get(uid,'Steam')
        short=uid[-4:]
        if sum(a[-4:]==short for a in self.accounts)>1:short=uid
        return (name[:12]+'…' if len(name)>13 else name)+' · '+short
