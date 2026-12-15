"""Stardew Valley archive command line."""
import argparse
import os
import sys
from app_version import VERSION
from manager import Manager, Problem, locked, token, SEED, PIN, digest, tempfile, Path, HOME, INSTALLED

def parser():
    p=argparse.ArgumentParser(prog='sdv',description='星露谷模组管理器 · 默认使用当前 Profile，--default 指向游戏 Mods 目录')
    p.add_argument('-V','--version',action='version',version=f'FarmMods {VERSION}')
    sub=p.add_subparsers(dest='cmd',required=True)
    completion=sub.add_parser('completion',help='生成 PowerShell Tab 补全脚本')
    completion.add_argument('shell',choices=['powershell'],nargs='?',default='powershell')
    action=completion.add_mutually_exclusive_group()
    action.add_argument('--install',action='store_true',help='为当前用户安装或刷新 PowerShell 补全')
    action.add_argument('--uninstall',action='store_true',help='移除本安装目录注册的 PowerShell 补全')
    completion.add_argument('--documents',type=Path,help=argparse.SUPPRESS)
    sub.add_parser('check-update',help='检查 FarmMods 管理器的正式版更新')
    nexus=sub.add_parser('nexus',help='管理与桌面端共用的 Nexus 密钥，不显示密钥内容')
    nexus.add_argument('action',choices=['status','verify','set','clear'],nargs='?',default='status',
                       help='查看来源、验证账号、交互输入并保存、清除已存密钥')
    migrate=sub.add_parser('migrate-portable',help='将便携版数据复制到空的用户数据目录')
    migrate.add_argument('source',type=Path,help='包含 local 的便携版程序目录')
    add=sub.add_parser('add',help='从 Nexus 新增模组到当前仓库，不改 Profile')
    add.add_argument('url',help='模组 ID 或官网链接')
    add.add_argument('--file-id',type=int,help='明确选择文件编号')
    add.add_argument('--archive',type=Path,help='已从原站下载的压缩包')
    pack=sub.add_parser('pack',help='导出 .fmpack，默认全库')
    pack.add_argument('path',type=Path)
    grp=pack.add_mutually_exclusive_group()
    grp.add_argument('--preset')
    grp.add_argument('-p','--profile')
    pack.add_argument('--base',type=Path,help='选择基包，只导出差异文件')
    unpack=sub.add_parser('import-pack',help='导入受信任的 .fmpack')
    unpack.add_argument('path',type=Path)
    unpack.add_argument('--create',help='同时新建独立 Profile')
    repo=sub.add_parser('repository',help='查看、刷新或校验仓库')
    repo.add_argument('action',choices=['show','refresh','verify'],nargs='?',default='show')
    create=sub.add_parser('create',help='创建独立配置')
    create.add_argument('name')
    source=create.add_mutually_exclusive_group()
    source.add_argument('--clone',metavar='源配置')
    source.add_argument('--preset',metavar='预设',help='使用预设编号或中文名，见 presets')
    create.add_argument('--offline',action='store_true',help='只使用本地仓库和本机归档')
    presets=sub.add_parser('presets',help='列出预设或预览指定预设的安装清单')
    presets.add_argument('preset',nargs='?',metavar='预设',help='预设编号或中文名')
    for command in (create,presets):
        command.add_argument('--no-zh',dest='chinese',action='store_false',help='不自动安装预设的独立汉化包')
    export=sub.add_parser('export',help='按编号导出原包和全部关联汉化，不启用')
    export.add_argument('mods',nargs='+')
    export.add_argument('--offline',action='store_true')
    sub.add_parser('use',help='切换默认配置').add_argument('name')
    sub.add_parser('profiles',help='列出所有配置')
    reinstall=sub.add_parser('reinstall',help='按仓库默认版本重新安装已装模组及配套汉化')
    reinstall.add_argument('-p','--profile',help='目标 Profile，默认使用当前配置')
    reinstall.add_argument('mods',nargs='*',help='已安装的模组 ID 或别名，可指定多个')
    reinstall.add_argument('--all',action='store_true',help='重新获取此配置的全部模组、前置和已启用的汉化')
    update=sub.add_parser('updates',help='检查当前 Profile 的模组和汉化更新')
    update.add_argument('-p','--profile',help='目标 Profile')
    update.add_argument('--s3-only',action='store_true',help='只查当前仓库，不查 Nexus 或 GitHub')
    update.add_argument('--prepare',action='store_true',help='临时下载新版并检查兼容性，命令结束后释放')
    update.add_argument('--apply',action='store_true',help='应用并同步到当前仓库，保留上一版清单，新配置默认用新版')
    for cmd,helptext in [('saves','列出存档与归属'),('bind','给存档分配 Profile'),('unbind','解除存档关联'),
                         ('clone-save','复制存档到目标 Profile'),('backup','备份指定存档')]:
        s=sub.add_parser(cmd,help=helptext)
        if cmd!='saves':s.add_argument('slot',help='saves 列出的完整存档目录名')
        if cmd=='saves':s.add_argument('--all-steam',action='store_true',help='同时列出其他账号在本机的只读存档缓存')
        if cmd in ('saves','bind','clone-save'):s.add_argument('-p','--profile',help='目标 Profile')
    sub.add_parser('search',help='按名称、用途或 ID 搜索').add_argument('text',nargs='?',default='')
    sub.add_parser('doctor',help='检查本地环境').add_argument('--s3',action='store_true',help='只读校验 S3 索引')
    listing=sub.add_parser('list',help='列出仓库模组并标记当前 Profile 的安装状态',
        description='默认查看当前仓库中已入库的主模组和子模组。单独指定 -p 时查看该配置的安装明细。')
    target=listing.add_mutually_exclusive_group()
    target.add_argument('-p','--profile',metavar='配置名',help='指定 Profile，不切换当前配置')
    target.add_argument('--default',action='store_true',help='列出游戏 Mods 目录实际安装的组件')
    views=listing.add_mutually_exclusive_group()
    views.add_argument('--all',action='store_true',help='查看仓库及安装状态，可配合 -p 使用')
    views.add_argument('--installed',action='store_true',help='只列已应用的模组及其依赖，无需联网')
    views.add_argument('--missing',action='store_true',help='列出仓库缺少或大小不符的资源，包含前置和汉化')
    for cmd,helptext in [('plan','预览安装及依赖'),('install','安装到指定配置'),('remove','从指定配置移除'),('launch','通过 SMAPI 启动'),('rollback','增量恢复上一版，模组设置恢复默认'),('path','显示当前 Mods 目录'),('fetch','逐包读取并校验，不保留下载副本')]:
        s=sub.add_parser(cmd,help=helptext)
        target=s.add_mutually_exclusive_group()
        target.add_argument('-p','--profile',help='配置名称')
        if cmd in ('launch','install','path','plan'):
            target.add_argument('--default',action='store_true',help='使用游戏原有 Mods 目录，不切换 Profile')
        if cmd=='launch':
            target.add_argument('--vanilla',action='store_true',help='启动原版游戏，不加载 SMAPI')
        if cmd in ('install','plan','remove','fetch'):
            s.add_argument('mods',nargs='+',help='模组 ID、别名、可选包编号'+('或 Nexus 官网网址' if cmd=='install' else ''))
            s.add_argument('--offline',action='store_true',help='禁止联网取包')
            s.add_argument('--zh',action=argparse.BooleanOptionalAction,default=None,help='整个配置是否自动安装汉化')
        if cmd=='install':
            s.description='优先使用当前仓库。缺包时从 Nexus 获取，普通账号在浏览器确认下载后自动入库并安装。'
            s.add_argument('--file-id',type=int,help='单个模组的 Nexus 文件编号')
            s.add_argument('--archive',type=Path,help='直接使用已下载的单个原包')
            s.add_argument('--downloads',type=Path,help='浏览器下载目录，默认用系统下载文件夹')
            s.add_argument('--timeout',type=int,default=600,metavar='秒',help='每个手动下载的等待时间，默认 600 秒')
        if cmd=='launch':
            s.add_argument('--dry-run',action='store_true',help='只打印启动参数')
            s.add_argument('--allow-missing',action='store_true',help='确认缺少扩展或农场地图变化时仍启动')
    return p

def show_presets(m,name,chinese):
    lib=m.lib
    from presets import PRESETS, get_preset
    if name is None:
        for preset in PRESETS:
            print(preset.key,preset.name,preset.summary,sep='  ')
        print('使用 sdv presets 预设名 查看详细清单。')
        return
    preset=get_preset(name)
    plan=m.install_plan(lib.preset_plan(preset.key,chinese),refresh=True)
    print(preset.name,preset.key)
    print(preset.summary)
    if preset.note:print('提示',preset.note)
    size=sum(e['bytes'] for e in plan.files)
    print('本体及前置',len(plan.packages),'汉化包',len(plan.patches),f'归档总大小 {size/1e6:.2f} MB')
    for e in plan.packages:
        k=token(e)
        print('已选择' if k in plan.roots else '前置',k,lib.info[k][0],e['name'],e['version'])
    for e in plan.patches:print('汉化',token(e),e['name'],e['version'])
    for w in dict.fromkeys(plan.warnings):print('提示',w)

def run(argv=None):
    cli=parser()
    args=cli.parse_args(argv)
    cmd=args.cmd
    if cmd=='nexus':
        import nexus_credentials as nexus
        if args.action=='set':
            from getpass import getpass
            if not sys.stdin.isatty():raise Problem('请在交互终端运行 sdv nexus set 或通过管理器设置密钥。')
            key=nexus.checked(getpass('Nexus API Key（输入不显示） '))
            print(nexus.verify(key,save=True).label())
            print('已加密保存，FarmMods 和 sdv 共用。')
        elif args.action=='verify':
            print(nexus.verify().label())
        else:
            if args.action=='clear':
                nexus.clear()
                print('已清除本机保存的 Nexus 密钥。环境变量和旧版密钥文件不变。')
            print('Nexus 密钥来源',nexus.source() or '未配置')
        return
    if cmd=='migrate-portable':
        from portable_import import import_portable
        import_portable(args.source,HOME)
        print('已导入便携版数据',HOME)
        return
    if cmd=='check-update':
        from app_updates import newer_tag, RELEASES
        try:tag=newer_tag()
        except Exception as exc:raise Problem('无法检查 FarmMods 更新，请稍后重试。') from exc
        print(f'FarmMods {VERSION}',f'发现新版 {tag}  {RELEASES}/tag/{tag}' if tag else '已是最新正式版')
        return
    if cmd=='completion':
        from shell_completion import powershell
        if args.install or args.uninstall:
            from manager import BASE
            from completion_install import configure,documents_folder
            if not INSTALLED:raise Problem('自动注册仅适用于安装版。便携版请使用 sdv completion powershell。')
            docs=args.documents or documents_folder()
            if not docs.is_absolute():raise Problem('文档目录需要绝对路径。')
            configure(BASE,docs,powershell(cli,Manager()) if args.install else None)
            print('已注册 PowerShell 补全，请重新打开终端。' if args.install else '已移除 PowerShell 补全。')
        else:print(powershell(cli,Manager()))
        return
    m=Manager()
    lib=m.lib
    if getattr(args,'default',False) or getattr(args,'vanilla',False):
        from game_directory import launch,scan,additions
        game=m.game_path()
        if cmd=='launch':
            if args.allow_missing:cli.error('--allow-missing 仅适用于 Profile')
            launch(m,args.vanilla,args.dry_run)
        elif cmd=='path':print(game/'Mods')
        elif cmd=='list':
            if args.missing or args.all:cli.error('--default 仅列出游戏目录中的已安装组件')
            items=scan(game)
            print(game/'Mods',len(items),'个组件')
            for uid,(_,data) in sorted(items.items()):
                print(data.get('name',uid),data.get('version',''),data['uniqueid'],sep='  ')
        elif cmd=='plan':
            inventory=scan(game)
            plan=additions(m,m.install_plan(lib.plan(args.mods,args.zh is not False),refresh=not args.offline),inventory)
            print('游戏默认目录 · 新增',len(plan.packages),'汉化包',len(plan.patches))
            for e in plan.files:print(token(e),e['name'],e['version'])
            for w in plan.warnings:print('提示',w)
        else:
            from cli_install import install
            install(m,args,None,scan(game),dict(roots=[],chinese=True))
        return
    if cmd=='list':
        from cli_list import show_list
        show_list(m,args)
        return
    if cmd=='repository':
        from repository import refresh
        from packs import audit
        if args.action=='refresh':refresh(m)
        print(m.cache.storage.label,len(m.lib.rows),'个包')
        if args.action=='verify':print(audit(m))
        return
    if cmd=='pack':
        from packs import export_pack
        mode='preset' if args.preset else 'profile' if args.profile else 'all'
        if args.path.exists():raise Problem('目标文件已存在，请使用新文件名。')
        print('导出文件数',export_pack(m,args.path,mode,args.preset or args.profile,args.base))
        return
    if cmd=='import-pack':
        from packs import import_pack
        print('新入库文件数',import_pack(m,args.path,args.create))
        return
    if cmd=='add':
        import nexus_add as nx
        raw=args.url
        mid,fid,_=nx.parse_link(raw)
        if args.file_id:
            if fid and fid!=args.file_id:raise Problem('文件编号不一致。')
            raw=nx.webpage(mid,args.file_id)
        if args.archive:rows=[nx.offline_entry(raw,args.archive)]
        else:rows=nx.discover(m,raw)
        if len(rows)>1:
            for e in rows:print(e['fileId'],e['version'],e['fileName'])
            raise Problem('请选择 --file-id 指定要添加的文件。')
        print('已入库',nx.ingest(m,raw,rows[0],args.archive))
        return
    if cmd=='presets':
        show_presets(m,args.preset,args.chinese)
        return
    if cmd=='search':
        pins=m.version_choices(lib.rows)
        for k in lib.search(args.text):
            cn,en,about,_=lib.info[k]
            print(k,cn,en,pins.get(k,lib.items[k])['version'],about,sep='  ')
        return
    if cmd=='export':
        files=[]
        for s in args.mods:
            e=next(x for x in lib.rows if x['modId']==2400) if s=='2400' else lib.items[lib.resolve(s)]
            files.extend([e]+[lib.by_file[i] for i in e.get('translationFileIds',[])])
        pins=m.version_choices(files,refresh=not args.offline)
        print(m.export([{**e,**pins.get(token(e),{})} for e in files],args.offline))
        return
    if cmd=='doctor':
        from manager import seven_status
        print(f'FarmMods {VERSION}', '安装版' if INSTALLED else '便携版 / 源码版')
        print('数据目录',m.home)
        print('Profile 目录',m.folder)
        if m.game is None:print('游戏目录 未自动找到，请检查游戏安装位置或设置 SDV_GAME。')
        else:
            source='SDV_GAME' if os.environ.get('SDV_GAME','').strip() else '自动检测'
            print('游戏目录',m.game,'SMAPI',(m.game/'StardewModdingAPI.exe').is_file(),f'（{source}）')
        print(seven_status())
        print('索引',len(lib.rows),'个包，当前来源',m.cache.storage.label)
        print('本机原包归档',SEED if SEED.is_dir() else '未找到')
        if args.s3:
            if not m.cache.storage.s3:raise Problem('当前为本地仓库，未连接 S3。')
            with tempfile.TemporaryDirectory() as tmp:
                f=Path(tmp)/'index.json'
                m.cache.download('index.json',f,8*1024**2)
                if digest(f)!=PIN:raise Problem('S3 清单已变化，当前版本继续使用本地锁定索引。')
                print('S3 索引一致')
        return
    if cmd=='create':
        if not args.chinese and args.preset is None:raise Problem('--no-zh 需要和 --preset 一起使用。')
        m.create(args.name,args.clone,preset=args.preset,chinese=args.chinese,offline=args.offline)
        if args.preset is not None:
            from presets import get_preset
            preset=get_preset(args.preset)
            if preset.note:print('提示',preset.note)
        return
    if not m.names():m.create('默认')
    name=getattr(args,'profile',None) or m.default()
    if cmd=='updates':
        from updates import Preferences,check,apply_report
        options=Preferences(upstream=not args.s3_only,prepare=args.prepare or args.apply)
        report=check(m,[name],options)[name]
        print(name,report.runtime,report.message())
        for issue in report.issues:print('提示',issue)
        for item in report.changes:
            origin=m.cache.storage.label if item.source=='S3' else item.source
            print(item.key,item.name,item.old,'→',item.new,origin,item.status,item.reason)
        if not report.rev:raise Problem('检查未完成。')
        if args.apply and report.ready:apply_report(m,report)
        return
    if cmd=='saves':
        from steam_saves import Inventory
        inventory=Inventory(m.saves)
        for row in inventory.rows:
            s=row.live
            if not s and not args.all_steam:continue
            if args.profile and (not s or args.profile!=s.profile):continue
            print(row.name,'只读' if row.readonly else s.profile or '未分配',row.status or '游戏目录',
                  inventory.label(row.account),sep='\t')
        return
    if cmd=='backup':
        print(m.saves.backup(args.slot))
        return
    if cmd in ('bind','unbind','clone-save'):
        if cmd=='clone-save':
            slot=m.saves.clone(args.slot,name)
        else:
            slot=args.slot
            m.saves.assign(slot,name if cmd=='bind' else '')
        s=m.saves.get(slot)
        print(s.name,'→',s.profile or '未分配')
        if s.profile:
            missing=m.saves.missing(s,m.current(name)['packages'])
            if missing:print('缺少内容扩展','、'.join(missing))
        return
    if cmd=='profiles':
        for n in m.names():print('*' if n==m.default() else ' ',n,len(m.current(n)['packages']),'个模组')
        return
    if cmd=='use':
        m.use(args.name)
        print('默认配置',args.name)
        return
    state=m.state(name)
    current=m.current(name)
    print('Profile',name)
    if cmd=='reinstall':
        if bool(args.mods)==args.all:cli.error('请指定已安装的模组，或单独使用 --all 全部重装。')
        m.reinstall(name,None if args.all else args.mods,expected=state['current'])
        print('重新安装完成',m.release(name)/'Mods')
    elif cmd=='install':
        from cli_install import install
        install(m,args,name,state['current'],current)
    elif cmd=='launch':
        slots=m.saves.scan()
        print('此配置可见',sum(s.profile==name for s in slots),'个存档，未分配',sum(not s.profile for s in slots),'个。用 saves 查看，bind 分配。')
        m.launch(name,args.dry_run,args.allow_missing)
    elif cmd=='path':print(m.release(name)/'Mods')
    elif cmd=='rollback':
        m.rollback(name)
        print('当前目录',m.release(name)/'Mods')
    else:
        ids=[lib.resolve(s) for s in args.mods]
        roots=list(current['roots'])
        zh=current['chinese'] if args.zh is None else args.zh
        if cmd=='fetch':roots=ids
        elif cmd=='remove':
            for k in set(ids):
                if k not in roots:raise Problem(lib.info[k][0]+' 未被直接选择，不能直接移除自动前置。')
                roots.remove(k)
        else:roots.extend(ids)
        plan=lib.plan(roots,zh)
        if cmd in ('plan','fetch'):
            plan=m.install_plan(plan,None if cmd=='fetch' else current,refresh=not getattr(args,'offline',False))
        print('本体及前置',len(plan.packages),'汉化包',len(plan.patches))
        if cmd=='plan':
            for e in plan.files:
                print(token(e),e['name'],e['version'])
            for w in plan.warnings:print('提示',w)
        elif cmd=='fetch':
            with locked(m.home):m.fetch(plan,args.offline)
        else:
            if plan.matches(current):
                print('已是目标配置。')
                return
            data=m.apply(name,plan,args.offline,state['current'])
            if cmd=='remove':
                for k in set(ids)&set(data['packages']):print('仍是其他组件所需的前置，已保留',lib.info[k][0])
            print(m.release(name)/'Mods')

if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if stream and hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    try:run()
    except KeyboardInterrupt:
        print('已中断操作。',file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print('操作失败',str(exc),file=sys.stderr)
        sys.exit(1)

