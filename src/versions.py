"""Approved repository versions. The bundled catalog stays immutable."""
from pathlib import Path
from contextlib import nullcontext
import hashlib
import json
import re

from compatibility import version
from manager import PREFIX,Problem,locked,read,relative,token,write
from repository import (LIMIT,InvalidCatalog,blob_key,check_storage,extra_rows,publish_index,
                        publish_remote,put_archive,read_remote_json,safe_path)

INDEX='versions.json'
FIELDS={'version','sha256','bytes','fileName','key','updateSource','updateFileId'}


def archive_pin(pin):
    # No authorization parameters or temporary download URLs in shared metadata.
    result={k:pin[k] for k in FIELDS|{'updateRequires','updateTarget'} if k in pin}
    if result['updateSource']!='S3':
        result.update(updateSource='S3',key=blob_key(pin))
    return result


def _validate(data):
    try:
        if set(data)!={'format','packages'} or data['format']!=1:raise ValueError
        for k,record in data['packages'].items():
            if not re.fullmatch(r'[zf]?-?\d+',k) or not re.fullmatch('[0-9a-f]{64}',record['base']):
                raise ValueError
            history=record['versions']
            if not isinstance(history,list) or not history:raise ValueError
            if 'defaultSha256' in record and record['defaultSha256'] not in {record['base'],*(p['sha256'] for p in history)}:
                raise ValueError
            last=None
            for p in history:
                v=version(p['version'])
                if (not isinstance(p['version'],str) or v is None or (last is not None and v<=last)
                    or not FIELDS<=set(p) or set(p)-FIELDS-{'updateRequires','updateTarget'}
                    or p['updateSource']!='S3' or not p['key'].startswith('archives/')
                    or not re.fullmatch('[0-9a-f]{64}',p['sha256'])
                    or type(p['bytes'])!=int or not 0<p['bytes']<=3*1024**3
                    or len(relative(p['fileName']).parts)!=1
                    or Path(p['fileName']).suffix.lower() not in ('.zip','.7z','.rar')
                    or not isinstance(p.get('updateRequires',[]),list)
                    or any(type(n)!=int for n in p.get('updateRequires',[]))
                    or any(p.get(f) is not None and type(p[f])!=int for f in ('updateFileId','updateTarget'))
                    or ('updateTarget' in p and not k.startswith(('z','f')))):
                    raise ValueError
                relative(p['key'])
                last=v
    except (KeyError,AttributeError,ValueError,TypeError,Problem):
        raise InvalidCatalog('仓库版本清单损坏，已停止使用，请检查 versions.json。') from None
    return data


def _path(cache):
    s=cache.storage
    if not s.s3:return safe_path(Path(s.folder),INDEX)
    scope=hashlib.sha256((s.endpoint.rstrip('/')+'/'+s.bucket).encode()).hexdigest()
    return safe_path(cache.folder,'versions/'+scope+'.json')


def _mirror(cache,data):
    try:write(_path(cache),data)
    except (OSError,Problem):pass  # The authoritative S3 write has already succeeded.


def load_history(cache,refresh=False,*,mirror=True):
    empty={'format':1,'packages':{}}
    if refresh and cache.storage.s3:
        data=_validate(read_remote_json(cache,INDEX,empty)[0])
        if mirror:_mirror(cache,data)
        return data
    path=_path(cache)
    try:
        if not path.exists():return empty
        if path.stat().st_size>LIMIT:raise Problem('仓库版本清单过大。')
        return _validate(read(path))
    except (OSError,ValueError) as exc:
        raise Problem('无法读取仓库版本清单 versions.json。') from exc


def _default_pin(record):
    if not record:return None
    target=record.get('defaultSha256')
    return next((p for p in reversed(record['versions'])
                 if p['sha256']!=record['base'] and (target is None or target==p['sha256'])),None)

def latest(history,e):
    record=history['packages'].get(token(e))
    if not record:return None
    if not e.get('updateSource') and record['base']!=e['sha256']:return None
    pin=_default_pin(record)
    if pin is None or pin['sha256']==e['sha256']:return None
    old=version(e['version'])
    return pin if old and version(pin['version'])>old else None


def approved_zh_revision(history,base,installed,pin):
    """A fourth-component +zh revision of the same file, approved in versions.json."""
    if not history or pin.get('updateSource')!='S3' or not pin['version'].endswith('+zh'):
        return False
    file_id=installed.get('updateFileId',installed.get('fileId'))
    if not file_id or pin.get('updateFileId')!=file_id:return False
    record=history['packages'].get(token(base))
    if not record or record['base']!=base['sha256'] or latest(history,installed)!=pin:return False
    # latest already requires a strictly newer package and a different SHA-256.
    return version(pin['version'])[:3]==version(installed['version'])[:3]


def history_options(history,base):
    """Return approved pins newest first. None means the original catalog entry."""
    record=history['packages'].get(token(base))
    if not record:return [None]
    if record['base']!=base['sha256']:
        raise Problem('仓库中同编号模组的原始文件不同，无法使用这份版本历史。')
    return [*[p for p in reversed(record['versions']) if p['sha256']!=record['base']],None]


def choices(history,entries,saved=None):
    """Keep installed versions, including installs without an explicit pin."""
    saved=saved or {}
    installed=set(saved.get('hashes',{}))|set(saved.get('packages',{}))
    installed.update('z'+str(i) for i in saved.get('translations',[]))
    pins=dict(saved.get('overrides',{}))
    for e in entries:
        k=token(e)
        if k not in installed and k not in pins:
            pin=latest(history,e)
            if pin:pins[k]=pin
    return pins


def _merge(data,batch):
    records=_validate(data)['packages'].copy()
    for k,(base,previous,new) in batch.items():
        record=records.get(k)
        if record and record['base']!=base:
            raise Problem('仓库中的原始模组与当前清单不一致 '+k)
        history=record['versions'] if record else []
        default=_default_pin(record)
        if default and version(new['version'])<version(default['version']):
            raise Problem('仓库已有更新版本，请重新检查 '+k)
        by_version={version(p['version']):p for p in history}
        for p in (previous,new):
            if p is None:continue
            v=version(p['version'])
            if v in by_version and by_version[v]['sha256']!=p['sha256']:
                raise Problem('同一版本的文件校验码不一致，已停止同步 '+k)
            by_version.setdefault(v,p)
        records[k]=dict(base=base,versions=[by_version[v] for v in sorted(by_version)])
        if records[k]['versions'][-1]['sha256']!=new['sha256']:records[k]['defaultSha256']=new['sha256']
    return _validate(dict(format=1,packages=records))


def _verify_remote(cache,e,*,missing_ok=False):
    """HEAD the precise object. Older buckets may need a streamed hash check."""
    from minio.error import S3Error
    keys=[blob_key(e)]
    if e['key'].startswith('archives/') and e['key']!=keys[0]:keys.insert(0,e['key'])
    for key in keys:
        try:info=cache.connect().stat_object(cache.storage.bucket,PREFIX+key)
        except S3Error as exc:
            if exc.code in ('NoSuchKey','NoSuchObject','NotFound'):continue
            raise Problem('无法验证旧归档 '+exc.code) from None
        except Exception as exc:raise Problem('无法查询旧归档 '+type(exc).__name__) from None
        sha=info.metadata.get('x-amz-meta-sha256')
        if info.size!=e['bytes'] or (sha and sha!=e['sha256']):raise Problem('旧归档大小或摘要不符。')
        if not sha:
            with cache.archive(e):pass
        return True
    if missing_ok:return False
    raise Problem('仓库缺少历史归档。')


def check_recovery(m,saved,data,delta,mods,publishing,offline):
    """Verify only objects needed to undo this change before retiring the live files."""
    from incremental import owner,setting_digest
    wanted={k for k,sha in saved.get('hashes',{}).items() if data['hashes'].get(k)!=sha}
    verified=set()
    # User-edited settings are carried forward, but rollback needs factory defaults.
    for k,record in delta.packages.items():
        if k in wanted or k not in saved['packages']:continue
        for name,sha in record['defaults'].items():
            path=mods/k/relative(name)
            if not sha or not path.is_file() or setting_digest(path)!=sha:
                wanted.add(k)
                break
    # An overlay newly replacing a shipped file can force a base reinstall on undo.
    for fid in data.get('translations',[]):
        key='z'+str(fid)
        if saved.get('hashes',{}).get(key)==data['hashes'].get(key):continue
        record=delta.patches.get(key,{})
        if any(row[3] for row in record.get('outputs',[])):
            wanted.add(owner(m.lib,m.lib.by_file[fid]))
    original={k:m.lib.items[k] for k in saved['packages'] if k in m.lib.items}
    original.update({'z'+str(fid):m.lib.by_file[fid] for fid in saved['translations'] if fid in m.lib.by_file})
    for k in sorted(wanted.intersection(original)):
        entry={**original[k],**saved.get('overrides',{}).get(k,{})}
        if entry['sha256']!=saved['hashes'][k]:raise Problem('无法核对原版本 '+k)
        try:
            if m.cache.storage.s3 and not offline:
                if publishing and saved['hashes'][k]!=data['hashes'].get(k):
                    # publish() backfills a verified seed before promoting its successor.
                    if m.cache.local_archive(entry,offline=True):continue
                _verify_remote(m.cache,entry)
                verified.add((k,entry['sha256']))
            elif not m.cache.local_archive(entry,offline=True):raise Problem('本地缺少旧归档或 SHA-256 校验失败。')
        except (OSError,Problem) as exc:
            raise Problem(f'无法保证回滚，已保留当前配置。请先补齐 {entry["name"]} {entry["version"]}。{exc}') from exc
    return verified


def publish(m,old,plan,sources,keys,*,verified=(),zh_revisions=None):
    """Publish verified archives before making the batch visible to new installs."""
    check_storage(m)
    cache=m.cache
    bases={token(e):e for e in m.lib.rows}
    before={token(e):e for e in old.files}
    batch={}
    custom=set()
    for k in sorted(keys):
        entry=before[k]
        if entry.get('custom'):custom.add(k)
        previous=None
        # Backfill locally available originals. Already-published objects are never removed.
        try:path,_=cache.obtain(entry,offline=True)
        except Problem:
            path=None
            if not cache.storage.s3:raise
            if (k,entry['sha256']) not in verified:_verify_remote(cache,entry)
        if path is not None:put_archive(cache,entry,path)
        if k in old.overrides:previous=archive_pin(old.overrides[k])
        pin=archive_pin(plan.overrides[k])
        put_archive(cache,{**bases[k],**pin},sources[k])
        batch[k]=(bases[k]['sha256'],previous,pin)
    if custom:
        publish_index(cache,[e for e in extra_rows(m.home,cache.storage) if token(e) in custom])

    def merge_current(doc):
        # Check again under the local lock or on each S3 conditional-write retry.
        if zh_revisions:_validate(doc)
        for k,pin in (zh_revisions or {}).items():
            if not approved_zh_revision(doc,bases[k],before[k],pin):
                raise Problem('仓库汉化修订已变化，请重新检查更新。')
        return _merge(doc,batch)

    if cache.storage.s3:
        data=publish_remote(cache,INDEX,dict(format=1,packages={}),merge_current)
        _mirror(cache,data)
    else:
        folder=Path(cache.storage.folder)
        with locked(folder) if folder!=m.home else nullcontext():
            data=merge_current(load_history(cache))
            if len(json.dumps(data,ensure_ascii=False,indent=2).encode())>LIMIT:
                raise Problem('仓库版本清单过大。')
            write(_path(cache),data)

