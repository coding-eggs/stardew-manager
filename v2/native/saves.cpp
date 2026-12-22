#include "save_internal.h"
#include <qt_windows.h>
#include <tlhelp32.h>

namespace farm {
namespace save_detail {
Str account(const Context &c){
    auto path=safeJoin(c.saves,"steam_autocloud.vdf");
    if(!QFileInfo::exists(path))return {};
    try{
        if(QFileInfo(path).size()>65536)return "?";
        static const QRegularExpression rx(R"vdf("accountid"\s*"([1-9][0-9]{0,9})")vdf",QRegularExpression::CaseInsensitiveOption);
        auto input=Str::fromUtf8(bytes(path));
        auto all=rx.globalMatch(input);
        if(!all.hasNext())return "?";
        auto uid=all.next().captured(1);
        return all.hasNext()||uid.toULongLong()>0xffffffffULL?"?":uid;
    }catch(const Str &){return "?";}
}
void ensure(const Context &c,const Str &uid){
    if(uid=="?"||account(c)!=uid)fail("Steam 存档账号已切换或标记异常，请刷新后重试。");
}
Str link(const Context &c,const Str &name,const Str &uid){
    const auto identity=uid.isEmpty()?name:"steam:"+uid+":"+name;
    return safeJoin(c.home,"save-links/"+sha(identity.toUtf8())+".json");
}
Str steamRoot(const Context &c){
    if(!c.steamRootOverride.isEmpty())return c.steamRootOverride;
    QSettings user("HKEY_CURRENT_USER\\Software\\Valve\\Steam",QSettings::NativeFormat);
    QSettings machine("HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Valve\\Steam",QSettings::NativeFormat);
    for(const auto &root:Keys{user.value("SteamPath").toString(),machine.value("InstallPath").toString(),
                               qEnvironmentVariable("ProgramFiles(x86)")+"/Steam",qEnvironmentVariable("ProgramFiles")+"/Steam"})
        if(!root.isEmpty()&&QFileInfo(root+"/userdata").isDir())return QDir::fromNativeSeparators(root);
    return {};
}
QMap<Str,Str> nicknames(const Str &steam){
    QMap<Str,Str> result;
    auto path=steam+"/config/loginusers.vdf";
    if(steam.isEmpty()||!QFileInfo(path).isFile()||QFileInfo(path).size()>4*1024*1024)return result;
    try{
        QRegularExpression id(R"rx(^"(\d{17})"$)rx"),nick(R"rx(^"PersonaName"\s*"([^"]+)")rx",QRegularExpression::CaseInsensitiveOption);
        Str uid;
        for(auto line:Str::fromUtf8(bytes(path)).split('\n')){
            line=line.trimmed();
            const auto m=id.match(line);
            if(m.hasMatch())uid=Str::number(m.captured(1).toULongLong()&0xffffffff);
            if(line=="}")uid.clear();
            if(!uid.isEmpty()&&nick.match(line).hasMatch())result[uid]=nick.match(line).captured(1).simplified().left(13);
        }
    }catch(const Str &){}
    return result;
}
// Cache-only records and healthy saves never receive a recovery ticket.
// Bind the confirmation to the exact local tree and Steam file, not just
// their directory timestamps, which may stay unchanged during sync.
void matchCache(Slot &s,const QFileInfo &source){
    s.cached=true;
    s.status="主档在缓存";
    try{
        const auto main=safeJoin(s.folder,s.name);
        const auto info=safeJoin(s.folder,"SaveGameInfo");
        const auto all=QDir::AllEntries|QDir::NoDotAndDotDot|QDir::Hidden|QDir::System;
        if(QFileInfo::exists(main)&&(!QFileInfo(main).isDir()||!QDir(main).isEmpty(all)))
            fail("主档位置已有内容，无法安全恢复。");
        if(!QFileInfo(info).isFile()||QFileInfo(info).size()<=0||QFileInfo(info).size()>8*1024*1024)
            fail("缺少可用的本地存档摘要，无法核对缓存进度。");
        if(source.size()>512LL*1024*1024)fail("缓存主档过大，无法安全校验。");
        s.original=treeSignature(s.folder);
        for(auto it=s.original.begin();it!=s.original.end();++it)
            if(it.key().endsWith("_STARDEWVALLEYSAVETMP",Qt::CaseInsensitive))
                fail("存在未完成的存档临时文件，请先退出游戏并等待同步。");
        s.cachedMain=source.absoluteFilePath();
        s.cacheHash=digest(s.cachedMain);
        s.hint="本地主档不可用，已找到同账号的 Steam 缓存。";
    }catch(const Str &reason){s.hint=reason;}
}
QList<Slot> scan(const Context &c,bool includeCache){
    auto uid=account(c);
    QList<Slot> rows;
    for(auto slot:QDir(c.saves).entryList(QDir::Dirs|QDir::NoDotAndDotDot|QDir::NoSymLinks)){
        auto folder=safeJoin(c.saves,slot),main=safeJoin(folder,slot),info=safeJoin(folder,"SaveGameInfo");
        if(!QFileInfo::exists(main)&&!QFileInfo::exists(info)&&!QFileInfo::exists(main+"_old")&&!QFileInfo::exists(main+"_STARDEWVALLEYSAVETMP"))continue;
        Slot r;r.name=slot;r.uid=uid;r.folder=folder;
        if(!QFileInfo(main).isFile())r.status="主档异常";
        else if(!QFileInfo(info).isFile())r.status="缺少摘要";
        r.modified=QFileInfo(r.status.isEmpty()?main:folder).lastModified().toMSecsSinceEpoch();
        const auto file=link(c,slot,uid);
        if(uid=="?"){r.status="账号待确认";r.hint="无法读取 Steam 账号标记。";}
        else if(QFileInfo::exists(file)){
            auto record=read(file);
            if(record["slot"]!=slot||text(record,"steamAccount")!=uid||!record["packages"].isObject()||!record["profile"].isString())
                fail("存档关联记录异常 "+slot);
            r.profile=text(record,"profile");r.packages=record["packages"].toObject();
        }else if(!uid.isEmpty()&&QFileInfo::exists(link(c,slot,{}))){
            r.hint="旧记录没有 Steam 账号。请核对存档并重新分配。";
        }
        rows<<r;
    }
    auto steam=includeCache?steamRoot(c):Str();
    if(!steam.isEmpty())for(const auto &id:QDir(steam+"/userdata").entryList(QDir::Dirs|QDir::NoSymLinks|QDir::NoDotAndDotDot)){
        if(!id.contains(QRegularExpression("^[1-9][0-9]{0,9}$"))||id.toULongLong()>0xffffffffULL)continue;
        try{
            auto root=safeJoin(steam,"userdata/"+id+"/413150/ac/WinAppDataRoaming/StardewValley/Saves");
            for(const auto &slot:QDir(root).entryList(QDir::Dirs|QDir::NoSymLinks|QDir::NoDotAndDotDot)){
                auto folder=safeJoin(root,slot);
                if(!slot.contains(QRegularExpression("_[0-9]+$")))continue;
                if(QFileInfo(safeJoin(folder,slot)).isDir())folder=safeJoin(folder,slot);
                QFileInfo main(safeJoin(folder,slot));
                if(!main.isFile()||main.size()<=0)continue;
                bool matched=false;
                for(auto &s:rows)if(s.uid==id&&s.name.compare(slot,Qt::CaseInsensitive)==0&&s.status=="主档异常"){
                    matchCache(s,main);
                    matched=true;break;
                }
                if(matched)continue;
                Slot r;r.live=false;r.cached=true;r.name=slot;r.folder=folder;r.uid=id;r.modified=main.lastModified().toMSecsSinceEpoch();
                r.status="Steam 缓存";r.hint="此账号的 Steam 缓存仅供查看。请在游戏目录确认主档后再分配。";rows<<r;
            }
        }catch(const Str &){}
    }
    if(account(c)!=uid)fail("Steam 存档账号已切换，请刷新。");
    std::sort(rows.begin(),rows.end(),[](const Slot &a,const Slot &b){return a.live!=b.live?a.live:a.modified>b.modified;});
    return rows;
}
Keys missing(const Context &c,const Slot &s,const Keys &installed){
    Keys out;
    for(auto key:s.packages.keys()){
        const auto group=c.entries[key]["group"].toString();
        if(!installed.contains(key)&&!c.hidden.contains(key)&&(group=="expansion"||group=="optional"))out<<label(c,key);
    }
    return out;
}
QMap<Str,Str> xmlFields(const QByteArray &raw,const Keys &keys,const Str &root,bool readPlayer){
    QXmlStreamReader xml(raw);
    QMap<Str,Str> fields;
    bool sawPlayer=false;
    if(!xml.readNextStartElement()||(!root.isEmpty()&&xml.name()!=root))return {};
    while(xml.readNextStartElement()){
        auto k=xml.name().toString();
        if(readPlayer&&k=="player"){
            if(sawPlayer)return {};
            sawPlayer=true;
            while(xml.readNextStartElement()){
                auto field=xml.name().toString();
                if(field=="name"||field=="farmName"){
                    if(fields.contains(field))return {};
                    fields[field]=xml.readElementText();
                }else xml.skipCurrentElement();
            }
        }else if(keys.contains(k)){
            if(fields.contains(k))return {};
            fields[k]=xml.readElementText();
        }else xml.skipCurrentElement();
    }
    while(!xml.atEnd())xml.readNext();
    return xml.hasError()?QMap<Str,Str>{}:fields;
}
void validateSave(const Slot &s,const QByteArray &raw,const QByteArray &summary){
    const auto save=xmlFields(raw,{"uniqueIDForThisGame","year","currentSeason","dayOfMonth"},"SaveGame",true);
    const auto info=xmlFields(summary,{"name","farmName","yearForSaveGame","seasonForSaveGame","dayOfMonthForSaveGame"},"Farmer");
    if(save.isEmpty()||info.isEmpty())fail("主档或存档摘要的 XML 不完整。");
    if(save.value("uniqueIDForThisGame")!=s.name.section('_',-1))
        fail("主档中的世界编号与存档目录不一致。");
    for(const Str &field:Keys{"name","farmName"})
        if(save.value(field).trimmed().isEmpty()||save.value(field)!=info.value(field))
            fail("主档中的玩家或农场名称与摘要不一致。");
    const auto season=Keys{"spring","summer","fall","winter"}.indexOf(save.value("currentSeason"));
    const int year=save.value("year").toInt(),day=save.value("dayOfMonth").toInt();
    if(year<1||day<1||day>28||season<0||info.value("yearForSaveGame").toInt()!=year||
       info.value("seasonForSaveGame")!=Str::number(season)||info.value("dayOfMonthForSaveGame").toInt()!=day)
        fail("主档的年份、季节或日期与摘要不一致。");
}
Obj listSaves(const Context &c,const Str &name){
    Arr rows,people;
    Obj revisions;
    Keys profiles;
    QList<Keys> packages;
    for(auto n:names(c)){
        try{
            auto st=state(c,n);auto saved=current(c,n);
            if(state(c,n)!=st)continue;
            revisions.insert(n,st["current"]); profiles<<n;packages<<saved["packages"].toObject().keys();
        }catch(const Str &){}
    }
    auto live=account(c);
    auto items=scan(c,true);
    auto nick=nicknames(steamRoot(c));
    Keys accounts{live};
    for(const auto &s:items)if(!accounts.contains(s.uid))accounts<<s.uid;
    auto display=[&](const Str &id)->Str{
        if(id=="?")return "账号待确认";
        if(id.isEmpty())return "本地 · 无标记";
        auto tail=id.right(4);
        for(auto k:accounts)if(k!=id&&k.endsWith(tail))tail=id;
        return nick.value(id,"Steam")+" · "+tail;
    };
    for(auto id:accounts)people.append(Obj{{"uid",id},{"label",display(id)}});
    for(const auto &s:items){
        Str title=s.name,progress,status=s.status;
        try{
            auto path=safeJoin(s.folder,"SaveGameInfo");
            if(QFileInfo(path).isFile()&&QFileInfo(path).size()<8*1024*1024){
                auto fields=xmlFields(bytes(path),{"name","farmName","yearForSaveGame","seasonForSaveGame","dayOfMonthForSaveGame"});
                Keys parts{fields["farmName"],fields["name"]};parts.removeAll("");
                if(!parts.isEmpty())title=parts.join(" · ");
                int year=fields["yearForSaveGame"].toInt(),month=fields.value("seasonForSaveGame","-1").toInt(),day=fields["dayOfMonthForSaveGame"].toInt();
                if(year>0&&month>=0&&month<4&&day>0&&day<=28)progress=Str("第 %1 年  %2 %3 日").arg(year).arg(Str("春夏秋冬").at(month)).arg(day);
            }
        }catch(const Str &){}
        Arr absent;
        if(!s.readonly())for(auto p:packages)absent.append(array(missing(c,s,p)));
        if(status.isEmpty()&&!s.profile.isEmpty()&&!s.readonly()){
            if(!profiles.contains(s.profile))status="配置不可用";
            else if(!absent.at(profiles.indexOf(s.profile)).toArray().isEmpty())status="缺少扩展";
        }
        if(status.isEmpty()&&!s.hint.isEmpty())status="旧关联待确认";
        rows.append(Obj{{"key",s.key()},{"slot",s.name},{"stamp",s.ticket()},{"account",s.uid},{"label",display(s.uid)},{"farm",title},
            {"progress",progress},{"modified",QDateTime::fromMSecsSinceEpoch(s.modified).toString("yyyy-MM-dd HH:mm")},
            {"live",s.live},{"cached",s.cached},{"recoverable",s.recoverable()},
            {"readonly",s.readonly()},{"complete",s.live&&s.status.isEmpty()},
            {"linked",s.readonly()?Str():s.profile},{"hint",s.hint},{"status",status},{"missing",absent}});
    }
    const auto backups=safeJoin(c.home,"backups");
    return {{"rows",rows},{"profiles",array(profiles)},{"revisions",revisions},{"active",name},{"accounts",people},
            {"current",display(live)},{"backups",QFileInfo(backups).isDir()?backups:Str()}};
}
Str backup(const Context &c,const QList<Slot> &items,const Str &name,const Str &reason){
    const auto folder=safeJoin(c.home,"backups/"+(name.isEmpty()?"_unassigned":name));
    QTemporaryDir stage;
    if(!stage.isValid())fail("无法建立备份暂存目录。");
    write(stage.filePath("farmmods-backup.json"),{{"format",1},{"account",items.first().uid},{"profile",name},{"reason",reason}});
    if(!name.isEmpty()&&!QFile::copy(safeJoin(releasePath(c,name),"profile.json"),stage.filePath("profile.json")))fail("配置清单无法备份。");
    for(const auto &s:items){
        ensure(c,s.uid);
        const auto file=link(c,s.name,s.uid);
        if(QFileInfo::exists(file)&&(!QDir().mkpath(stage.filePath("save-links"))||!QFile::copy(file,stage.filePath("save-links/"+QFileInfo(file).fileName()))))
            fail("无法备份存档关联。");
        copyTree(s.folder,stage.filePath("Saves/"+s.name));
    }
    const Str dest=folder+"/"+QDateTime::currentDateTime().toString("yyyyMMdd-HHmmss-")+reason+"-"+QUuid::createUuid().toString(QUuid::Id128).left(8)+".zip";
    zip(c,stage.path(),dest);
    ensure(c,items.first().uid);
    c.log("已备份 "+Str::number(items.size())+" 个存档。");
    return dest;
}
Str nativePath(const Str &path){
    const auto p=QDir::toNativeSeparators(path);
    return p.size()>245&&p.at(1)==':'?Str("\\\\?\\")+p:p;
}
Str restoreCached(const Context &c,const Slot &s){
    if(!s.recoverable())fail("只有当前账号主档缺失且有同名 Steam 缓存的存档可以恢复。");
    const auto main=safeJoin(s.folder,s.name),info=safeJoin(s.folder,"SaveGameInfo");
    const SaveReadLock marker(safeJoin(c.saves,"steam_autocloud.vdf")),cache(s.cachedMain),summary(info);
    ensure(c,s.uid);
    if(treeSignature(s.folder)!=s.original||digest(s.cachedMain)!=s.cacheHash)
        fail("存档或缓存已变化，请刷新后重新确认。");

    c.log("正在备份并校验原存档目录…");
    const auto profile=names(c).contains(s.profile)?s.profile:Str();
    const auto archive=backup(c,{s},profile,"steam-restore");
    try{
        const SaveReadLock saved(archive);
        QTemporaryDir check;
        if(!check.isValid())fail("无法创建备份校验目录。");
        unpack(c,archive,check.path(),true);
        const auto copy=safeJoin(check.path(),"Saves/"+s.name);
        if(treeSignature(copy)!=s.original)fail("备份与原存档目录不一致。");

        c.log("正在核对缓存主档、农场和游戏进度…");
        const auto raw=bytes(s.cachedMain);
        if(sha(raw)!=s.cacheHash)fail("Steam 缓存已变化，请刷新后重试。");
        validateSave(s,raw,bytes(safeJoin(copy,"SaveGameInfo")));
        QTemporaryDir stage(QFileInfo(c.saves).absolutePath()+"/.farmmods-restore-XXXXXX");
        if(!stage.isValid())fail("无法在存档所在磁盘暂存主档。");
        const auto staged=stage.filePath(s.name);
        writeBytes(staged,raw);
        if(digest(staged)!=s.cacheHash)fail("暂存主档的内容校验失败。");

        checkIdle(c);
        ensure(c,s.uid);
        if(safeJoin(c.saves,s.name)!=s.folder||treeSignature(s.folder)!=s.original)
            fail("本地存档已变化，请刷新后重试。");
        // Never replace an existing file. Remove only a confirmed empty
        // placeholder, then use a same-volume, no-replace rename.
        const auto from=nativePath(staged),to=nativePath(main);
        const bool placeholder=s.original.value(s.name)=="dir";
        if(placeholder&&!QDir().rmdir(main))fail("主档位置已被占用或目录不为空。");
        if(!MoveFileExW(reinterpret_cast<LPCWSTR>(from.utf16()),reinterpret_cast<LPCWSTR>(to.utf16()),MOVEFILE_WRITE_THROUGH)){
            if(placeholder&&!QFileInfo::exists(main)&&!QDir().mkdir(main))
                fail("无法写入主档或还原空目录，请检查备份。");
            fail("无法写入主档，目标已存在或目录不可写。");
        }
    }catch(const Str &reason){
        fail(reason+" 恢复已停止，备份位于 "+archive);
    }
    return archive;
}
void bindSlot(const Context &c,const Slot &s,const Str &name,const Str &profile){
    ensure(c,s.uid);
    Obj packages=s.packages;
    if(packages.isEmpty()&&s.profile.isEmpty()&&!profile.isEmpty()){
        packages=current(c,profile)["packages"].toObject();
        auto raw=bytes(safeJoin(s.folder,s.name)).toLower();
        for(auto key:Keys{"3753","5787","7286","8587","12369"})
            for(QJsonValue component:c.entries[key]["components"].toArray())
                if(!packages.contains(key)&&raw.contains(component["uniqueId"].toString().toLower().toUtf8()))packages[key]="unknown";
    }
    ensure(c,s.uid);
    write(link(c,name,s.uid),{{"slot",name},{"steamAccount",s.uid},{"profile",profile},{"packages",packages}});
}
Str cloneSlot(const Context &c,const Slot &s,const Str &name){
    auto match=QRegularExpression("^(.+)_([0-9]+)$").match(s.name);
    if(!match.hasMatch()||!s.status.isEmpty())fail("只支持复制完整的标准农场存档。");
    Str id,target;
    do{
        id=Str::number(1000000000+QRandomGenerator::system()->bounded(1000000000));
        target=match.captured(1)+"_"+id;
    }while(!QDir(c.saves).entryList(Keys{"*_"+id},QDir::Dirs).isEmpty()||QFileInfo::exists(link(c,target,s.uid)));
    QTemporaryDir temp(QFileInfo(c.saves).absolutePath()+"/.farmmods-XXXXXX");
    if(!temp.isValid())fail("无法暂存副本。");
    auto stage=temp.filePath(target);
    copyTree(s.folder,stage);
    for(auto file:Keys{s.name,"SaveGameInfo"})if(QFileInfo::exists(stage+"/"+file+"_STARDEWVALLEYSAVETMP"))fail("存档含未完成的临时文件。");
    const Str key="uniqueIDForThisGame";
    for(auto suffix:Keys{"","_old"}){
        auto path=stage+"/"+s.name+suffix;
        if(!QFileInfo::exists(path))continue;
        auto data=bytes(path);
        auto marker=QByteArray("<uniqueIDForThisGame>")+match.captured(2).toUtf8()+"</uniqueIDForThisGame>";
        if(data.count(marker)!=1||xmlFields(data,{key},"SaveGame")[key]!=match.captured(2))fail("存档世界编号不匹配。");
        data.replace(marker,QByteArray("<uniqueIDForThisGame>")+id.toUtf8()+"</uniqueIDForThisGame>");
        if(xmlFields(data,{key},"SaveGame")[key]!=id)fail("副本校验失败。");
        writeBytes(path,data);
        if(!QFile::rename(path,stage+"/"+target+suffix))fail("副本重命名失败。");
    }
    checkIdle(c);
    bindSlot(c,s,target,name);
    try{
        ensure(c,s.uid);
        if(!QDir().rename(stage,safeJoin(c.saves,target)))fail("副本发布失败。");
    }catch(...){QFile::remove(link(c,target,s.uid));throw;}
    return target;
}
} // namespace save_detail
using namespace save_detail;
void checkIdle(const Context &c){
    QFile lease(safeJoin(c.home,"savelink.running"));
    if(lease.exists()&&!lease.open(QFile::ReadWrite|QFile::ExistingOnly))fail("当前游戏正在使用存档，请先退出游戏。");
    auto handle=CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS,0);
    if(handle==INVALID_HANDLE_VALUE)fail("无法检查游戏运行状态。");
    auto close=qScopeGuard([&]{CloseHandle(handle);});
    PROCESSENTRY32W p{};p.dwSize=sizeof p;
    if(!Process32FirstW(handle,&p))fail("无法读取游戏运行状态。");
    do{
        if(Keys{"StardewModdingAPI.exe","Stardew Valley.exe"}.contains(Str::fromWCharArray(p.szExeFile),Qt::CaseInsensitive))
            fail("请先退出星露谷物语，再操作存档。");
    }while(Process32NextW(handle,&p));
}
void beforeChange(Context &c,const Str &name,const Str &action){
    checkIdle(c);
    const auto id=account(c);ensure(c,id);
    QList<Slot> items;
    for(const auto &s:scan(c,false))if(s.profile==name)items<<s;
    if(!items.isEmpty())backup(c,items,name,action);
    ensure(c,id);
}
Keys saveWarnings(const Context &c,const Str &name,const Keys &packageKeys){
    Keys warnings;
    auto maps=strings(c.rules["risky"]);
    auto map=[&](const Keys &p){
        Keys labels;
        for(auto k:maps)if(p.contains(k))labels<<label(c,k);
        return labels.isEmpty()?Str("不替换农场"):labels.join("、");
    };
    ensure(c,account(c));
    for(const auto &s:scan(c,false))if(s.profile==name){
        auto old=map(s.packages.keys()),now=map(packageKeys);
        if(old!=now)warnings<<s.name+" 的农场地图将从「"+old+"」改为「"+now+"」，建筑和作物可能错位。建议先复制存档。";
        auto absent=missing(c,s,packageKeys+maps);
        if(!absent.isEmpty())warnings<<s.name+" 缺少 "+absent.join("、");
    }
    return warnings;
}
Obj savesHandle(Context &c,const Str &op,const Obj &data){
    auto name=text(data,"name");
    if(op=="saves.list")return listSaves(c,name);
    if(op=="saves.history"||op.endsWith("Backup"))return manageBackups(c,op,data);
    checkIdle(c);
    auto target=text(data,"target");
    if(!text(data,"expected").isEmpty()&&state(c,name)["current"]!=data["expected"])fail("当前配置已变化。");
    for(const auto &s:scan(c,true))if(s.key()==text(data,"key")){
        if(s.uid!=text(data,"account")||s.ticket()!=text(data,"stamp"))fail("存档或缓存已变化，请刷新。");
        if(op=="saves.restore"){
            const auto archive=restoreCached(c,s);
            return merge(listSaves(c,name),{{"selected",s.name},{"backup",archive},
                {"message","已从 Steam 缓存恢复主档。原目录已备份并校验，可在「备份目录」查看。"}});
        }
        if(s.readonly())fail("存档只读，无法执行此操作。");
        if(op=="saves.bind"||op=="saves.clone"){
            if(!s.status.isEmpty()||state(c,target)["current"]!=data["targetRevision"])fail("存档不完整或目标配置已更改。");
        }
        Str selected=s.name,msg;
        if(op=="saves.clone"){
            selected=cloneSlot(c,s,target);msg="已创建独立副本并关联到「"+target+"」。";
        }else if(op=="saves.backup"){
            msg="已备份并校验 "+QFileInfo(backup(c,{s},s.profile,"manual")).fileName();
        }else if(op=="saves.bind"||op=="saves.unbind"){
            if(op=="saves.unbind")target.clear();
            if(s.profile!=target){
                if(!s.profile.isEmpty())backup(c,{s},s.profile,"reassign");
                bindSlot(c,s,s.name,target);
            }
            msg=target.isEmpty()?"已解除关联，原存档保留。":"已关联到「"+target+"」。";
        }else fail("未知存档操作。");
        return merge(listSaves(c,name),{{"selected",selected},{"message",msg}});
    }
    fail("找不到该存档，请刷新。");
}
}
