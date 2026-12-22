#include "save_internal.h"

namespace farm::save_detail {
namespace {
struct Archive {
    Str path, id;
    bool smapi;
    qint64 time;
};
QList<Archive> archives(const Context &c){
    QList<Archive> out;
    auto add=[&](const Str &dir,bool smapi){
        for(const auto &f:QDir(dir).entryInfoList({"*.zip"},QDir::Files|QDir::NoSymLinks)){
            const auto path=safeJoin(dir,f.fileName());
            out.append({path,sha(path.toUtf8()),smapi,f.lastModified().toMSecsSinceEpoch()});
        }
    };
    const auto root=safeJoin(c.home,"backups");
    for(auto dir:QDir(root).entryList(QDir::Dirs|QDir::NoDotAndDotDot|QDir::NoSymLinks))
        add(safeJoin(root,dir),false);
    if(!c.game.isEmpty())add(safeJoin(c.game,"save-backups"),true);
    std::sort(out.begin(),out.end(),[](const Archive &a,const Archive &b){return a.time>b.time;});
    return out;
}
Str reason(const Archive &a){
    if(a.smapi)return "SMAPI 自动";
    auto name=QFileInfo(a.path).fileName();
    if(name.contains("-manual-"))return "手动备份";
    if(name.contains("-steam-restore-"))return "缓存恢复前";
    if(name.contains("-restore-"))return "还原前";
    if(name.contains("-reassign-"))return "关联变更前";
    return "配置变更前";
}
bool standardSlot(const Str &name){
    static const QRegularExpression rx(R"(^[^/\\]+_[0-9]{1,20}$)");
    return rx.match(name).hasMatch();
}
Obj summary(const Str &folder,const Str &slot){
    auto path=safeJoin(folder,"SaveGameInfo");
    if(!QFileInfo(path).isFile()||QFileInfo(path).size()>8*1024*1024)return {};
    const auto fields=xmlFields(bytes(path),{"name","farmName","yearForSaveGame","seasonForSaveGame","dayOfMonthForSaveGame"},"Farmer");
    int year=fields.value("yearForSaveGame").toInt(),month=fields.value("seasonForSaveGame","-1").toInt(),day=fields.value("dayOfMonthForSaveGame").toInt();
    if(year<1||month<0||month>3||day<1||day>28)return {};
    auto title=fields.value("farmName")+" · "+fields.value("name");
    return {{"slot",slot},{"farm",title},{"progress",Str("第 %1 年  %2 %3 日").arg(year).arg(Str("春夏秋冬").at(month)).arg(day)}};
}
Obj history(const Context &c){
    Arr rows;
    const auto list=archives(c);
    int i=0;
    for(const auto &a:list){
        c.log(Str("正在读取备份摘要  %1 / %2").arg(++i).arg(list.size()));
        Obj base{{"archive",a.id},{"file",QFileInfo(a.path).fileName()},{"source",reason(a)},{"smapi",a.smapi},
                 {"folder",QFileInfo(a.path).absolutePath()},{"date",QDateTime::fromMSecsSinceEpoch(a.time).toString("yyyy-MM-dd HH:mm:ss")}};
        try{
            SaveReadLock hold(a.path);
            base["hash"]=digest(a.path);
            QTemporaryDir tmp;
            if(!tmp.isValid())fail("无法暂存备份摘要。");
            const auto files=unpackSummaries(c,a.path,tmp.path());
            const Str prefix=a.smapi?"":"Saves/";
            Keys farms;
            for(auto path:files){
                if(!path.startsWith(prefix))continue;
                const auto slot=path.mid(prefix.size()).section('/',0,0);
                if(standardSlot(slot)&&!farms.contains(slot))farms<<slot;
            }
            if(farms.isEmpty())fail("未识别出农场存档。");
            base["count"]=farms.size();
            for(const auto &slot:farms){
                auto row=merge(base,{{"slot",slot},{"farm",slot}});
                auto meta=summary(safeJoin(tmp.path(),prefix+slot),slot);
                if(!files.contains(prefix+slot+"/"+slot))row["problem"]="主档缺失";
                else if(meta.isEmpty())row["problem"]="摘要异常";
                rows.append(merge(row,meta));
            }
        }catch(const Str &err){
            rows.append(merge(base,{{"problem","无法读取"},{"error",err},{"farm",base["file"]}}));
        }
    }
    return {{"rows",rows},{"total",list.size()}};
}

Str restoreOriginal(const Context &c,const Slot &source,const Slot &live,const Obj &before){
    const auto dest=safeJoin(c.saves,source.name);
    const auto parent=QFileInfo(c.saves).absolutePath();
    QTemporaryDir work(parent+"/.farmmods-backup-XXXXXX");
    if(!work.isValid())fail("无法暂存还原数据。");
    const auto stage=work.filePath("verified"),old=work.filePath("original");
    copyTree(source.folder,stage);
    if(treeSignature(stage)!=treeSignature(source.folder))fail("还原副本校验失败。");
    Str archive;
    if(!live.name.isEmpty()){
        if(treeSignature(dest)!=before)fail("存档已变化，请刷新。");
        const auto profile=names(c).contains(live.profile)?live.profile:Str();
        archive=backup(c,{live},profile,"restore");
        const SaveReadLock hold(archive);
        QTemporaryDir test;
        if(!test.isValid())fail("无法校验还原前备份。");
        unpack(c,archive,test.path(),true);
        if(treeSignature(safeJoin(test.path(),"Saves/"+live.name))!=before)fail("还原前备份校验失败。");
    }
    checkIdle(c);
    ensure(c,source.uid);
    if(!live.name.isEmpty()){
        if(treeSignature(dest)!=before||!QDir().rename(dest,old))fail("原档被占用或发生变化，已停止还原。");
    }
    try{
        ensure(c,source.uid);
        if(!live.name.isEmpty()&&treeSignature(old)!=before)fail("原档在还原期间发生变化。");
        if(QFileInfo::exists(dest)||!QDir().rename(stage,dest))fail("无法发布存档，请检查目录和 Steam 同步状态。");
    }catch(...){
        if(!live.name.isEmpty()&&!QDir().rename(old,dest)){
            work.setAutoRemove(false);
            fail("无法自动放回原档。原目录保留在 "+old+"，备份位于 "+archive);
        }
        throw;
    }
    return archive;
}

Obj inspectOrRestore(Context &c,const Archive &a,const Obj &data,bool commit){
    const auto uid=account(c),slot=text(data,"slot"),target=text(data,"target");
    if(!standardSlot(slot))fail("无效的存档编号。");
    QTemporaryDir tmp;
    if(!tmp.isValid())fail("无法暂存备份。");
    c.log("正在校验压缩包、存档编号和进度…");
    unpack(c,a.path,tmp.path(),true);
    Slot source,live;
    source.name=slot;source.uid=uid;
    source.folder=safeJoin(tmp.path(),(a.smapi?Str():"Saves/")+slot);
    const auto main=safeJoin(source.folder,slot);
    auto details=summary(source.folder,slot);
    if(details.isEmpty()||!QFileInfo(main).isFile()||QFileInfo(main).size()>512LL*1024*1024)
        fail("备份主档或摘要无效，无法还原。");
    const auto raw=bytes(main);
    validateSave(source,raw,bytes(safeJoin(source.folder,"SaveGameInfo")));
    auto tree=treeSignature(source.folder);
    for(auto k:tree.keys())
        if(k.endsWith("_STARDEWVALLEYSAVETMP",Qt::CaseInsensitive))fail("包含未完成的保存文件，无法还原。");

    Obj packages;
    Str owner,profile;
    bool known=false;
    if(!a.smapi){
        const auto manifest=tmp.filePath("farmmods-backup.json");
        if(QFileInfo::exists(manifest)){
            const auto meta=read(manifest);
            if(meta["format"]!=1||!meta["account"].isString())fail("备份信息异常。");
            owner=text(meta,"account");known=true;profile=text(meta,"profile");
        }
        QDir links(tmp.filePath("save-links"));
        for(auto file:links.entryList({"*.json"},QDir::Files)){
            const auto record=read(links.filePath(file));
            if(text(record,"slot")!=slot)continue;
            if(known&&owner!=text(record,"steamAccount"))fail("备份账号记录不一致。");
            known=record["steamAccount"].isString();
            owner=text(record,"steamAccount");profile=text(record,"profile");
            source.packages=record["packages"].toObject();
        }
        if(QFileInfo::exists(tmp.filePath("profile.json"))){
            packages=read(tmp.filePath("profile.json"))["packages"].toObject();
            if(profile.isEmpty())profile=QFileInfo(a.path).dir().dirName();
        }
    }
    if(source.packages.isEmpty())source.packages=packages;
    // Old SMAPI archives lack a manifest. Only infer expansions with explicit map IDs.
    for(auto [key,prefix]:{std::pair{"7286","Custom_Ridgeside_"},{"8587","Custom_DTZ_"},
                           {"8630","Tarniyar.CP.WalkToDesert_"},{"5787","EastScarp_"},{"3753","Custom_SVE_"}})
        if(raw.contains(prefix)&&!source.packages.contains(key))source.packages[key]="unknown";
    for(auto s:scan(c,false))if(s.name==slot){live=s;break;}
    const auto dest=safeJoin(c.saves,slot);
    const bool exists=!live.name.isEmpty();
    const auto original=exists?treeSignature(dest):Obj{};
    const auto now=exists?summary(dest,slot):Obj{};
    const bool accountOK=uid!="?"&&(!known||uid==owner);
    const bool sameFarm=!now.isEmpty()&&now["farm"]==details["farm"];
    const bool replaceOK=accountOK&&(exists?(sameFarm||(known&&now.isEmpty())):
                                             (known&&!QFileInfo::exists(dest)&&!QFileInfo::exists(link(c,slot,uid))));
    const auto linked=live.profile;
    const auto profiles=names(c);
    Obj versions,revisions;
    for(const auto &name:Keys{target,linked}){
        if(name.isEmpty()||!profiles.contains(name))continue;
        revisions[name]=state(c,name)["current"];
        versions[name]=current(c,name)["packages"];
    }
    auto warnings=[&](const Str &name){
        Keys issues,absent,changed;
        if(!known)issues<<"备份没有账号记录，请核对农场和当前账号。";
        if(packages.isEmpty())issues<<"无配置清单，仅能根据存档线索检查部分扩展。";
        if(!versions.contains(name))issues<<"未关联可用配置，无法对照模组。";
        else{
            const auto mods=versions[name].toObject();
            auto expected=packages;
            for(auto key:source.packages.keys())if(!expected.contains(key))expected[key]=source.packages[key];
            for(auto key:expected.keys()){
                if(!mods.contains(key))absent<<label(c,key);
                else if(packages.contains(key)&&packages[key]!=mods[key])changed<<label(c,key);
            }
            if(!absent.isEmpty())issues<<"可能缺少 "+absent.join("、");
            if(!changed.isEmpty())issues<<"版本不同 "+changed.join("、");
            auto maps=strings(c.rules["risky"]);
            for(auto key:maps)if(!packages.isEmpty()&&packages.contains(key)!=mods.contains(key)){
                issues<<"农场地图配置有变化，建筑或作物可能错位。";break;
            }
        }
        return issues.join("\n");
    };
    Keys mods;
    for(auto k:packages.keys())mods<<label(c,k)+"  "+text(packages,k);
    const auto ticket=stamp(Arr{a.id,data["hash"],slot,uid,original,live.ticket(),target,revisions,replaceOK});
    if(account(c)!=uid)fail("账号已切换，请刷新。");
    if(!commit){
        return merge(details,{{"profile",profile},{"mods",array(mods)},{"account",known?(owner.isEmpty()?"本地":"Steam · "+owner.right(4)):"未记录"},
            {"ticket",ticket},{"target",target},{"linked",linked},{"current",now["progress"]},{"exists",exists},
            {"canCopy",accountOK&&versions.contains(target)},{"canReplace",replaceOK},
            {"block",!accountOK?"账号不匹配，禁止恢复。":!replaceOK?"无法核对原档归属，仅可恢复为副本。":""},
            {"copyWarning",warnings(target)},{"warning",warnings(linked)}});
    }
    if(data["ticket"]!=ticket||!accountOK||!data["asCopy"].isBool())fail("备份、账号、配置或当前存档已变化，请重新检查。");
    checkIdle(c);
    std::unique_ptr<SaveReadLock> marker;
    if(!uid.isEmpty())marker=std::make_unique<SaveReadLock>(safeJoin(c.saves,"steam_autocloud.vdf"));
    ensure(c,uid);
    Str msg,selected=slot,archive;
    if(data["asCopy"].toBool()){
        if(!versions.contains(target))fail("请选择可用的目标配置。");
        if(packages.isEmpty()){
            const auto installed=versions[target].toObject();
            for(auto key:installed.keys())source.packages[key]=installed[key];
        }
        selected=cloneSlot(c,source,target);
        msg="已恢复为独立副本并关联到「"+target+"」。";
    }else{
        if(!replaceOK)fail("无法确认原档，已停止还原。");
        archive=restoreOriginal(c,source,live,original);
        msg=exists?"已备份原目录并还原选中的农场，当前配置关联保持不变。":"已还原存档，请关联配置。";
    }
    return merge(listSaves(c,text(data,"name")),{{"selected",selected},{"message",msg},{"backup",archive}});
}
}

Obj manageBackups(Context &c,const Str &op,const Obj &data){
    if(op=="saves.history")return history(c);
    for(const auto &a:archives(c)){
        if(data["archive"]!=a.id)continue;
        if(op=="saves.deleteBackup"){
            if(data["confirmFile"]!=QFileInfo(a.path).fileName()||digest(a.path)!=data["hash"])
                fail("备份已变化，请刷新后重新确认。");
            if(!QFile::moveToTrash(a.path))fail("无法移入回收站，原文件保留。");
            return {{"message","已将整份 ZIP 移入回收站。"},{"archive",a.id}};
        }
        const SaveReadLock hold(a.path);
        if(digest(a.path)!=data["hash"])fail("备份文件已变化，请刷新后重试。");
        if(op=="saves.exportBackup"){
            auto path=localPath(text(data,"path"));
            if(!path.endsWith(".zip",Qt::CaseInsensitive)||QFileInfo::exists(path))fail("请指定未使用的 ZIP 文件名。");
            auto parent=QFileInfo(path).absolutePath();
            path=safeJoin(parent,QFileInfo(path).fileName());
            if(!QFile::copy(a.path,path))fail("导出失败，请检查目标目录。");
            if(digest(path)!=data["hash"])fail("导出校验失败。");
            return {{"message","已导出并校验整份 ZIP。"}};
        }
        if(op=="saves.inspectBackup"||op=="saves.restoreBackup")
            return inspectOrRestore(c,a,data,op=="saves.restoreBackup");
        break;
    }
    fail("备份不存在，请刷新。");
}
} // namespace farm::save_detail
