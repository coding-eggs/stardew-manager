"""Offline-first Profile manager for the Stardew Valley S3 archive."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from game_location import find_game, GAME_EXE, SMAPI_EXE, LIBRARY_GAME

SRC = Path(__file__).resolve().parent

def runtime_paths(executable, env):
    """Resolve both executables against the same installation, independent of cwd."""
    base = executable.parent if executable else SRC.parent
    if (executable and base.name.lower() == 'bin' and
            (base.parent / 'farmmods.install').is_file()):
        base = base.parent
    installed = bool(executable and (base / 'farmmods.install').is_file())
    if env.get('SDV_HOME'):
        home = Path(env['SDV_HOME'])
    elif installed:
        home = Path(env.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'FarmMods'
    else:
        home = base / 'local'
    return base, home.resolve(), installed

FROZEN = getattr(sys, 'frozen', False)
BASE, HOME, INSTALLED = runtime_paths(Path(sys.executable) if FROZEN else None, os.environ)
APP = SRC if FROZEN else BASE / 'resources'
SEED = Path(os.environ.get('SDV_ARCHIVE', BASE.parent / 'temp' / 'sdv-personal-sync-20261214'))
PREFIX = 'stardewvalley/'
PIN = 'cebedf61ad5ea396f5e8a47e04a5a90eebffce559aa45609d31220d033696f4e'
LABEL = {'utility':'实用功能','expansion':'内容扩展','dependency':'前置框架','visual':'外观美化','optional':'可选地图与补丁'}
ALIASES = {'sve':'3753','es':'5787','esr':'5787','eastscarp':'5787','rsv':'7286',
           'speed':'2736','移速':'2736','东斯卡普':'5787','gmcm':'5098','cp':'1915',
           'sword':'12369','祖祖城':'8587','ui2':'7098','ftm':'3231'}
CONFLICTS = [{'20599','10021'}, {'7000','8265'}, {'f135999','f136000','f136001'}]
NO_INSTALL = {'20236':'纯图片素材，需要按包内安装图手动配置。'}
NO_AUTO = {21735,18263,29832,30159,38359,47938}
FLAGS = getattr(subprocess,'CREATE_NO_WINDOW',0)
class Problem(Exception):
    pass

class MissingArchive(Problem):
    """Let an interactive installer acquire the file after leaving the manager lock."""
    def __init__(self, entry):
        super().__init__('仓库缺包 '+entry['name'])
        self.entry=entry

class IncompleteInstall(Problem):
    """Offline launch preflight failed. Reapplying this Profile can repair it."""

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):
            h.update(b)
    return h.hexdigest()

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def write(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name('.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(tmp,p)
    finally:
        tmp.unlink(missing_ok=True)

def safe_name(name):
    if not re.fullmatch(r'[\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,47}',name) or name.endswith((' ','.')) or Path(name).is_reserved():
        raise Problem('名称请用 1–48 个汉字、字母、数字、空格或短横线，不能包含路径。')
    return name

def relative(name):
    parts=name.replace('\\','/').rstrip('/').split('/')
    if any(not p or p in ('.','..') or p.endswith(('.',' ')) or re.search(r'[\0-\x1f<>:"|?*]',p) or Path(p).is_reserved() for p in parts):
        raise Problem('不安全的文件名 '+name[:100])
    return Path(*parts)

def is_link(p):
    return p.is_symlink() or bool(getattr(p.lstat(),'st_file_attributes',0)&0x400)

# Older profiles used a full UUID. Only accept the two exact forms, including
# when deciding whether a retired folder is eligible for cleanup.
REVISION = re.compile(r'(?:[0-9a-f]{12}|[0-9a-f]{32})')

def io_path(path):
    """Use extended Windows paths for disk I/O only, never in state or SMAPI args."""
    if os.name!='nt' or path is None:return path
    raw=os.path.abspath(path)
    if raw.startswith(('\\\\?\\','\\\\.\\')):return Path(raw)
    if raw.startswith('\\\\'):return Path('\\\\?\\UNC\\'+raw[2:])
    return Path('\\\\?\\'+raw)

@contextlib.contextmanager
def locked(home):
    home.mkdir(parents=True,exist_ok=True)
    with (home/'manager.lock').open('a+b') as f:
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise Problem('另一个窗口正在修改配置，请稍后重试。') from exc
        yield

def token(e):
    if e['group']=='optional':return 'f'+str(e['fileId'])
    if e['group']=='zh-CN':return 'z'+str(e['fileId'])
    return str(e['modId'])

def translation_source(lib,entry,stock=None):
    ids=entry.get('translationFileIds',[])
    if stock is not None and ids:
        ids=[i for i in ids if token(lib.by_file[i]) in stock]
        if not ids and 'embedded' not in entry['zhStatus']:return '未入库'
    if 'embedded' in entry['zhStatus']:
        return '内置＋独立' if ids else '内置中文'
    if ids:
        return '手动汉化' if all(lib.by_file[i]['modId'] in NO_AUTO for i in ids) else '独立汉化'
    return '未见文本' if entry['zhStatus']=='no-player-text-found' else '未检测到'

@dataclass
class Plan:
    roots:list
    chinese:bool
    packages:list=field(default_factory=list)
    patches:list=field(default_factory=list)
    warnings:list=field(default_factory=list)
    overrides:dict=field(default_factory=dict)
    library:object=field(default=None,repr=False,compare=False)
    def pinned(self,overrides):
        if not overrides:return self
        from compatibility import overlay
        expanded=self.library.plan(self.roots,self.chinese,requirements=overrides) if self.library else self
        return overlay(expanded,overrides)
    @property
    def files(self):return self.packages+self.patches

    def matches(self,saved):
        return (self.roots==saved['roots'] and self.chinese==saved['chinese']
                and {token(e) for e in self.packages}==set(saved['packages']))

class Library:
    def __init__(self,extras=None):
        from relationships import Relationships
        src=APP/'catalog.json'
        if digest(src)!=PIN:raise Problem('归档索引校验失败，请恢复 catalog.json。')
        self.rows=read(src)
        self.info={}
        if extras:
            from repository import extend,merge
            extend(self,merge(extras))
        self.by_file={e.get('fileId'):e for e in self.rows}
        self.items={token(e):e for e in self.rows if e['group'] in LABEL}
        for line in (APP/'guide.txt').read_text(encoding='utf-8-sig').splitlines():
            key,*parts=line.split('|')
            self.info[key]=parts
        self.guide_order=[k for k in self.info if k in self.items]
        self.words={}
        for k in self.guide_order:
            e=self.items[k]
            self.words[k]=' '.join([k,str(e.get('fileId','')),e['name'],*self.info[k][:3],
                *(c['uniqueId'] for c in e['components']),*(s for s,v in ALIASES.items() if v==k)]).casefold()
        path=(HOME if INSTALLED else BASE)/'relationships.json'
        self.relations=Relationships(self,path if path.exists() else APP/'relationships.json')

    def search(self,s):
        terms=s.strip().casefold().split()
        return [k for k in self.guide_order if all(t in self.words[k] for t in terms)]

    def preset_plan(self,text,chinese=True):
        from presets import get_preset
        return self.plan(get_preset(text).roots,chinese)

    def resolve(self,s):
        s=str(s).strip().casefold()
        k=ALIASES.get(s,s)
        if k in self.items:return k
        if k=='2400':raise Problem('SMAPI 由游戏目录提供，无需安装到 Profile。')
        exact=[x for x in self.guide_order if s in (self.info[x][0].casefold(),self.info[x][1].split(' · ')[0].casefold(),self.items[x]['name'].casefold())]
        if len(exact)==1:return exact[0]
        raise Problem(f'找不到唯一的模组「{s}」，请用 search 查询编号。可选包使用 f 加文件 ID。')

    def plan(self,requests,chinese=True,*,requirements=None):
        roots=list(dict.fromkeys(self.resolve(s) for s in requests))
        result=Plan(roots,chinese,library=self)
        visiting=set()
        added=set()
        def extra(k,owner=None):
            pin=(requirements or {}).get(k,{})
            if not isinstance(pin,dict):raise Problem('版本记录无效 '+k)
            deps=pin.get('updateRequires',[])
            if not isinstance(deps,list) or any(type(dep)!=int for dep in deps):raise Problem('版本前置声明格式错误 '+k)
            for dep in deps:
                if str(dep)!=owner:add(str(dep))
        def add(k):
            if k=='2400' or k in added:return
            if k in visiting:raise Problem('循环依赖 '+k)
            if k in NO_INSTALL:raise Problem(self.info[k][0]+' 需手动处理。'+NO_INSTALL[k])
            if k not in self.items:raise Problem('缺少依赖 '+k)
            visiting.add(k)
            e=self.items[k]
            for dep in e['requiresModIds']:add(str(dep))
            extra(k)
            if k in self.relations.parent:add(self.relations.parent[k])
            for dep in self.relations.extra.get(k,[]):add(dep)
            if k in ('10021','20599','7000','8265') or k.startswith('f'):
                if e.get('note'):result.warnings.append(e['note'])
            if chinese:
                ids=e.get('translationInstallOrder') or e.get('translationFileIds',[])
                if e.get('preferredTranslationFileId'):ids=[e['preferredTranslationFileId']]
                for i in ids:
                    z=self.by_file[i]
                    if z['targetFileId']!=e.get('fileId'):raise Problem('汉化对应版本错误')
                    if z['modId'] in NO_AUTO:
                        result.warnings.append(self.info[k][0]+' 的 '+z['name']+' 已留作手动处理，未覆盖本体。')
                        continue
                    for dep in z['requiresModIds']:
                        if dep!=z['target'] and str(dep) in self.items:add(str(dep))
                    if z.get('targetSha256') and z['targetSha256']!=e['sha256']:
                        raise Problem('本地补丁不匹配 '+k)
                    extra(token(z),k)
                    if not z.get('versionLabelMatch'):
                        result.warnings.append(self.info[k][0]+' 汉化版本标注不同，仅取中文资源。')
                    result.patches.append(z)
            result.packages.append(e)
            added.add(k)
            visiting.remove(k)
        for k in roots:add(k)
        # Preserve known incompatibilities even if local rules are edited.
        for group in self.relations.conflicts+CONFLICTS:
            mix=group&added
            if len(mix)>1:raise Problem('请选择其中一种方案：'+'、'.join(self.info[k][0] for k in sorted(mix)))
        return result

class Cache:
    def __init__(self,home,seed=SEED):
        from repository import Storage
        self.storage=Storage.load(home)
        self.folder=home/'cache'
        self.seed=seed
        self.remote=None
    def path(self,e):
        return self.folder/(e['sha256']+Path(e['fileName']).suffix.lower())
    def valid(self,p,e):
        return p.is_file() and not is_link(p) and p.stat().st_size==e['bytes'] and digest(p)==e['sha256']
    def connect(self):
        if self.remote is None:
            from s3_credentials import client
            self.remote=client(self.storage)
        return self.remote
    def download(self,key,dest,size):
        relative(key)
        if not self.storage.s3:
            from repository import safe_path
            path=safe_path(Path(self.storage.folder),key)
            if not path.is_file() and key=='index.json':
                write(dest,[])
                return
            if not path.is_file() or path.stat().st_size>size:raise Problem('本地仓库缺包或大小不符。')
            shutil.copyfile(path,dest)
            return
        try:
            r=self.connect().get_object(self.storage.bucket,PREFIX+key)
            try:
                with dest.open('wb') as out:
                    for chunk in r.stream(1024**2):
                        if out.tell()+len(chunk)>size:raise Problem('远端大小不匹配')
                        out.write(chunk)
            finally:
                r.close();r.release_conn()
        except Problem:raise
        except Exception as exc:
            raise Problem('S3 读取失败，请检查局域网、桶权限和密钥。'+type(exc).__name__) from exc
    def local_archive(self,e,offline=False):
        from repository import blob_key,safe_path
        if not self.storage.s3:
            for key in dict.fromkeys((e['key'],blob_key(e))):
                if not key.startswith('archives/'):continue
                path=safe_path(Path(self.storage.folder),key)
                if self.valid(path,e):return path,'本地仓库'
        if (offline or not self.storage.s3) and self.seed:
            path=self.seed/relative(e['key'])
            if self.valid(path,e):return path,'本机归档'
    def obtain(self,e,offline=False,*,scratch=None,allow_upstream=False):
        """Borrow a verified local archive or write to the caller's temporary workspace."""
        from repository import blob_key
        local=self.local_archive(e,offline)
        if local:return local
        keys=[blob_key(e)]
        if e['key'].startswith('archives/') and e['key']!=keys[0]:keys.insert(0,e['key'])
        if offline:raise Problem('离线缺包 '+e['name'])
        if scratch is None:raise Problem('下载需要临时目录。')
        tmp=Path(scratch)/self.path(e).name
        upstream=e.get('updateSource') in ('Nexus','GitHub')
        if self.storage.s3 or e.get('updateSource')=='S3':
            for key in keys:
                try:self.download(key,tmp,e['bytes'])
                except Problem:
                    if key==keys[-1] and not (allow_upstream and upstream):raise
                    tmp.unlink(missing_ok=True)
                    continue
                if self.valid(tmp,e):return tmp,self.storage.label
                raise Problem('仓库 SHA-256 校验失败 '+e['name'])
        if not allow_upstream:raise Problem('仓库缺包，请导入对应原包。'+e['name'])
        from update_sources import fetch_upstream
        if upstream:
            origin=e['updateSource']
            fetch_upstream(e,tmp)
        elif not e.get('updateSource') and (e.get('source')=='github' or (e.get('source')=='nexus' and e.get('fileId'))):
            origin='Nexus' if e['source']=='nexus' else 'GitHub'
            try:fetch_upstream(dict(e,updateSource=origin,updateFileId=e.get('fileId'),asset=e.get('url')),tmp)
            except Problem as ex:raise Problem(f"{e['name']} 缺少归档。请导入资源包或在「新增模组」中手动选择原包。{ex}") from None
        else:raise Problem('仓库缺包，请导入相应资源包。'+e['name'])
        if not self.valid(tmp,e):raise Problem('SHA-256 校验失败 '+e['name'])
        return tmp,origin

    @contextlib.contextmanager
    def archive(self,e,offline=False,*,allow_upstream=False):
        # Only the download workspace is owned here. Local repository files are borrowed.
        with tempfile.TemporaryDirectory(prefix='farmmods-package-') as tmp:
            yield self.obtain(e,offline,scratch=tmp,allow_upstream=allow_upstream)

def seven(args):
    from archive_runtime import verify
    if os.name=='nt' or FROZEN:
        try:exe=verify(APP/'7zip')
        except (OSError,ValueError) as exc:
            raise Problem('内置 7-Zip 组件缺失或校验失败，请重新安装 FarmMods。') from exc
    else:
        # Non-Windows source checkouts cannot run the Windows console binary.
        program=shutil.which('7zz') or shutil.which('7z')
        if not program:raise Problem('非 Windows 源码运行需要 7zz 或 7z。')
        exe=Path(program).resolve()
    try:
        r=subprocess.run([exe,*args],cwd=exe.parent,stdin=subprocess.DEVNULL,
                         capture_output=True,timeout=120,creationflags=FLAGS)
    except subprocess.TimeoutExpired as exc:raise Problem('7-Zip 处理归档超时。') from exc
    except OSError as exc:raise Problem('无法启动 7-Zip 解压组件。') from exc
    if r.returncode:raise Problem('7-Zip 无法读取归档，请检查文件是否损坏或加密。')
    return r.stdout

def seven_status():
    info=seven(['i','-sccUTF-8']).decode('utf-8',errors='replace')
    if not all(re.search(r'\s'+fmt+r'\s+',info) for fmt in ('7z','Rar','Rar5')):
        raise Problem('7-Zip 缺少 RAR 或 7z 解压支持。')
    return ('内置' if os.name=='nt' or FROZEN else '系统')+' '+info.strip().splitlines()[0].split(' : ')[0]+' · RAR / RAR5 / 7z'

def unpack(archive,folder):
    """Only materialize regular files under a fresh staging directory."""
    folder=io_path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    size=0
    def path(name,n):
        nonlocal size
        rel=relative(name)
        if '__MACOSX' in rel.parts or rel.name.startswith('._') or rel.name=='.DS_Store':return None
        dst=folder/rel
        if os.name=='nt' and (any(len(part.encode('utf-16-le'))>510 for part in rel.parts)
                              or len(str(dst).encode('utf-16-le'))>=65534):
            raise Problem('模组文件名或路径超过 Windows 文件系统限制，请检查原包或缩短安装目录。'+name[:160])
        size+=n
        if n<0 or size>3*1024**3:
            raise Problem('归档超限或含越界路径。')
        if dst.exists():raise Problem('压缩包内有重名文件 '+name)
        dst.parent.mkdir(parents=True,exist_ok=True)
        return dst
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                if entry.is_dir():continue
                if stat.S_ISLNK(entry.external_attr>>16):raise Problem('拒绝归档内的符号链接。')
                dst=path(entry.filename,entry.file_size)
                if dst:
                    with z.open(entry) as src,dst.open('xb') as out:
                        shutil.copyfileobj(src,out,1024*1024)
    else:
        archive=archive.resolve()
        listing=seven(['l','-slt','-ba','-sccUTF-8','-p-',str(archive)]).decode('utf-8').replace('\r','')
        for block in listing.strip().split('\n\n'):
            fields=dict(s.split(' = ',1) for s in block.splitlines() if ' = ' in s)
            if fields.get('Folder')=='+' or fields.get('Attributes','').startswith('D'):continue
            name=fields['Path']
            if name.startswith(('@','-')):raise Problem('无效的归档文件名。')
            n=int(fields['Size'])
            if n>128*1024**2:raise Problem('7z 单文件过大。')
            dst=path(name,n)
            if dst:
                data=seven(['x','-so','-spd','-p-',str(archive),'--',name])
                if len(data)!=n:raise Problem('7-Zip 解压大小不符。')
                dst.write_bytes(data)

def manifest(path):
    raw=path.read_text(encoding='utf-8-sig')
    # SMAPI manifests allow comments and a trailing comma.
    pattern=r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/|,(?=\s*[}\]])'
    clean=re.sub(pattern,lambda m:m[0] if m[0].startswith('"') else '',raw,flags=re.S)
    clean=re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',lambda m:m[0] if m[0].startswith('"') else '',clean)
    try:
        return {k.lower():v for k,v in json.loads(clean).items()}
    except (ValueError,AttributeError) as exc:
        raise Problem('无法解析模组清单 '+str(path)) from exc

NORA_MAP = '[NPC] Nora the Herpetologist v.2.9.2 ESR/[CP] The Herpetologist/content.json'
NORA_ORIGINAL = 'a0258ede282d7e64c48fb13af4763cd1c6994678b68fdcf1bb3d6c6e209c4b6d'

def fix_nora_map(entry,folder,hashes=None):
    """Use Nora's own locale key for both SVE and vanilla East Scarp map labels."""
    if entry.get('modId')!=18176 or entry.get('fileId')!=155655:return False
    path=folder/NORA_MAP
    if not path.is_file() or is_link(path) or path.resolve()!=path.absolute():return False
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=NORA_ORIGINAL:return False
    old=b'"Tori and Nora\'s House"'
    if raw.count(old)!=3:return False
    fixed=raw.replace(old,b'"{{i18n:MiniMap.House.Name}}"')
    replace_content(path,fixed)
    if hashes is not None:hashes[NORA_MAP]=hashlib.sha256(fixed).hexdigest()
    return True

def replace_content(path,fixed):
    # Incremental staging may share a hard link with the active release.
    tmp=path.with_name('.'+uuid.uuid4().hex+'.tmp')
    try:
        tmp.write_bytes(fixed)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

POLY_CONTENT = 'PolyamorySweet/[CP] Polyamory Sweet/content.json'
POLY_ORIGINAL = '9b8b79da0fa036276a3397df70de7217241e4456c1c7be5781e13552ddb70d6f'
POLY_FLOWERS = {
    'AineFlower': ('安雅花', '相传这种花最早盛开在爱尔兰的安雅湖畔，得名于掌管夏日、爱情与情欲的女神安雅。送给配偶，可让对方主要负责照料家庭。也可以送给心爱的人。'),
    'AineFlowerSeeds': ('安雅花种子', '春、夏、秋三季均可播种，9天成熟。相传安雅花会在花舞节当天盛开。'),
    'AphroditeFlower': ('阿芙洛狄忒花', '以掌管爱情、情欲与战争的女神阿芙洛狄忒命名。送给心爱的人，表达想和对方一起养育孩子的心愿。'),
    'AphroditeFlowerSeeds': ('阿芙洛狄忒花种子', '像爱情一样，四季都能生长。播种后6天成熟。'),
}

def fix_poly_flowers(entry,folder,hashes,chinese):
    """Overlay only Chinese display fields on the known 1.6.1 content pack."""
    if entry.get('modId')!=20599 or entry.get('fileId')!=173541:return False
    path=folder/POLY_CONTENT
    if not path.is_file() or is_link(path) or path.resolve()!=path.absolute():return False
    raw=path.read_bytes()
    # The last array is Changes. Keep the pack's JSON comments and trailing commas.
    before,end,after=raw.rpartition(b']')
    if not end:return False
    fields={'ApryllForever.CPPolyamorySweet_'+key:dict(DisplayName=name,Description=desc)
            for key,(name,desc) in POLY_FLOWERS.items()}
    patch=dict(Action='EditData',Target='Data/Objects',When={'Language':'zh'},Fields=fields)
    extra=b',\r\n    '+json.dumps(patch,ensure_ascii=False).encode('utf-8')+b'\r\n  '
    before=before.removesuffix(extra)
    original=before+end+after
    if hashlib.sha256(original).hexdigest()!=POLY_ORIGINAL:return False
    fixed=before+extra+end+after if chinese else original
    if fixed==raw:return False
    replace_content(path,fixed)
    hashes[POLY_CONTENT]=hashlib.sha256(fixed).hexdigest()
    return True

def translation_inputs(z,source):
    from incremental import BRIDGE_PATCHES
    for p in source.rglob('*'):
        if not p.is_file() or p.suffix.lower()!='.json':continue
        parts=p.relative_to(source).parts
        low=[x.casefold() for x in parts]
        if low[:3]==['configmenuchinesebridge','dictionary','mods'] and z['modId'] in BRIDGE_PATCHES:
            yield p,parts,low,'bridge'
        elif z['modId']==-21264 and low==['buslocations','[bl] desert','content.json']:
            yield p,parts,low,'desert'
        elif 'zh' in low or low[-1]=='zh.json':
            yield p,parts,low,'language'

def apply_translation(z,source,base,components,mods,outputs=None):
    count=0
    for p,parts,low,kind in translation_inputs(z,source):
        if kind=='bridge':
            dst=mods/'55734'/Path(*parts)
        elif kind=='desert':
            dst=base/Path(*parts)
            before=read(dst)
            before['locations'][0]['displayname']='卡利科沙漠'
            if before!=read(p):raise Problem('沙漠线路补丁与本体不匹配。')
        else:
            j=low.index('zh') if 'zh' in low else len(low)-1
            suffix=parts[j:]
            parent=low[:j]
            if parent and parent[-1]=='i18n':parent=parent[:-1]
            candidates=[]
            for part in reversed(parent):
                candidates=[x for x in components if x.name.casefold()==part]
                if candidates:break
            if not candidates:
                candidates=[x for x in components if (x/'i18n').is_dir()]
            if not candidates and len(components)==1:candidates=components
            if len(candidates)!=1:continue
            dst=candidates[0]/'i18n'/Path(*suffix)
        if not dst.resolve().is_relative_to(mods.resolve()):raise Problem('越界补丁。')
        dst.parent.mkdir(parents=True,exist_ok=True)
        # A reused file can share an inode with the active release. Replace its
        # staged directory entry before writing, so failure leaves the original intact.
        existed=dst.exists()
        if existed:dst.unlink()
        shutil.copyfile(p,dst)
        if outputs is not None:outputs.append((p,dst,existed))
        count+=1
    return count

def config_copy(previous,current,*,require_paths=False):
    if not previous or not previous.exists():return
    from incremental import setting
    for old in previous.rglob('config.json'):
        if not setting(old.relative_to(previous)):continue
        dest=current/old.relative_to(previous)
        if not old.is_file() or old.resolve()!=old or is_link(old) or not dest.parent.is_dir():
            if require_paths:raise Problem('无法保留模组设置，已取消重装。请检查 '+str(old.relative_to(previous)))
            continue
        if old.stat().st_size<=8*1024**2:
            if dest.exists():dest.unlink()
            shutil.copyfile(old,dest)
        elif require_paths:raise Problem('模组设置文件过大，已取消重装。'+str(old.relative_to(previous)))

def validate(mods,packages):
    detected={}
    for m in mods.rglob('manifest.json'):
        data=manifest(m)
        uid=data.get('uniqueid','').lower()
        if not uid:raise Problem('无 UniqueID '+str(m))
        if uid in detected:raise Problem('组件重复 '+uid)
        dll=data.get('entrydll')
        if dll and not (m.parent/relative(dll)).is_file():raise Problem('组件缺失 '+dll)
        detected[uid]=data
    for e in packages:
        for comp in e['components']:
            uid=comp['uniqueId'].lower()
            if uid not in detected:raise Problem('缺少组件 '+uid)
    for uid,m in detected.items():
        deps=list(m.get('dependencies') or [])
        if m.get('contentpackfor'):deps.append(m['contentpackfor'])
        for dep in deps:
            d={k.lower():v for k,v in dep.items()}
            target=d['uniqueid'].lower()
            if d.get('isrequired',True) and target not in detected:
                raise Problem(f'{uid} 缺少前置 {target}')
    return sorted(detected)

class Manager:
    def __init__(self,home=HOME,game=None,seed=SEED,log=print,saves_root=None):
        from saves import SaveStore
        from profile_location import configured
        self.home=Path(home).resolve()
        self.game=Path(game).resolve() if game is not None else find_game()
        self.cache=Cache(self.home,seed)
        from repository import catalog_library,extra_rows
        self.folder=configured(self.home)
        self.lib=catalog_library(self,extra_rows(self.home,self.cache.storage))
        self.log=log
        self.last_install=''
        self.settings=self.home/'selection.json'
        self.saves=SaveStore(self,saves_root)
    def game_path(self):
        if self.game is None:
            raise Problem(f'未找到星露谷物语。已按盘符检查 {LIBRARY_GAME} 和 Steam 默认安装目录。\n'
                          '如果游戏装在其他位置，请将 SDV_GAME 设为游戏文件夹，重新打开管理器。')
        return self.game
    def game_exe(self,vanilla=False):
        game=self.game_path()
        exe=game/(GAME_EXE if vanilla else SMAPI_EXE)
        if not exe.is_file():
            if not vanilla and (game/GAME_EXE).is_file():
                raise Problem(f'已找到游戏，但未找到 SMAPI。请在此目录安装 SMAPI，或选择「原版游戏」。\n{game}\n缺少 {SMAPI_EXE}')
            raise Problem(f'未找到 {exe}\n请核对游戏目录或检查 SDV_GAME 设置。')
        return exe
    def set_profile_folder(self,folder):
        from profile_location import relocate
        relocate(self,folder)
    def profile(self,name):
        from profile_location import check_current
        check_current(self)
        path=self.folder/safe_name(name)
        if path.resolve()!=path or (path.exists() and is_link(path)):raise Problem('Profile 指向外部目录。')
        return path
    def names(self):
        from profile_location import check_current
        check_current(self)
        if not self.folder.exists():return []
        names=sorted(p.name for p in self.folder.iterdir() if p.is_dir() and not is_link(p) and (p/'state.json').is_file())
        if not names and self.folder!=self.home/'profiles' and self.settings.exists():
            raise Problem(f'指定位置没有可用的 Profile，请检查磁盘和目录。\n{self.folder}')
        return names
    def default(self):
        return read(self.settings)['profile'] if self.settings.exists() else '默认'
    def state(self,name):
        path=self.profile(name)/'state.json'
        if not path.is_file():raise Problem('Profile 不存在，请先创建 '+name)
        if name not in self.names():raise Problem('请使用 Profile 的原始名称，注意大小写。')
        return read(path)
    def release(self,name,rev=None):
        rev=rev or self.state(name)['current']
        if not REVISION.fullmatch(rev):raise Problem('无效版本号。')
        path=self.profile(name)/'releases'/rev
        if path.resolve()!=path:raise Problem('版本目录异常。')
        return path
    def current(self,name):
        return read(self.release(name)/'profile.json')
    def check_profile(self,name):
        saved=self.current(name)
        if (not isinstance(saved,dict) or not isinstance(saved.get('roots'),list)
                or not all(isinstance(k,str) for k in saved['roots']) or type(saved.get('chinese'))!=bool
                or not isinstance(saved.get('overrides',{}),dict) or not isinstance(saved.get('packages'),dict)):
            raise Problem('配置清单损坏 '+name)
        self._check_bases(saved)
        self.lib.plan(saved['roots'],saved['chinese']).pinned(saved.get('overrides'))
        return saved
    def _check_bases(self,saved):
        for k in saved['packages']:
            e=self.lib.items.get(k)
            if e and e.get('custom'):
                baseline=saved.get('customCatalog',{}).get(k,{}).get('sha256')
                if not baseline and k not in saved.get('overrides',{}):baseline=saved.get('hashes',{}).get(k)
                if baseline and baseline!=e['sha256']:
                    raise Problem('当前仓库中的同编号模组原包不同，请切回原仓库。'+k)
    def version_choices(self,entries,saved=None,refresh=False):
        from versions import choices,load_history
        from repository import InvalidCatalog
        try:history=load_history(self.cache,refresh)
        except InvalidCatalog:raise
        except Problem as exc:
            if not refresh or not self.cache.storage.s3:raise
            self.log('未能刷新 S3 版本，使用此仓库上次的记录。'+str(exc))
            history=load_history(self.cache)
        return choices(history,entries,saved)
    def install_plan(self,plan,saved=None,refresh=False,*,choices=None):
        if not plan.files:return plan
        base=self.lib.plan(plan.roots,plan.chinese)
        if choices is not None:pins=dict(choices)
        elif saved and all(token(e) in saved.get('hashes',{}) for e in base.files):
            pins=dict(saved.get('overrides',{}))
        else:pins=self.version_choices(self.lib.rows,saved,refresh)
        pins.update(plan.overrides)
        fixed=set((saved or {}).get('hashes',{}))|set(plan.overrides)
        return self._compatible_plan(base,pins,fixed)

    def _compatible_plan(self,base,pins,fixed):
        """Drop only automatic candidates. Each retry removes at least one pin."""
        from compatibility import overlay
        warnings=[]
        def check_locks(patches):
            for z in patches:
                k=token(self.lib.by_file[z['targetFileId']])
                if not z.get('targetSha256') or k not in pins or pins[k]['sha256']==z['targetSha256']:continue
                if k in fixed:
                    raise Problem(self.lib.info[k][0]+' 的汉化或修正锁定了初始版，请先在历史版本中选择初始版，或取消汉化。')
                del pins[k]
                warnings.append(self.lib.info[k][0]+' 的汉化或修正需要原包，已为本配置选择兼容的初始版本。')
        check_locks(base.patches)
        while True:
            expanded=self.lib.plan(base.roots,base.chinese,requirements=pins)
            size=len(pins)
            check_locks(expanded.patches)
            if len(pins)!=size:continue
            for e in expanded.files:
                k=token(e)
                target=pins.get(k,{}).get('updateTarget')
                if not target or k in fixed:continue
                parent=self.lib.by_file[e['targetFileId']]
                if pins.get(token(parent),{}).get('updateFileId',parent['fileId'])!=target:
                    del pins[k]
                    warnings.append(e['name']+' 的新版与当前本体不匹配，已使用配套初始版本。')
            if len(pins)==size:break
        result=overlay(expanded,pins) if pins else expanded
        result.warnings.extend(warnings)
        return result
    def create(self,name,clone=None,*,preset=None,chinese=True,offline=False,pack_plan=None):
        from repository import check_storage
        if clone is not None and preset is not None:raise Problem('复制配置和使用预设只能选一种。')
        with locked(self.home):
            check_storage(self)
            path=self.profile(name)
            if path.exists():raise Problem('已有同名目录，请换一个名称。')
            if pack_plan is not None:
                plan=pack_plan
                prev=None
            elif clone:
                src=self.check_profile(clone)
                plan=self.lib.plan(src['roots'],src['chinese']).pinned(src.get('overrides'))
                prev=self.release(clone)/'Mods'
            else:
                plan=self.lib.preset_plan(preset,chinese) if preset is not None else self.lib.plan([],chinese)
                plan=self.install_plan(plan,refresh=not offline)
                prev=None
            path.mkdir(parents=True)
            try:
                self._build(name,plan,offline,previous=prev)
            except Exception:
                if not (path/'state.json').exists():
                    for child in (path/'releases',path):
                        if child.exists() and not any(child.iterdir()):child.rmdir()
                raise
            if not self.settings.exists():write(self.settings,{'profile':name})
    def use(self,name):
        with locked(self.home):
            self.check_profile(name)
            write(self.settings,{'profile':name})
    def fetch(self,plan,offline=False):
        """Check availability and integrity without retaining a second copy."""
        from repository import check_storage
        check_storage(self)
        for e in plan.files:
            with self.cache.archive(e,offline) as (_,origin):
                self.log(f'已校验  {origin}  {e["name"]}')

    def export(self,entries,offline=False):
        """Copy verified originals into dedicated subdirectories. Never deploy these files."""
        from repository import check_storage
        with locked(self.home):
            check_storage(self)
            for e in entries:
                dest=self.home/'exports'/token(e)/relative(e['fileName'])
                if not dest.resolve().is_relative_to(self.home):raise Problem('导出路径异常。')
                dest.parent.mkdir(parents=True,exist_ok=True)
                if self.cache.valid(dest,e):
                    self.log(f'已导出  {dest}')
                    continue
                if dest.exists():raise Problem('导出目录里已有内容不同的同名文件，请先移走。')
                with self.cache.archive(e,offline,allow_upstream=True) as (src,origin):
                    tmp=dest.with_name(uuid.uuid4().hex+'.part')
                    try:
                        shutil.copyfile(src,tmp)
                        if not self.cache.valid(tmp,e):raise Problem('导出文件不完整。')
                        tmp.rename(dest)
                    finally:tmp.unlink(missing_ok=True)
                    self.log(f'{origin}  {dest}')
        return self.home/'exports'

    def apply(self,name,plan,offline=False,expected=None,confirmed=None,*,repository_plan=False):
        from repository import check_storage
        with locked(self.home):
            check_storage(self)
            self.saves.check_idle()
            state=self.state(name)
            if expected and state['current']!=expected:raise Problem('配置已经变化，请先刷新。')
            previous=self.release(name,state['current'])/'Mods'
            saved=read(previous.parent/'profile.json')
            self._check_bases(saved)
            if repository_plan:
                # The CLI already resolved one exact plan for the entire download session.
                if not expected or confirmed is not None:raise Problem('安装计划缺少原配置版本。')
            elif confirmed is None:
                plan=self.install_plan(plan,saved,refresh=not offline)
            else:
                if confirmed.storage!=self.cache.storage:
                    raise Problem('检查后仓库已切换，请重新检查更新。')
            return self._build(name,plan,offline,state,previous,confirmed,repository_plan=repository_plan)

    def reinstall(self,name,requests,*,expected=None,storage=None):
        """Rebuild installed packages from repository defaults. None explicitly means all."""
        from repository import check_storage
        from versions import choices,history_options,load_history
        from incremental import owner
        with locked(self.home):
            check_storage(self)
            if storage is not None and storage!=self.cache.storage:raise Problem('仓库已切换，请重新选择。')
            state=self.state(name)
            if expected and state['current']!=expected:raise Problem('配置已经变化，请先刷新。')
            self.saves.check_idle(external=True)
            saved=self.check_profile(name)
            current=self.lib.plan(saved['roots'],saved['chinese']).pinned(saved.get('overrides'))
            if not current.matches(saved):raise Problem('前置规则已变化，请先应用当前配置。')
            installed=set(saved['packages'])
            selected=installed if requests is None else {self.lib.resolve(s) for s in requests}
            if not selected:raise Problem('没有可重新安装的模组。')
            if selected-installed:
                raise Problem('当前配置未安装这些模组：'+'、'.join(sorted(selected-installed)))
            # Keep unrelated pins, including shared dependencies. A repair must
            # fail on a catalog read error rather than use a stale local mirror.
            history=load_history(self.cache,refresh=True)
            pins=choices(history,self.lib.rows,saved)
            defaults=choices(history,self.lib.rows)
            force=selected.copy()
            for z in current.patches:
                target=token(self.lib.by_file[z['targetFileId']])
                if target in selected or owner(self.lib,z) in selected:force.add(token(z))
            for e in self.lib.rows:
                key=token(e)
                if key not in force:continue
                history_options(history,e)  # Reject a history from a different catalog base.
                pins.pop(key,None)
                if key in defaults:pins[key]=defaults[key]
            base=self.lib.plan(saved['roots'],saved['chinese'])
            plan=self._compatible_plan(base,pins,set(saved['hashes']))
            warnings=self.saves.warnings(name,{token(e) for e in plan.packages})
            if warnings:raise Problem('存在未解决的存档兼容问题。\n'+'\n'.join(warnings))
            previous=self.release(name,state['current'])/'Mods'
            return self._build(name,plan,False,state,previous,action='reinstall',force=force)

    def install_version(self,name,key,version,*,sha256=None,expected=None,storage=None,offline=False):
        """Select one exact archive for this profile without publishing a new default."""
        from repository import check_storage
        from versions import choices,history_options,load_history
        with locked(self.home):
            check_storage(self)
            if storage is not None and self.cache.storage!=storage:
                raise Problem('仓库已切换，请重新打开历史版本。')
            state=self.state(name)
            if expected and state['current']!=expected:raise Problem('配置已经变化，请先刷新。')
            self.saves.check_idle(external=True)
            previous=self.release(name,state['current'])/'Mods'
            saved=read(previous.parent/'profile.json')
            plan=self.lib.plan(saved['roots'],saved['chinese'],requirements=saved.get('overrides'))
            if not plan.matches(saved):raise Problem('前置规则已变化，请先应用当前配置。')
            if key not in {token(e) for e in plan.files}:
                if key not in self.lib.items or key in self.lib.relations.hidden:
                    raise Problem('请先将对应的主模组和配套内容加入配置。')
                roots=self.lib.relations.change(plan.roots,key)
                if not set(plan.roots)<=set(roots):raise Problem('此操作将移除其他模组，请先在主界面调整选择。')
                plan=self.lib.plan(roots,saved['chinese'])
            base=next(e for e in plan.files if token(e)==key)
            # A dialog has just loaded the bucket-specific mirror. Direct callers refresh it here.
            history=load_history(self.cache,refresh=not offline and storage is None)
            matches=[p for p in history_options(history,base) if (p or base)['version']==version
                     and (sha256 is None or (p or base)['sha256']==sha256)]
            if len(matches)!=1:raise Problem('所选版本已变化或不在当前仓库中，请重新查看历史版本。')
            pins=choices(history,self.lib.rows,saved)
            if matches[0] is None:pins.pop(key,None)
            else:pins[key]=matches[0]
            plan=self._compatible_plan(self.lib.plan(plan.roots,plan.chinese),pins,set(saved['hashes'])|{key})
            if saved.get('hashes',{}).get(key)==(matches[0] or base)['sha256'] and plan.matches(saved):
                raise Problem('当前配置已安装所选版本。')
            warnings=self.saves.warnings(name,{token(e) for e in plan.packages})
            if warnings:raise Problem('存在未解决的存档兼容问题。\n'+'\n'.join(warnings))
            return self._build(name,plan,offline,state,previous,action='version')

    @contextlib.contextmanager
    def _stage(self,dest):
        # Publish by switching state.json only. Windows can lock freshly extracted DLLs.
        dest.mkdir()
        try:
            with tempfile.TemporaryDirectory(dir=io_path(dest.parent),prefix='.patch-') as tmp:
                yield Path(tmp)
        except (Exception,KeyboardInterrupt):
            self._discard_stage(dest)
            raise

    def _discard_stage(self,dest):
        resolved=dest.resolve()
        if resolved==dest and resolved.is_relative_to(self.folder) and dest.is_dir() and not is_link(dest):
            shutil.rmtree(io_path(resolved),ignore_errors=True)

    def _restore_plan(self,saved):
        plan=self.lib.plan(saved['roots'],saved['chinese']).pinned(saved.get('overrides'))
        if ({token(e):e['sha256'] for e in plan.files}!=saved.get('hashes')
                or {token(e):e['version'] for e in plan.packages}!=saved['packages']
                or not isinstance(saved.get('translations'),list)):
            raise Problem('版本清单的校验值或前置规则不一致，无法按原版本重建。')
        return plan

    def _prune_history(self,name,current):
        """Called under the manager lock, after committing the new active release."""
        removed=0
        try:
            live=self.release(name,current)
            if self.state(name)['current']!=current or not (live/'Mods').is_dir() or not (live/'profile.json').is_file():
                raise Problem('活动版本已变化或不完整。')
            for entry in live.parent.iterdir():
                if entry.name==current or not REVISION.fullmatch(entry.name):continue
                mods=entry/'Mods'
                if not mods.is_dir():continue
                try:
                    if entry!=self.release(name,entry.name) or mods.resolve()!=mods or is_link(mods):
                        raise Problem('历史目录指向外部路径。')
                    metadata=entry/'profile.json'
                    if not metadata.is_file() or is_link(metadata):raise Problem('缺少有效的历史清单。')
                    self._restore_plan(read(metadata))
                    if self.state(name)['current']!=current:raise Problem('活动版本已变化。')
                    # Remove only the retired, manager-owned payload, never the manifest or siblings.
                    shutil.rmtree(io_path(mods))
                    removed+=1
                except (OSError,Problem,ValueError,KeyError,TypeError,AttributeError) as exc:
                    self.log('跳过历史目录 '+entry.name[:8]+'，'+str(exc))
        except (OSError,Problem,ValueError,KeyError) as exc:
            self.log('历史目录暂未清理。'+str(exc))
        return removed

    def compact_history(self,name):
        """Migrate existing history without switching the active revision."""
        with locked(self.home):
            self.saves.check_idle(external=True)
            return self._prune_history(name,self.state(name)['current'])

    def _build(self,name,plan,offline,state=None,previous=None,confirmed=None,*,action='apply',restore=None,repository_plan=False,force=frozenset()):
        from saves import deploy
        from incremental import Deployment,replay_translation
        previous=io_path(previous)
        live=io_path(self.release(name,state['current'])/'Mods') if state else previous
        saved=read(live.parent/'profile.json') if live else None
        if saved:self._check_bases(saved)
        delta=Deployment(self.lib,plan,live,saved,rollback=restore is not None,clone=state is None)
        cache=self.cache
        if force:
            # A reinstall must use the selected repository, never a developer
            # seed or a Nexus fallback. Keep the same authenticated S3 client.
            from copy import copy
            cache=copy(self.cache)
            cache.seed=None
        taken=set()
        for entry in plan.packages:
            if entry.get('unavailable') and token(entry) not in (saved or {}).get('packages',{}):
                raise Problem('当前仓库缺少该模组，请先导入或切回原仓库。'+entry['name'])
            if entry.get('missing'):raise Problem('缺少前置 '+', '.join(entry['missing']))
        sources={}
        if confirmed is not None:
            for item in confirmed.ready:
                if item.prepared is None:raise Problem('更新临时包已失效，请重新准备。')
                sources[item.key]=item.prepared.path
        profile=self.profile(name)
        # Reuse a manifest-only revision on rollback. Never overwrite a legacy installation.
        reuse=restore is not None and not (self.release(name,state['previous'])/'Mods').exists()
        # Short IDs leave room for nested content packs. Keep the original
        # directory on rollback so old installations and save links still work.
        while True:
            rev=state['previous'] if reuse else uuid.uuid4().hex[:12]
            dest=self.release(name,rev)
            if reuse or not os.path.lexists(dest):break
        dest.parent.mkdir(parents=True,exist_ok=True)
        warnings=plan.warnings.copy()
        mods=io_path(dest/'Mods')
        created=dest/'Mods' if reuse else dest
        with self._stage(created) as folder:
            def extract(entry,target):
                key=token(entry)
                taken.add(key)
                if key in sources:
                    if not self.cache.valid(sources[key],entry):
                        raise Problem('待确认更新包已变化，请重新准备。'+entry['name'])
                    unpack(sources[key],target)
                    return
                acquired=False
                try:
                    with cache.archive(entry,offline,allow_upstream=not force and restore is None and not repository_plan) as (archive,origin):
                        acquired=True
                        self.log(f'{origin}  {entry["name"]}')
                        unpack(archive,target)
                except Problem as exc:
                    if repository_plan and not acquired and not offline:
                        from packs import _has_base
                        if not _has_base(self.cache,entry,include_seed=True):
                            raise MissingArchive(entry) from exc
                    if restore is not None:
                        raise Problem(f"无法恢复 {entry['name']} {entry['version']}，当前配置未切换。{exc}") from exc
                    raise
            if not reuse:mods.mkdir()
            components={}
            for e in plan.packages:
                k=token(e)
                if k not in force and delta.reuse(e,mods/k):
                    self.log('复用  '+self.lib.info[k][0])
                else:
                    self.log('解包  '+self.lib.info[k][0])
                    extract(e,mods/k)
                    delta.record_package(e,mods/k)
                fix_nora_map(e,mods/k,delta.packages[k]['files'])
                fix_poly_flowers(e,mods/k,delta.packages[k]['files'],plan.chinese)
                components[k]=[m.parent for m in (mods/k).rglob('manifest.json')]
            for foldername in ('SaveBackup','ConsoleCommands'):
                if self.game is None:break
                src=self.game/'Mods'/foldername
                if not (src/'manifest.json').is_file():continue
                m=manifest(src/'manifest.json')
                if m.get('uniqueid','').casefold()!='smapi.'+foldername.casefold():continue
                target=mods/foldername
                target.mkdir()
                for fn in ('manifest.json',foldername+'.dll'):
                    shutil.copyfile(src/fn,target/fn)
            applied=[]
            for z in plan.patches:
                if token(z) in delta.carried and token(z) not in force:
                    applied.append(z['fileId'])
                    continue
                e=self.lib.by_file[z['targetFileId']]
                k=token(e)
                src=Path(folder)/token(z)
                if token(z) in force or token(z) in sources or not replay_translation(delta.index,live,z,src):extract(z,src)
                outputs=[]
                n=apply_translation(z,src,mods/k,components[k],mods,outputs)
                if n:
                    applied.append(z['fileId'])
                    delta.record_translation(z,src,mods,outputs)
                else:warnings.append(z['name']+' 无法安全定位语言文件，已跳过。')
            delta.finish(mods)
            config_copy(previous,mods,require_paths=action=='reinstall')
            deploy(mods)
            ids=validate(mods,plan.packages)
            if action in ('version','reinstall') or plan.overrides or any(e.get('custom') for e in plan.packages):
                from compatibility import Runtime,components as inspect_mods
                runtime=Runtime(self.game)
                if not runtime.game or not runtime.api:raise Problem('无法验证当前游戏或 SMAPI 版本，更新未应用。')
                runtime.check(inspect_mods(mods))
                if len(applied)!=len(plan.patches):
                    raise Problem('更新后的汉化没有完整应用，已保留原配置。')
            if restore is not None and applied!=restore['translations']:
                raise Problem('无法恢复上一版的汉化组合，当前配置未切换。')
            data=dict(roots=plan.roots,chinese=plan.chinese,components=ids,translations=applied,
                packages={token(e):e['version'] for e in plan.packages},warnings=warnings,
                hashes={token(e):e['sha256'] for e in plan.files})
            if plan.overrides:data['overrides']=plan.overrides
            custom={token(e):self.lib.items[token(e)] for e in plan.packages if e.get('custom')}
            if custom:
                from repository import check_entry
                data['customCatalog']={k:check_entry(e) for k,e in custom.items()}
            if confirmed is not None:
                from versions import archive_pin,publish
                keys={item.key for item in confirmed.ready}
                old=read(previous.parent/'profile.json')
                before=self.lib.plan(old['roots'],old['chinese']).pinned(old.get('overrides'))
                data['overrides']={k:archive_pin(p) if k in keys else p for k,p in plan.overrides.items()}
            if not reuse:write(dest/'profile.json',data)
            if state:
                from versions import check_recovery
                verified=check_recovery(self,saved,data,delta,mods,confirmed is not None,offline)
                self.saves.check_idle(external=True)
                owner_id=self.saves.before_change(name,'rollback' if action=='rollback' else 'apply')
                delta.keep_sidecars(mods,self.home/'backups'/name/'mod-data',self.log)
                for line in self.saves.warnings(name,data['packages']):self.log('存档提醒  '+line)
            if confirmed is not None:
                self.log('正在同步更新到'+self.cache.storage.label+'…')
                revisions={item.key:item.zh_revision for item in confirmed.ready if item.zh_revision}
                try:publish(self,before,plan,sources,keys,verified=verified,zh_revisions=revisions)
                except (OSError,Problem) as exc:
                    raise Problem('同步仓库失败，当前 Profile 保持原版本。'+str(exc)) from exc
            if state:self.saves._check_account(owner_id)
        try:write(profile/'state.json',dict(current=rev,previous=state['current'] if state else None))
        except OSError as exc:
            self._discard_stage(created)
            if confirmed is not None:raise Problem('仓库已同步，但 Profile 切换失败，请重新应用。') from exc
            raise
        if state:self._prune_history(name,rev)
        for w in warnings:self.log('提示  '+w)
        prepared=len(taken.intersection(sources))
        self.last_install=f'复用 {len(plan.files)-len(taken)} 个包，新取 {len(taken)-prepared} 个包'
        if prepared:self.last_install+=f'，使用已准备的更新包 {prepared} 个'
        self.log(f'已就绪  {name} · {self.last_install} · {len(applied)} 个汉化包')
        return data
    def rollback(self,name,expected=None):
        from repository import check_storage
        with locked(self.home):
            state=self.state(name)
            if expected and state['current']!=expected:raise Problem('配置已经变化，请先刷新。')
            prev=state['previous']
            if not prev or prev==state['current']:raise Problem('没有可切换的上一个版本。')
            folder=self.release(name,prev)
            metadata=folder/'profile.json'
            if not metadata.is_file() or is_link(metadata):raise Problem('缺少上一版的 profile.json，无法确定要恢复的版本。')
            if (folder/'Mods').resolve()!=folder/'Mods':raise Problem('上一版的模组目录指向外部路径。')
            check_storage(self)
            self.saves.check_idle(external=True)
            saved=read(metadata)
            plan=self._restore_plan(saved)
            self.log('正在复用未变化的模组，从'+self.cache.storage.label+'补齐上一版…')
            self._build(name,plan,False,state,action='rollback',restore=saved)
            return True
    def launch(self,name,dry=False,allow_missing=False):
        from saves import deploy
        with locked(self.home):
            path=self.release(name)/'Mods'
            saved=self.check_profile(name)
            try:
                from incremental import verify_launch
                verify_launch(io_path(path),saved,self.lib)
            except (Problem,OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
                raise IncompleteInstall('当前模组目录不完整，已停止启动。请先修复此配置。'+str(exc)) from exc
            exe=self.game_exe()
            args=[str(exe),'--mods-path',str(path)]
            self.log(subprocess.list2cmdline(args))
            warnings=self.saves.warnings(name,saved['packages'])
            for line in warnings:self.log('存档提醒  '+line)
            if not dry:
                self.saves.check_idle()
                if warnings and not allow_missing:
                    raise Problem('检测到存档兼容性风险。请恢复对应模组，或确认风险后使用 --allow-missing。\n'+'\n'.join(warnings))
                deploy(path)
                env=dict(os.environ,FARMMODS_HOME=str(self.home),FARMMODS_PROFILES=str(self.folder))
                subprocess.Popen(args,cwd=self.game,env=env)
            return args

