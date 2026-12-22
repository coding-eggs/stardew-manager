#include "repo.h"
#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <io.h>
#endif

namespace farm {
namespace repository {
namespace {
const Str Custom="custom-index.json", Versions="versions.json";

Str safeString(const QJsonValue &val,int limit=200)
{
    const auto s=val.toString().trimmed();
    if (s.isEmpty() || s.size()>limit || s.contains('\0')) fail("模组清单文字字段无效。");
    return s;
}
qint64 number(const QJsonValue &val,qint64 max=4294967295LL)
{
    const auto n=val.toInteger();
    if (!val.isDouble() || n<=0 || n>max) fail("模组编号或文件大小无效。");
    return n;
}
Str fileName(const QJsonValue &val)
{
    const auto s=safeString(val,240);
    static const QRegularExpression invalid(R"re([\\/:*?"<>|\x00-\x1f]|^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$))re", QRegularExpression::CaseInsensitiveOption);
    if (s.contains(invalid) || !Keys{"zip","rar","7z"}.contains(QFileInfo(s).suffix().toLower()))
        fail("模组归档文件名无效。");
    return s;
}
Str indexPath(const Context &c,const Str &key)
{
    if (!s3(c.storage)) return safeJoin(text(c.storage,"folder"),key);
    const Str scope=sha((baseUrl(c.storage)+"/"+text(c.storage,"bucket")).toUtf8());
    return safeJoin(c.home, (key==Versions ? "cache/versions/" : "cache/catalog/")+scope+".json");
}
QJsonDocument loadIndex(const Context &c,const Str &key,bool remote,QByteArray *etag=nullptr)
{
    auto fallback=key==Versions ? QJsonDocument(emptyHistory()) : QJsonDocument(Arr{});
    QJsonDocument doc;
    const bool inventoryIndex=key=="index.json";
    const auto max=inventoryIndex?64*1024*1024:IndexLimit;
    if (s3(c.storage) && remote) {
        const auto r=request(c,"GET",key,max);
        if (r.missing()) return fallback;
        r.check("读取 "+key);
        if (etag) {
            if (r.etag.isEmpty()) fail("S3 未返回索引版本标记，已停止更新。");
            *etag=r.etag;
        }
        doc=QJsonDocument::fromJson(r.body);
    } else {
        auto path=indexPath(c,key);
        if (!QFileInfo::exists(path) && s3(c.storage) && key==Custom
                && !QFileInfo::exists(QFileInfo(path).absolutePath()) && loadStorage(c)==c.storage)
            path=safeJoin(c.home,"added-mods.json");
        if (!QFileInfo::exists(path)) return fallback;
        if (QFileInfo(path).size()>max) fail("仓库索引过大。");
        doc=document(path);
    }
    if (doc.isNull() || (key==Custom && !doc.isArray()) || (key==Versions && !doc.isObject()))
        fail("仓库索引格式错误，请检查 "+key);
    return doc;
}

// Coordinate local repository mutations with both Qt and 1.x clients. The
// manager's home directory lock is held by the dispatcher.
class IndexLock {
public:
    explicit IndexLock(const Context &c) {
        const auto folder=text(c.storage,"folder");
        if (s3(c.storage) || QDir(folder)==QDir(c.home)) return;
        if (!QDir().mkpath(folder)) fail("无法创建仓库。");
        f.setFileName(safeJoin(folder,"manager.lock"));
        if (!f.open(QIODevice::ReadWrite)) fail("无法打开仓库锁。");
#ifdef Q_OS_WIN
        OVERLAPPED ov{};
        if (!LockFileEx(reinterpret_cast<HANDLE>(_get_osfhandle(f.handle())),
                        LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY,0,1,0,&ov))
            fail("其他客户端正在修改仓库，请稍后重试。");
#endif
    }
private:
    QFile f;
};

QJsonDocument publishIndex(Context &c,const Str &key,
                           const std::function<QJsonDocument(const QJsonDocument &)> &combine,
                           const std::function<void(const Obj &)> &guard={})
{
    if (c.readonly || loadStorage(c)!=c.storage) fail("仓库已切换或当前只读。");
    IndexLock lock(c);
    for (int retry=0;retry<3;++retry) {
        QByteArray etag;
        const auto before=loadIndex(c,key,true,&etag);
        if (guard) guard(validatedHistory(before.object()));
        const auto after=combine(before);
        if (before==after) return before;
        auto payload=after.toJson(QJsonDocument::Compact);
        if (payload.size()>IndexLimit) fail("仓库索引过大。");
        if (!s3(c.storage)) {
            writeBytes(indexPath(c,key),payload);
            return after;
        }
        QBuffer buffer(&payload);
        buffer.open(QIODevice::ReadOnly);
        const auto r=request(c,"PUT",key,IndexLimit,nullptr,&buffer,sha(payload).toLatin1(),
                             etag.isEmpty()?QByteArray("*"):etag);
        if (r.status==409 || r.status==412) continue;
        r.check("保存 "+key);
        const auto check=loadIndex(c,key,true);
        if (combine(check)==check) return check;
    }
    fail("其他客户端正在更新仓库索引，请重试。");
}

void mirror(const Context &c,const Str &key,const QJsonDocument &doc)
{
    if (!s3(c.storage)) return;
    try {
        writeBytes(indexPath(c,key),doc.toJson(QJsonDocument::Compact));
    } catch (const Str &error) {
        c.log("S3 已确认保存，本地索引副本更新失败。"+error);
    }
}

void validatePin(const Str &key,const Obj &pin)
{
    static const Keys required{"version","sha256","bytes","fileName","key","updateSource","updateFileId"};
    static const QRegularExpression version(R"(^[vV]?[0-9]{1,8}(?:\.[0-9]{1,8}){0,3}(?:\+[\w.-]+)?$)");
    for (const auto &k : required) if (!pin.contains(k)) fail("版本清单缺少 "+k);
    for (const auto &k : pin.keys())
        if (!required.contains(k) && k!="updateRequires" && k!="updateTarget") fail("版本清单包含无效字段。");
    if (!version.match(pin["version"].toString()).hasMatch() || pin["updateSource"]!="S3" ||
            !pin["key"].toString().startsWith("archives/")) fail("仓库版本内容无效。");
    const Str path=text(pin,"key");
    if (QDir::cleanPath(path)!=path || path.contains(QRegularExpression(R"re([<>:"|?*\\\x00-\x1f])re")))
        fail("仓库版本路径无效。");
    fileName(pin["fileName"]);
    number(pin["bytes"],3LL*1024*1024*1024);
    blobKey(pin);
    for (const auto &id : Keys{"updateTarget","updateFileId"}) {
        if (!pin.contains(id)) continue;
        if (id=="updateTarget" && !key.startsWith('z') && !key.startsWith('f'))
            fail("仓库版本目标无效。");
        if (!pin[id].isNull() && (!pin[id].isDouble() || pin[id].toDouble()!=pin[id].toInteger()))
            fail("仓库版本文件编号无效。");
    }
    if (pin.contains("updateRequires") && !pin["updateRequires"].isArray()) fail("前置声明无效。");
    for (const auto &id : pin["updateRequires"].toArray())
        if (!id.isDouble() || id.toDouble()!=id.toInteger()) fail("前置声明格式无效。");
}

void publishHistory(Context &c,const Obj &records,bool preserve,const QSet<Str> &base,
                    const std::function<void(const Obj &)> &guard={})
{
    if (records.isEmpty()) {
        if (s3(c.storage)) mirror(c,Versions,QJsonDocument(c.history));
        return;
    }
    auto doc=publishIndex(c,Versions,[&](const QJsonDocument &old) {
        return QJsonDocument(mergeHistory(old.object(),records,preserve,base));
    },guard);
    c.history=doc.object();
    mirror(c,Versions,doc);
}
}

Arr mergeCustom(const Arr &a,const Arr &b)
{
    Arr out;
    QHash<Str,Obj> seen;
    for (const auto &rows : {a,b}) {
        for (const auto &v : rows) {
            const auto e=customEntry(v.toObject());
            const auto key=token(e);
            if (!seen.contains(key)) { seen.insert(key,e); out.append(e); }
            else if (e!=seen.value(key)) fail("模组 "+key+" 已有不同的归档记录，请用模组更新管理版本。");
        }
    }
    return out;
}

Obj validatedHistory(const Obj &raw)
{
    static const QRegularExpression key(R"(^[zf]?-?\d+$)"), hash("^[a-f0-9]{64}$");
    if (raw.size()!=2 || raw["format"].toInteger()!=1 || !raw["packages"].isObject())
        fail("版本清单损坏，请检查 versions.json。");
    const auto records=raw["packages"].toObject();
    for (auto it=records.constBegin();it!=records.constEnd();++it) {
        const auto rec=it.value().toObject();
        const auto list=rec["versions"].toArray();
        if (!key.match(it.key()).hasMatch() || !hash.match(rec["base"].toString()).hasMatch() || list.isEmpty())
            fail("仓库版本历史无效。");
        Str previous;
        bool validDefault=!rec.contains("defaultSha256") || rec["defaultSha256"]==rec["base"];
        for (const auto &v : list) {
            auto pin=v.toObject();
            validatePin(it.key(),pin);
            const auto current=text(pin,"version");
            if (!previous.isEmpty() && compareVersion(current,previous)<=0) fail("仓库版本历史顺序无效。");
            previous=current;
            if (pin["sha256"]==rec["defaultSha256"]) validDefault=true;
        }
        if (!validDefault) fail("仓库默认版本不存在。");
    }
    return raw;
}

Obj mergeHistory(const Obj &current,const Obj &records,bool preserve,const QSet<Str> &keepBase)
{
    auto known=validatedHistory(current)["packages"].toObject();
    validatedHistory({{"format",1},{"packages",records}});
    for (auto it=records.constBegin();it!=records.constEnd();++it) {
        const auto key=it.key();
        const auto old=known[key].toObject(), addition=it.value().toObject();
        if (!old.isEmpty() && old["base"]!=addition["base"]) fail("原始归档与仓库版本历史不一致 "+key);
        auto selected=[](const Obj &o) {
            return o["defaultSha256"].toString(text(o["versions"].toArray().last().toObject(),"sha256"));
        };
        auto target=selected(addition);
        if (preserve && !old.isEmpty()) target=selected(old);
        if (preserve && old.isEmpty() && keepBase.contains(key)) target=text(addition,"base");
        auto pins=old["versions"].toArray();
        if (!preserve && !old.isEmpty()) {
            for (const auto &prev : std::as_const(pins)) {
                const auto version=prev.toObject();
                if (version["sha256"]==selected(old) &&
                        compareVersion(text(version,"version"),text(addition["versions"].toArray().last().toObject(),"version"))>0)
                    fail("仓库已有更新版本，请重新检查 "+key);
            }
        }
        for (const auto &v : addition["versions"].toArray()) {
            const auto pin=v.toObject();
            qsizetype pos=0;
            while (pos<pins.size() && compareVersion(text(pins[pos].toObject(),"version"),text(pin,"version"))<0) ++pos;
            if (pos<pins.size() && !compareVersion(text(pins[pos].toObject(),"version"),text(pin,"version"))) {
                const auto original=pins[pos].toObject();
                if (pin["sha256"]!=original["sha256"] || pin["bytes"]!=original["bytes"])
                    fail("同一版本的文件摘要不同，已停止同步 "+key);
            } else pins.insert(pos,pin);
        }
        Obj record{{"base",addition["base"]},{"versions",pins}};
        if (text(pins.last().toObject(),"sha256")!=target) record["defaultSha256"]=target;
        known[key]=record;
    }
    const auto merged=validatedHistory({{"format",1},{"packages",known}});
    if (QJsonDocument(merged).toJson(QJsonDocument::Compact).size()>IndexLimit) fail("仓库版本清单体积超限。");
    return merged;
}

void importHistory(Context &c,const Obj &records,const QSet<Str> &base)
{
    publishHistory(c,records,true,base);
}
}

using namespace repository;
Obj customEntry(const Obj &raw)
{
    const auto mid=number(raw["modId"]);
    const auto fid=raw["fileId"].isNull() || raw["fileId"].isUndefined() ? QJsonValue(QJsonValue::Null)
                                                                      : QJsonValue(number(raw["fileId"]));
    auto comps=raw["components"].toArray(), deps=raw["requiredIds"].toArray();
    if (comps.isEmpty() || comps.size()>256 || !raw["requiredIds"].isArray() || deps.size()>1024)
        fail("模组清单缺少组件或前置声明。");
    Arr components, required;
    for (const auto &item : std::as_const(comps)) {
        const auto c=item.toObject();
        components.append(Obj{{"uniqueId",safeString(c["uniqueId"])},{"version",safeString(c["version"],80)}});
    }
    for (const auto &dep : std::as_const(deps)) required.append(safeString(dep));
    const auto url="https://www.nexusmods.com/stardewvalley/mods/"+Str::number(mid)+"?tab=files";
    Obj e{{"modId",mid},{"fileId",fid},{"fileName",fileName(raw["fileName"])},
          {"name",safeString(raw["name"])},{"bytes",number(raw["bytes"],3LL*1024*1024*1024)},
          {"sha256",safeString(raw["sha256"])},{"version",safeString(raw["version"],80)},
          {"components",components},{"requiredIds",required},{"zhStatus",raw["zhStatus"]=="embedded"?"embedded":"unknown"},
          {"description",raw["description"].toString().isEmpty()?Str("从 Nexus 添加的模组。"):safeString(raw["description"],1200)},
          {"source","nexus"},{"group","utility"},{"custom",true},{"requiresModIds",Arr{2400}},
          {"translationFileIds",Arr{}},{"url",fid.isNull()?url:url+"&file_id="+Str::number(fid.toInteger())}};
    e["key"]=blobKey(e);
    return e;
}

QJsonDocument repoIndex(Context &c) { return loadIndex(c,"index.json",true); }
Arr loadExtras(Context &c,bool remote) { return mergeCustom(loadIndex(c,Custom,remote).array(),{}); }
Obj loadHistory(Context &c,bool remote) { return validatedHistory(loadIndex(c,Versions,remote).object()); }

void publishCustom(Context &c,const Arr &entries)
{
    auto rows=entries.isEmpty() ? loadExtras(c,true) : publishIndex(c,Custom,[&](const QJsonDocument &old){
        const auto combined=mergeCustom(old.array(),entries);
        Context check=c;
        loadCatalog(check,combined);
        return QJsonDocument(combined);
    }).array();
    mirror(c,Custom,QJsonDocument(rows));
    if (!rows.isEmpty()) {
        auto legacy=safeJoin(c.home,"added-mods.json");
        auto previous=QFileInfo::exists(legacy)?document(legacy).array():Arr{};
        Obj byId;
        for (const auto &e : std::as_const(previous)) byId[token(e.toObject())]=e;
        for (const auto &e : std::as_const(rows)) byId[token(e.toObject())]=e;
        Arr merged;
        for (const auto &e : std::as_const(byId)) merged.append(e);
        writeBytes(legacy,QJsonDocument(merged).toJson(QJsonDocument::Compact));
    }
    loadCatalog(c,rows);
}

void publishVersions(Context &c,const Obj &records)
{
    publishHistory(c,records,false,{});
}

void publishVersions(Context &c,const Obj &records,const std::function<void(const Obj &)> &guard)
{
    publishHistory(c,records,false,{},guard);
}
}
