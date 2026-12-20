"""Profile-specific update plans. Only pending reviews retain temporary downloads."""
from dataclasses import dataclass,field
import tempfile
from pathlib import Path
import time

from compatibility import Runtime, check_requirements, components, version
from manager import Problem, apply_translation, io_path, manifest, read, token, unpack, write
from update_sources import Sources
from versions import approved_zh_revision


@dataclass(frozen=True)
class Preferences:
    startup:bool=True
    hours:int=12
    prepare:bool=True
    upstream:bool=True

    def __post_init__(self):
        if self.hours not in (0,6,12,24,48,168) or any(type(x)!=bool for x in (self.startup,self.prepare,self.upstream)):
            raise Problem('模组更新设置无效。')

    @classmethod
    def load(cls,home):
        try:return cls(**read(home/'update-settings.json'))
        except (FileNotFoundError,ValueError,TypeError,Problem):return cls()

    def save(self,home):
        write(home/'update-settings.json',vars(self))


@dataclass
class Change:
    key:str
    name:str
    old:str
    new:str='—'
    source:str=''
    status:str='已拦截'
    reason:str=''
    pin:dict=field(default_factory=dict)
    prepared:object=field(default=None,repr=False,compare=False)
    zh_revision:dict=field(default_factory=dict,repr=False)


@dataclass
class Report:
    name:str
    rev:str
    count:int=0
    changes:list=field(default_factory=list)
    issues:list=field(default_factory=list)
    checked:float=0
    runtime:str=''
    storage:object=field(default=None,repr=False)
    refresh_error:str=''

    @property
    def ready(self):
        return [x for x in self.changes if x.status=='待应用']

    def discard(self):
        for item in self.ready:
            item.prepared=None
            item.status='已取消'

    def message(self):
        if not self.rev:return '未能完成配置检查。'
        if not self.count and not self.issues:return '当前配置没有已安装的模组。'
        n=len(self.changes)
        if n:state=f'有 {n} 项需要关注，{len(self.ready)} 项待应用'
        else:state='已响应的来源没有发现新版' if self.issues else '没有发现可识别的稳定新版'
        return f'已检查 {self.count} 个包，{state}。'+('部分来源不可用。' if self.issues else '')


def _read_archive(change,old,archive,temp,live,plan,history):
    folder=temp/change.key
    if old['group']!='zh-CN':
        if any(z.get('targetFileId')==old.get('fileId') and z.get('targetSha256') and
               z['targetSha256']!=change.pin['sha256'] for z in plan.patches):
            raise Problem('配套本地汉化或兼容修正锁定了旧版，请等待配套更新。')
    unpack(archive,folder)
    if old['group']=='zh-CN':
        if old.get('targetSha256'):raise Problem('本地补丁需随本体重新核验。')
        files=[p for p in folder.rglob('*.json') if p.name.casefold()=='zh.json'
               or 'zh' in [s.casefold() for s in p.relative_to(folder).parts]]
        if not files:raise Problem('未识别可安全合并的中文资源。')
        for p in files:
            try:manifest(p)
            except (Problem,UnicodeError):raise Problem('中文资源不是可解析的 JSON 对象 '+p.name) from None
        return {}
    before=components(live/change.key)
    after=components(folder)
    if not after or set(after)!=set(before):
        raise Problem('组件 UniqueID 发生变化，需核对作者的迁移说明。')
    upgraded=False
    for uid,d in after.items():
        a,b=version(before[uid].get('version')),version(d.get('version'))
        if not a or not b or b<a:raise Problem('组件版本不明确或降级 '+uid)
        if b>a:upgraded=True
    if not upgraded:
        if not approved_zh_revision(history,plan.library.items[change.key],old,change.pin):
            raise Problem('安装包已变化，但所有组件版本均未提升，请到原下载页核对版本说明。')
        # Retain the exact approved record before adding inferred dependencies.
        change.zh_revision=change.pin.copy()
    # Nexus metadata does not describe SMAPI dependencies. Preserve requirements
    # observed in the verified update so later Profiles can reconstruct its graph.
    owners={c['uniqueId'].casefold():e['modId'] for e in plan.packages if e['group']!='optional'
            for c in e.get('components',[])}
    required=set(change.pin.get('updateRequires',[]))
    for component in after.values():
        deps=list(component.get('dependencies') or [])
        if component.get('contentpackfor'):deps.append(component['contentpackfor'])
        for raw in deps:
            dep={k.casefold():v for k,v in raw.items()}
            if not dep.get('isrequired',True):continue
            provider=owners.get(dep.get('uniqueid','').casefold())
            if provider and provider!=old['modId']:required.add(provider)
    if required:change.pin['updateRequires']=sorted(required)
    for old_cfg in (live/change.key).rglob('config.json'):
        if not (folder/old_cfg.parent.relative_to(live/change.key)).is_dir():
            raise Problem('配置文件所在目录变化，需要手动迁移。')
    return after


def _check_set(active,staged,rt):
    combined=dict(active)
    for part in staged.values():combined.update(part)
    rt.check(combined)


def _translation_check(m,plan,selected,temp,live):
    """Dry-run on copies only. Never merge a candidate into a live Mods directory."""
    from incremental import catalog_index,index_for,replay_translation
    result={}
    index=None
    for z in plan.patches:
        base=token(m.lib.by_file[z['targetFileId']])
        if base not in selected and token(z) not in selected:continue
        try:
            src=temp/(token(z) if token(z) in selected else 'installed-'+token(z))
            if not src.exists():
                if index is None:index=index_for(live) or catalog_index()
                if not replay_translation(index,live,z,src):
                    with m.cache.archive(z) as (archive,_):unpack(archive,src)
            base_dir=temp/base if base in selected else live/base
            with tempfile.TemporaryDirectory(dir=temp) as scratch:
                import shutil
                out=Path(scratch)/base
                # A real dry run preserves the language path matching rules, including nested packs.
                for mf in base_dir.rglob('manifest.json'):
                    dest=out/mf.parent.relative_to(base_dir)
                    dest.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(mf,dest/mf.name)
                    if (mf.parent/'i18n').is_dir():(dest/'i18n').mkdir(exist_ok=True)
                parts=[p.parent for p in out.rglob('manifest.json')]
                if not apply_translation(z,src,out,parts,Path(scratch)):
                    raise Problem('汉化无法定位到新版组件。')
        except (OSError,Problem) as exc:
            for k in (base,token(z)):
                if k in selected:result[k]=str(exc)
    return result


def inspect_profile(m,name,sources,prepare=True,progress=lambda _:None,cancel=lambda:False):
    rev=m.state(name)['current']
    release=m.release(name,rev)
    live=io_path(release/'Mods')
    saved=read(release/'profile.json')
    m._check_bases(saved)
    plan=m.lib.plan(saved['roots'],saved['chinese']).pinned(saved.get('overrides'))
    report=Report(name,rev,storage=m.cache.storage)
    if not plan.matches(saved):raise Problem('前置规则已变化，请先应用当前配置。')
    if not plan.files:
        report.checked=time.time()
        return report
    rt=Runtime(m.game)
    report.runtime=f'游戏 {rt.game or "未知"}  ·  SMAPI {rt.api or "未知"}'
    rows={token(e):e for e in plan.files}
    selected={}
    with tempfile.TemporaryDirectory(dir=io_path(Path(tempfile.gettempdir())),prefix='farmmods-check-') as folder:
        temp=Path(folder)
        for i,(k,old) in enumerate(rows.items(),1):
            if cancel():raise Problem('已取消更新检查。')
            label=m.lib.info[k][0] if k in m.lib.info else '汉化 · '+old['name']
            progress(f'{name}  ·  {i}/{len(rows)}  {label}')
            item=Change(k,label,old['version'])
            report.count+=1
            if old.get('unavailable'):
                report.issues.append(label+' 未在当前仓库收录，请先补齐原包。')
                continue
            try:
                pin=sources.candidate(old)
                if not pin:continue
                item.new=pin['version']
                item.source=pin['updateSource']
                # Preparing one Profile must not mutate the shared repository record.
                pin=pin.copy()
                item.pin=pin
                if not prepare:
                    item.status='发现新版'
                    item.reason='点击「准备更新」下载并检查兼容性。'
                else:
                    check_requirements(plan,pin)
                    if not rt.api or not rt.game:raise Problem('未能识别游戏或 SMAPI 版本，请检查游戏目录。')
                    if old['group']!='zh-CN' and any(z.get('targetFileId')==old.get('fileId')
                        and z.get('targetSha256') for z in plan.patches):
                        raise Problem('已启用锁定旧版本的本地汉化或兼容修正，等待配套更新。')
                    prepared=sources.obtain(old,pin)
                    # Nexus and some GitHub releases only provide a digest after download.
                    if pin['sha256']==old['sha256']:continue
                    selected[k]=_read_archive(item,old,prepared.path,temp,live,plan,sources.history)
                    item.prepared=prepared
                    item.status='待应用'
                    notes=['已核对前置、组件与 SMAPI 版本要求']
                    if item.zh_revision:notes.insert(0,'仓库汉化修订已校验，组件版本不变')
                    if old['group'] in ('expansion','optional'):notes.append('地图和剧情变化请先核对作者说明')
                    if old['group']=='zh-CN' or old.get('translationFileIds'):notes.append('仅检查中文资源路径，译文覆盖率需进游戏确认')
                    if item.source=='S3':notes.append('按当前仓库清单校验 SHA-256')
                    item.reason='。'.join(notes)+'。'
            except Exception as exc:
                item.reason=str(exc)[:350] if isinstance(exc,Problem) else '无法验证更新包或版本信息 '+type(exc).__name__
            report.changes.append(item)
        if selected:
            active=components(live)
            problems={}
            pins={x.key:x.pin for x in report.changes}
            # Re-check dependents against the version that will actually be installed
            # whenever a base package or its translation is removed from the batch.
            while selected:
                size=len(selected)
                try:_check_set(active,selected,rt)
                except Problem:
                    valid={}
                    for key,group in selected.items():
                        try:_check_set(active,{**valid,key:group},rt)
                        except Problem as err:problems[key]=str(err)
                        else:valid[key]=group
                    selected=valid
                for key,old in rows.items():
                    target=(pins[key] if key in selected else old).get('updateTarget')
                    if not target:continue
                    base=token(m.lib.by_file[old['targetFileId']])
                    package=pins[base] if base in selected else rows[base]
                    if package.get('updateFileId',package.get('fileId'))!=target:
                        reject=key if key in selected else base
                        if reject in selected:
                            problems[reject]=old['name']+' 指定的本体版本不匹配。'
                            del selected[reject]
                problems.update(_translation_check(m,plan,selected,temp,live))
                for k in problems:selected.pop(k,None)
                if len(selected)==size:break
            for item in report.changes:
                if item.key in problems:
                    item.prepared=None
                    item.status='已拦截'
                    item.reason=problems[item.key]
    if m.state(name)['current']!=rev:raise Problem('检查期间配置已切换版本，请重新检查。')
    report.issues.extend(dict.fromkeys(sources.errors))
    report.checked=time.time()
    return report


def check(m,names,options,progress=lambda _:None,cancel=lambda:False):
    sources=None
    output={}
    for name in names:
        if cancel():break
        try:
            if sources is None and m.current(name)['packages']:
                progress('正在读取'+m.cache.storage.label+'更新清单…')
                sources=Sources(m.cache,options.upstream)
            output[name]=inspect_profile(m,name,sources,options.prepare,progress,cancel)
        except Exception as exc:
            error=str(exc) if isinstance(exc,Problem) else '检查失败 '+type(exc).__name__
            output[name]=Report(name,'',issues=[error],checked=time.time())
    return output


def apply_report(m,report):
    if not report.ready:raise Problem('没有通过检查的更新。')
    if m.state(report.name)['current']!=report.rev:raise Problem('检查后配置已变化，请重新检查。')
    m.saves.check_idle(external=True)
    saved=m.current(report.name)
    if any(x.pin['sha256']==saved.get('hashes',{}).get(x.key) for x in report.ready):
        raise Problem('更新包与已安装的归档相同，请重新检查。')
    plan=m.lib.plan(saved['roots'],saved['chinese'])
    pins={**saved.get('overrides',{}),**{x.key:x.pin for x in report.ready}}
    plan=plan.pinned(pins)
    if not plan.matches(saved):raise Problem('前置组合已变化，请重新检查。')
    warnings=m.saves.warnings(report.name,saved['packages'])
    if warnings:raise Problem('存在未解决的存档兼容问题。\n'+'\n'.join(warnings))
    result=m.apply(report.name,plan,expected=report.rev,confirmed=report)
    for item in report.ready:
        item.prepared=None
        item.status='已应用'
    return result
