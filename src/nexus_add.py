"""Resolve Nexus links only for Stardew Valley. Authorizations never enter the catalog."""
from pathlib import Path
import re,shutil,tempfile,time
from urllib.parse import urlsplit,parse_qs
from manager import Problem,Library,locked,digest,unpack,token,relative,is_link
from compatibility import components
from repository import check_entry,check_storage,read_remote,extra_rows,merge,commit_catalog,put_archive
from update_sources import request,fetch_upstream,NEXUS,MAX_PACKAGE

def parse_link(value):
    value=value.strip()
    if re.fullmatch('[1-9][0-9]{0,8}',value):return int(value),None,{}
    try:
        u=urlsplit(value)
        q=parse_qs(u.query)
        if u.scheme=='https' and u.netloc.lower() in ('nexusmods.com','www.nexusmods.com'):
            match=re.fullmatch(r'/(?:games/)?stardewvalley/mods/([1-9]\d{0,8})/?',u.path,re.I)
            if match:
                fid=q.get('file_id',[''])[0]
                if fid and not re.fullmatch('[1-9][0-9]{0,9}',fid):raise ValueError()
                return int(match[1]),int(fid) if fid else None,{}
        if u.scheme=='nxm' and u.netloc.lower()=='stardewvalley':
            match=re.fullmatch(r'/mods/([1-9]\d{0,8})/files/([1-9]\d{0,9})/?',u.path)
            if match:
                auth={}
                if 'key' in q or 'expires' in q:
                    auth={'key':q['key'][0],'expires':int(q['expires'][0])}
                    if auth['expires']<=time.time():raise Problem('授权已过期，请从原站重新获取。')
                return int(match[1]),int(match[2]),auth
    except (ValueError,KeyError,IndexError):pass
    raise Problem('请输入星露谷 Nexus 模组 ID、官网地址或有效的 NXM 链接。')

def webpage(mid,fid=None):
    return f'https://www.nexusmods.com/stardewvalley/mods/{mid}?tab=files'+(f'&file_id={fid}' if fid else '')

def existing(lib,mid,fid):
    if fid:
        e=lib.by_file.get(fid)
        if e and e['modId']!=mid:raise Problem('这个文件编号不属于指定的模组。')
        if e:return e
    same=[e for e in lib.rows if e['modId']==mid]
    if not same:return
    if not fid and len(same)==1:return same[0]
    if not fid and str(mid) in lib.items:return lib.items[str(mid)]
    if not fid:raise Problem('该项目有多个已收录文件，请使用带 file_id 的原站地址。')
    raise Problem('此模组已收录。新版请使用「模组更新」，不会覆盖现有版本。')

def metadata(mid,listing):
    return request(f'{NEXUS}{mid}{listing}.json',('api.nexusmods.com',),key=True)

def discover(m,value):
    mid,fid,_=parse_link(value)
    s=m.cache.storage
    # Consult a shared index before requesting a fresh download.
    base=m.lib
    if s.s3 and str(mid) not in base.items:
        base=Library(merge(extra_rows(m.home,s),read_remote(m.cache)[0]))
    e=existing(base,mid,fid)
    if e:
        if e['group']=='loader':raise Problem('SMAPI 请直接安装到游戏目录。')
        return [e]
    main=metadata(mid,'')
    rows=metadata(mid,'/files')['files']
    out=[]
    for f in rows:
        if fid and f['file_id']!=fid:continue
        if not fid and f.get('category_name') not in ('MAIN','OPTIONAL'):continue
        if f.get('category_name') in ('DELETED','ARCHIVED'):continue
        if Path(f['file_name']).suffix.lower() not in ('.zip','.7z','.rar'):continue
        if not 0<int(f.get('size_in_bytes') or 0)<=MAX_PACKAGE:continue
        out.append(dict(modId=mid,fileId=f['file_id'],name=main['name'],variant=f['name'],
            version=f.get('version') or main.get('version') or '未知',fileName=f['file_name'],
            bytes=int(f['size_in_bytes']),description=(main.get('summary') or '')[:1000],
            order=(not f.get('is_primary'),f.get('category_name')!='MAIN',-int(f['file_id']))))
    if not out:raise Problem('没有找到可下载的 ZIP、RAR 或 7z 文件，请核对原站文件编号。')
    return sorted(out,key=lambda x:x['order'])

def offline_entry(value,path):
    """A manually saved file can also be imported without configuring an API key."""
    mid,fid,_=parse_link(value)
    return dict(modId=mid,fileId=fid,fileName=path.name,bytes=path.stat().st_size,manual=True)

def scan_package(record,src,folder):
    if not 0<src.stat().st_size<=MAX_PACKAGE or src.stat().st_size!=record['bytes']:
        raise Problem('大小与原站记录不符，请选择指定版本的压缩包。')
    unpack(src,folder)
    mods=components(folder)
    if not mods:raise Problem('未找到 SMAPI manifest.json。纯汉化、贴图或安装器不能作为独立模组加入。')
    required=set()
    rows=[]
    for entry in mods.values():
        rows.append({'uniqueId':entry['uniqueid'],'version':str(entry.get('version') or '')})
        deps=list(entry.get('dependencies') or [])
        if entry.get('contentpackfor'):deps.append(entry['contentpackfor'])
        for d in deps:
            dep={k.lower():v for k,v in d.items()}
            if dep.get('isrequired',True):required.add(dep['uniqueid'])
    primary=next(iter(mods.values()))
    if len(mods)==1:
        keys=[str(x).lower().split('@',1)[0] for x in primary.get('updatekeys') or []]
        ids={int(x[6:]) for x in keys if re.fullmatch('nexus:[0-9]+',x)}
        if ids and record['modId'] not in ids:raise Problem('清单中的 Nexus 编号和输入不一致。')
    if not record.get('fileId'):
        expected='nexus:'+str(record['modId'])
        identified=any(str(k).casefold().split('@')[0]==expected for mf in mods.values()
                       for k in mf.get('updatekeys') or [])
        if not identified and '-'+str(record['modId'])+'-' not in record['fileName']:
            raise Problem('无法从清单或原包文件名核对模组编号。请提供含 file_id 的原站链接。')
    embedded=any(p.name.lower()=='zh.json' or 'zh' in [x.lower() for x in p.relative_to(folder).parts]
                 for p in folder.rglob('*.json'))
    return check_entry(dict(record,name=record.get('name') or primary.get('name'),
                   version=record.get('version') or primary.get('version'),components=rows,
                   requiredIds=sorted(required),sha256=digest(src),zhStatus='embedded' if embedded else 'unknown'))

def ingest(m,value,choice,manual=None):
    """Add to the selected repository, without editing the running Profile."""
    mid,fid,auth=parse_link(value)
    if choice.get('modId')!=mid or (fid and fid!=choice.get('fileId')):
        raise Problem('输入已变化，请重新解析。')
    fid=choice['fileId']
    if len(relative(choice['fileName']).parts)!=1:raise Problem('文件信息无效。')
    with locked(m.home),tempfile.TemporaryDirectory() as tmp:
        check_storage(m)
        storage=m.cache.storage
        rows=extra_rows(m.home,storage)
        shared=read_remote(m.cache)[0] if storage.s3 else []
        rows=merge(rows,shared)
        lib=Library(rows)
        old=existing(lib,mid,fid)
        if old and old['group']=='loader':raise Problem('请在游戏目录安装 SMAPI。')
        source=None
        origin=None
        if old:
            choice=old
            m.log('正在核对已有归档…')
            try:source,origin=m.cache.obtain(old,offline=not storage.s3,scratch=tmp)
            except Problem:pass
        if source is None:
            source=Path(tmp)/'package.bin'
            if manual:
                p=Path(manual)
                if (not p.is_file() or is_link(p) or p.stat().st_size!=choice['bytes']
                        or p.stat().st_size>MAX_PACKAGE or p.suffix.lower()!=Path(choice['fileName']).suffix.lower()):
                    raise Problem('请选择与当前编号、大小及格式匹配的官方压缩包。')
                shutil.copyfile(p,source)
            else:
                if not fid:raise Problem('未记录原文件编号，请从原站选择已下载的文件。')
                m.log('正在通过 Nexus 获取原包…')
                fetch_upstream(dict(choice,updateSource='Nexus',updateFileId=fid),source,auth)
        if old:
            if not m.cache.valid(source,old):raise Problem('SHA-256 与已收录的版本不符。')
            entry=old
        else:
            m.log('正在检查 SMAPI 组件和依赖…')
            entry=scan_package(choice,source,Path(tmp)/'unpacked')
            lib=Library(merge(rows,[entry]))
            entry=lib.items[str(mid)]
            if not entry['missing']:
                for zh in (True,False):lib.plan([str(mid)],zh)
        extras=[entry] if entry.get('custom') else []
        m.log('正在写入'+storage.label+'…')
        # A pre-existing curated S3 object needs no additional object or write permission.
        if origin!=storage.label:put_archive(m.cache,entry,source)
        if extras:publish=not any(e['modId']==mid for e in shared)
        else:publish=False
        if publish:
            from repository import publish_index
            publish_index(m.cache,extras)
        commit_catalog(m,merge(shared,extras),False)
        key=token(entry)
        if entry['group']=='zh-CN':key=token(lib.by_file[entry['targetFileId']])
        return key

