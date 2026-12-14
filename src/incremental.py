"""Reuse verified files from one active installation in a separate deployment stage."""
import gzip
import hashlib
import json
import os
import shutil
import stat
import uuid
import zipfile
from functools import lru_cache
from pathlib import Path

from manager import APP, PIN, Problem, digest, is_link, manifest, read, relative, token, translation_inputs, write

INDEX='.farmmods-files.json'
BRIDGE_PATCHES={-923,-963,-2697}


@lru_cache(maxsize=1)
def catalog_index():
    # Only paths and SHA-256 fingerprints from the pinned catalog. No mod contents.
    try:
        with gzip.open(APP/'catalog_files.json.gz','rt',encoding='utf-8') as f:
            data=json.load(f)
        if data['catalog']==PIN:return data
    except (OSError,EOFError,ValueError,TypeError,KeyError):pass
    return {}


def setting_digest(path):
    # SMAPI can change the BOM, indentation and key order when saving defaults.
    try:
        if path.stat().st_size<=8*1024**2:
            data=json.dumps(read(path),sort_keys=True,separators=(',',':')).encode()
            return 'json:'+hashlib.sha256(data).hexdigest()
    except (ValueError,RecursionError):pass
    return digest(path)


def setting(path):
    return path.name.casefold()=='config.json' and 'i18n' not in path.as_posix().lower().split('/')


def owner(lib,z):
    # These three bundled translations are dictionaries for Config Menu Chinese Bridge.
    if z['modId'] in BRIDGE_PATCHES:return '55734'
    return token(lib.by_file[z['targetFileId']])


def inventory(root):
    """Do not traverse junctions or import symlinks from a game-writable directory."""
    files={}
    folders=[]
    def visit(folder):
        with os.scandir(folder) as entries:
            for entry in entries:
                path=folder/entry.name
                info=entry.stat(follow_symlinks=False)
                if getattr(info,'st_file_attributes',0)&0x400 or stat.S_ISLNK(info.st_mode):
                    raise Problem('模组目录中存在链接，已停止复用。'+str(path))
                if stat.S_ISDIR(info.st_mode):
                    folders.append(path.relative_to(root))
                    visit(path)
                elif stat.S_ISREG(info.st_mode):
                    files[path.relative_to(root).as_posix()]=path
                else:raise Problem('异常模组文件 '+str(path))
    if root.is_dir():
        if is_link(root) or root.resolve()!=root:raise Problem('模组目录不能是链接。')
        visit(root)
    return files,folders


def index_for(mods):
    if not mods or not mods.is_dir():return {}
    if is_link(mods) or mods.resolve()!=mods:raise Problem('当前 Mods 目录不能是链接。')
    path=mods/INDEX
    if not path.exists():return {}  # Legacy profiles only have archive hashes.
    if is_link(path):raise Problem('模组文件清单不能是链接。')
    try:
        data=read(path)
        if (data['format']==1 and isinstance(data['packages'],dict)
                and isinstance(data['patches'],dict)):return data
    except (ValueError,TypeError,KeyError,OSError):pass
    # A damaged index must not silently downgrade to legacy integrity checks.
    return {'invalid':True}


def replay_translation(index,live,z,target):
    """Recreate the original translation inputs from unchanged, verified installed JSON."""
    record=index.get('patches',{}).get(token(z))
    if not isinstance(record,dict) or record.get('sha256')!=z['sha256'] or not record.get('complete'):return False
    inputs=[]
    try:
        for src,dst,sha,_ in record['outputs']:
            existing=live/relative(dst)
            output=target/relative(src)
            if (existing.suffix.lower()!='.json' or output.suffix.lower()!='.json'
                    or existing.resolve()!=existing or is_link(existing) or digest(existing)!=sha):return False
            inputs.append((existing,output))
    except (Problem,OSError,KeyError,TypeError,ValueError,AttributeError):return False
    if not inputs:return False
    for existing,output in inputs:
        output.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(existing,output)
    return True


def has_components(files,entry):
    # Lightweight launch check only. Never use manifest identity to trust unknown bytes.
    found=set()
    try:
        for name,path in files.items():
            if path.name.casefold()!='manifest.json':continue
            data=manifest(path)
            uid=data['uniqueid'].casefold()
            if not uid or uid in found:return False
            dll=data.get('entrydll')
            if dll:
                entrypoint=path.parent/relative(dll)
                if not entrypoint.is_file() or entrypoint.resolve()!=entrypoint or is_link(entrypoint):return False
            found.add(uid)
        return found=={c['uniqueId'].casefold() for c in entry['components']}
    except (Problem,ValueError,OSError,AttributeError,KeyError,TypeError):return False


def verify_launch(mods,saved,lib):
    if not mods.is_dir() or mods.resolve()!=mods or is_link(mods):raise Problem('缺少 Mods 目录或目录异常。')
    index=index_for(mods)
    if index.get('invalid'):raise Problem('模组文件索引损坏。')
    for k in saved['packages']:
        root=mods/k
        entry=lib.items[k]
        if not root.is_dir() or root.resolve()!=root or is_link(root):raise Problem('缺少模组目录 '+entry['name'])
        record=index.get('packages',{}).get(k) if index else catalog_index().get('packages',{}).get(k)
        if record and record.get('sha256')==saved.get('hashes',{}).get(k):
            files={n:root/relative(n) for n in record['files'] if n.casefold().split('/')[-1]=='manifest.json'}
        else:files,_=inventory(root)
        if any(p.resolve()!=p or is_link(p) for p in files.values() if p.name.casefold()=='manifest.json'):
            raise Problem('组件清单路径异常 '+entry['name'])
        if not has_components(files,entry):raise Problem('组件清单或入口 DLL 异常 '+entry['name'])


def place_file(source,dest,link):
    if link:
        try:
            os.link(source,dest)
            return
        except OSError:pass  # Unsupported volume, permissions, or hard-link count limit.
    shutil.copyfile(source,dest)


class Deployment:
    def __init__(self,lib,plan,live,saved,*,rollback=False,clone=False):
        self.live=live
        self.saved=saved or {}
        self.rollback=rollback
        self.link=not clone
        self.index=index_for(live)
        self.packages={}
        self.patches={}
        self.carried=set()
        self.inventory={}
        self.old={}
        self.new={}
        hashes=self.saved.get('hashes',{})
        for fid in self.saved.get('translations',[]):
            z=lib.by_file.get(fid)
            if not z or z.get('group')!='zh-CN':
                self.index={'invalid':True}
                break
            self.old.setdefault(owner(lib,z),[]).append((token(z),hashes.get(token(z))))
        for z in plan.patches:
            self.new.setdefault(owner(lib,z),[]).append((token(z),z['sha256']))
        if live and not self.index:
            self.index=self._legacy_index(hashes)

    def _legacy_index(self,hashes):
        # Rebuild expected installed paths for old profiles from base + ordered patches.
        known=catalog_index()
        packages={}
        patches={}
        for k in self.saved.get('packages',{}):
            original=known.get('packages',{}).get(k)
            if not original or original['sha256']!=hashes.get(k):continue
            files=original['files'].copy()
            for key,sha in self.old.get(k,[]):
                record=known['patches'].get(key)
                if not record or record['sha256']!=sha:break
                patches[key]=record
                for _,dst,h,_ in record['outputs']:
                    directory,sub=dst.split('/',1)
                    if directory!=k:raise Problem('汉化清单与目标目录不匹配。')
                    files[sub]=h
            else:packages[k]=dict(original,files=files)
        return dict(legacy=True,packages=packages,patches=patches)

    def _patch_changes(self,k,*,reapply=False):
        old=self.old.get(k,[])
        new=self.new.get(k,[])
        if not reapply and old==new[:len(old)]:return old,set()
        # Removing a translation must not leave old strings in the reused directory.
        # If the first writer overwrote an original, only its archive has the original bytes.
        remove=set()
        for key,sha in old:
            record=self.index.get('patches',{}).get(key)
            if not isinstance(record,dict) or record.get('sha256')!=sha or not record.get('outputs'):return None
            for _,dst,_,existed in record['outputs']:
                path=relative(dst)
                if path.parts[0]!=k:return None
                sub=Path(*path.parts[1:]).as_posix()
                if existed and sub not in remove:return None
                remove.add(sub)
        return [],remove

    def reuse(self,entry,dest):
        k=token(entry)
        if (not self.live or self.index.get('invalid') or self.saved.get('hashes',{}).get(k)!=entry['sha256']
                or self.saved.get('packages',{}).get(k)!=entry['version']):return False
        files,folders=inventory(self.live/k)
        self.inventory[k]=files
        if not files:return False
        record=self.index.get('packages',{}).get(k)
        try:
            changes=self._patch_changes(k)
            if changes is None:return False
            keep,remove=changes
            if record:
                if not record or record['sha256']!=entry['sha256']:return False
                hashes=record['files']
                defaults=record['defaults']
                if not isinstance(hashes,dict) or not hashes or not isinstance(defaults,dict):return False
                if hashes.keys() & defaults.keys():return False
                damaged={name for name,sha in hashes.items()
                         if name not in remove and (name not in files or digest(files[name])!=sha)}
                if damaged:
                    # Standalone translation files can be repaired without reacquiring the base.
                    changes=self._patch_changes(k,reapply=True)
                    if not changes or not damaged.issubset(changes[1]):return False
                    keep,remove=changes
                if any(sha and name not in files for name,sha in defaults.items()):return False
            else:
                # Old third-party packages have no trusted per-file hashes. Bootstrap
                # from the recorded, verified archive once instead of trusting live DLLs.
                return False
            if self.rollback and any(not sha or name not in files or setting_digest(files[name])!=sha
                                     for name,sha in defaults.items()):return False
        except (OSError,ValueError,KeyError,TypeError,AttributeError):return False
        dest.mkdir()
        for folder in folders:(dest/folder).mkdir()
        for name in hashes:
            if name not in remove:place_file(files[name],dest/name,self.link)
        if self.rollback:
            for name in defaults:place_file(files[name],dest/name,False)
        for key,_ in keep:
            self.carried.add(key)
            if key in self.index.get('patches',{}):self.patches[key]=self.index['patches'][key]
        self.packages[k]={'sha256':entry['sha256'],'files':{n:h for n,h in hashes.items() if n not in remove},
                          'defaults':defaults}
        return True

    def record_package(self,entry,folder):
        files,_=inventory(folder)
        hashes={}
        defaults={}
        for name,f in files.items():
            if setting(Path(name)):defaults[name]=setting_digest(f)
            else:hashes[name]=digest(f)
        self.packages[token(entry)]={'sha256':entry['sha256'],'files':hashes,'defaults':defaults}

    def record_translation(self,z,src,mods,outputs):
        rows=[]
        for source,dest,existed in outputs:
            path=dest.relative_to(mods)
            sha=digest(dest)
            self.packages[path.parts[0]]['files'][Path(*path.parts[1:]).as_posix()]=sha
            rows.append((source.relative_to(src).as_posix(),path.as_posix(),sha,existed))
        complete=len(rows)==sum(1 for _ in translation_inputs(z,src))
        self.patches[token(z)]={'sha256':z['sha256'],'outputs':rows,'complete':complete}

    def keep_sidecars(self,mods,backup,log):
        # Only move extra user data forward. Never reintroduce an old executable,
        # deleted translation, manifest or settings file into the staged package.
        spare=[]
        for k,sha in self.saved.get('hashes',{}).items():
            old=self.index.get('packages',{}).get(k)
            if not isinstance(old,dict) or old.get('sha256')!=sha:continue
            if not isinstance(old.get('files'),dict) or not isinstance(old.get('defaults'),dict):continue
            files=self.inventory.get(k)
            if files is None:files,_=inventory(self.live/k)
            extra=files.keys()-old['files'].keys()-old['defaults'].keys()
            unchanged=self.packages.get(k,{}).get('sha256')==sha
            for name in sorted(extra):
                src=files[name]
                dst=mods/k/name
                if setting(Path(name)):continue
                if (unchanged and not self.rollback and not dst.exists() and src.name.casefold()!='manifest.json'
                        and src.suffix.casefold() in {'.json','.jsonl','.xml','.txt','.ini','.yaml','.yml','.toml','.csv','.db','.sqlite'}):
                    dst.parent.mkdir(exist_ok=True,parents=True)
                    shutil.copyfile(src,dst)
                else:spare.append((src,k+'/'+name))
        if not spare:return
        if backup.resolve()!=backup:raise Problem('模组附加数据备份路径异常。')
        backup.mkdir(parents=True,exist_ok=True)
        target=backup/(uuid.uuid4().hex+'.zip')
        tmp=target.with_suffix('.part')
        try:
            with zipfile.ZipFile(tmp,'x',zipfile.ZIP_DEFLATED) as out:
                for src,name in spare:out.write(src,name)
            with zipfile.ZipFile(tmp) as out:
                if out.testzip():raise Problem('模组附加数据备份校验失败。')
            tmp.rename(target)
        finally:tmp.unlink(missing_ok=True)
        log('已备份模组附加文件 '+str(target))

    def finish(self,mods):
        write(mods/INDEX,dict(format=1,packages=self.packages,patches=self.patches))

