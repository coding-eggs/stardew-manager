#include "repo.h"

namespace farm {
using namespace repository;

namespace {
void validate(const Obj &s)
{
    const auto folder=text(s,"folder");
    if ((!s3(s) && s["mode"]!="local") || !QDir::isAbsolutePath(folder)
            || folder.startsWith(':') || (s.contains("sealed") && !s["sealed"].isString()))
        fail("仓库类型或目录无效。");
    if (!s3(s)) return;
    const QUrl u(text(s,"endpoint"),QUrl::StrictMode);
    if (!u.isValid() || (u.scheme()!="http" && u.scheme()!="https") || u.host().isEmpty()
            || u.port()==0 || !u.userInfo().isEmpty() || u.authority().contains('@')
            || (!u.path().isEmpty() && u.path()!="/") || u.hasQuery() || u.hasFragment()
            || !QRegularExpression("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$").match(text(s,"bucket")).hasMatch())
        fail("请填写完整的 HTTP(S) 服务地址和有效桶名。");
}

Obj changeSettings(const Context &c, const Obj &data)
{
    const auto &old=c.storage;
    Obj s=old;
    s["mode"]=data["mode"];
    const Str folder=data["folder"].toString(text(old,"folder")).trimmed();
    s["folder"]=QDir::cleanPath(QDir::fromNativeSeparators(localPath(folder)));
    if (s3(s)) {
        s["endpoint"]=text(data,"endpoint").trimmed();
        s["endpoint"]=baseUrl(s);
        s["bucket"]=text(data,"bucket").trimmed();
    }
    validate(s);
    if (!s3(s)) return s;
    const bool same=entropy(old)==entropy(s);
    if (!same || data["forget"].toBool()) s["sealed"]="";
    const auto access=text(data,"access").trimmed(), secret=text(data,"secret").trimmed();
    if (!access.isEmpty() || !secret.isEmpty()) {
        validatePair(access,secret);
        auto value=QJsonDocument(Arr{access,secret}).toJson(QJsonDocument::Compact);
        s["sealed"]=Str::fromLatin1(protect(value,entropy(s),false).toBase64());
        value.fill(0);
    } else if (!same && !text(old,"sealed").isEmpty()) {
        fail("服务地址或桶名已变化，请重新填写两项密钥。");
    }
    return s;
}

void checkFolder(const Context &c, const Str &folder)
{
    auto plain=[](const Str &value) {
        return QDir::cleanPath(QDir::fromNativeSeparators(value)).toCaseFolded()+"/";
    };
    if (QDir(folder).isRoot()) fail("请为仓库选择独立的目录。");
    const auto check=plain(folder);
    for (const auto &item : Keys{c.folder,c.home+"/cache",c.saves,c.home+"/save-links",
                                 c.home+"/backups",c.game,c.home+"/exports"}) {
        if (item.isEmpty()) continue;
        if (plain(item).startsWith(check) || check.startsWith(plain(item)))
            fail("请为仓库选择独立的普通目录。");
    }
    safeJoin(folder,"custom-index.json");
    if (!QDir().mkpath(folder)) fail("无法创建仓库目录。");
}

bool valid(const Str &path,const Obj &entry)
{
    QFileInfo info(path);
    return info.isFile() && info.size()==entry["bytes"].toInteger() && digest(path)==entry["sha256"];
}

Keys candidates(const Obj &e)
{
    Keys keys{blobKey(e)};
    const auto legacy=text(e,"key");
    if (legacy.startsWith("archives/") && legacy!=keys[0]) {
        if (QDir::cleanPath(legacy)!=legacy || legacy.contains('\\') || legacy.contains('\0'))
            fail("无效的旧版归档位置。");
        keys.prepend(legacy);
    }
    return keys;
}

Str remoteGet(const Context &c,const Obj &entry,const Str &key,const Str &temp)
{
    if (temp.isEmpty() || !QDir().mkpath(temp)) fail("无法创建临时下载目录。");
    const Str path=safeJoin(temp,QFileInfo(blobKey(entry)).fileName());
    if (valid(path,entry)) return path;
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly)) fail("无法写入临时归档。");
    const auto response=request(c,"GET",key,entry["bytes"].toInteger(),&file);
    if (response.missing()) return {};
    response.check("下载归档");
    if (!file.commit() || !valid(path,entry)) fail("S3 归档 SHA-256 校验失败 "+text(entry,"name"));
    return path;
}
}

Obj loadStorage(const Context &c)
{
    const Str path=safeJoin(c.home,"repository.json");
    Obj s{{"mode","local"},{"folder",c.home+"/repository"},{"endpoint",""},{"bucket",""},{"sealed",""}};
    if (QFileInfo::exists(path)) {
        const auto stored=read(path);
        for (auto i=stored.constBegin(); i!=stored.constEnd(); ++i)
            if (!s.contains(i.key()) || !i.value().isString()) fail("仓库设置损坏，请检查 repository.json。");
        for (const auto &key : Keys{"folder","mode","endpoint","bucket"})
            if (!stored.contains(key)) fail("仓库设置不完整，请检查 repository.json。");
        s=merge(s,stored);
        s["folder"]=QDir::fromNativeSeparators(text(s,"folder"));
    }
    validate(s);
    return s;
}

Str blobKey(const Obj &entry)
{
    static const QRegularExpression hash("^[a-f0-9]{64}$");
    const auto id=text(entry,"sha256");
    const auto suffix=QFileInfo(text(entry,"fileName")).suffix().toLower();
    if (!hash.match(id).hasMatch() || !Keys{"zip","rar","7z"}.contains(suffix))
        fail("归档校验码或后缀无效。");
    return "archives/objects/"+id+"."+suffix;
}

QSet<Str> inventory(Context &c)
{
    QMap<Str,QPair<Str,qint64>> index;
    QSet<Str> found;
    for (const auto &item : std::as_const(c.rows)) {
        const auto base=item.toObject();
        if (base["unavailable"].toBool()) continue;
        const auto e=latest(c,base);
        const auto size=e["bytes"].toInteger();
        for (const Str &key : candidates(e)) {
            if (s3(c.storage)) index.insert(key,{token(base),size});
            else {
                const QFileInfo file(safeJoin(text(c.storage,"folder"),key));
                if (file.isFile() && file.size()==size) { found.insert(token(base)); break; }
            }
        }
    }
    return s3(c.storage) ? remoteInventory(c,index) : found;
}

Str obtain(Context &c, const Obj &entry, const Str &temp)
{
    for (const auto &key : candidates(entry)) {
        if (s3(c.storage)) {
            const auto path=remoteGet(c,entry,key,temp);
            if (!path.isEmpty()) return path;
        } else {
            auto path=safeJoin(text(c.storage,"folder"),key);
            if (valid(path,entry)) return path;
        }
    }
    fail("仓库缺包或文件校验失败，请先补齐 "+text(entry,"name")+" "+text(entry,"version"));
}

bool verifyArchive(Context &c,const Obj &entry)
{
    bool corrupt=false;
    for (const auto &key : candidates(entry)) {
        if (!s3(c.storage)) {
            const auto path=safeJoin(text(c.storage,"folder"),key);
            if (!QFileInfo::exists(path)) continue;
            if (valid(path,entry)) return true;
            corrupt=true;
            continue;
        }
        const auto head=request(c,"HEAD",key);
        if (head.missing()) continue;
        head.check("校验归档");
        if (head.length!=entry["bytes"].toInteger() ||
                (!head.hash.isEmpty() && head.hash!=text(entry,"sha256").toLatin1()))
            fail("S3 同名归档大小或摘要不同，已停止操作。");
        if (head.hash.isEmpty()) {
            QTemporaryDir tmp;
            if (!tmp.isValid() || remoteGet(c,entry,key,tmp.path()).isEmpty())
                fail("未能验证 S3 旧归档。");
        }
        return true;
    }
    if (corrupt) fail("归档校验失败 "+text(entry,"name"));
    return false;
}

bool putArchive(Context &c,const Obj &entry,const Str &path)
{
    if (c.readonly || loadStorage(c)!=c.storage) fail("仓库为只读或设置已变化。");
    const auto key=blobKey(entry);
    if (!valid(path,entry)) fail("归档校验失败 "+text(entry,"name"));
    QFile src(path);
    if (!src.open(QIODevice::ReadOnly)) fail("无法读取归档文件。");
    if (s3(c.storage)) {
        if (verifyArchive(c,entry)) return false;
        const auto put=request(c,"PUT",key,IndexLimit,nullptr,&src,text(entry,"sha256").toLatin1(),"*");
        if (put.status!=412 && put.status!=409) put.check("上传归档");
        if (!verifyArchive(c,entry)) fail("无法验证刚上传的归档。");
        return put.status!=412 && put.status!=409;
    }
    for (const auto &choice : candidates(entry))
        if (valid(safeJoin(text(c.storage,"folder"),choice),entry)) return false;
    auto dest=safeJoin(text(c.storage,"folder"),key);
    if (!QDir().mkpath(QFileInfo(dest).absolutePath())) fail("无法创建归档目录。");
    QSaveFile target(dest);
    if (!target.open(QIODevice::WriteOnly)) fail("无法写入仓库归档。");
    QCryptographicHash check(QCryptographicHash::Sha256);
    while (!src.atEnd()) {
        auto chunk=src.read(1024*1024);
        if (chunk.isEmpty() || target.write(chunk)!=chunk.size()) fail("归档复制失败。");
        check.addData(chunk);
    }
    if (check.result().toHex()!=text(entry,"sha256").toLatin1() || !target.commit()) fail("归档复制校验失败。");
    return true;
}

Obj repoSettings(const Context &c)
{
    const auto &s=c.storage;
    const auto source=nexusSource();
    return {{"revision",stamp(s)},{"mode",s["mode"]},{"folder",QDir::toNativeSeparators(text(s,"folder"))},
            {"endpoint",s["endpoint"]},{"bucket",s["bucket"]},{"encrypted",!text(s,"sealed").isEmpty()},
            {"accountSource",source},{"accountSaved",source=="Windows 加密保存"},
            {"presets",c.presets},{"translations",QFileInfo::exists(c.assets+"/private-zh.zip")},{"rules",QFileInfo::exists(c.assets+"/zh-deltas.json")}};
}

Obj repoHandle(Context &c,const Str &op,const Obj &data)
{
    if (op=="repo.show") return {{"settings",repoSettings(c)}};
    if (data["revision"]!=stamp(c.storage) || loadStorage(c)!=c.storage)
        fail("仓库设置已变化，请重新打开仓库管理。");
    if (op=="repo.probe" || op=="repo.configure") {
        Context next=c;
        next.storage=changeSettings(c,data);
        if (op=="repo.probe") {
            if (!s3(next.storage)) fail("请先选择 S3 仓库。");
            for (const auto &key : Keys{"index.json","custom-index.json",""}) {
                const auto head=request(next,"HEAD",key,IndexLimit,nullptr,nullptr,{},{},{},true);
                if (head.missing() && !key.isEmpty()) continue;
                head.check("连接测试");
                return {{"message","已连接 S3。未测试写入权限，未保存设置。"}};
            }
        }
        if (c.readonly) fail("只读模式不可保存设置。");
        if (!s3(next.storage)) checkFolder(next,text(next.storage,"folder"));
        else if (!data["forget"].toBool()) credentials(next.storage);
        const auto local=loadExtras(next,false);
        loadCatalog(next,local);
        Obj record=next.storage;
        record["folder"]=QDir::toNativeSeparators(text(record,"folder"));
        write(safeJoin(c.home,"repository.json"),record);
        c.storage=next.storage;
        return {{"message","已保存"+repository::label(c.storage)+"设置。"},{"refresh",true},{"settings",repoSettings(c)}};
    }
    if (op=="repo.refresh") {
        const auto history=loadHistory(c,true);
        const auto extras=loadExtras(c,true);
        loadCatalog(c,extras);
        c.history=history;
        publishCustom(c,{});
        importHistory(c,{},{});
        return {{"message","仓库清单已刷新。"},{"refresh",true}};
    }
    return packs(c,op,data);
}
}
