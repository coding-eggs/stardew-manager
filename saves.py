"""Profile bindings live outside Saves. The only game-side write is publishing a new clone."""
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from manager import APP, FLAGS, Problem, is_link, locked, read, safe_name, write
from steam_saves import UNKNOWN, account, steam_root

SAVES = Path(os.environ.get('APPDATA', Path.home()/'.config'))/'StardewValley'/'Saves'
PLUGIN = 'FarmMods.SaveLink'
SUFFIXES = ('', '_old', '_STARDEWVALLEYSAVETMP')


def deploy(mods):
    target=mods/PLUGIN
    if is_link(mods) or (target.exists() and is_link(target)):
        raise Problem('存档插件目录不能是链接。')
    target.mkdir(exist_ok=True)
    for name in (PLUGIN+'.dll','manifest.json'):
        source=APP/'SaveLink'/name
        dest=target/name
        if dest.exists():
            if is_link(dest):raise Problem('存档插件文件不能是链接。')
            if source.read_bytes()==dest.read_bytes():continue
        tmp=target/(uuid.uuid4().hex+'.tmp')
        try:
            shutil.copyfile(source,tmp)
            os.replace(tmp,dest)
        finally:tmp.unlink(missing_ok=True)


def files(folder):
    for f in folder.iterdir():
        if is_link(f):raise Problem('存档中存在链接，已停止操作。')
        if f.is_dir():yield from files(f)
        elif f.is_file():yield f
        else:raise Problem('无法读取存档文件 '+f.name)


@dataclass
class Slot:
    name:str
    profile:str
    packages:dict
    modified:float
    status:str
    account:str=''
    legacy:bool=False


class SaveStore:
    def __init__(self,manager,root=None):
        self.m=manager
        self.root=Path(root) if root is not None else SAVES
        self.steam=steam_root() if self.root==SAVES else None
        self.links=manager.home/'save-links'
        self.backups=manager.home/'backups'

    def key(self,name,uid=None):
        if uid is None:uid=account(self.root)
        identity=f'steam:{uid}:{name}' if uid else name
        return self.links/(hashlib.sha256(identity.encode('utf-8')).hexdigest()+'.json')

    def _check_account(self,expected=None):
        uid=account(self.root)
        if uid==UNKNOWN:raise Problem('无法读取 Steam 存档账号标记，请先检查同步状态。')
        if expected is not None and uid!=expected:
            raise Problem('Steam 存档账号已变化，请刷新列表后重新选择。')
        return uid

    def check_idle(self,external=False):
        lease=self.m.home/'savelink.running'
        if lease.exists():
            try:
                with lease.open('r+b'):pass
            except OSError as exc:
                raise Problem('FarmMods 游戏正在运行，请退出游戏后再操作。') from exc
        if external and self.root==SAVES and os.name=='nt':
            tool=Path(os.environ['SystemRoot'])/'System32'/'tasklist.exe'
            tasks=subprocess.check_output([str(tool),'/FO','CSV','/NH'],creationflags=FLAGS,timeout=15)
            if re.search(rb'^"(?:StardewModdingAPI|Stardew Valley)\.exe",',tasks,re.I|re.M):
                raise Problem('请先退出星露谷物语，再操作存档。')

    def scan(self,*,expected=None):
        result=[]
        # Read-only inventory can display an unreadable Steam marker. Actions
        # must stay on the account that was checked before looking up bindings.
        uid=account(self.root) if expected is None else self._check_account(expected)
        if not self.root.exists():return result
        if self.links.exists() and is_link(self.links):
            raise Problem('存档索引目录不能是链接。')
        for d in self.root.iterdir():
            if not d.is_dir() or is_link(d):continue
            slot=d.name
            candidates=[d/(slot+s) for s in SUFFIXES]
            if not any(p.exists() for p in candidates+[d/'SaveGameInfo']):continue
            main=candidates[0]
            status=''
            if not main.is_file() or is_link(main):status='主档异常'
            elif not (d/'SaveGameInfo').is_file():status='缺少摘要'
            p=self.key(slot,uid)
            data={}
            legacy=bool(uid and uid!=UNKNOWN and not p.exists() and self.key(slot,'').is_file())
            if uid!=UNKNOWN and p.exists():
                if is_link(p):raise Problem('存档索引文件不能是链接。')
                data=read(p)
                if (data.get('slot')!=slot or data.get('steamAccount','')!=uid or not isinstance(data.get('packages'),dict)
                        or not isinstance(data.get('profile'),str)):
                    raise Problem('存档关联记录异常 '+slot)
            result.append(Slot(slot,data.get('profile',''),data.get('packages',{}),
                               (main if not status else d).stat().st_mtime,status,uid,legacy))
        if account(self.root)!=uid:raise Problem('Steam 存档账号已变化，请刷新列表。')
        return sorted(result,key=lambda s:s.modified,reverse=True)

    def get(self,name,*,expected=None):
        for s in self.scan():
            if s.name==name:
                if expected is not None and s.account!=expected:
                    raise Problem('Steam 存档账号已变化，请刷新列表后重新选择。')
                return s
        raise Problem('找不到存档，请刷新列表后重试。')

    def missing(self,s,packages):
        lib=self.m.lib
        return sorted(lib.info[k][0] for k in s.packages if k not in packages
                      and k in lib.items and k not in lib.relations.hidden
                      and lib.items[k]['group'] in ('expansion','optional'))

    def warnings(self,profile,packages):
        lines=[]
        lib=self.m.lib
        maps=lib.relations.risky
        target=maps.intersection(packages)
        def label(keys):
            return '、'.join(lib.info[k][0] for k in sorted(keys)) or '不替换农场'
        for s in self.scan(expected=self._check_account()):
            if s.profile!=profile:continue
            previous=maps.intersection(s.packages)
            if previous!=target:
                lines.append(f'{s.name} 的农场地图将从「{label(previous)}」变为「{label(target)}」，旧档中的建筑和作物可能错位。建议使用新档或副本。')
            missing=self.missing(s,set(packages)|maps)
            if missing:lines.append(s.name+' 缺少 '+'、'.join(missing))
        return lines

    def baseline(self,s,profile):
        if s.profile or s.packages:return s.packages
        packages=self.m.current(profile)['packages'].copy()
        # A save may predate FarmMods. Use explicit content ID hints where possible.
        if not s.status:
            raw=(self.root/s.name/s.name).read_bytes().lower()
            for k in ('3753','5787','7286','8587','12369'):
                if any(c['uniqueId'].lower().encode() in raw for c in self.m.lib.items[k]['components']):
                    packages.setdefault(k,'unknown')
        return packages

    def _bind(self,slot,profile,packages,expected=None):
        uid=self._check_account(expected)
        if self.links.exists() and is_link(self.links):raise Problem('存档索引目录异常。')
        write(self.key(slot,uid),dict(slot=slot,profile=profile,packages=packages,steamAccount=uid))

    def assign(self,name,profile,*,expected=None):
        with locked(self.m.home):
            self.check_idle(True)
            s=self.get(name,expected=expected)
            self._check_account(s.account)
            if profile and s.status:raise Problem('请先检查存档文件，完整的游戏目录存档才能关联 Profile。')
            if profile and profile not in self.m.names():raise Problem('请选择已有 Profile。')
            if s.profile==profile:return
            packages=s.packages
            if s.profile:
                self._archive([s],s.profile,'reassign')
            elif profile:packages=self.baseline(s,profile)
            self._bind(name,profile,packages,s.account)

    def backup(self,name,*,expected=None):
        with locked(self.m.home):
            self.check_idle(True)
            s=self.get(name,expected=expected)
            return self._archive([s],s.profile,'manual')

    def before_change(self,profile,reason):
        # Caller holds manager.lock. No state change may precede successful verification.
        self.check_idle()
        uid=self._check_account()
        bound=[s for s in self.scan(expected=uid) if s.profile==profile]
        if bound:
            self.check_idle(True)
            self._archive(bound,profile,reason)
        return self._check_account(uid)

    def _archive(self,slots,profile,reason):
        folder=self.backups/(safe_name(profile) if profile else '_unassigned')
        if not folder.resolve().is_relative_to(self.m.home):raise Problem('备份目录异常。')
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/(datetime.now().strftime('%Y%m%d-%H%M%S-')+reason+'-'+uuid.uuid4().hex[:8]+'.zip')
        tmp=path.with_suffix('.part')
        try:
            with zipfile.ZipFile(tmp,'x',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                if profile:
                    z.write(self.m.release(profile)/'profile.json','profile.json')
                for s in slots:
                    self._check_account(s.account)
                    key=self.key(s.name,s.account)
                    if key.exists():z.write(key,'save-links/'+key.name)
                    for f in files(self.root/s.name):
                        z.write(f,'Saves/'+f.relative_to(self.root).as_posix())
            with zipfile.ZipFile(tmp) as z:
                if z.testzip() is not None:raise Problem('存档备份校验失败。')
            self._check_account(slots[0].account)
            tmp.rename(path)
        finally:tmp.unlink(missing_ok=True)
        self.m.log('已备份 '+str(len(slots))+' 个存档  '+str(path))
        return path

    def clone(self,name,profile,*,expected=None):
        with locked(self.m.home):
            self.check_idle(True)
            s=self.get(name,expected=expected)
            self._check_account(s.account)
            if profile not in self.m.names():raise Problem('请选择已有 Profile。')
            match=re.fullmatch(r'(.+)_([0-9]+)',name)
            if s.status or not match:raise Problem('仅支持复制完整的标准农场存档。')
            prefix,oldid=match.groups()
            ids={p.name.rsplit('_',1)[-1] for p in self.root.iterdir()}
            while True:
                newid=str(1_000_000_000+secrets.randbelow(1_000_000_000))
                target=prefix+'_'+newid
                if newid not in ids and not self.key(target,s.account).exists():break
            src=self.root/name
            dest=self.root/target
            # Stage on the same volume, outside the game save list.
            with tempfile.TemporaryDirectory(dir=self.root.parent,prefix='.farmmods-') as work:
                stage=Path(work)/target
                stage.mkdir()
                for f in files(src):
                    rel=f.relative_to(src)
                    out=stage/rel
                    out.parent.mkdir(parents=True,exist_ok=True)
                    if f.parent==src and f.name in (name+'_STARDEWVALLEYSAVETMP','SaveGameInfo_STARDEWVALLEYSAVETMP'):
                        raise Problem('存档含未完成的临时文件，请先在游戏中检查。')
                    if f.parent==src and f.name in (name,name+'_old'):
                        out=stage/(target+f.name[len(name):])
                        rewrite_id(f,out,oldid,newid)
                    else:shutil.copy2(f,out)
                packages=self.baseline(s,profile)
                self._bind(target,profile,packages,s.account)
                try:
                    self._check_account(s.account)
                    if dest.exists():raise Problem('副本名称已存在。')
                    stage.rename(dest)
                except Exception:
                    self.key(target,s.account).unlink(missing_ok=True)
                    raise
            return target


def rewrite_id(source,dest,old,new):
    # Only the world's ID changes. Farmer IDs, mod data and item IDs must stay intact.
    raw=source.read_bytes()
    try:
        tree=ET.fromstring(raw)
    except ET.ParseError as exc:raise Problem('存档不是可验证的 XML，已取消复制。') from exc
    if tree.tag!='SaveGame' or tree.findtext('uniqueIDForThisGame')!=old:
        raise Problem('存档 ID 与目录不匹配，已取消复制。')
    start=b'<uniqueIDForThisGame>'
    end=b'</uniqueIDForThisGame>'
    marker=start+old.encode()+end
    if raw.count(marker)!=1:raise Problem('无法唯一识别存档 ID。')
    result=raw.replace(marker,start+new.encode()+end,1)
    if ET.fromstring(result).findtext('uniqueIDForThisGame')!=new:
        raise Problem('副本 ID 校验失败。')
    dest.write_bytes(result)
