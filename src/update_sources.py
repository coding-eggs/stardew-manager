"""Read-only index discovery and retrieval of a selected archive. No cloud uploads."""
import json
import http.client
import os
from pathlib import Path
import re
import tempfile
import weakref
import threading
import urllib.error
import urllib.parse
import urllib.request

from app_version import VERSION
from compatibility import version
from versions import latest,load_history
from manager import Problem, digest, read, relative

MAX_INDEX=12*1024**2
MAX_PACKAGE=3*1024**3
NEXUS='https://api.nexusmods.com/v1/games/stardewvalley/mods/'
VALIDATE='https://api.nexusmods.com/v1/users/validate.json'


class RateLimited(Problem):
    pass


class PermissionDenied(Problem):
    pass


def api_key():
    key=os.getenv('NEXUS_API_KEY','').strip()
    if not key:
        try:
            path=Path(os.getenv('SDV_CREDENTIALS',Path.home()/'Desktop'/'Nexus'))
            key=next(s.strip() for s in path.read_text(encoding='utf-8-sig').splitlines() if s.strip())
        except (StopIteration,OSError,ValueError):pass
    if not key:raise Problem('未配置 Nexus 密钥')
    return key


def allowed(url,domains):
    parsed=urllib.parse.urlparse(url)
    host=parsed.hostname or ''
    if (parsed.scheme!='https' or parsed.username or parsed.port not in (443,None)
            or not any(host==d or host.endswith('.'+d) for d in domains)):
        raise Problem('下载地址不在来源站点内')


class Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self,domains):
        self.domains=domains

    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if req.has_header('Apikey'):raise Problem('Nexus API 重定向已停止')
        allowed(newurl,self.domains)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


_sessions=threading.local()


def _metadata(url,headers,limit):
    # Reuse the TLS connection across all files for this service. Never follow
    # redirects with authorization headers or include signed URLs in logs.
    import urllib3
    if not hasattr(_sessions,'pool'):
        proxy=urllib.request.getproxies().get('https')
        options=dict(timeout=urllib3.Timeout(connect=6,read=16),retries=False,cert_reqs='CERT_REQUIRED')
        _sessions.pool=urllib3.ProxyManager(proxy,**options) if proxy else urllib3.PoolManager(**options)
    try:
        r=_sessions.pool.request('GET',url,headers=headers,redirect=False,preload_content=False)
        try:
            if r.status!=200:
                raise urllib.error.HTTPError(url,r.status,'HTTP',{},None)
            raw=r.read(limit+1)
            if len(raw)>limit:raise Problem('更新索引过大')
            return json.loads(raw)
        finally:
            if not r.isclosed():r.close()
            r.release_conn()
    except urllib3.exceptions.HTTPError as exc:
        raise Problem('连接异常 '+type(exc).__name__) from None


def request(url,domains,*,key=False,out=None,limit=MAX_INDEX):
    allowed(url,domains)
    # Nexus mirrors may return a raw space or Unicode in the archive name.
    # Preserve the CDN's signed query and already escaped path segments.
    u=urllib.parse.urlsplit(url)
    url=u._replace(path=urllib.parse.quote(u.path,safe="/%:@!$&'()*+,;=-._~")).geturl()
    headers={'User-Agent':f'FarmMods/{VERSION}','Accept':'application/json' if out is None else 'application/octet-stream'}
    if key:
        if not url.startswith(NEXUS) and url!=VALIDATE:raise Problem('Nexus 地址无效')
        headers.update({'apikey':api_key() if key is True else key,'application-name':'FarmMods','application-version':VERSION})
    req=urllib.request.Request(url,headers=headers)
    try:
        if out is None:return _metadata(url,headers,limit)
        with urllib.request.build_opener(Redirect(domains)).open(req,timeout=60) as r:
            with out.open('xb') as f:
                for chunk in iter(lambda:r.read(1024**2),b''):
                    if f.tell()+len(chunk)>limit:raise Problem('更新包大小超限')
                    f.write(chunk)
    except urllib.error.HTTPError as exc:
        if exc.code==429:raise RateLimited('达到接口限额，稍后重试') from None
        if exc.code in (401,403):
            raise PermissionDenied('账号或密钥无下载权限，请检查授权或从原站下载后入库' if 'download_link' in url else '接口拒绝访问，请检查密钥或限额') from None
        raise Problem(f'服务器返回 HTTP {exc.code}') from None
    except (OSError,ValueError,http.client.HTTPException) as exc:
        raise Problem('网络或响应异常 '+type(exc).__name__) from None


def github_repo(e):
    parsed=urllib.parse.urlparse(e['url'])
    parts=parsed.path.split('/')
    if parsed.hostname!='github.com' or len(parts)<5 or parts[3]!='releases':
        raise Problem('未识别的 GitHub 项目')
    return '/'.join(parts[1:3])


def fetch_upstream(e,tmp,authorization=None,*,credential=True):
    if e['updateSource']=='GitHub':
        url=e['asset']
        if not url.startswith('https://github.com/'+github_repo(e)+'/releases/download/'):
            raise Problem('GitHub 资源不属于原项目')
        domains=('github.com','githubusercontent.com')
    else:
        endpoint=f"{NEXUS}{int(e['modId'])}/files/{int(e['updateFileId'])}/download_link.json"
        if authorization:
            endpoint+='?'+urllib.parse.urlencode(authorization)
        mirrors=request(endpoint,('api.nexusmods.com',),key=credential)
        if not isinstance(mirrors,list) or not mirrors:raise Problem('Nexus 没有可用下载地址')
        url=mirrors[0]['URI']
        domains=('nexusmods.com','nexus-cdn.com')
    request(url,domains,out=tmp,limit=e['bytes'])
    if tmp.stat().st_size!=e['bytes']:raise Problem('更新包未完整下载')


def _newer(old,new):
    a,b=version(old),version(new)
    return a is not None and b is not None and b>a


def _pin(source,ver,filename,size,file_id,sha=None,key=None,asset=None):
    size=int(size)
    if not 0<size<=MAX_PACKAGE or not isinstance(filename,str) or len(relative(filename).parts)!=1:
        raise Problem('文件名或大小异常')
    if Path(filename).suffix.lower() not in ('.zip','.7z','.rar'):raise Problem('更新包格式不受支持')
    if sha and not re.fullmatch('[0-9a-f]{64}',sha):raise Problem('更新包校验码无效')
    result=dict(version=str(ver),fileName=filename,bytes=size,updateSource=source,updateFileId=file_id,
                key=key or 'updates/'+filename,sha256=sha)
    if asset:result['asset']=asset
    return result


def s3_candidate(e,rows):
    candidates=[]
    for row in rows:
        if row.get('modId')!=e['modId'] or row.get('group')!=e['group']:continue
        if e['group'] in ('optional','zh-CN') and (row.get('target')!=e.get('target') or row.get('name')!=e['name']):continue
        # Ignore a relabelled copy before choosing the highest genuine upgrade.
        if row.get('sha256') and row['sha256']==e.get('sha256'):continue
        if _newer(e['version'],row.get('version')):candidates.append(row)
    if not candidates:return
    top=max(candidates,key=lambda x:version(x['version']))
    if sum(version(r['version'])==version(top['version']) for r in candidates)!=1:
        raise Problem('S3 同版本存在多个包')
    if not top['key'].startswith('archives/') or not top.get('sha256'):raise Problem('S3 索引条目不完整')
    relative(top['key'])
    pin=_pin('S3',top['version'],top['fileName'],top['bytes'],top.get('fileId'),top['sha256'],top['key'])
    pin['updateRequires']=top.get('requiresModIds',[])
    if e['group'] in ('optional','zh-CN') and top.get('targetFileId'):
        pin['updateTarget']=top['targetFileId']
    return pin


def nexus_candidate(e,data):
    old=e.get('updateFileId',e.get('fileId'))
    if not old and not e.get('custom'):return
    successors={old}
    edges=data.get('file_updates') or []
    while True:
        more={u['new_file_id'] for u in edges if u['old_file_id'] in successors}-successors
        if not more:break
        successors.update(more)
    files=[f for f in data['files'] if f.get('category_name') in ('MAIN','OPTIONAL','UPDATE')
           and f.get('file_id')!=old and _newer(e['version'],f.get('version'))
           and not re.search(r'\b(android|mobile|legacy|beta|alpha|unofficial|experimental)\b',f.get('name',''),re.I)]
    matched=[f for f in files if f['file_id'] in successors]
    if not matched:
        matched=[f for f in files if f.get('name','').casefold()==e['name'].casefold()]
    if not matched and e['group'] not in ('optional','zh-CN'):
        matched=[f for f in files if f['category_name']=='MAIN' and f.get('is_primary')]
    if len(matched)>1:raise Problem('存在多个新文件，需在原站核对版本分支')
    if not matched:return
    f=matched[0]
    return _pin('Nexus',f['version'],f['file_name'],f['size_in_bytes'],int(f['file_id']))


def github_candidate(e,data):
    tag=data['tag_name']
    if data.get('prerelease') or data.get('draft') or not _newer(e['version'],tag):return
    assets=[a for a in data['assets'] if a['name'].lower().endswith('.zip')]
    if len(assets)!=1:raise Problem('GitHub 新版需手动选择压缩包')
    a=assets[0]
    sha=(a.get('digest') or '').removeprefix('sha256:') or None
    if sha and sha==e.get('sha256'):return
    return _pin('GitHub',tag,a['name'],a['size'],a['id'],sha,asset=a['browser_download_url'])


class PreparedArchive:
    """The last review using this package owns the lifetime of its download."""
    def __init__(self):
        workspace=tempfile.TemporaryDirectory(prefix='farmmods-pending-')
        self.folder=Path(workspace.name)
        weakref.finalize(self,workspace.cleanup)


class Sources:
    def __init__(self,cache,online):
        self.cache=cache
        self.online=online
        self.errors=[]
        self.data={}
        self.prepared=weakref.WeakValueDictionary()
        self.disabled=set()
        self.s3=[]
        self.history=None
        try:self.history=load_history(cache,refresh=True)
        except Problem as exc:self.errors.append(cache.storage.label+' · '+str(exc))
        try:
            with tempfile.TemporaryDirectory() as temp:
                dest=Path(temp)/'index.json'
                cache.download('index.json',dest,MAX_INDEX)
                entries=read(dest)
                if not isinstance(entries,list) or not all(isinstance(x,dict) for x in entries):
                    raise Problem('索引格式错误')
                self.s3=entries
        except (Problem,OSError,ValueError) as exc:self.errors.append(cache.storage.label+' · '+str(exc))

    def candidate(self,e):
        local=s3_candidate(e,self.s3)
        approved=latest(self.history,e) if self.history else None
        if approved and approved['sha256']!=e['sha256'] and (not local or version(approved['version'])>=version(local['version'])):
            local=approved
        if not self.online or e['source']=='local':return local
        github=e['source']=='github'
        service='GitHub' if github else 'Nexus'
        if service in self.disabled:return local
        url=('https://api.github.com/repos/'+github_repo(e)+'/releases/latest' if github else
             f"{NEXUS}{int(e['modId'])}/files.json")
        try:
            if url not in self.data:
                self.data[url]=request(url,('api.github.com' if github else 'api.nexusmods.com',),key=not github)
            candidate=(github_candidate if github else nexus_candidate)(e,self.data[url])
        except Problem as exc:
            if url not in self.data:
                self.errors.append(service+' · '+str(exc))
                if '404' not in str(exc):self.disabled.add(service)
                return local
            if local:return local
            raise
        # Prefer a published upgrade even when the public channel is further ahead.
        return local or candidate

    def obtain(self,e,pin):
        identity=(pin['updateSource'],e['modId'],pin['updateFileId'],pin['sha256'],pin['bytes'],pin['fileName'])
        prepared=self.prepared.get(identity)
        if prepared is not None:
            pin['sha256']=prepared.sha256
            if not self.cache.valid(prepared.path,pin):raise Problem('更新临时包校验失败，请重新检查。')
            return prepared
        prepared=PreparedArchive()
        record={**e,**pin}
        if pin['sha256']:
            prepared.path,_=self.cache.obtain(record,scratch=prepared.folder,allow_upstream=True)
        else:
            # Official files without a published digest are hashed after the HTTPS download.
            prepared.path=prepared.folder/pin['fileName']
            fetch_upstream(record,prepared.path)
            pin['sha256']=digest(prepared.path)
        prepared.sha256=pin['sha256']
        self.prepared[identity]=prepared
        return prepared
