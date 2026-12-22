#include "upstream_updates.h"
#include <future>

namespace farm::upstream {
Str Report::summary() const {
    if (revision.isEmpty()) return "未能完成配置检查。";
    if (!count && issues.isEmpty()) return "当前配置没有已安装的模组。";
    Str message;
    if (!changes.isEmpty()) message=Str("有 %1 项需要关注，%2 项待应用").arg(changes.size()).arg(ready.size());
    else message=issues.isEmpty()?"没有发现可识别的稳定新版":"已响应的来源没有发现新版";
    return Str("已检查 %1 个包，%2。").arg(count).arg(message)+(issues.isEmpty()?"":"部分来源不可用。");
}
namespace {
Obj options(const Obj &input) {
    const Obj defaults{{"startup",true},{"hours",12},{"prepare",true},{"upstream",true}};
    const auto settings=merge(defaults,input);
    if (settings.size()!=defaults.size() || !QList<int>{0,6,12,24,48,168}.contains(settings["hours"].toInt(-1)) ||
        !settings["startup"].isBool() || !settings["prepare"].isBool() || !settings["upstream"].isBool())
        fail("模组更新设置无效。");
    return settings;
}
Obj preferences(const Context &c) {
    try {return options(read(c.home+"/update-settings.json"));}
    catch (const Str &) {return options({});}
}
Arr versions(const Obj &history,const Obj &base) {
    const auto record=history["packages"][token(base)].toObject();
    if (!record.isEmpty() && record["base"]!=base["sha256"])
        fail("仓库中同编号模组的原始文件不同，无法使用这份版本历史。");
    const auto list=record["versions"].toArray();
    Arr result;
    for (auto i=list.size();i>0;--i) if (list.at(i-1)["sha256"]!=base["sha256"]) result.append(list.at(i-1));
    result.append(base);
    return result;
}
Obj versionRows(const Context &c,const Obj &saved,const Obj &history,const Str &key,const Str &title) {
    const auto base=c.entries[key].toObject(),pin=saved["overrides"][key].toObject();
    auto hash=saved["hashes"][key].toString();
    if (hash.isEmpty() && saved["packages"].toObject().contains(key)) hash=text(pin.isEmpty()?base:pin,"sha256");
    auto choices=versions(history,base);
    const auto def=history["packages"][key]["defaultSha256"].toString(choices.first().toObject()["sha256"].toString());
    if (!pin.isEmpty() && std::none_of(choices.cbegin(),choices.cend(),[&](const QJsonValue &e){return e["sha256"]==hash;}))
        choices.prepend(pin);
    Arr rows;
    for (const QJsonValue e:choices) {
        Keys labels;
        if (e["sha256"]==hash) labels<<"已安装";
        if (e["sha256"]==def) labels<<"默认";
        if (e["sha256"]==base["sha256"] && choices.size()>1) labels<<"初始版";
        const auto size=e["bytes"].toDouble();
        const auto id=fileId(e.toObject()).toInteger();
        rows.append(Obj{{"version",e["version"]},{"sha",e["sha256"]},{"installed",e["sha256"]==hash},
            {"status",labels.isEmpty()?Str("历史版"):labels.join(" · ")},{"fileName",e["fileName"]},
            {"fileId",id?Str::number(id):Str("—")},
            {"size",size<1000000?Str::number(size/1000,'f',1)+" KB":Str::number(size/1000000,'f',2)+" MB"}});
    }
    const bool missing=base["missing"].toBool() || !base["missing"].toArray().isEmpty() || base["unavailable"].toBool();
    return {{"key",key},{"label",title},{"rows",rows},{"missing",missing}};
}
bool isMain(const Context &c,const Str &key) {
    return c.entries.contains(key) && !key.startsWith('z') && key!="2400";
}
struct Review {
    Str name, rev, action, ticket;
    Keys selected;
    Obj history;
    Arr packages;
};
Obj inspect(Context &c,const Str &name,const Str &rev,const Obj &data,Review &review) {
    review={};
    const auto key=text(data,"key"),action=text(data,"action");
    if (!Keys{"repairAll","repair","history"}.contains(action)) fail("请重新选择模组操作。");
    if (action!="repairAll" && !isMain(c,key)) fail("未找到所选模组。");
    const auto saved=current(c,name),installed=saved["packages"].toObject();
    Keys selected;
    if(action=="repairAll")selected=installed.keys();
    if(action=="repair"){
        selected=data.contains("keys")?strings(data["keys"]):Keys{key};
        if(!selected.contains(key))fail("请重新检查要重装的模组。");
        for(const auto &id:selected)
            if(!installed.contains(id)||!isMain(c,id))fail("当前配置未安装该模组。"+id);
    }
    if(action!="history"&&selected.isEmpty())fail("没有可重新安装的模组。");
    Str warning;
    Obj history;
    try {history=loadHistory(c,true);}
    catch (const Str &) {
        if (action!="history" || !repository::s3(c.storage)) throw;
        history=loadHistory(c,false);
        warning="无法刷新 S3，仅显示本机记录。请恢复连接并刷新后再安装。";
    }
    Arr packages;
    if (action=="history") {
        packages.append(versionRows(c,saved,history,key,label(c,key)+"  ·  "+text(c.entries[key].toObject(),"name")));
        if (installed.contains(key)) {
            const auto p=plan(c,{key},saved["chinese"].toBool(),saved,saved["overrides"].toObject(),true);
            for (const QJsonValue z:p.patches) {
                const auto id=token(z.toObject());
                if (saved["hashes"].toObject().contains(id) && saved["translations"].toArray().contains(z["fileId"]))
                    packages.append(versionRows(c,saved,history,id,"汉化  ·  "+z["name"].toString()));
            }
            for (const QJsonValue e:p.packages) {
                const auto id=token(e.toObject());
                if (id!=key && c.hidden.contains(id) && saved["hashes"].toObject().contains(id))
                    packages.append(versionRows(c,saved,history,id,"前置  ·  "+label(c,id)));
            }
        }
    }
    const auto ticket=staging::id();
    if (warning.isEmpty()) review={name,rev,action,ticket,selected,history,packages};
    const auto subject=action=="repairAll"?Str("全部 %1 个模组（含前置）").arg(installed.size()):label(c,key);
    return {{"ticket",ticket},{"subject",subject},{"installed",installed.contains(key)},{"warning",warning},
            {"packages",packages},{"storage",repository::label(c.storage)}};
}
void checkSaves(const Context &c,const Str &name,const Plan &p) {
    Keys keys;
    for (const auto e:p.packages) keys<<token(e.toObject());
    const auto warnings=saveWarnings(c,name,keys);
    if (!warnings.isEmpty()) fail("存在未解决的存档兼容问题。\n"+warnings.join('\n'));
}
Obj confirm(Context &c,const Str &op,const Str &name,const Str &rev,const Obj &data,const Review &review) {
    if (review.ticket.isEmpty() || review.name!=name || review.rev!=rev || review.ticket!=text(data,"ticket"))
        fail("配置、仓库或选择已变化，请重新打开确认窗口。");
    if (loadHistory(c,true)!=review.history) fail("仓库版本清单已变化，请刷新并重新确认。");
    checkIdle(c);
    c.history=review.history;
    auto saved=current(c,name);
    const auto installed=installedPlan(c,saved);
    auto roots=installed.roots;
    auto pins=installed.overrides;
    auto hashes=saved["hashes"].toObject();
    QSet<Str> force;
    Str action,message;
    if (op=="mods.install" && review.action=="history") {
        const auto key=text(data,"key"),hash=text(data,"sha");
        int matches=0;
        for (const QJsonValue pkg:review.packages) if (pkg["key"]==key && !pkg["missing"].toBool())
            for (const QJsonValue row:pkg["rows"].toArray())
                if (row["sha"]==hash && !row["installed"].toBool()) ++matches;
        if (matches!=1) fail("请选择可安装的版本。");
        if (!byToken(installed).contains(key)) {
            if (!isMain(c,key) || c.hidden.contains(key)) fail("请先将对应的主模组和配套内容加入配置。");
            const auto group=sections(c).value(key).toObject();
            const auto owner=text(group,"parent");
            if (!owner.isEmpty() && !roots.contains(owner)) roots.append(owner);
            if (group["single"].toBool())
                for (const auto &sibling:strings(group["items"]))
                    if (roots.contains(sibling)) fail("此操作将替换已选子模组，请先在主界面调整选择。");
            roots.append(key);
        }
        const auto base=c.entries[key].toObject();
        Obj chosen;
        for (const QJsonValue row:versions(review.history,base)) if (row["sha256"]==hash) chosen=row.toObject();
        if (chosen.isEmpty()) fail("所选版本已变化或不在当前仓库中。");
        pins.remove(key);
        if (chosen["sha256"]!=base["sha256"]) pins[key]=chosen;
        hashes[key]=hash; // keep an explicitly selected original even for a fresh install
        message="已安装 "+text(chosen,"version");action="version";
    } else if (op=="mods.reinstall" && (review.action=="repair" || review.action=="repairAll")) {
        for (const auto &key:saved["packages"].toObject().keys())
            if (review.selected.contains(key)) force.insert(key);
        if (force.isEmpty()) fail("没有可重新安装的模组。");
        for (const auto z:installed.patches) {
            if (force.contains(staging::archiveTarget(c,z.toObject())) || force.contains(staging::patchOwner(c,z.toObject())))
                force.insert(token(z.toObject()));
        }
        for (const auto &key:std::as_const(force)) {
            const auto base=c.entries[key].toObject(),currentDefault=latest(c,base);
            pins.remove(key);
            for (const QJsonValue e:versions(review.history,base))
                if (e["sha256"]!=base["sha256"] && e["sha256"]==currentDefault["sha256"]) pins[key]=e;
            hashes[key]=currentDefault["sha256"];
        }
        message="已重新安装";action="reinstall";
    } else fail("请重新选择模组操作。");
    saved["hashes"]=hashes;saved["overrides"]=pins;
    const auto p=plan(c,roots,installed.chinese,saved);
    if (action=="version" && byToken(p)[text(data,"key")].toObject()["sha256"]!=data["sha"])
        fail("所选版本与当前配置不匹配。");
    checkSaves(c,name,p);
    auto result=deploy(c,name,p,rev,action,{},force);
    result["message"]=message+" · "+text(result,"message");result["refresh"]=true;
    return result;
}

Obj exportFiles(Context &c,const Str &name,const Str &key) {
    if (!isMain(c,key)) fail("请选择要导出的模组。");
    const auto saved=current(c,name);
    c.history=loadHistory(c,!c.offline);
    Keys list{key};
    for (const auto &id:strings(c.entries.value(key).toObject()["translationFileIds"])) list.append("z"+id);
    for (const auto &id:list) {
        const auto base=c.entries.value(id).toObject();
        if (base.isEmpty()) fail("缺少归档记录 "+id);
        const auto entry=saved["hashes"].toObject().contains(id) || saved["packages"].toObject().contains(id) ||
                         saved["overrides"].toObject().contains(id)
                         ?merge(base,saved["overrides"][id].toObject()):latest(c,base);
        checkPackage(entry);
        const auto dest=safeJoin(c.home,"exports/"+id+"/"+text(entry,"fileName"));
        const auto valid=[&](const Str &path) {
            return QFileInfo(path).isFile() && QFileInfo(path).size()==entry["bytes"].toInteger() &&
                   digest(path)==text(entry,"sha256");
        };
        if (QFileInfo::exists(dest)) {
            if (!valid(dest)) fail("导出目录里已有内容不同的同名文件，请先移走。");
            continue;
        }
        QTemporaryDir temp;
        if (!temp.isValid()) fail("无法创建导出临时目录。");
        const auto path=obtain(c,entry,temp.path());
        const auto part=QFileInfo(dest).absolutePath()+"/"+staging::id()+".part";
        const auto cleanup=qScopeGuard([&]{QFile::remove(part);});
        staging::copyFile(path,part);
        if (!valid(part) || !QFile::rename(part,dest)) fail("导出文件不完整或无法写入。");
        c.log("已导出  "+dest);
    }
    return {{"message",Str("已导出 %1 个文件，未修改配置。").arg(list.size())},
            {"folder",QUrl::fromLocalFile(c.home+"/exports").toString()}};
}

Obj apply(Context &c,const Str &name,const Report &r) {
    if (r.ready.isEmpty()) fail("没有通过检查的更新。");
    checkIdle(c);
    const auto saved=current(c,name);
    const auto before=installedPlan(c,saved);
    const auto after=plan(c,before.roots,before.chinese,saved,merge(before.overrides,r.pins),true);
    const auto previous=byToken(before),next=byToken(after);
    if (previous.keys()!=next.keys()) fail("前置组合已变化，请重新检查。");
    checkSaves(c,name,after);
    Obj prepared,records;
    Arr custom;
    for (auto i=r.ready.cbegin();i!=r.ready.cend();++i) {
        const auto key=i.key();
        const auto base=c.entries.value(key).toObject(),old=previous[key].toObject(),pin=r.pins[key].toObject();
        if (old.isEmpty() || old["sha256"]==pin["sha256"] || next[key]["sha256"]!=pin["sha256"] ||
            digest(i.value()->path)!=text(pin,"sha256")) fail("临时包或安装状态已变化，请重新检查。");
        prepared[key]=i.value()->path;
        Arr list;
        if (before.overrides.contains(key)) list.append(archivePin(before.overrides[key].toObject()));
        list.append(pin);
        records[key]=Obj{{"base",base["sha256"]},{"versions",list}};
        if (base["custom"].toBool()) custom.append(customEntry(base));
    }
    const auto publish=[&] {
        for (auto it=prepared.constBegin();it!=prepared.constEnd();++it) {
            if (!verifyArchive(c,previous[it.key()].toObject())) fail("旧包未入库，无法确保回滚。"+it.key());
            putArchive(c,next[it.key()].toObject(),it.value().toString());
        }
        if (!custom.isEmpty()) publishCustom(c,custom);
        publishVersions(c,records,[&](const Obj &history) {
            for (auto it=r.approved.begin();it!=r.approved.end();++it)
                if (!approvedRevision(history,c.entries.value(it.key()).toObject(),
                    previous[it.key()].toObject(),it.value().toObject())) fail("仓库汉化修订已变化，请重新检查更新。");
        });
    };
    auto result=deploy(c,name,after,r.revision,"update",{},{},prepared,publish);
    result["message"]="已应用更新并同步到"+repository::label(c.storage)+" · "+text(result,"message");
    return result;
}

struct ScanProgress {
    QMutex mutex;
    Str message="正在读取已应用的配置…";
    std::shared_ptr<std::atomic_bool> cancel=std::make_shared<std::atomic_bool>(false);
};
struct Service {
    Review review;
    Reports reports;
    std::future<Reports> job;
    std::shared_ptr<ScanProgress> progress;
    Str context,notice;
    bool all=false;

    void clear() {
        if (job.valid()) progress->cancel->store(true);
        review={};reports.clear();notice.clear();
    }
    void collect() {
        if (!job.valid() || job.wait_for(std::chrono::seconds(0))!=std::future_status::ready) return;
        Reports fresh;
        try {fresh=job.get();}
        catch (const Str &msg) {notice=msg;return;}
        catch (...) {notice="检查失败，请稍后重试。";return;}
        if (*progress->cancel) {notice="本次检查已取消。";return;}
        if (all) for (const auto &name:reports.keys()) if (!fresh.contains(name)) reports.remove(name);
        for (auto i=fresh.cbegin();i!=fresh.cend();++i) {
            auto old=reports.find(i.key());
            if (old!=reports.end() && !old->ready.isEmpty() && (i->revision.isEmpty() ||
                (old->revision==i->revision && !i->issues.isEmpty() && i->changes.isEmpty())))
                old->notice="检查未完成，已保留上次待确认的更新。"+i->issues.join(" / ");
            else reports.insert(i.key(),i.value());
        }
    }
    void start(Context c,const Str &name,Obj settings,const Obj &data) {
        if (job.valid()) fail("正在检查，请稍候。");
        if (data["prepare"].isBool()) settings["prepare"]=data["prepare"];
        if (data["s3Only"].toBool()) settings["upstream"]=false;
        all=data["allProfiles"].toBool();
        const Keys profiles=all?names(c):Keys{name};
        notice={};
        progress=std::make_shared<ScanProgress>();
        c.stop=progress->cancel;
        c.log=[state=progress](const Str &msg) {
            QMutexLocker lock(&state->mutex);
            state->message=msg;
        };
        job=std::async(std::launch::async,[ctx=std::move(c),profiles,settings]() mutable {
            return scan(ctx,profiles,settings);
        });
    }
    Obj status(const Str &name,const Obj &settings) const {
        Keys others;
        qsizetype total=0;
        for (auto it=reports.begin();it!=reports.end();++it) {
            total+=it->changes.size();
            if (it.key()!=name && !it->changes.isEmpty()) others.append(it.key());
        }
        const auto found=reports.constFind(name);
        const Report empty;
        const auto &r=found==reports.cend()?empty:found.value();
        Str summary=found==reports.cend()?Str("尚未检查。点击「检查新版」核对当前配置的模组、前置和汉化。"):r.checked+r.summary();
        const bool stopping=job.valid() && *progress->cancel;
        if (job.valid()) {
            QMutexLocker lock(&progress->mutex);
            summary=stopping?"正在停止检查，等待当前文件处理完毕…":progress->message;
        }
        return {{"options",settings},{"running",job.valid()},{"notice",r.notice.isEmpty()?notice:r.notice},
                {"ticket",found==reports.cend()?Str{}:r.ticket},{"ready",r.ready.size()},{"changes",r.changes},
                {"issues",array(r.issues)},{"runtime",r.runtime},{"others",array(others)},{"total",total},
                {"summary",summary},{"stopping",stopping}};
    }
};
Service &service() {
    static Service instance;
    return instance;
}
} // namespace

Obj update(Context &c,const Str &op,const Obj &data) {
    auto &s=service();
    const auto name=text(data,"name"),rev=text(data,"expected");
    auto settings=preferences(c);
    auto syncScope=[&] {
        const auto scope=stamp(Arr{c.home,c.folder,c.game,c.storage,settings.value("upstream")});
        if (scope!=s.context) {s.clear();s.context=scope;}
    };
    syncScope();
    s.collect();
    if (name.isEmpty() || rev.isEmpty() || text(state(c,name),"current")!=rev) fail("配置已变化，请刷新后重试。");
    auto report=s.reports.constFind(name);
    if (report!=s.reports.cend() && !report->revision.isEmpty() && report->revision!=rev) {
        s.reports.remove(name);
        report=s.reports.cend();
    }
    if (op=="mods.inspect") return inspect(c,name,rev,data,s.review);
    if (op=="mods.export") return exportFiles(c,name,text(data,"key"));
    if (op=="mods.apply" || op=="mods.install" || op=="mods.reinstall") {
        Obj result;
        if (op=="mods.apply") {
            if (s.job.valid() || report==s.reports.cend() || report->ticket!=text(data,"ticket") || report->revision!=rev)
                fail("检查结果已变化，请重新核对待应用更新。");
            result=apply(c,name,report.value());
        } else result=confirm(c,op,name,rev,data,s.review);
        s.review={};s.reports.remove(name);
        return result;
    }
    if (op=="mods.cancel") {
        if (s.job.valid()) s.progress->cancel->store(true);
    } else if (op=="mods.check") s.start(c,name,settings,data);
    else if (op=="mods.preferences") {
        if (s.job.valid()) fail("请等待检查结束后再修改设置。");
        if (!data["options"].isObject()) fail("模组更新设置无效。");
        settings=options(data["options"].toObject());
        write(safeJoin(c.home,"update-settings.json"),settings);
        syncScope();
    } else if (op!="mods.status") fail("未知模组操作。");
    return s.status(name,settings);
}
} // namespace farm::upstream

namespace farm {
void shutdownUpdates() {
    auto &s=upstream::service();
    s.clear();
    if (s.job.valid()) s.job.wait();
    s.collect();
}
} // namespace farm
