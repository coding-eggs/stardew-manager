"""Local and private S3 repositories. Publishing a payload precedes publishing its metadata."""
from dataclasses import dataclass,asdict,field
from pathlib import Path
import hashlib,json,os,re,shutil,tempfile,uuid
from urllib.parse import urlsplit
from manager import HOME,PREFIX,Problem,read,write,relative,locked,token

CUSTOM='custom-index.json'
LIMIT=12*1024**2

class InvalidCatalog(Problem):
    """Received a response, but it cannot be used as a repository manifest."""

@dataclass(frozen=True)
class Storage:
    mode:str
    folder:str
    endpoint:str
    bucket:str
    sealed:str=field(default='',repr=False)

    @property
    def s3(self):return self.mode=='s3'

    @property
    def label(self):return 'S3 私有库' if self.s3 else '本地仓库'

    def validate(self):
        if self.mode not in ('local','s3') or not Path(self.folder).is_absolute() or not isinstance(self.sealed,str):
            raise Problem('仓库类型或目录无效。')
        if self.s3:
            try:
                u=urlsplit(self.endpoint)
                valid=(u.scheme in ('http','https') and u.hostname and u.username is None and u.password is None
                       and u.path in ('','/') and not u.query and not u.fragment and (u.port is None or u.port>0))
            except ValueError:valid=False
            if not valid or not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]',self.bucket):
                raise Problem('请填写完整的 HTTP(S) 服务地址和有效桶名。')
        return self

    @classmethod
    def load(cls,home):
        try:return cls(**read(home/'repository.json')).validate()
        except FileNotFoundError:pass
        except (TypeError,ValueError):raise Problem('仓库设置损坏，请检查 repository.json。') from None
        if os.environ.get('LIVE_S3')=='1' and home!=HOME:
            return cls.load(HOME)
        return cls('local',str(home/'repository'),'','')

def blob_key(e):
    sha=e['sha256']
    if not re.fullmatch('[0-9a-f]{64}',sha):raise Problem('归档校验码无效。')
    return 'archives/objects/'+sha+Path(e['fileName']).suffix.lower()

def safe_path(root,key):
    path=root/relative(key)
    if path.resolve()!=path or not path.resolve().is_relative_to(root.resolve()):
        raise Problem('仓库路径包含链接或指向目录外部。')
    return path

def available_packages(cache,rows,*,history=None):
    """Inventory by key and length only. Installation still verifies SHA-256."""
    from versions import load_history,latest
    storage=cache.storage
    if history is None:history=load_history(cache)
    candidates={}
    for e in rows:
        if e.get('unavailable'):continue
        current=latest(history,e) or e
        for key in (current['key'],blob_key(current)):
            if key.startswith('archives/'):
                candidates[key]=(token(e),current['bytes'])
    found=set()
    if not storage.s3:
        root=Path(storage.folder)
        if not root.is_dir():return found
        for key,(k,size) in candidates.items():
            if k in found:continue
            path=root/relative(key)
            try:
                if path.is_file() and path.stat().st_size==size and path.resolve()==path:
                    found.add(k)
            except OSError:continue
        return found

    from minio.error import S3Error
    client=cache.connect()
    try:
        for obj in client.list_objects(storage.bucket,prefix=PREFIX+'archives/',recursive=True):
            item=candidates.get(obj.object_name.removeprefix(PREFIX))
            if item and item[1]==obj.size:found.add(item[0])
    except S3Error as exc:
        if exc.code!='AccessDenied':raise
        # Some accounts can read objects but cannot list the bucket.
        for key,(k,size) in candidates.items():
            if k in found:continue
            try:actual=client.stat_object(storage.bucket,PREFIX+key).size
            except S3Error as err:
                if err.code not in ('NoSuchKey','NoSuchObject','NotFound'):raise
            else:
                if actual==size:found.add(k)
    return found

def check_entry(r):
    """Allow only new Nexus IDs and derive all paths, links and installation rules locally."""
    if not isinstance(r,dict):raise Problem('新增模组记录无效。')
    def string(s,n=200):
        if not isinstance(s,str) or not s.strip() or len(s)>n or '\0' in s:raise Problem('新增模组文字字段无效。')
        return s.strip()
    def number(v):
        if type(v)!=int or not 0<v<2**32:raise Problem('新增模组编号或文件大小无效。')
        return v
    mid=number(r.get('modId'))
    fid=number(r['fileId']) if r.get('fileId') is not None else None
    filename=string(r.get('fileName'),240)
    if (len(relative(filename).parts)!=1 or Path(filename).suffix.lower() not in ('.zip','.7z','.rar')
            or '/' in filename or '\\' in filename):raise Problem('新增模组文件名无效。')
    size=number(r.get('bytes'))
    if size>3*1024**3:raise Problem('模组超过大小限制。')
    sha=string(r.get('sha256'))
    comps=r.get('components')
    deps=r.get('requiredIds')
    if (not isinstance(comps,list) or not 0<len(comps)<=256 or not all(isinstance(c,dict) for c in comps)
            or not isinstance(deps,list) or len(deps)>1024):raise Problem('模组清单缺少组件或前置声明。')
    components=[dict(uniqueId=string(c.get('uniqueId')),version=string(c.get('version'),80)) for c in comps]
    e=dict(modId=mid,fileId=fid,fileName=filename,name=string(r.get('name')),bytes=size,sha256=sha,
           version=string(r.get('version'),80),components=components,requiredIds=[string(x) for x in deps],
           zhStatus='embedded' if r.get('zhStatus')=='embedded' else 'unknown',
           description=string(r.get('description') or '从 Nexus 添加的模组。',1200),
           source='nexus',group='utility',custom=True,requiresModIds=[2400],translationFileIds=[],
           url=f'https://www.nexusmods.com/stardewvalley/mods/{mid}?tab=files&file_id={fid}')
    e['key']=blob_key(e)
    return e

def merge(*sources):
    result={}
    for rows in sources:
        if not isinstance(rows,list):raise Problem('新增模组清单格式错误。')
        for raw in rows:
            e=check_entry(raw)
            k=e['modId']
            if k in result and result[k]!=e:
                raise Problem(f'模组 {k} 已有不同的归档记录，请用模组更新管理版本。')
            result[k]=e
    return list(result.values())

def _catalog_path(home,storage):
    if not storage.s3:return safe_path(Path(storage.folder),CUSTOM)
    scope=hashlib.sha256((storage.endpoint.rstrip('/')+'/'+storage.bucket).encode()).hexdigest()
    return safe_path(home,'cache/catalog/'+scope+'.json')

def extra_rows(home,storage):
    """Only metadata belonging to this repository can supply new installations."""
    path=_catalog_path(home,storage)
    if path.is_file():return merge(read(path))
    legacy=home/'added-mods.json'
    if storage.s3 and not path.parent.exists() and legacy.is_file() and Storage.load(home)==storage:
        return merge(read(legacy))
    return []

def _remember(home,storage,rows):
    if storage.s3:write(_catalog_path(home,storage),rows)
    # A lookup for old profile manifests only. Never publish or list this union.
    if rows:
        legacy=home/'added-mods.json'
        entries={e['modId']:e for e in (read(legacy) if legacy.exists() else [])}
        entries.update({e['modId']:e for e in rows})
        write(legacy,list(entries.values()))

def catalog_library(m,rows):
    """Retain installed metadata for offline launch, separately from available stock."""
    from manager import Library,is_link,REVISION
    lib=Library(rows)
    legacy=m.home/'added-mods.json'
    known={str(e['modId']):e for e in read(legacy)} if legacy.exists() else {}
    if not m.folder.is_dir() or m.folder.resolve()!=m.folder:return lib
    retained={}
    for directory in m.folder.iterdir():
        if not directory.is_dir() or is_link(directory):continue
        try:
            state=directory/'state.json'
            if not state.is_file() or is_link(state):continue
            rev=read(state)['current']
            if not REVISION.fullmatch(rev):continue
            path=directory/'releases'/rev/'profile.json'
            if path.resolve()!=path:continue
            saved=read(path)
            for k in saved['packages']:
                if k in lib.items or k in retained:continue
                e=saved.get('customCatalog',{}).get(k) or known.get(k)
                if not e or str(e.get('modId'))!=k:continue
                if k not in saved.get('overrides',{}) and e['sha256']!=saved.get('hashes',{}).get(k):continue
                candidate=Library([*rows,*retained.values(),check_entry(e)])
                lib=candidate
                retained[k]=e
        except (ValueError,KeyError,TypeError,AttributeError,Problem,OSError):continue
    for k in retained:
        lib.items[k]['unavailable']=True
        lib.info[k][0]+='（当前仓库缺包）'
    return lib

def extend(lib,entries):
    used={r['modId'] for r in lib.rows}
    files={e.get('fileId') for e in lib.rows}
    ids={}
    for e in lib.rows:
        if e['group'] not in ('optional','zh-CN','loader'):
            for c in e.get('components',[]):ids[c['uniqueId'].casefold()]=e['modId']
    for e in entries:
        mid=e['modId']
        if mid in used or (e['fileId'] and e['fileId'] in files):raise Problem(f'Nexus 编号或文件已收录 {mid}')
        used.add(mid)
        files.add(e['fileId'])
        for c in e['components']:
            uid=c['uniqueId'].casefold()
            if uid in ids:raise Problem('组件已由其他模组提供 '+uid)
            ids[uid]=mid
    for e in entries:
        missing=[]
        for uid in e['requiredIds']:
            dep=ids.get(uid.casefold())
            if dep is None:missing.append(uid)
            elif dep!=e['modId'] and dep not in e['requiresModIds']:e['requiresModIds'].append(dep)
        e['missing']=missing
        lib.info[token(e)]=[e['name'],e['name'],e['description'],'按原作者说明配置。未人工验证玩法与汉化。']
        if e['fileId'] is None:e['url']=e['url'].split('&file_id=',1)[0]
        lib.rows.append(e)

def read_remote_json(cache,key,missing):
    from minio.error import S3Error
    s=cache.storage
    try:
        response=cache.connect().get_object(s.bucket,PREFIX+key)
        try:
            data=response.read(LIMIT+1)
            if len(data)>LIMIT:raise InvalidCatalog('远端仓库清单过大。')
            etag=response.headers.get('ETag')
            if not etag:raise InvalidCatalog('远端没有返回清单版本标记。')
            try:return json.loads(data),etag
            except (ValueError,RecursionError):raise InvalidCatalog('远端清单损坏，请检查 '+key) from None
        finally:
            response.close()
            response.release_conn()
    except S3Error as exc:
        if exc.code in ('NoSuchKey','NoSuchObject'):return missing,None
        raise Problem('读取 S3 清单失败 '+exc.code) from None
    except Problem:raise
    except Exception as exc:raise Problem('无法读取 S3 清单 '+type(exc).__name__) from None

def read_remote(cache):
    rows,etag=read_remote_json(cache,CUSTOM,[])
    return merge(rows),etag

def as_json(rows):
    data=json.dumps(merge(rows),ensure_ascii=False).encode('utf8')
    if len(data)>LIMIT:raise Problem('新增模组清单过大。')
    return data

def publish_index(cache,entries):
    if not entries:return
    s=cache.storage
    if not s.s3:
        dst=safe_path(Path(s.folder),CUSTOM)
        with locked(Path(s.folder)):
            rows=merge(read(dst) if dst.is_file() else [],entries)
            as_json(rows)
            write(dst,rows)
        return
    publish_remote(cache,CUSTOM,[],lambda current:merge(current,entries))

def publish_remote(cache,key,missing,combine):
    """Merge on the latest revision, retrying a concurrent conditional PUT."""
    from minio.error import S3Error
    for _ in range(3):
        current,etag=read_remote_json(cache,key,missing)
        new=combine(current)
        if new==current:return current
        data=json.dumps(new,ensure_ascii=False).encode('utf8')
        if len(data)>LIMIT:raise Problem('仓库清单过大。')
        headers={'Content-Type':'application/json'}
        headers.update({'If-Match':etag} if etag else {'If-None-Match':'*'})
        try:
            # Minio.put_object metadata creates x-amz-meta-* instead of HTTP preconditions.
            cache.connect()._put_object(cache.storage.bucket,PREFIX+key,data,headers)
            check,_=read_remote_json(cache,key,missing)
            if combine(check)!=check:continue
            return check
        except S3Error as exc:
            if exc.code not in ('PreconditionFailed','ConditionalRequestConflict'):raise Problem('S3 清单写入失败 '+exc.code) from None
        except Problem:raise
        except Exception as exc:raise Problem('S3 清单写入失败 '+type(exc).__name__) from None
    raise Problem('其他客户端正在更新仓库，请重试。')

def put_archive(cache,e,path):
    """Only content-addressed objects may be written, never overwrite curated keys."""
    s=cache.storage
    key=blob_key(e)
    if not cache.valid(path,e):raise Problem('归档校验失败 '+e['name'])
    if not s.s3:
        if e['key']!=key and e['key'].startswith('archives/'):
            if cache.valid(safe_path(Path(s.folder),e['key']),e):return False
        dest=safe_path(Path(s.folder),key)
        if cache.valid(dest,e):return False
        dest.parent.mkdir(parents=True,exist_ok=True)
        tmp=dest.with_name(uuid.uuid4().hex+'.part')
        try:
            shutil.copyfile(path,tmp)
            if not cache.valid(tmp,e):raise Problem('复制校验失败。')
            os.replace(tmp,dest)
        finally:tmp.unlink(missing_ok=True)
    else:
        from minio.error import S3Error
        try:
            client=cache.connect()
            # Legacy archives use their original names. Verify them before creating
            # a second copy at a content address, even if old metadata lacks SHA-256.
            keys=[key]
            if e['key']!=key and e['key'].startswith('archives/'):keys.insert(0,e['key'])
            for candidate in keys:
                try:obj=client.stat_object(s.bucket,PREFIX+candidate)
                except S3Error as exc:
                    if exc.code not in ('NoSuchKey','NoSuchObject','NotFound'):raise
                    continue
                if obj.size==e['bytes']:
                    if obj.metadata.get('x-amz-meta-sha256')==e['sha256']:return False
                    with tempfile.TemporaryDirectory() as d:
                        existing=Path(d)/'archive'
                        cache.download(candidate,existing,e['bytes'])
                        if cache.valid(existing,e):return False
                raise Problem('同名 S3 对象校验失败，已停止覆盖。')
            client.fput_object(s.bucket,PREFIX+key,str(path),metadata={'sha256':e['sha256']})
            if client.stat_object(s.bucket,PREFIX+key).size!=e['bytes']:raise Problem('S3 对象大小不符。')
        except Problem:raise
        except Exception as exc:raise Problem('S3 归档失败，请检查写权限。'+type(exc).__name__) from None
    return True

def check_storage(m):
    if Storage.load(m.home)!=m.cache.storage:raise Problem('仓库设置已变化，请重新打开管理器。')

def commit_catalog(m,extras,publish=True,*,replace=False):
    check_storage(m)
    rows=merge(extras) if replace else merge(extra_rows(m.home,m.cache.storage),extras)
    lib=catalog_library(m,rows)
    if publish:publish_index(m.cache,extras)
    _remember(m.home,m.cache.storage,rows)
    m.lib=lib
    return lib

def refresh(m):
    from versions import load_history
    with locked(m.home):
        check_storage(m)
        load_history(m.cache,refresh=True)
        rows=read_remote(m.cache)[0] if m.cache.storage.s3 else extra_rows(m.home,m.cache.storage)
        return commit_catalog(m,rows,False,replace=True)

def configure(m,storage):
    storage.validate()
    with locked(m.home):
        check_storage(m)
        if not storage.s3:
            path=Path(storage.folder)
            if path.resolve()!=path or any(path.is_relative_to(x) or x.is_relative_to(path) for x in
                (m.folder,m.cache.folder,m.saves.root,m.saves.links,m.saves.backups,m.game,m.home/'exports') if x is not None):
                raise Problem('请为仓库选择独立的普通目录。')
            path.mkdir(parents=True,exist_ok=True)
        old=m.cache.storage
        if old.s3:_remember(m.home,old,extra_rows(m.home,old))
        rows=extra_rows(m.home,storage)
        lib=catalog_library(m,rows)
        _remember(m.home,storage,rows)
        write(m.home/'repository.json',asdict(storage))
        m.cache.storage=storage
        m.cache.remote=None
        m.lib=lib

