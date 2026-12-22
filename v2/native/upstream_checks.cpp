#include "upstream_updates.h"

namespace farm::upstream {
namespace {
const QRegularExpression stable(R"(^[vV]?([0-9]{1,8}(?:\.[0-9]{1,8}){0,3})(?:\+[\w.-]+)?$)");

Obj preferred(const Obj &history,const Obj &base,const Obj &old) {
    const auto record=history["packages"][token(base)].toObject();
    if (record["base"]!=base["sha256"]) return {};
    const auto versions=record["versions"].toArray();
    for (qsizetype i=versions.size();i>0;--i) {
        const auto pin=versions.at(i-1).toObject();
        if (record.contains("defaultSha256") && pin["sha256"]!=record["defaultSha256"]) continue;
        if (pin["sha256"]!=base["sha256"] && pin["sha256"]!=old["sha256"] &&
            compareVersion(text(pin,"version"),text(old,"version"))>0) return pin;
        break;
    }
    return {};
}
bool extension(const Obj &e) {
    return e["group"]=="optional" || e["group"]=="zh-CN";
}
Obj fromIndex(const Obj &old,const Arr &rows) {
    Obj top;
    bool duplicate=false;
    for (auto value:rows) {
        const auto e=value.toObject();
        if (e["modId"]!=old["modId"] || e["group"]!=old["group"] ||
            e["sha256"]==old["sha256"] || compareVersion(text(e,"version"),text(old,"version"))<=0) continue;
        if (extension(e) && (e["target"]!=old["target"] || e["name"]!=old["name"])) continue;
        const int order=compareVersion(text(e,"version"),text(top,"version"));
        if (top.isEmpty() || order>0) {top=e;duplicate=false;}
        else if (!order) duplicate=true;
    }
    if (duplicate) fail("仓库同版本存在多个包，请核对。");
    if (top.isEmpty()) return {};
    if (!text(top,"key").startsWith("archives/")) fail("仓库索引条目不完整。");
    Obj pin{{"updateSource","S3"},{"updateFileId",top.value("fileId").toInteger()>0?top.value("fileId"):QJsonValue::Null},
            {"updateRequires",top.value("requiresModIds").toArray()}};
    for (auto k:{"version","fileName","sha256","key","bytes"}) pin[k]=top[k];
    if (extension(old) && top["targetFileId"].toInteger()>0) pin["updateTarget"]=top["targetFileId"];
    if (top.contains("requiresModIds") && !top["requiresModIds"].isArray()) fail("仓库前置声明格式错误。");
    checkPackage(pin);
    blobKey(pin);
    return pin;
}
Obj fromNexus(const Obj &old,const Obj &doc) {
    const auto previous=fileId(old).toInteger();
    if (previous<=0 && !old["custom"].toBool()) return {};
    QHash<qint64,QList<qint64>> edges;
    for (const QJsonValue edge:doc["file_updates"].toArray()) {
        const qint64 from=edge["old_file_id"].toInteger(), to=edge["new_file_id"].toInteger();
        if (from>0 && to>0) edges[from].append(to);
    }
    QSet<qint64> linked{previous};
    QList<qint64> queue{previous};
    while (!queue.isEmpty()) {
        for (const auto id:edges.value(queue.takeFirst())) if (!linked.contains(id)) {
            linked.insert(id);
            queue.append(id);
        }
    }
    static const QRegularExpression exclude(R"(\b(android|mobile|legacy|beta|alpha|unofficial|experimental)\b)",
                                             QRegularExpression::CaseInsensitiveOption);
    Arr byId, byName, primary;
    if (!doc["files"].isArray()) fail("Nexus 未返回文件列表。");
    for (const QJsonValue f:doc["files"].toArray()) {
        const auto id=f["file_id"].toInteger();
        if (id<=0 || id==previous || !Keys{"MAIN","OPTIONAL","UPDATE"}.contains(f["category_name"].toString()) ||
            compareVersion(f["version"].toString(),text(old,"version"))<=0 || f["name"].toString().contains(exclude)) continue;
        if (linked.contains(id)) byId.append(f);
        if (f["name"].toString().compare(text(old,"name"),Qt::CaseInsensitive)==0) byName.append(f);
        if (!extension(old) && f["is_primary"].toBool() && f["category_name"]=="MAIN") primary.append(f);
    }
    const auto matched=!byId.isEmpty()?byId:!byName.isEmpty()?byName:primary;
    if (matched.size()>1) fail("存在多个新文件，需在原站核对版本分支。");
    if (matched.isEmpty()) return {};
    const auto f=matched.first().toObject();
    return {{"updateSource","Nexus"},{"version",f["version"]},{"updateFileId",f["file_id"]},
            {"fileName",f["file_name"]},{"bytes",f["size_in_bytes"]}};
}
Obj fromGithub(const Obj &old,const Obj &doc) {
    if (doc["prerelease"].toBool() || doc["draft"].toBool() ||
        compareVersion(text(doc,"tag_name"),text(old,"version"))<=0) return {};
    Arr assets;
    for (const QJsonValue a:doc["assets"].toArray())
        if (a["name"].toString().endsWith(".zip",Qt::CaseInsensitive)) assets.append(a);
    if (assets.size()!=1) fail("GitHub 新版需手动选择压缩包。");
    const auto a=assets.first().toObject();
    auto hash=text(a,"digest");
    if (hash.startsWith("sha256:")) hash.remove(0,7);
    if (!hash.isEmpty() && hash==old["sha256"]) return {};
    Obj pin{{"updateSource","GitHub"},{"version",doc["tag_name"]},{"updateFileId",a["id"]},
            {"fileName",a["name"]},{"bytes",a["size"]},{"asset",a["browser_download_url"]}};
    if (!hash.isEmpty()) {pin["sha256"]=hash;blobKey(pin);}
    return pin;
}
Str downloadPage(const Obj &e) {
    if (e["source"]=="nexus") return website(e["modId"].toInteger());
    if (e["source"]=="github") {
        try {return "https://github.com/"+githubProject(e)+"/releases";}
        catch (const Str &) {}
    }
    return {};
}
struct Sources {
    Context &c;
    bool online;
    Keys errors;
    Arr index;
    QSet<Str> unavailable;
    QMap<Str,Obj> responses;
    QMap<Str,std::weak_ptr<PendingArchive>> shared;
    Sources(Context &ctx,bool query):c(ctx),online(query) {
        c.history={};
        const auto prefix=repository::label(c.storage)+" · ";
        try { c.history=loadHistory(c,true); }
        catch (const Str &msg) {errors<<prefix+msg;}
        try {
            const auto doc=repoIndex(c);
            if (!doc.isArray()) fail("索引格式错误。");
            for (const QJsonValue e:doc.array()) if (!e.isObject()) fail("索引格式错误。");
            index=doc.array();
        } catch (const Str &msg) {errors<<prefix+msg;}
    }
    Obj candidate(const Obj &old) {
        auto local=fromIndex(old,index);
        const auto published=preferred(c.history,c.entries[token(old)].toObject(),old);
        if (!published.isEmpty() && (local.isEmpty() ||
            compareVersion(text(published,"version"),text(local,"version"))>=0)) local=published;
        if (!online || old["source"]=="local") return local;
        const bool github=old["source"]=="github";
        const Str service=github?"GitHub":"Nexus";
        if (unavailable.contains(service)) return local;
        Str url;
        try {
            url=github ? "https://api.github.com/repos/"+githubProject(old)+"/releases/latest"
                       : NexusBase+Str::number(old["modId"].toInteger())+"/files.json";
            if (!responses.contains(url)) responses.insert(url,metadata(c,url,!github));
        } catch (const Str &msg) {
            errors<<service+" · "+msg;
            if (!msg.contains("404")) unavailable.insert(service);
            return local;
        }
        if (!local.isEmpty()) return local;
        return github?fromGithub(old,responses.value(url)):fromNexus(old,responses.value(url));
    }
    std::shared_ptr<PendingArchive> prepare(const Obj &old,Obj &pin) {
        const auto identity=stamp(Arr{old["modId"],pin});
        auto item=shared.value(identity).lock();
        if (!item) {
            item=std::make_shared<PendingArchive>();
            if (!item->folder.isValid()) fail("无法创建临时下载目录。");
            auto entry=merge(old,pin);
            if (pin["updateSource"]=="S3") {
                item->path=obtain(c,entry,item->folder.path());
            } else {
                item->path=safeJoin(item->folder.path(),text(pin,"fileName"));
                fetch(c,entry,item->path);
            }
            item->hash=digest(item->path);
            shared.insert(identity,item);
        } else if (digest(item->path)!=item->hash) fail("临时包已变化。");
        if (QFileInfo(item->path).size()!=pin["bytes"].toInteger() ||
            (pin.contains("sha256") && pin["sha256"]!=item->hash)) fail("更新包 SHA-256 或大小不匹配。");
        pin["sha256"]=item->hash;
        return item;
    }
};

void checkDependencies(const Plan &p,const Obj &pin) {
    if (pin.contains("updateRequires") && !pin["updateRequires"].isArray())
        fail("仓库前置声明格式错误。");
    QSet<qint64> installed{2400};
    for (const QJsonValue e:p.packages) if (e["group"]!="optional") installed.insert(e["modId"].toInteger());
    Keys missing;
    for (const auto dep:pin["updateRequires"].toArray()) {
        if (dep.toInteger()<=0) fail("仓库前置声明格式错误。");
        if (!installed.contains(dep.toInteger())) missing.append(Str::number(dep.toInteger()));
    }
    if (!missing.isEmpty()) fail("缺少前置模组 "+missing.join("、"));
}
void recordDependencies(const Plan &p,const Obj &old,const Obj &components,Obj &pin) {
    QMap<Str,qint64> owners;
    for (const QJsonValue e:p.packages) if (e["group"]!="optional")
        for (const auto &uid:staging::componentIds(e.toObject())) owners.insert(uid,e["modId"].toInteger());
    QSet<qint64> required;
    for (const auto dep:pin.value("updateRequires").toArray()) required.insert(dep.toInteger());
    for (const QJsonValue mf:components) {
        auto deps=mf["dependencies"].toArray();
        if (mf["contentpackfor"].isObject()) deps.append(mf["contentpackfor"]);
        for (auto dep:deps) {
            auto fields=dep.toObject();
            Obj folded;
            for (auto i=fields.begin();i!=fields.end();++i) folded.insert(i.key().toCaseFolded(),i.value());
            if (!folded["isrequired"].toBool(true)) continue;
            const auto owner=owners.value(text(folded,"uniqueid").toCaseFolded());
            if (owner>0 && owner!=old["modId"].toInteger()) required.insert(owner);
        }
    }
    auto sorted=required.values();
    std::sort(sorted.begin(),sorted.end());
    Arr ids;
    for (auto id:sorted) ids.append(id);
    if (!ids.isEmpty()) pin["updateRequires"]=ids;
}

struct Candidate {
    Obj pin, approved, manifests;
    std::shared_ptr<PendingArchive> item;
};
using Batch = QMap<Str,Candidate>;

Candidate examine(Sources &sources,const Plan &p,const Obj &old,Obj pin,const Str &live,const Str &dest) {
    auto &c=sources.c;
    const auto key=token(old);
    checkPackage(pin);
    checkDependencies(p,pin);
    for (const QJsonValue z:p.patches)
        if (z["targetFileId"]==old["fileId"] && !z["targetSha256"].toString().isEmpty())
            fail("已启用锁定旧版本的本地汉化或兼容修正，等待配套更新。");
    if (!text(old,"targetSha256").isEmpty()) fail("本地补丁需随本体重新核验。");
    auto item=sources.prepare(old,pin);
    if (old["sha256"]==pin["sha256"]) return {};
    unpack(c,item->path,dest);
    Candidate result{pin,{},{},item};
    if (old["group"]=="zh-CN") {
        bool found=false;
        for (const auto &path:staging::inventoryOf(dest).files) {
            const auto lower=path.toCaseFolded();
            if (!lower.endsWith(".json") || !(lower.section('/',-1)=="zh.json" || lower.split('/').contains("zh"))) continue;
            manifest(dest+"/"+path);
            found=true;
        }
        if (!found) fail("未识别可安全合并的中文资源。");
        return result;
    }
    const auto before=components(live+"/"+key),after=components(dest);
    if (after.isEmpty() || after.keys()!=before.keys()) fail("组件 UniqueID 发生变化，需核对作者的迁移说明。");
    bool upgraded=false;
    for (const auto &uid:after.keys()) {
        const auto a=before[uid]["version"].toString().trimmed(),b=after[uid]["version"].toString().trimmed();
        if (!stable.match(a).hasMatch() || !stable.match(b).hasMatch() || compareVersion(b,a)<0)
            fail("组件版本不明确或降级 "+uid);
        if (compareVersion(b,a)>0) upgraded=true;
    }
    if (!upgraded) {
        if (!approvedRevision(c.history,c.entries[key].toObject(),old,pin))
            fail("安装包已变化，但所有组件版本均未提升，请到原下载页核对版本说明。");
        result.approved=pin;
    }
    for (const auto &path:staging::inventoryOf(live+"/"+key).files) {
        if (path.section('/',-1).compare("config.json",Qt::CaseInsensitive)==0 &&
            !QFileInfo(QFileInfo(dest+"/"+path).absolutePath()).isDir()) fail("配置文件所在目录变化，需手动迁移。");
    }
    recordDependencies(p,old,after,result.pin);
    result.manifests=after;
    return result;
}

// Exercise the same path matching as installation, with no links to live files.
void dryRun(Context &c,const Obj &z,const Str &key,const Str &base,const Str &src,const Str &temp) {
    if (!QFileInfo::exists(src)) unpack(c,obtain(c,z,temp),src);
    QTemporaryDir scratch(temp+"/check-XXXXXX");
    if (!scratch.isValid()) fail("无法创建汉化校验目录。");
    const auto out=scratch.filePath(key);
    for (const auto &path:staging::inventoryOf(base).files) {
        if (path.section('/',-1).compare("manifest.json",Qt::CaseInsensitive)!=0) continue;
        staging::copyFile(base+"/"+path,out+"/"+path);
        const auto i18n=QFileInfo(base+"/"+path).absolutePath()+"/i18n";
        if (QFileInfo(i18n).isDir() && !QDir().mkpath(QFileInfo(out+"/"+path).absolutePath()+"/i18n"))
            fail("无法创建汉化目标目录。");
    }
    if (mergeTranslation(z,src,out,scratch.path()).isEmpty()) fail("汉化无法定位到新版组件。");
}

// Rejecting one update can invalidate its dependants. Repeat until a complete
// compatible subset remains, checking both staged and unchanged manifests.
void validateBatch(Context &c,const Plan &p,Batch &selected,const Str &temp,const Str &live,Arr &changes) {
    const auto active=components(live),rows=byToken(p);
    Obj problems;
    while (!selected.isEmpty()) {
        if (*c.stop) fail("已取消更新检查。");
        const auto count=selected.size();
        auto combined=active;
        for (const auto &item:std::as_const(selected)) combined=merge(combined,item.manifests);
        try {runtimeCheck(c,combined);}
        catch (const Str &) {
            combined=active;
            for (const auto &key:selected.keys()) {
                auto part=merge(combined,selected.value(key).manifests);
                try {runtimeCheck(c,part);combined=part;}
                catch (const Str &error) {problems[key]=error;selected.remove(key);}
            }
        }
        for (auto it=rows.begin();it!=rows.end();++it) {
            const auto key=it.key();
            const auto e=it.value().toObject();
            const auto target=selected.contains(key)?selected.value(key).pin.value("updateTarget"):e["updateTarget"];
            if (target.toInteger()<=0) continue;
            const auto base=staging::archiveTarget(c,e);
            const auto owner=selected.contains(base)?selected.value(base).pin:rows[base].toObject();
            if (fileId(owner)==target) continue;
            const auto reject=selected.contains(key)?key:base;
            if (selected.remove(reject)) problems[reject]=text(e,"name")+" 指定的本体版本不匹配。";
        }
        for (const QJsonValue z:p.patches) {
            const auto key=token(z.toObject()),base=staging::archiveTarget(c,z.toObject());
            if (!selected.contains(key) && !selected.contains(base)) continue;
            const auto src=temp+"/"+(selected.contains(key)?key:"installed-"+key);
            const auto target=(selected.contains(base)?temp:live)+"/"+base;
            try {dryRun(c,z.toObject(),base,target,src,temp);}
            catch (const Str &msg) {
                if (selected.remove(key)) problems[key]=msg;
                if (selected.remove(base)) problems[base]=msg;
            }
        }
        if (selected.size()==count) break;
    }
    for (qsizetype i=0;i<changes.size();++i) {
        auto change=changes.at(i).toObject();
        const auto key=text(change,"key");
        if (!problems.contains(key)) continue;
        change["status"]="已拦截";change["reason"]=problems.value(key);
        changes[i]=change;
    }
}

Report inspectProfile(Context &c,const Str &name,bool prepare,bool online,std::unique_ptr<Sources> &sources) {
    Report r;
    r.revision=text(state(c,name),"current");
    const auto live=releasePath(c,name,r.revision)+"/Mods";
    const auto p=installedPlan(c,current(c,name));
    const auto entries=p.files();
    if (entries.isEmpty()) return r;
    if (!sources) {
        c.log("正在读取"+repository::label(c.storage)+"更新清单…");
        sources=std::make_unique<Sources>(c,online);
    }
    const auto versions=runtimeVersions(c);
    const auto api=text(versions,"api"),game=text(versions,"game");
    r.runtime="游戏 "+(game.isEmpty()?Str("未知"):game)+"  ·  SMAPI "+(api.isEmpty()?Str("未知"):api);
    QTemporaryDir scratch(QDir::tempPath()+"/farmmods-check-XXXXXX");
    if (!scratch.isValid()) fail("无法创建临时检查目录。");
    Batch selected;
    for (const QJsonValue e:entries) {
        if (*c.stop) fail("已取消更新检查。");
        const auto old=e.toObject();
        const auto key=token(old),display=key.startsWith('z')?"汉化 · "+text(old,"name"):label(c,key);
        c.log(Str("%1  ·  %2/%3  %4").arg(name).arg(++r.count).arg(entries.size()).arg(display));
        if (old["unavailable"].toBool()) {r.issues<<display+" 未在当前仓库收录，请先补齐原包。";continue;}
        Obj change{{"key",key},{"name",display},{"old",old["version"]},{"new","—"},
                   {"source",""},{"status","已拦截"},{"url",downloadPage(old)}};
        try {
            const auto pin=sources->candidate(old);
            if (pin.isEmpty()) continue;
            change["new"]=pin["version"];
            const auto source=text(pin,"updateSource");
            change["source"]=source=="S3"?repository::label(c.storage):source;
            if (!prepare) {
                change["status"]="发现新版";
                change["reason"]="点击「准备更新」下载并检查兼容性。";
            } else {
                if (api.isEmpty() || game.isEmpty()) fail("未能识别游戏或 SMAPI 版本，请检查游戏目录。");
                auto item=examine(*sources,p,old,pin,live,scratch.filePath(key));
                if (!item.item) continue;
                Keys notes;
                if (!item.approved.isEmpty()) notes<<"仓库汉化修订已校验，组件版本不变";
                notes<<"已核对前置、组件与 SMAPI 版本要求";
                if (old["group"]=="expansion" || old["group"]=="optional") notes<<"地图和剧情变化请先核对作者说明";
                if (old["group"]=="zh-CN" || !old["translationFileIds"].toArray().isEmpty())
                    notes<<"已检查中文资源路径，译文覆盖率需进游戏确认";
                if (source=="S3") notes<<"按当前仓库清单校验 SHA-256";
                change["status"]="待应用";
                change["reason"]=notes.join("。")+"。";
                selected.insert(key,item);
            }
        } catch (const Str &msg) {change["reason"]=msg.left(350);}
        r.changes.append(change);
    }
    if (!selected.isEmpty()) {
        validateBatch(c,p,selected,scratch.path(),live,r.changes);
        for (auto it=selected.cbegin();it!=selected.cend();++it) {
            r.pins[it.key()]=archivePin(it->pin);
            r.ready.insert(it.key(),it->item);
            if (!it->approved.isEmpty()) r.approved[it.key()]=it->approved;
        }
    }
    if (text(state(c,name),"current")!=r.revision) fail("检查期间配置已切换版本，请重新检查。");
    r.issues+=sources->errors;
    r.issues.removeDuplicates();
    return r;
}
} // namespace

Obj archivePin(Obj pin) {
    if (pin["updateSource"]!="S3") {
        pin["key"]=blobKey(pin);
        pin["updateSource"]="S3";
        pin.remove("asset");
    }
    return pin;
}
bool approvedRevision(const Obj &history,const Obj &base,const Obj &old,const Obj &pin) {
    if (pin["updateSource"]!="S3" || !text(pin,"version").endsWith("+zh") ||
        fileId(old).toInteger()<=0 || fileId(old)!=pin["updateFileId"] || preferred(history,base,old)!=pin) return false;
    const auto core=[](const Obj &e) {
        const auto value=stable.match(text(e,"version").trimmed()).captured(1).section('.',0,2);
        return QVersionNumber::fromString(value).normalized();
    };
    return core(pin)==core(old);
}
Plan installedPlan(const Context &c,const Obj &saved) {
    const auto p=plan(c,strings(saved["roots"]),saved["chinese"].toBool(),saved,saved["overrides"].toObject(),true);
    Obj packages;
    for (const QJsonValue e:p.packages) {
        const auto key=token(e.toObject());
        packages[key]=true;
        auto hash=saved["customCatalog"][key]["sha256"];
        if (!hash.isString() && !p.overrides.contains(key)) hash=saved["hashes"][key];
        if (e["custom"].toBool() && hash.isString() && hash!=c.entries[key]["sha256"])
            fail("当前仓库同编号模组原包不同，请切回原仓库。"+key);
    }
    if (packages.keys()!=saved["packages"].toObject().keys()) fail("前置规则已变化，请先应用当前配置。");
    return p;
}
Reports scan(Context &c,const Keys &profiles,const Obj &options) {
    Reports reports;
    std::unique_ptr<Sources> sources;
    for (const auto &name:profiles) {
        if (*c.stop) break;
        Report report;
        try {report=inspectProfile(c,name,options["prepare"].toBool(),options["upstream"].toBool(),sources);}
        catch (const Str &msg) {report.issues<<msg;}
        report.checked=QDateTime::currentDateTime().toString("MM-dd HH:mm   ");
        reports.insert(name,report);
    }
    return reports;
}
} // namespace farm::upstream
