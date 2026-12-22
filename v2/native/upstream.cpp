#include "upstream.h"
#include "deploy.h"
#include <QtNetwork>
#include <algorithm>
#include <future>
#include <tuple>

namespace farm {
namespace {
const QByteArray Scope("FarmMods/Nexus/v1/api.nexusmods.com");
const Str Saved = "Windows 加密保存", Environment = "环境变量 NEXUS_API_KEY", Legacy = "旧版密钥文件";
const Str Validation = "https://api.nexusmods.com/v1/users/validate.json";

Str keyPath() {
    return QDir::fromNativeSeparators(qEnvironmentVariable("LOCALAPPDATA", QDir::homePath()+"/AppData/Local"))
        + "/FarmMods.Credentials/nexus.key";
}
Str legacyPath() {
    return qEnvironmentVariable("SDV_CREDENTIALS", QDir::homePath()+"/Desktop/Nexus");
}
Str checked(Str key) {
    key = key.trimmed();
    if (key.isEmpty() || key.size() > 4096 || key.contains(QRegularExpression("[^!-~]")))
        fail("请检查 Nexus API Key 是否完整，不能包含空格或换行。");
    return key;
}
Str apiKey() {
    const auto source = nexusSource();
    if (source == Saved) {
        if (QFileInfo(keyPath()).size() > 65536) fail("已保存的 Nexus 密钥无效，请重新保存。");
        return checked(Str::fromLatin1(protect(bytes(keyPath()), Scope, true)));
    }
    if (source == Environment) return checked(qEnvironmentVariable("NEXUS_API_KEY"));
    if (source == Legacy) {
        QFile input(legacyPath());
        if (input.open(QIODevice::ReadOnly) && input.size() <= 65536) {
            while (!input.atEnd()) {
                const auto line = Str::fromUtf8(input.readLine()).trimmed();
                if (!line.isEmpty()) return checked(line);
            }
        }
        fail("无法读取旧版密钥文件，请打开 Nexus 账号设置。");
    }
    fail("请先配置 Nexus API Key，或从原站手动下载。");
}
}
Str nexusSource() {
    if (QFileInfo(keyPath()).isFile()) return Saved;
    if (!qEnvironmentVariable("NEXUS_API_KEY").trimmed().isEmpty()) return Environment;
    if (QFileInfo(legacyPath()).isFile()) return Legacy;
    return {};
}

namespace upstream {
namespace {
bool allowed(const QUrl &url, const Keys &hosts) {
    if (!url.isValid() || url.scheme()!="https" || url.port(443)!=443 ||
        !url.userInfo().isEmpty() || url.hasFragment()) return false;
    for (const auto &h : hosts)
        if (url.host()==h || url.host().endsWith("." + h)) return true;
    return false;
}

// The endpoint and all redirects are validated independently. API keys never
// accompany CDN requests, and no signed URLs are included in error messages.
QJsonDocument request(Context &c, QUrl url, const Keys &hosts, const Str &key = {},
                      const Str &dest = {}, qint64 limit = 12*1024*1024) {
    if (!key.isEmpty() && (url.host()!="api.nexusmods.com" ||
        !(url.toString().startsWith(NexusBase) || url.toString()==Validation)))
        fail("拒绝向此地址发送 Nexus 密钥。");
    const bool download = !dest.isEmpty();
    QSaveFile output(dest);
    if (download && (QFileInfo::exists(dest) || !output.open(QIODevice::WriteOnly)))
        fail("无法创建临时下载文件。");
    QNetworkAccessManager network;
    for (int hops=0; hops<6; ++hops) {
        if (!allowed(url, hosts)) fail("下载地址不在来源站点内。");
        if (c.stop->load()) fail("操作已取消。");
        QNetworkRequest req(url);
        req.setTransferTimeout(download ? 60000 : 17000);
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::ManualRedirectPolicy);
        req.setHeader(QNetworkRequest::UserAgentHeader, "FarmMods/2.0.1");
        req.setRawHeader("Accept", download ? "application/octet-stream" : "application/json");
        if (!key.isEmpty()) {
            req.setRawHeader("apikey", checked(key).toLatin1());
            req.setRawHeader("application-name", "FarmMods");
            req.setRawHeader("application-version", "2.0.1");
        }

        QEventLoop loop;
        QTimer cancel;
        QScopedPointer<QNetworkReply> reply(network.get(req));
        reply->setReadBufferSize(1024*1024);
        QByteArray data;
        Str problem;
        qint64 received = 0;
        auto drain = [&] {
            if (!problem.isEmpty()) return;
            while (reply->bytesAvailable()) {
                const auto chunk = reply->read(1024*1024);
                if (chunk.isEmpty()) break;
                if (reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt()!=200) continue;
                received += chunk.size();
                if (received>limit) problem="服务器返回的内容超出大小限制。";
                else if (!download) data.append(chunk);
                else if (output.write(chunk)!=chunk.size()) problem="无法写入下载文件。";
                if (!problem.isEmpty()) {
                    reply->abort();
                    break;
                }
            }
        };
        QObject::connect(reply.data(), &QNetworkReply::readyRead, &loop, drain);
        QObject::connect(reply.data(), &QNetworkReply::finished, &loop, &QEventLoop::quit);
        QObject::connect(&cancel, &QTimer::timeout, &loop, [&] {
            if (c.stop->load()) reply->abort();
        });
        cancel.start(150);
        if (!reply->isFinished()) loop.exec();
        cancel.stop();
        drain();
        if (c.stop->load()) fail("操作已取消。");
        if (!problem.isEmpty()) fail(problem);
        const int status=reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (status>=300 && status<400) {
            if (!download || !key.isEmpty()) fail("已停止接口重定向。");
            const auto location=reply->attribute(QNetworkRequest::RedirectionTargetAttribute).toUrl();
            if (location.isEmpty()) fail("下载站重定向地址无效。");
            url=url.resolved(location);
            continue;
        }
        if (status==429) fail("接口达到限额（HTTP 429），请稍后重试。");
        if (status==401 || status==403)
            fail("接口拒绝访问（HTTP "+Str::number(status)+"），请检查账号授权或从原站下载。");
        if (status && status!=200) fail("服务器返回 HTTP "+Str::number(status));
        if (status!=200 || reply->error()!=QNetworkReply::NoError) fail("无法完成 HTTPS 请求，请检查网络。");
        if (download) {
            if (received!=limit || !output.commit()) fail("下载文件大小不符或写入失败。");
            return {};
        }
        const auto json=QJsonDocument::fromJson(data);
        if (json.isNull()) fail("服务器响应不是有效的 JSON。");
        return json;
    }
    fail("下载重定向次数过多。");
}

Obj validate(Context &c,const Str &key) {
    const Obj raw=request(c,Validation,{"api.nexusmods.com"},key).object();
    if (!raw["is_premium"].isBool()) fail("Nexus 未返回有效的账号状态。");
    Str name=raw["name"].toString().trimmed();
    if (name.isEmpty() || name.contains(key) || name.contains(QRegularExpression("[\\p{C}]")))
        name="Nexus 用户";
    Str until;
    for (const auto k: {"premium_expiry","premium_expires_at","premium_expiration"}) {
        const QJsonValue value=raw[k];
        if (value.toInteger()>0) until=QDateTime::fromSecsSinceEpoch(value.toInteger()).date().toString(Qt::ISODate);
        else until=QDate::fromString(value.toString().left(10),Qt::ISODate).toString(Qt::ISODate);
        if (!until.isEmpty()) break;
    }
    const bool member=raw["is_premium"].toBool();
    Str label=name.left(64)+"  ·  ";
    label += member ? "Premium  ·  "+(until.isEmpty()?Str("未提供到期日"):"到期日 "+until) : "普通账号";
    return {{"premium",member},{"label",label}};
}

Obj account(Context &c,const Str &op,const Obj &input) {
    Str message;
    bool premium=false;
    if (op=="repo.forgetAccount") {
        if (!input["confirm"].toBool()) fail("请确认清除当前用户已保存的 Nexus 密钥。");
        if (QFileInfo::exists(keyPath()) && !QFile::remove(keyPath())) fail("无法清除已保存的 Nexus 密钥。");
        message="已清除已保存的 Nexus 密钥。";
    } else {
        const auto submitted=input["key"].toString().trimmed();
        const auto key=submitted.isEmpty()?apiKey():checked(submitted);
        const auto info=validate(c,key);
        premium=info["premium"].toBool();
        message=text(info,"label")+"  ·  ";
        if (op=="repo.saveAccount") {
            writeBytes(keyPath(), protect(key.toLatin1(),Scope,false));
            message+="密钥已由 Windows 加密保存。";
        } else message+="验证通过。";
    }
    return {{"message",message},{"premium",premium},{"settings",repoSettings(c)}};
}
}

Obj metadata(Context &c,const Str &url,bool nexus) {
    if (c.offline) fail("离线模式不检查上游来源。");
    const auto doc=request(c,url,nexus ? Keys{"api.nexusmods.com"} : Keys{"api.github.com"},
                           nexus ? apiKey() : Str{});
    if (!doc.isObject()) fail("上游服务返回的模组信息无效。");
    return doc.object();
}
Str githubProject(const Obj &entry) {
    const auto match=QRegularExpression("^https://github\\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/releases/").match(text(entry,"url"));
    if (!match.hasMatch() || match.captured(1).split('/').contains("..")) fail("未识别的 GitHub 项目。");
    return match.captured(1);
}
Str website(qint64 mod,qint64 file) {
    return "https://www.nexusmods.com/stardewvalley/mods/"+Str::number(mod)+"?tab=files"
           +(file>0 ? "&file_id="+Str::number(file) : Str{});
}
void checkPackage(const Obj &entry) {
    const auto name=text(entry,"fileName");
    const qint64 size=entry["bytes"].toInteger();
    if (size<=0 || size>MaxPackage || name.isEmpty() || name.size()>240 ||
        name.contains(QRegularExpression("[\\\\/:*?\"<>|\\x00-\\x1F]")) ||
        !Keys{"zip","7z","rar"}.contains(QFileInfo(name).suffix().toLower()))
        fail("模组文件名、格式或大小无效。");
}
void fetch(Context &c,const Obj &entry,const Str &dest,const Str &credential,const Str &authorization) {
    if (c.offline) fail("离线模式无法下载上游文件。");
    checkPackage(entry);
    const auto size=entry["bytes"].toInteger();
    if (text(entry,"updateSource")=="GitHub") {
        const auto url=text(entry,"asset");
        if (!url.startsWith("https://github.com/"+githubProject(entry)+"/releases/download/"))
            fail("GitHub 资源不属于原项目。");
        request(c,url,{"github.com","githubusercontent.com"},{},dest,size);
    } else {
        const auto mid=entry["modId"].toInteger(), fid=entry["updateFileId"].toInteger();
        if (mid<=0 || fid<=0) fail("请在原站选择要下载的文件。");
        const auto url=NexusBase+Str::number(mid)+"/files/"+Str::number(fid)+"/download_link.json"+authorization;
        auto mirrors=request(c,url,{"api.nexusmods.com"},credential.isEmpty()?apiKey():credential).array();
        if (mirrors.isEmpty()) fail("Nexus 没有可用的下载地址。");
        request(c,mirrors.at(0).toObject()["URI"].toString(),{"nexusmods.com","nexus-cdn.com"},{},dest,size);
    }
}

namespace {
struct Source {
    qint64 mod=0, file=0;
    Str authorization;
};

Source parse(const Str &raw) {
    const Str value=raw.trimmed();
    if (value.contains(QRegularExpression("^[1-9][0-9]{0,8}$"))) return {value.toLongLong(),0,{}};
    const QUrl url(value, QUrl::StrictMode);
    const QUrlQuery query(url);
    if (url.isValid() && url.userInfo().isEmpty() && url.port()==-1) {
        if (url.scheme()=="https" && (url.host()=="nexusmods.com" || url.host()=="www.nexusmods.com")) {
            const auto m=QRegularExpression("^/(?:games/)?stardewvalley/mods/([1-9][0-9]{0,8})/?$",
                                            QRegularExpression::CaseInsensitiveOption).match(url.path());
            const auto fid=query.queryItemValue("file_id");
            if (m.hasMatch() && (fid.isEmpty() || fid.contains(QRegularExpression("^[1-9][0-9]{0,9}$"))))
                return {m.captured(1).toLongLong(),fid.toLongLong(),{}};
        }
        if (url.scheme()=="nxm" && url.host()=="stardewvalley") {
            const auto m=QRegularExpression("^/mods/([1-9][0-9]{0,8})/files/([1-9][0-9]{0,9})/?$").match(url.path());
            if (m.hasMatch()) {
                Str auth;
                if (query.hasQueryItem("key") || query.hasQueryItem("expires")) {
                    const auto key=query.queryItemValue("key",QUrl::FullyDecoded);
                    const auto expires=query.queryItemValue("expires").toLongLong();
                    if (key.isEmpty() || expires<=QDateTime::currentSecsSinceEpoch())
                        fail("授权已过期或无效，请从原站重新获取。");
                    auth="?key="+Str::fromLatin1(QUrl::toPercentEncoding(key))+"&expires="+Str::number(expires);
                }
                return {m.captured(1).toLongLong(),m.captured(2).toLongLong(),auth};
            }
        }
    }
    fail("请输入星露谷 Nexus 模组 ID、官网地址或有效的 NXM 链接。");
}

Obj known(const Context &c,const Source &src) {
    Obj found;
    int count=0;
    for (const auto &v : c.rows) {
        const auto e=v.toObject();
        if (src.file && e["fileId"].toInteger()==src.file) {
            if (src.mod!=e["modId"].toInteger()) fail("这个文件编号不属于指定的模组。");
            return e;
        }
        if (e["modId"].toInteger()==src.mod) {
            ++count;
            found=e;
        }
    }
    if (!count) return {};
    if (src.file) fail("此模组已收录。新版请使用「模组更新」。");
    if (count==1) return found;
    if (c.entries.contains(Str::number(src.mod))) return c.entries[Str::number(src.mod)].toObject();
    fail("该项目有多个已收录文件，请使用带 file_id 的原站地址。");
}

QList<Obj> discover(Context &c,const Source &src,const Obj &old) {
    if (!old.isEmpty()) return {old};
    const Str base=NexusBase+Str::number(src.mod);
    const Obj main=metadata(c,base+".json",true);
    const auto listing=metadata(c,base+"/files.json",true)["files"].toArray();
    QList<Obj> files;
    for (const auto &v : listing) {
        const auto f=v.toObject();
        const auto fid=f["file_id"].toInteger();
        const auto group=text(f,"category_name");
        if (fid<=0 || (src.file && src.file!=fid) || (!src.file && group!="MAIN" && group!="OPTIONAL") ||
            group=="DELETED" || group=="ARCHIVED") continue;
        Str version=text(f,"version");
        if (version.isEmpty()) version=text(main,"version");
        Obj entry{{"modId",src.mod},{"fileId",fid},{"name",main["name"]},{"variant",f["name"]},
                  {"version",version.isEmpty()?Str("未知"):version},{"fileName",f["file_name"]},
                  {"primary",f["is_primary"]},{"main",group=="MAIN"},
                  {"bytes",text(f,"size_in_bytes").toLongLong()},
                  {"description",main["summary"].toString().left(1000)}};
        try {checkPackage(entry);} catch(const Str &) { continue; }
        files.append(entry);
    }
    if (files.isEmpty()) fail("没有找到可下载的 ZIP、RAR 或 7z 文件，请核对原站文件编号。");
    auto order=[](const Obj &e) {
        return std::tuple{e["primary"].toBool(),e["main"].toBool(),e["fileId"].toInteger()};
    };
    std::sort(files.begin(),files.end(),[&](const Obj &a,const Obj &b){return order(a)>order(b);});
    return files;
}

Obj choice(const Obj &e) {
    Obj identity;
    for (auto field:{"modId","fileId","version","fileName","bytes","sha256"}) identity[field]=e[field];
    const auto fid=text(e,"fileId");
    const auto label=text(e,"variant").isEmpty()?text(e,"name"):text(e,"variant");
    identity["main"]=e["main"].toBool();
    identity["primary"]=e["primary"].toBool();
    identity["label"]=label+"  ·  "+text(e,"version")+(fid.isEmpty()?Str{}:"  ·  #"+fid)+"  ·  "+
                      Str::number(e["bytes"].toDouble()/1048576,'f',2)+" MiB";
    identity["stamp"]=stamp(identity);
    return identity;
}
bool fileMatches(const Str &name,qint64 mid) {
    auto stem=QFileInfo(name).completeBaseName();
    stem.remove(QRegularExpression(" \\([0-9]+\\)$"));
    const auto date=QRegularExpression("\\s+\\d{4}-\\d\\d-\\d\\dT\\d\\d-\\d\\dZ\\s+\\S+$").match(stem);
    auto m=date.hasMatch()?QRegularExpression("\\s([0-9]+)\\s+\\S+$").match(stem.left(date.capturedStart()))
                          :QRegularExpression("-([0-9]+)-(?=.)").match(stem);
    return m.hasMatch() && m.capturedStart()>0 && m.captured(1).toLongLong()==mid;
}
Obj lowerKeys(const Obj &value) {
    Obj result;
    for (auto it=value.begin();it!=value.end();++it) result[it.key().toLower()]=it.value();
    return result;
}
Obj scan(Context &c,Obj row,const Str &src,const Str &folder) {
    if (QFileInfo(src).size()!=row["bytes"].toInteger()) fail("文件大小不符。");
    unpack(c,src,folder);
    const auto mods=components(folder);
    if (mods.isEmpty()) fail("未找到 SMAPI 组件，无法将素材或汉化作为独立模组添加。");
    QSet<Str> required;
    QSet<qint64> ids;
    Arr parts;
    for (const auto &m : mods) {
        const auto part=m.toObject();
        parts.append(Obj{{"uniqueId",part["uniqueid"]},{"version",text(part,"version")}});
        auto deps=part["dependencies"].toArray();
        if (part["contentpackfor"].isObject()) deps.append(part["contentpackfor"]);
        for (const auto &v:deps) {
            const auto d=lowerKeys(v.toObject());
            if (d["isrequired"].toBool(true)) required.insert(text(d,"uniqueid"));
        }
        for (const auto &v:part["updatekeys"].toArray()) {
            const auto match=QRegularExpression("^nexus:([0-9]+)(?:@.*)?$").match(v.toString().toLower());
            if (match.hasMatch()) ids.insert(match.captured(1).toLongLong());
        }
    }
    const auto mid=row["modId"].toInteger();
    if (!ids.isEmpty() && !ids.contains(mid)) fail("清单中的 Nexus 编号和输入不一致。");
    if (ids.isEmpty() && !row["fileId"].toInteger() && !fileMatches(text(row,"fileName"),mid))
        fail("无法核对模组编号。请保留原站下载的文件名或使用带 file_id 的网址。");
    const Obj main=mods.constBegin().value().toObject();
    if (text(row,"name").isEmpty()) row["name"]=main["name"];
    if (text(row,"version").isEmpty()) row["version"]=main["version"];
    bool embedded=false;
    QDirIterator it(folder,{"*.json"},QDir::Files,QDirIterator::Subdirectories);
    while (it.hasNext()) {
        const auto path=QDir(folder).relativeFilePath(it.next()).toLower();
        if (QFileInfo(path).fileName()=="zh.json" || path.split('/').contains("zh")) {embedded=true;break;}
    }
    auto requiredIds=required.values();
    std::sort(requiredIds.begin(),requiredIds.end());
    row["components"]=parts;
    row["requiredIds"]=array(requiredIds);
    row["sha256"]=digest(src);
    row["zhStatus"]=embedded?"embedded":"unknown";
    return customEntry(row);
}

Obj add(Context &source,const Str &op,const Obj &data) {
    auto src=parse(text(data,"value"));
    const auto requested=data["fileId"].toInteger();
    if (requested) {
        if (requested<0 || (src.file && requested!=src.file)) fail("文件编号不一致。");
        src.file=requested;
    }
    if (op=="repo.page") return {{"url",website(src.mod,src.file)}};
    Context c=source;
    auto shared=loadExtras(c,true);
    loadCatalog(c,shared);
    const auto old=known(c,src);
    if (text(old,"group")=="loader") fail("SMAPI 请直接安装到游戏目录。");
    const auto manual=text(data,"path").isEmpty()?Str{}:localPath(text(data,"path"));
    Obj entry;
    if (op=="repo.add" && !manual.isEmpty() && text(data,"stamp").isEmpty()) {
        if (!old.isEmpty()) entry=old;
        else entry=Obj{{"modId",src.mod},{"fileId",src.file?QJsonValue(src.file):QJsonValue(QJsonValue::Null)},
                       {"fileName",QFileInfo(manual).fileName()},{"bytes",QFileInfo(manual).size()}};
    } else {
        const auto options=discover(c,src,old);
        Arr choices;
        for (const auto &row:options) {
            const Obj item=choice(row);
            choices.append(item);
            if (item["stamp"]==data["stamp"] || (text(data,"stamp").isEmpty() && options.size()==1))
                entry=row;
        }
        if (op=="repo.resolve") return {{"choices",choices}};
        if (entry.isEmpty()) fail("请选择当前版本的安装文件，或重新解析模组。");
    }
    checkPackage(entry);
    if (old.isEmpty() || !verifyArchive(c,entry)) {
        QTemporaryDir tmp;
        if (!tmp.isValid()) fail("无法创建临时目录。");
        const auto archive=tmp.filePath("mod."+QFileInfo(text(entry,"fileName")).suffix());
        if (!manual.isEmpty()) {
            QFileInfo f(manual);
            if (!f.isAbsolute() || !f.isFile() || f.isSymLink() || f.size()!=entry["bytes"].toInteger() ||
                f.suffix().compare(QFileInfo(text(entry,"fileName")).suffix(),Qt::CaseInsensitive) ||
                !QFile::copy(manual,archive))
                fail("请选择与编号、大小及格式匹配的官方压缩包。");
        } else {
            c.log("正在通过 Nexus 获取原包…");
            fetch(c,merge(entry,{{"updateSource","Nexus"},{"updateFileId",entry["fileId"]}}),archive,{},src.authorization);
        }
        if (old.isEmpty()) {
            c.log("正在检查组件和依赖…");
            const auto custom=scan(c,entry,archive,tmp.filePath("components"));
            shared.append(custom);
            loadCatalog(c,shared);
            entry=c.entries[Str::number(src.mod)].toObject();
            if (entry.isEmpty()) fail("无法登记此模组。");
            if (entry["missing"].toArray().isEmpty()) {
                plan(c,{token(entry)},true);
                plan(c,{token(entry)},false);
            }
        }
        c.log("正在写入仓库…");
        putArchive(c,entry,archive);
    }
    if (old.isEmpty() || (old["custom"].toBool() && old["unavailable"].toBool()))
        publishCustom(c,Arr{customEntry(entry)});
    Str k=token(entry);
    if (text(entry,"group")=="zh-CN")
        for (const auto &v:c.rows)
            if (v.toObject()["fileId"]==entry["targetFileId"]) k=token(v.toObject());
    Str suffix;
    if (k=="20236") suffix="此素材需手动安装。";
    if (c.hidden.contains(k)) suffix="前置模组会在需要时自动安装。";
    const auto missing=strings(entry["missing"]);
    if (!missing.isEmpty()) suffix="还需补齐前置模组 "+missing.join("、");
    const bool queue=data["queue"].toBool() && suffix.isEmpty();
    if (queue) suffix="请在当前 Profile 核对选择并应用更改。";
    return {{"message","已入库 "+text(entry,"name")+"。"+suffix},{"refresh",true},
            {"key",k},{"queueKey",queue?k:Str{}},{"missing",array(missing)}};
}

Arr selection(Context &c,const Str &scope,bool complete) {
    Arr rows;
    if (scope.isEmpty() || scope=="translations") rows=c.rows;
    else {
        Keys roots;
        for (const auto &v:c.presets)
            if (text(v.toObject(),"key")==scope || text(v.toObject(),"name")==scope)
                roots=strings(v.toObject()["roots"]);
        if (roots.isEmpty()) fail("请选择有效的预设。");
        rows=plan(c,roots,true,{}, {},true).files();
        const auto original=rows;
        for (const auto &v:original) {
            if (text(v.toObject(),"source")!="local") continue;
            const Obj target=c.entries[staging::archiveTarget(c,v.toObject())].toObject();
            for (const auto &id:target["translationFileIds"].toArray())
                if (id.toInteger()>0) rows.append(c.entries["z"+Str::number(id.toInteger())]);
        }
    }
    Arr result;
    QSet<Str> seen;
    for (const auto &v:rows) {
        const auto e=v.toObject();
        const Str hash=text(e,"sha256");
        const bool local=text(e,"source")=="local";
        if (e["custom"].toBool() || hash.isEmpty() || seen.contains(hash) ||
            (scope=="translations" && !local) || (scope!="translations" && !complete && local)) continue;
        result.append(e);
        seen.insert(hash);
    }
    return result;
}

Obj sync(Context &c,const Str &op,const Obj &data) {
    const Str scope=text(data,"scope");
    const bool bundle=scope=="translations";
    if (bundle && !QFileInfo::exists(c.assets+"/private-zh.zip")) fail("此版本没有内嵌汉化。");
    const auto rows=selection(c,scope,data["complete"].toBool(true));
    qint64 size=0;
    int nexusCount=0,gitCount=0,localCount=0;
    for (const auto &v:rows) {
        const auto entry=v.toObject();
        const auto src=text(entry,"source");
        if (src=="local") {++localCount;continue;}
        size+=entry["bytes"].toInteger();
        if (src=="github") ++gitCount;
        else if (src=="nexus") ++nexusCount;
        else fail("清单包含未知来源。");
    }
    if (op=="repo.syncPlan") {
        const auto message=Str("共 %1 个包，Nexus %2 个，GitHub %3 个，本地汉化 %4 个。最多下载 %5 MiB。")
            .arg(rows.size()).arg(nexusCount).arg(gitCount).arg(localCount).arg(double(size)/1048576,0,'f',1);
        return {{"message",message}};
    }
    QTemporaryDir bundled;
    Obj verified;
    Arr pending,patches,errors;
    bool needsKey=false;
    int existing=0,generated=0,added=0,failed=0,missing=0,n=0;
    auto progress=[&](const Str &s,const Obj &e) {
        c.log(s+"  "+Str::number(++n)+"/"+Str::number(rows.size())+"  ·  "+text(e,"name").left(55));
    };
    const bool rulesAvailable=QFileInfo::exists(c.assets+"/zh-deltas.json");
    for (const auto &v:rows) {
        if (c.stop->load()) break;
        const auto e=v.toObject();
        progress("核对仓库",e);
        bool present=false;
        try {present=verifyArchive(c,e);}
        catch (const Str &error) {
            if (c.stop->load()) break;
            if (c.storage.value("mode")=="s3") throw;
            ++failed;
            errors.append(text(e,"name")+"  ·  "+error);
            continue;
        }
        if (present) {
            ++existing;
            verified[text(e,"fileId")]=e;
        } else if (text(e,"source")=="local") {
            if (bundle || rulesAvailable) patches.append(e);
            else { ++missing; errors.append("未随附  ·  "+text(e,"name")); }
        } else {
            if (text(e,"source")=="nexus") needsKey=true;
            pending.append(e);
        }
    }
    Str key;
    if (!c.stop->load() && needsKey) {
        key=text(data,"key").trimmed();
        key=key.isEmpty()?apiKey():checked(key);
        if (!validate(c,key)["premium"].toBool())
            fail("未确认当前账号具有 Nexus Premium 权限，已停止。");
    }
    if (!c.stop->load() && bundle && !patches.isEmpty()) {
        if (!bundled.isValid()) fail("无法创建临时目录。");
        unpack(c,c.assets+"/private-zh.zip",bundled.filePath("bundle"));
    }
    n=existing+missing+failed;
    // No patch worker starts until all its potential inputs are published.
    // Work on copies of the request context. Only counters and the next
    // phase's verified inputs are shared, never a network manager or reply.
    const auto run=[&](const Arr &group,bool translating) {
        if (group.isEmpty() || *c.stop) return;
        const Obj inputs=verified;
        const Str bundledPath=bundled.filePath("bundle");
        std::atomic<qsizetype> cursor{0};
        QMutex mutex,localWriter;
        const auto worker=[&](Context ctx) {
            while (!*ctx.stop) {
                const auto index=cursor.fetch_add(1);
                if (index>=group.size()) break;
                const auto e=group.at(index).toObject();
                const auto src=text(e,"source");
                {
                    QMutexLocker lock(&mutex);
                    progress(translating?"正在补全汉化":"正在入库",e);
                }
                try {
                    QTemporaryDir temp;
                    if (!temp.isValid()) fail("无法创建临时目录。");
                    auto path=temp.filePath("package.bin");
                    if (translating) {
                        if (bundle) path=safeJoin(bundledPath,text(e,"sha256"));
                        else writeBytes(path,translation(ctx,e,inputs));
                    } else {
                        const auto file=merge(e,{{"updateSource",src=="github"?"GitHub":"Nexus"},
                                                 {"updateFileId",e["fileId"]},{"asset",e["url"]}});
                        for (int attempt=0; ; ++attempt) {
                            try {fetch(ctx,file,path,key);break;}
                            catch (const Str &reason) {
                                if (reason.contains("HTTP 4") || attempt==2 || *ctx.stop) throw;
                                for (int t=0;t<(10<<attempt) && !*ctx.stop;++t) QThread::msleep(100);
                            }
                        }
                    }
                    if (*ctx.stop) break;
                    // The first three files may arrive at once. On Windows a
                    // racing mkpath on a new repository can fail for a peer.
                    // Keep downloads parallel, but commit local files serially.
                    bool created=false;
                    if (ctx.storage.value("mode")=="s3") created=putArchive(ctx,e,path);
                    else {
                        QMutexLocker writer(&localWriter);
                        if (*ctx.stop) break;
                        created=putArchive(ctx,e,path);
                    }
                    QMutexLocker lock(&mutex);
                    if (created) {
                        ++added;
                        if (translating && !bundle) ++generated;
                    } else ++existing;
                    verified[text(e,"fileId")]=e;
                } catch (const Str &problem) {
                    QMutexLocker lock(&mutex);
                    if (*ctx.stop) break;
                    ++failed;
                    errors.append(text(e,"name")+"  ·  "+problem);
                    if (problem.contains("HTTP 429")) *ctx.stop=true;
                }
            }
        };
        std::vector<std::future<void>> jobs;
        for (qsizetype i=0;i<group.size() && i<3;++i)
            jobs.push_back(std::async(std::launch::async,worker,c));
        for (auto &job:jobs) job.get();
    };
    run(pending,false);
    run(patches,true);
    const auto message=Str("新增 %1（含补全汉化 %2），已存在 %3，未随附 %4，失败 %5，未执行 %6。")
        .arg(added).arg(generated).arg(existing).arg(missing).arg(failed)
        .arg(rows.size()-added-existing-missing-failed);
    return {{"message",message},{"details",errors},{"refresh",true}};
}

Obj checkApp(Context &c) {
    const auto release=metadata(c,"https://api.github.com/repos/coding-eggs/stardew-manager/releases/latest",false);
    const auto tag=text(release,"tag_name");
    auto match=QRegularExpression("^v?([0-9]{1,6})\\.[0-9]{1,6}\\.[0-9]{1,6}$").match(tag);
    if (!match.hasMatch() || release["draft"].toBool(true) || release["prerelease"].toBool(true))
        fail("无法识别 GitHub 正式版。");
    Str message="GitHub 最新正式版为 "+tag+"。";
    message+=match.captured(1).toInt()<2 ? "此版本不会降级到 1.x。" : "请在发布记录中查看对应的安装包。";
    return {{"message",message},{"tag",tag}};
}
} // namespace
} // namespace upstream

Obj upstreamHandle(Context &c,const Str &op,const Obj &data) {
    if (op=="app.check") return upstream::checkApp(c);
    if (op.startsWith("mods.")) return upstream::update(c,op,data);
    if (op=="repo.saveAccount" || op=="repo.verifyAccount" || op=="repo.forgetAccount")
        return upstream::account(c,op,data);
    if (op=="repo.resolve" || op=="repo.add" || op=="repo.page") return upstream::add(c,op,data);
    if (op=="repo.sync" || op=="repo.syncPlan") return upstream::sync(c,op,data);
    fail("未知上游操作。");
}
} // namespace farm
