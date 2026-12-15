"""Read-only compatibility checks for installed and staged Stardew components."""
from pathlib import Path
import os
import re

from manager import Problem, manifest, relative


def version(value):
    # Deliberately don't guess the order of beta releases or non-numeric labels.
    match=re.fullmatch(r'[vV]?([0-9]{1,8}(?:\.[0-9]{1,8}){0,3})(?:\+[\w.-]+)?',str(value).strip())
    if not match:return None
    nums=tuple(map(int,match[1].split('.')))
    return nums+(0,)*(4-len(nums))


def file_version(path):
    if os.name!='nt' or not path.is_file():return None
    import ctypes as c
    api=c.windll.version
    size=api.GetFileVersionInfoSizeW(str(path),None)
    if not size:return None
    data=c.create_string_buffer(size)
    ptr=c.POINTER(c.c_uint32)()
    length=c.c_uint()
    if not api.GetFileVersionInfoW(str(path),0,size,data):return None
    if not api.VerQueryValueW(data,'\\',c.byref(ptr),c.byref(length)) or length.value<16:return None
    if ptr[0]!=0xfeef04bd:return None
    return '.'.join(map(str,(ptr[2]>>16,ptr[2]&65535,ptr[3]>>16)))


def components(folder):
    result={}
    for f in folder.rglob('manifest.json'):
        d=manifest(f)
        uid=str(d.get('uniqueid') or '').strip().casefold()
        if not uid or uid in result:raise Problem('组件 ID 缺失或重复 '+uid)
        dll=d.get('entrydll')
        if dll and not (f.parent/relative(dll)).is_file():raise Problem('缺少组件文件 '+dll)
        result[uid]=d
    return result


def _applies(spec,installed):
    if not spec or spec.lower()=='default':return True
    if not installed:return True
    if '~' not in spec:return version(spec)==installed
    a,b=spec.split('~',1)
    return (not a or (version(a) or ())<=installed) and (not b or installed<=(version(b) or (10**10,)))


class Runtime:
    def __init__(self,game):
        self.blocked=set()
        self.metadata={}
        if game is None:
            self.game=self.api=None
            return
        game=Path(game)
        self.game=file_version(game/'Stardew Valley.dll')
        self.api=file_version(game/'StardewModdingAPI.dll')
        for name in ('blacklist.json','blacklist-updated.json','metadata.json'):
            path=game/'smapi-internal'/name
            if not path.is_file():continue
            data=manifest(path)
            for row in data.get('blacklist',[]):
                if row.get('Id'):self.blocked.add(row['Id'].casefold())
            for row in data.get('moddata',{}).values():
                if row.get('Id'):self.metadata[row['Id'].casefold()]=row

    def check(self,all_mods,*,only=None):
        errors=[]
        def require(uid,target,current,minimum):
            if not minimum:return
            actual,needed=version(current),version(minimum)
            if not actual or not needed or actual<needed:
                errors.append(f'{uid} 要求 {target} ≥ {minimum}，检测到 {current or "未知"}')
        for uid,d in all_mods.items():
            if only is not None and uid not in only:continue
            if uid in self.blocked:errors.append(uid+' 被本机 SMAPI 禁用')
            for field,value in self.metadata.get(uid,{}).items():
                parts=[x.strip() for x in field.split('|')]
                if parts[-1]=='Status' and value in ('AssumeBroken','Obsolete') and all(
                    _applies(s,version(d.get('version'))) for s in parts[:-1]):
                    errors.append(uid+' 在本机 SMAPI 兼容性记录中不可用')
            require(uid,'SMAPI',self.api,d.get('minimumapiversion'))
            require(uid,'星露谷物语',self.game,d.get('minimumgameversion'))
            deps=list(d.get('dependencies') or [])
            if d.get('contentpackfor'):deps.append(d['contentpackfor'])
            for dep in deps:
                dep={k.lower():v for k,v in dep.items()}
                target=dep.get('uniqueid','').casefold()
                if target not in all_mods:
                    if dep.get('isrequired',True):errors.append(uid+' 缺少前置 '+target)
                else:require(uid,target,all_mods[target].get('version'),dep.get('minimumversion'))
        if errors:raise Problem('；'.join(dict.fromkeys(errors))[:1000])


def check_requirements(plan,pin):
    installed={e['modId'] for e in plan.packages if e['group']!='optional'}|{2400}
    required=pin.get('updateRequires',[])
    if not isinstance(required,list) or not all(type(x)==int for x in required):
        raise Problem('S3 前置声明格式错误。')
    missing=set(required)-installed
    if missing:raise Problem('S3 声明缺少前置模组 '+', '.join(map(str,sorted(missing))))


def overlay(plan,overrides):
    """Keep stable catalog IDs for roots, map variants and translation targets."""
    from dataclasses import replace
    from manager import token
    allowed={'bytes','sha256','version','fileName','key','updateFileId','updateSource','asset',
             'updateRequires','updateTarget'}
    pins={}
    def apply(old):
        key=token(old)
        if key not in overrides:return old
        pin=overrides[key]
        if (not isinstance(pin,dict) or set(pin)-allowed
                or not {'key','fileName','bytes','version','sha256','updateSource','updateFileId'}<=set(pin)
                or not re.fullmatch('[0-9a-f]{64}',str(pin.get('sha256','')))):
            raise Problem('更新记录损坏 '+key)
        source=pin['updateSource']
        if source=='S3':
            if not pin['key'].startswith('archives/'):raise Problem('更新对象路径无效 '+key)
        elif (source not in ('Nexus','GitHub') or source.lower()!=old['source']
              or type(pin['updateFileId'])!=int or pin['updateFileId']<=0):
            raise Problem('更新来源无效 '+key)
        if pin.get('updateTarget') and not old.get('targetFileId'):
            raise Problem('配套文件缺少目标版本信息 '+key)
        check_requirements(plan,pin)
        if not version(pin.get('version')) or not version(old['version']) or version(pin['version'])<=version(old['version']):
            raise Problem('更新版本无效 '+key)
        if not isinstance(pin['bytes'],int) or not 0<pin['bytes']<=3*1024**3:
            raise Problem('更新文件大小无效 '+key)
        if len(relative(pin['fileName']).parts)!=1:raise Problem('更新文件名无效')
        relative(pin['key'])
        pins[key]=pin
        return {**old,**pin}
    packages=[apply(e) for e in plan.packages]
    patches=[apply(z) for z in plan.patches]
    targets={e.get('fileId'):e for e in packages}
    for e in packages+patches:
        if e.get('updateTarget'):
            base=targets[e['targetFileId']]
            if base.get('updateFileId',base['fileId'])!=e['updateTarget']:
                raise Problem(e['name']+' 指定的本体版本不匹配。')
    for z in patches:
        if z.get('targetSha256') and z['targetSha256']!=targets[z['targetFileId']]['sha256']:
            raise Problem('本地汉化或修正补丁锁定了旧版本，请等待配套更新。')
    return replace(plan,packages=packages,patches=patches,overrides=pins)
