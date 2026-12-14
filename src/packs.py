"""Portable bundles. Never export a directory tree or extract paths supplied by a ZIP."""
import json,os,shutil,tempfile,zipfile,re
from contextlib import nullcontext
from pathlib import Path
from compatibility import version
from manager import Library,Problem,PIN,token,locked,safe_name,write
from repository import (check_storage,commit_catalog,put_archive,merge,blob_key,extra_rows,
                        publish_remote,read_remote,safe_path,LIMIT)
import versions

FORMAT='farmmods/1'
MAX_TOTAL=24*1024**3

def _manifest(z):
    names=z.namelist()
    if (len(names)>10000 or len(names)!=len(set(names)) or 'manifest.json' not in names
            or z.getinfo('manifest.json').file_size>LIMIT):raise Problem('资源包索引异常。')
    info=json.loads(z.read('manifest.json'))
    if not isinstance(info,dict) or info.get('format')!=FORMAT or info.get('catalog')!=PIN:
        raise Problem('资源包版本或内置清单不匹配。')
    files=info.get('files')
    if (not isinstance(files,dict) or not files or
        not all(isinstance(s,str) and re.fullmatch('[a-f0-9]{64}',s) for s in files.values())):
        raise Problem('无效的文件校验清单。')
    omitted=info.get('reuse')
    if not isinstance(omitted,list) or not set(omitted)<=set(files.values()):raise Problem('增量清单异常。')
    expected={'manifest.json'}|{'files/'+sha for sha in set(files.values())-set(omitted)}
    if set(names)!=expected:raise Problem('资源包缺失文件或包含额外文件。')
    if sum(e.file_size for e in z.infolist())>MAX_TOTAL:raise Problem('资源包体积超限。')
    return info

def inspect_pack(path):
    try:
        with zipfile.ZipFile(path) as z:return _manifest(z)
    except (ValueError,TypeError,KeyError,zipfile.BadZipFile,RuntimeError) as ex:
        raise Problem('无法读取资源包。') from ex

def _portable(pin):
    return dict(versions.archive_pin(pin),key=blob_key(pin))

def _history_rows(bases,history,*,portable=False):
    rows=[]
    for k,record in versions._validate(history)['packages'].items():
        e=bases.get(k)
        if not e or e['sha256']!=record['base'] or not version(e['version']):
            raise Problem('版本历史与模组原始清单不匹配 '+k)
        for pin in record['versions']:
            if version(pin['version'])<=version(e['version']):
                raise Problem('版本历史早于或等于原始版本 '+k)
            if portable and pin['key']!=blob_key(pin):
                raise Problem('资源包不能指定外部归档地址。')
            rows.append({**e,**pin})
    return rows

def _warehouse(m,refresh):
    bases={token(e):e for e in m.lib.rows if not e.get('unavailable')}
    if refresh:
        # A second client can add modules while this window is open.
        # Use the repository's index, not another store's retained rows.
        storage=m.cache.storage
        extras=read_remote(m.cache)[0] if storage.s3 else extra_rows(m.home,storage)
        bases={k:e for k,e in bases.items() if not e.get('custom')}
        if extras:
            bases.update({token(e):e for e in Library(extras).rows if e.get('custom')})
    history=versions.load_history(m.cache,refresh=refresh)
    if not refresh:
        history=dict(format=1,packages={k:r for k,r in history['packages'].items() if k in bases})
    return bases,history

def _selection(m,mode,name,*,refresh):
    if mode=='all':
        bases,history=_warehouse(m,refresh)
        updates=_history_rows(bases,history)
        records={}
        omitted=set()
        for k,r in history['packages'].items():
            record=dict(base=r['base'],versions=[_portable(p) for p in r['versions']])
            if 'defaultSha256' in r:record['defaultSha256']=r['defaultSha256']
            if (refresh and record.get('defaultSha256')!=record['base']
                    and not _has_base(m.cache,bases[k],include_seed=True)):
                # A recipe-only import can legitimately lack the original.
                # The destination still needs its catalog entry as the anchor.
                omitted.add(k)
                m.log('未找到初始归档，将导出可用的已确认版本。'+bases[k]['name'])
            records[k]=record
        rows=[e for k,e in bases.items() if k not in omitted]+updates
        return rows,None,dict(format=1,packages=records),list(bases.values())
    if mode=='profile':
        current=m.current(name)
        plan=m.lib.plan(current['roots'],current['chinese']).pinned(current.get('overrides'))
        if not plan.matches(current):raise Problem('请先应用已变化的前置规则。')
    elif mode=='preset':plan=m.install_plan(m.lib.preset_plan(name),refresh=refresh)
    else:raise Problem('未知导出范围。')
    if not plan.files:raise Problem('当前配置没有模组。')
    # Use content addresses only. No private paths or temporary download URLs.
    pins={key:_portable(pin) for key,pin in plan.overrides.items()}
    return plan.files,dict(roots=plan.roots,chinese=plan.chinese,overrides=pins),None,m.lib.rows

def contents(m,mode,name=None):
    """Estimate from the local snapshot. Only the export worker refreshes S3."""
    rows,recipe,_,_=_selection(m,mode,name,refresh=False)
    return list({e['sha256']:e for e in rows}.values()),recipe

def _files(rows,full):
    # Keep farmmods/1 base and recipe keys. Additional full-library payloads
    # participate in the same digest, delta and ZIP membership checks.
    files={}
    for e in rows:
        k=token(e)
        if full and e.get('updateSource'):k='history:'+k+':'+e['sha256']
        files[k]=e['sha256']
    return files

def export_pack(m,path,mode='all',name=None,base=None):
    path=Path(path)
    if path.suffix.lower()!='.fmpack' or (base and Path(base).resolve()==path.resolve()):
        raise Problem('请选择新的 .fmpack 文件名，不能覆盖增量基包。')
    with locked(m.home):
        check_storage(m)
        rows,recipe,history,catalog=_selection(m,mode,name,refresh=True)
        ids={token(e) for e in rows}
        extras=[e for e in catalog if e.get('custom') and token(e) in ids]
        files=_files(rows,recipe is None)
        skip=set(inspect_pack(base)['files'].values())&set(files.values()) if base else set()
        data=dict(format=FORMAT,catalog=PIN,mode=mode,files=files,recipe=recipe,custom=merge(extras),reuse=sorted(skip))
        if history and history['packages']:data['history']=history
        unique={e['sha256']:e for e in rows if e['sha256'] not in skip}
        if sum(e['bytes'] for e in unique.values())>MAX_TOTAL-LIMIT:raise Problem('请分批导出。')
        path.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as d:
            tmp=Path(d)/'out.fmpack'
            with zipfile.ZipFile(tmp,'x',compression=zipfile.ZIP_STORED) as z:
                z.writestr('manifest.json',json.dumps(data,ensure_ascii=False).encode())
                for i,(sha,e) in enumerate(unique.items(),1):
                    m.log(f'导出 {i}/{len(unique)}  '+e['name'])
                    try:
                        with m.cache.archive(e) as (source,_):
                            if source.stat().st_size!=e['bytes']:raise Problem('文件大小已变化。')
                            with source.open('rb') as src,z.open('files/'+sha,'w',force_zip64=True) as out:
                                shutil.copyfileobj(src,out,1024**2)
                    except Problem as exc:
                        raise Problem(f'无法导出 {e["name"]} {e["version"]}，请检查仓库归档。{exc}') from exc
            with zipfile.ZipFile(tmp) as z:
                _manifest(z)
                if z.testzip():raise Problem('导出校验失败。')
            os.replace(tmp,path)
        return len(unique)

def _resolve(m,info):
    extras=merge(info['custom'])
    current=extra_rows(m.home,m.cache.storage)
    if extras and m.cache.storage.s3:
        merge(read_remote(m.cache)[0],extras)  # detect remote conflicts before uploading files
    lib=Library(merge(current,extras))
    bases={token(e):e for e in lib.rows}
    files=info['files']
    recipe=info['recipe']
    plan=None
    if recipe is None:
        if info['mode']!='all':raise Problem('资源包缺少配置清单。')
        rows=[e for e in lib.rows if token(e) in files]
        history=info.get('history',dict(format=1,packages={}))
        rows+=_history_rows(bases,history,portable=True)
        for k,r in history['packages'].items():
            if r.get('defaultSha256')==r['base'] and k not in files:
                raise Problem('资源包缺少默认版本的原始归档 '+k)
    else:
        if (info['mode'] not in ('profile','preset') or 'history' in info
                or not isinstance(recipe,dict) or not isinstance(recipe.get('roots'),list)
                or not all(isinstance(k,str) and k in lib.items for k in recipe['roots'])
                or type(recipe.get('chinese'))!=bool or not isinstance(recipe.get('overrides'),dict)):
            raise Problem('资源包配置内容无效。')
        plan=lib.plan(recipe['roots'],recipe['chinese']).pinned(recipe['overrides'])
        rows=plan.files
        if plan.overrides!=recipe['overrides']:raise Problem('资源包包含配方之外的版本。')
        # Older Profile bundles carry the only copy of the selected pin in
        # their recipe. Index it even if the user does not create a Profile.
        history=dict(format=1,packages={k:dict(base=bases[k]['sha256'],versions=[p])
                                      for k,p in plan.overrides.items()})
        _history_rows(bases,history,portable=True)
    if _files(rows,plan is None)!=files:raise Problem('资源包与模组版本或依赖不符。')
    if not {token(e) for e in extras}<={token(e) for e in rows}:raise Problem('存在未声明的附加模组。')
    return extras,rows,plan,history,bases

def _has_base(cache,e,*,include_seed=False):
    """A warehouse with only the original archive also has a working default."""
    s=cache.storage
    if s.s3:return versions._verify_remote(cache,e,missing_ok=True)
    for key in dict.fromkeys((e['key'],blob_key(e))):
        path=safe_path(Path(s.folder),key)
        if path.exists():
            if not cache.valid(path,e):raise Problem('初始归档校验失败 '+e['name'])
            return True
    if include_seed and cache.seed:
        return cache.valid(safe_path(cache.seed,e['key']),e)
    return False

def _merge_history(current,incoming,keep_base):
    records=versions._validate(current)['packages'].copy()
    for k,addition in incoming['packages'].items():
        old=records.get(k)
        if old and old['base']!=addition['base']:raise Problem('仓库原始模组与资源包不一致 '+k)
        default=old or addition
        selected=default.get('defaultSha256',default['versions'][-1]['sha256'])
        if not old and k in keep_base:selected=addition['base']
        by_version={version(p['version']):p for p in old['versions']} if old else {}
        for pin in addition['versions']:
            previous=by_version.setdefault(version(pin['version']),pin)
            if previous['sha256']!=pin['sha256'] or previous['bytes']!=pin['bytes']:
                raise Problem('同一版本的文件校验码不一致，已停止导入 '+k)
        pins=[by_version[v] for v in sorted(by_version)]
        record=dict(base=addition['base'],versions=pins)
        if selected!=pins[-1]['sha256']:record['defaultSha256']=selected
        records[k]=record
    result=versions._validate(dict(format=1,packages=records))
    if len(json.dumps(result,ensure_ascii=False,indent=2).encode())>LIMIT:
        raise Problem('仓库版本清单过大。')
    return result

def _publish_history(m,incoming,keep_base):
    if not incoming['packages']:return
    cache=m.cache
    def combine(current):return _merge_history(current,incoming,keep_base)
    if cache.storage.s3:
        data=publish_remote(cache,versions.INDEX,dict(format=1,packages={}),combine)
        versions._mirror(cache,data)
    else:
        folder=Path(cache.storage.folder)
        with locked(folder) if folder!=m.home else nullcontext():
            current=versions.load_history(cache)
            data=combine(current)
            if data!=current:write(versions._path(cache),data)

def import_pack(m,path,create=None):
    """Validate all payloads before publishing. Never change an active profile."""
    if create:
        safe_name(create)
        if m.profile(create).exists():raise Problem('已有同名配置，请换一个名字。')
    try:
        with locked(m.home),zipfile.ZipFile(path) as z,tempfile.TemporaryDirectory() as d:
            check_storage(m)
            info=_manifest(z)
            extras,rows,plan,history,bases=_resolve(m,info)
            if create and plan is None:raise Problem('全库包不含配置配方，请从预设库新建配置。')
            keep_base=set()
            previous={}
            if history['packages']:
                current=versions.load_history(m.cache,refresh=True)
                keep_base={k for k in history['packages'] if k not in current['packages']
                           and _has_base(m.cache,bases[k])}
                _merge_history(current,history,keep_base)  # reject conflicts before any writes
                for k,r in current['packages'].items():
                    if k in history['packages']:
                        previous.update({(k,p['sha256']):p['key'] for p in r['versions']})
            ready={}
            skip=set(info['reuse'])
            for i,e in enumerate(rows,1):
                sha=e['sha256']
                if sha in ready:
                    first=ready[sha][0]
                    if e['bytes']!=first['bytes'] or blob_key(e)!=blob_key(first):
                        raise Problem('资源包中同一归档的格式或大小不一致。')
                    continue
                m.log(f'校验 {i}/{len(rows)}  '+e['name'])
                if sha in skip:
                    # The base may predate content-addressed archive keys.
                    source=dict(e,key=previous.get((token(e),sha),e['key']))
                    try:src,_=m.cache.obtain(source,scratch=d)
                    except Problem:raise Problem('增量包需要先导入基包，缺少 '+e['name']) from None
                    if plan is None:e=source  # full merges retain a verified legacy key
                else:
                    member=z.getinfo('files/'+sha)
                    if member.file_size!=e['bytes']:raise Problem('包内文件大小不符。')
                    src=Path(d)/sha
                    with z.open(member) as stream,src.open('xb') as out:shutil.copyfileobj(stream,out,1024**2)
                if not m.cache.valid(src,e):raise Problem('SHA-256 校验失败 '+e['name'])
                ready[sha]=(e,src)
            count=0
            for i,(e,src) in enumerate(ready.values(),1):
                m.log(f'入库 {i}/{len(ready)}  '+e['name'])
                count+=put_archive(m.cache,e,src)
            commit_catalog(m,extras)
            _publish_history(m,history,keep_base)
    except (ValueError,TypeError,KeyError,AttributeError,zipfile.BadZipFile,RuntimeError) as ex:
        raise Problem('资源包损坏或格式错误。') from ex
    if create:
        try:m.create(create,pack_plan=plan)
        except Exception as exc:raise Problem('资源已入库，创建独立配置失败。'+str(exc)) from exc
    return count

def audit(m):
    # Report missing curated entries separately from damaged local files.
    s=m.cache.storage
    missing=damaged=good=total=0
    with locked(m.home):
        check_storage(m)
        bases,history=_warehouse(m,refresh=True)
        rows=list(bases.values())+_history_rows(bases,history)
        for i,e in enumerate(rows,1):
            m.log(f'检查 {i}/{len(rows)}  '+e['name']+' '+e['version'])
            if s.s3:
                from minio.error import S3Error
                from manager import PREFIX
                keys=list(dict.fromkeys((e['key'],blob_key(e))))
                for key in keys:
                    try:
                        size=m.cache.connect().stat_object(s.bucket,PREFIX+key).size
                        break
                    except S3Error as exc:
                        if exc.code not in ('NoSuchKey','NoSuchObject','NotFound'):raise Problem('无法检查 S3 权限。') from None
                else:
                    missing+=1
                    continue
                if size!=e['bytes']:damaged+=1;continue
                with tempfile.TemporaryDirectory() as d:
                    tmp=Path(d)/'check'
                    m.cache.download(key,tmp,size)
                    if not m.cache.valid(tmp,e):damaged+=1;continue
            else:
                paths=[safe_path(Path(s.folder),key) for key in (blob_key(e),e['key'])]
                if not any(p.is_file() for p in paths):missing+=1;continue
                if not any(m.cache.valid(p,e) for p in paths):damaged+=1;continue
            good+=1
            total+=e['bytes']
    return f'已校验 {good} 个包，共 {total/1e6:.1f} MB。缺少 {missing} 个，损坏 {damaged} 个。'

