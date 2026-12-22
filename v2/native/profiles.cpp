#include "core.h"
#include <qt_windows.h>

namespace farm {
void startGameProcess(QProcess &game){
    game.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *p){
        // The worker's standard streams carry JSON. Give SMAPI its own
        // console handles so it neither reads requests nor writes replies.
        p->flags=(p->flags & ~CREATE_NO_WINDOW) | CREATE_NEW_CONSOLE;
        p->inheritHandles=false;
        p->startupInfo->dwFlags &= ~STARTF_USESTDHANDLES;
    });
    if(!game.startDetached())fail("游戏启动失败，请检查游戏目录。");
}
namespace {
Str normal(const Str &path){return QDir::cleanPath(QFileInfo(QDir::fromNativeSeparators(path)).absoluteFilePath());}
Str configured(const Context &c){
    const auto path=safeJoin(c.home,"paths.json");
    if(!QFileInfo::exists(path))return c.home+"/profiles";
    const auto value=read(path).value("profiles");
    if(value.isNull())return c.home+"/profiles";
    const auto folder=localPath(value.toString());
    if(!QFileInfo(folder).isDir())fail("无法访问指定的 Profile 目录。"+folder);
    return folder;
}
Str findGame(){
    const Str specified=qEnvironmentVariable("SDV_GAME").trimmed();
    if(!specified.isEmpty())return normal(specified);
    Keys folders;
    for(const auto &drive:QDir::drives())folders<<drive.absoluteFilePath()+"SteamLibrary/steamapps/common/Stardew Valley";
    folders<<qEnvironmentVariable("ProgramFiles(x86)")+"/Steam/steamapps/common/Stardew Valley";
    for(const auto &folder:folders)
        if(QFileInfo::exists(folder+"/Stardew Valley.exe")||QFileInfo::exists(folder+"/StardewModdingAPI.exe"))return normal(folder);
    return {};
}
class Guard {
    HANDLE handle=INVALID_HANDLE_VALUE;
    OVERLAPPED range{};
public:
    Guard(const Context &c,bool write){
        if(!write)return;
        if(!QDir().mkpath(c.home))fail("无法创建数据目录。");
        auto path=QDir::toNativeSeparators(safeJoin(c.home,"manager.lock"));
        handle=CreateFileW(reinterpret_cast<LPCWSTR>(path.utf16()),GENERIC_READ|GENERIC_WRITE,
            FILE_SHARE_READ|FILE_SHARE_WRITE,nullptr,OPEN_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
        if(handle==INVALID_HANDLE_VALUE)fail("无法打开数据目录锁。");
        if(!LockFileEx(handle,LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY,0,1,0,&range)){
            CloseHandle(handle);fail("另一个窗口正在修改配置，请稍后重试。");
        }
    }
    ~Guard(){if(handle!=INVALID_HANDLE_VALUE){UnlockFileEx(handle,0,1,0,&range);CloseHandle(handle);}}
    Q_DISABLE_COPY(Guard)
};
void selectProfile(const Context &c,const Str &name){
    current(c,name);
    write(safeJoin(c.home,"selection.json"),{{"profile",name}});
}
void makeProfile(Context &c,const Str &name,const Plan &p,const Str &clone={}){
    const auto path=profilePath(c,name);
    if(QFileInfo::exists(path)||!QDir().mkpath(c.folder)||!QDir(c.folder).mkdir(name))fail("同名配置已存在或无法创建。");
    try{
        deploy(c,name,p,{},"create",clone);
    }catch(...){
        QDir(path).rmdir("releases");
        QDir(c.folder).rmdir(name);
        throw;
    }
    if(!QFileInfo::exists(c.home+"/selection.json"))selectProfile(c,name);
}
bool containsPath(Str a,Str b){
    a=normal(a).toCaseFolded()+"/";b=normal(b).toCaseFolded()+"/";
    return b.startsWith(a);
}
void relocate(Context &c,const Str &path){
    const auto dest=localPath(path);
    if(dest.compare(c.folder,Qt::CaseInsensitive)==0)return;
    if(QDir(dest).isRoot()||containsPath(dest,c.home)||names(c).isEmpty())fail("请选择独立的新目录并确认当前已有配置。");
    for(const auto &other:Keys{c.folder,c.game,c.saves,text(c.storage,"folder"),c.home+"/cache",c.home+"/backups",c.home+"/save-links",c.home+"/exports"})
        if(!other.isEmpty()&&(containsPath(dest,other)||containsPath(other,dest)))fail("目录与现有目录重叠。");
    checkIdle(c);
    safeJoin(dest,"paths.json");
    auto sig=treeSignature(c.folder);
    if(QFileInfo::exists(dest)&&!QDir(dest).isEmpty()){
        if(sig!=treeSignature(dest))fail("目标目录已有不同的文件，请选择空目录。");
    }else{
        const auto parent=QFileInfo(dest).absolutePath();
        if(!QDir().mkpath(parent))fail("无法创建父目录。");
        QTemporaryDir stage(parent+"/.farmmods-move-XXXXXX");
        if(!stage.isValid())fail("无法创建临时目录。");
        c.log("正在复制并核对 Profile…");
        copyTree(c.folder,stage.path());
        if(treeSignature(stage.path())!=sig||treeSignature(c.folder)!=sig)fail("原目录发生变化，请重试。");
        if(QFileInfo::exists(dest)&&!QDir().rmdir(dest))fail("目标目录已被占用。");
        if(!QDir().rename(stage.path(),dest))fail("新目录无法发布，原目录保持不变。");
        stage.setAutoRemove(false);
    }
    checkIdle(c);
    write(safeJoin(c.home,"paths.json"),{{"profiles",dest==c.home+"/profiles"?QJsonValue(QJsonValue::Null):QJsonValue(QDir::toNativeSeparators(dest))}});
    c.folder=dest;
}
Obj launch(Context &c,const Str &name,const Obj &data,bool preview){
    const auto mode=text(data,"mode");
    bool profile=mode!="default"&&mode!="vanilla";
    Keys args,warnings;
    auto env=QProcessEnvironment::systemEnvironment();
    env.remove("FARMMODS_HOME");env.remove("FARMMODS_PROFILES");env.remove("SMAPI_MODS_PATH");
    if(profile){
        warnings=saveWarnings(c,name,current(c,name)["packages"].toObject().keys());
        args<<"--mods-path"<<QDir::toNativeSeparators(releasePath(c,name)+"/Mods");
        env.insert("FARMMODS_HOME",QDir::toNativeSeparators(c.home));
        env.insert("FARMMODS_PROFILES",QDir::toNativeSeparators(c.folder));
    }
    const auto ticket=stamp(Arr{name,data["expected"],array(warnings),c.game});
    if(preview)return {{"ticket",ticket},{"warnings",array(warnings)}};
    if(profile&&data["ticket"]!=ticket)fail("请重新核对存档提醒。");
    if(c.game.isEmpty())fail("找不到游戏，请设置 SDV_GAME。");
    const auto exe=c.game+(mode=="vanilla"?"/Stardew Valley.exe":"/StardewModdingAPI.exe");
    if(!QFileInfo(exe).isFile())fail("未找到启动程序，请检查游戏或 SMAPI 安装。"+exe);
    if(data["dry"].toBool()){
        if(profile){
            auto check=c;
            check.readonly=true;
            verifyLaunch(check,name);
        }
        return {{"message",QDir::toNativeSeparators(exe)+" "+args.join(' ')}};
    }
    checkIdle(c);
    if(profile)verifyLaunch(c,name);
    QProcess game;
    game.setProgram(exe);game.setArguments(args);game.setProcessEnvironment(env);game.setWorkingDirectory(c.game);
    startGameProcess(game);
    return {{"message","已启动游戏。"}};
}
Obj handleProfile(Context &c,const Str &op,const Obj &data){
    auto name=text(data,"name"),expected=text(data,"expected"),target=text(data,"target");
    if(op=="relocate"){
        relocate(c,text(data,"path"));
        return {{"message","已切换 Profile 位置，原有目录保留。"},{"refresh",true}};
    }
    if(op=="use"){
        if(!text(data,"targetRevision").isEmpty()&&state(c,target)["current"]!=data["targetRevision"])fail("目标配置已变更，请刷新。");
        selectProfile(c,target);
        return {{"target",target}};
    }
    if(op=="launch"&&(data["mode"]=="default"||data["mode"]=="vanilla"))return launch(c,name,data,false);
    if(op=="create"&&!data["clone"].toBool()){
        Keys roots;
        auto preset=text(data,"preset");
        if(!preset.isEmpty()){
            for(QJsonValue p:c.presets)if(p["key"]==preset||p["name"]==preset)roots=strings(p["roots"]);
            if(roots.isEmpty())fail("找不到指定预设。");
            c.history=loadHistory(c,!c.offline);
        }
        createProfile(c,target,plan(c,roots,data["chinese"].toBool(true)));
        if(!data["keepSelection"].toBool())selectProfile(c,target);
        return {{"refresh",true},{"message","已创建配置「"+target+"」。"}};
    }
    if(name.isEmpty()||expected.isEmpty()||state(c,name)["current"]!=expected)fail("当前配置已变化，请刷新后重试。");
    if(op=="launch"||op=="launchPlan")return launch(c,name,data,op=="launchPlan");
    const auto saved=current(c,name);
    if(op=="create"){
        makeProfile(c,target,plan(c,strings(saved["roots"]),saved["chinese"].toBool(),{},saved["overrides"].toObject(),true),name);
        if(!data["keepSelection"].toBool())selectProfile(c,target);
        return {{"refresh",true},{"message","已复制配置。原存档关联保持不变。"}};
    }
    if(op=="plan"||op=="apply"){
        if(!data["roots"].isArray()||!data["chinese"].isBool())fail("缺少模组选项。");
        c.history=loadHistory(c,!data["offline"].toBool());
        auto p=plan(c,strings(data["roots"]),data["chinese"].toBool(),saved);
        auto previous=saved["packages"].toObject();
        Keys added,keys;
        int same=0;
        Obj hashes;
        for(QJsonValue f:p.files()){
            auto k=token(f.toObject());
            hashes[k]=f["sha256"];
            if(saved["hashes"][k]==f["sha256"])++same;
        }
        for(QJsonValue f:p.packages){
            auto k=token(f.toObject());keys<<k;
            if(!strings(f["missing"]).isEmpty())fail("缺少前置 "+strings(f["missing"]).join("、"));
            if(!previous.contains(k)&&!p.roots.contains(k))added<<label(c,k);
        }
        auto warnings=p.warnings+saveWarnings(c,name,keys);
        Keys removed;
        for(const auto &k:previous.keys())
            if(!keys.contains(k)&&!strings(saved["roots"]).contains(k))removed<<label(c,k);
        if(!removed.isEmpty())warnings<<"同时移除不再需要的前置及组件  "+removed.join("、");
        for(auto k:strings(saved["roots"]))if(!p.roots.contains(k)&&keys.contains(k))warnings<<label(c,k)+" 仍是其他模组的前置，将继续保留。";
        warnings.removeDuplicates();
        const auto ticket=stamp(Arr{name,expected,c.storage,array(p.roots),p.chinese,hashes,array(warnings)});
        if(op=="plan")return {{"ticket",ticket},{"warnings",array(warnings)},{"packages",p.packages.size()},{"translations",p.patches.size()},
                              {"unchanged",same},{"extra",array(added)},{"files",p.files()}};
        if(data["ticket"]!=ticket)fail("安装清单或存档提醒已改变，请重新预览。");
        return deploy(c,name,p,expected);
    }
    if(op=="rollbackPlan"||op=="rollback"){
        const auto prev=text(state(c,name),"previous");
        if(prev.isEmpty()||prev==expected)fail("没有可回滚的版本。");
        const auto old=read(safeJoin(releasePath(c,name,prev),"profile.json"));
        const auto warnings=saveWarnings(c,name,old["packages"].toObject().keys());
        const auto ticket=stamp(Arr{name,expected,prev,old,c.storage,array(warnings)});
        if(op=="rollbackPlan")return {{"ticket",ticket},{"warnings",array(warnings)},{"packages",old["packages"].toObject().size()},
                                      {"translations",old["translations"].toArray().size()}};
        if(data["ticket"]!=ticket)fail("回滚目标或存档提醒已变化，请重新核对。");
        return deploy(c,name,plan(c,strings(old["roots"]),old["chinese"].toBool(),{},old["overrides"].toObject(),true),expected,"rollback");
    }
    fail("未识别的操作 "+op);
}
}
void initialize(Context &c){
    if(c.home.isEmpty())c.home=qEnvironmentVariable("SDV_HOME");
    const auto base=QCoreApplication::applicationDirPath();
    if(c.home.isEmpty()&&QFileInfo(base+"/farmmods.portable").isFile())c.home=base+"/local";
    if(c.home.isEmpty())c.home=qEnvironmentVariable("LOCALAPPDATA",QDir::homePath()+"/AppData/Local")+"/FarmMods";
    c.home=normal(c.home);
    if(c.assets.isEmpty())c.assets=QCoreApplication::applicationDirPath()+"/data";
    c.folder=configured(c);
    if(c.saves.isEmpty())c.saves=normal(qEnvironmentVariable("APPDATA",QDir::homePath()+"/AppData/Roaming")+"/StardewValley/Saves");
    if(c.game.isEmpty())c.game=findGame();
    c.storage=loadStorage(c);
}
void refresh(Context &c){
    initialize(c);
    c.online=false;c.stock.clear();c.warning.clear();c.history={};
    c.log(c.storage["mode"]=="s3"?"正在读取 S3 清单和库存…":"正在核对本地仓库…");
    try{
        loadCatalog(c,loadExtras(c,true));
        c.history=loadHistory(c,!c.offline);
        c.stock=inventory(c);
        c.online=true;
    }catch(const Str &error){
        c.warning="仓库暂不可用，仅显示已安装的模组。"+error;
        loadCatalog(c,loadExtras(c,false));
        c.history=loadHistory(c,false);
    }
}
Str profilePath(const Context &c,const Str &name){
    static const QRegularExpression valid(R"(^[\p{L}\p{N}_][\p{L}\p{N}_ .-]{0,47}$)");
    if(!valid.match(name).hasMatch())fail("请使用 1 到 48 个汉字、字母、数字、空格或短横线。");
    return safeJoin(c.folder,name);
}
Keys names(const Context &c){
    Keys result;
    for(auto info:QDir(c.folder).entryInfoList(QDir::Dirs|QDir::NoDotAndDotDot|QDir::NoSymLinks,QDir::Name))
        if(QFileInfo(info.filePath()+"/state.json").isFile())result<<info.fileName();
    if(result.isEmpty()&&c.folder!=c.home+"/profiles"&&QFileInfo::exists(c.home+"/selection.json"))
        fail("指定位置没有可用的配置，请检查磁盘和目录。");
    return result;
}
Str active(const Context &c){
    const auto path=safeJoin(c.home,"selection.json");
    if(QFileInfo::exists(path))return text(read(path),"profile");
    auto list=names(c);
    return list.contains("默认")?"默认":list.value(0);
}
Obj state(const Context &c,const Str &name){
    if(!names(c).contains(name))fail("配置不存在或名称大小写不匹配。"+name);
    return read(safeJoin(profilePath(c,name),"state.json"));
}
Str releasePath(const Context &c,const Str &name,Str rev){
    if(rev.isEmpty())rev=text(state(c,name),"current");
    if(!rev.contains(QRegularExpression("^(?:[0-9a-f]{12}|[0-9a-f]{32})$")))fail("无效的配置版本。");
    return safeJoin(profilePath(c,name),"releases/"+rev);
}
Obj current(const Context &c,const Str &name){
    auto saved=read(safeJoin(releasePath(c,name),"profile.json"));
    if(!saved["roots"].isArray()||!saved["chinese"].isBool()||!saved["packages"].isObject()||
       (saved.contains("overrides")&&!saved["overrides"].isObject()))fail("配置清单损坏。"+name);
    for(auto k:saved["packages"].toObject().keys()){
        if(!c.entries[k]["custom"].toBool())continue;
        auto base=saved["customCatalog"][k]["sha256"].toString();
        if(base.isEmpty()&&!saved["overrides"].toObject().contains(k))base=saved["hashes"][k].toString();
        if(!base.isEmpty()&&base!=c.entries[k]["sha256"])fail("仓库中同编号模组不同，请切回原仓库。"+k);
    }
    return saved;
}
void createProfile(Context &c,const Str &name,const Plan &p){makeProfile(c,name,p);}
Obj dispatch(Context &c,const Str &op,const Obj &data){
    if(op=="snapshot")return snapshot(c);
    const QSet<Str> views{"plan","rollbackPlan","launchPlan","repo.show","saves.list","saves.history","saves.inspectBackup","game.list","game.available","game.preview","mods.status","mods.inspect"};
    if(c.readonly&&!views.contains(op))fail("只读模式无法执行此操作。");
    const QSet<Str> mutations{"create","apply","rollback","use","relocate","launch","saves.bind","saves.unbind","saves.clone","saves.backup","saves.restore",
        "saves.restoreBackup","saves.deleteBackup","saves.exportBackup",
        "game.install","mods.install","mods.apply","mods.reinstall","mods.export","repo.configure","repo.refresh","repo.export","repo.import",
        "repo.add","repo.sync","mods.preferences","repo.saveAccount","repo.forgetAccount"};
    if(c.entries.isEmpty())fail("请先加载配置与仓库。");
    Guard guard(c,mutations.contains(op)&&!(op=="launch"&&data["dry"].toBool()));
    if(configured(c)!=c.folder||loadStorage(c)!=c.storage)fail("仓库或配置位置已经变化，请重新读取配置和仓库。");
    if(op.startsWith("game."))return gameHandle(c,op,data);
    if(op.startsWith("saves."))return savesHandle(c,op,data);
    if(op.startsWith("repo.")&&op!="repo.show"&&data["revision"]!=stamp(c.storage))fail("仓库设置已变化，请重新打开。");
    if(op.startsWith("mods.")||op=="app.check"||Keys{"repo.verifyAccount","repo.saveAccount","repo.forgetAccount","repo.page",
            "repo.resolve","repo.add","repo.syncPlan","repo.sync"}.contains(op))return upstreamHandle(c,op,data);
    if(op.startsWith("repo."))return repoHandle(c,op,data);
    return handleProfile(c,op,data);
}
}
