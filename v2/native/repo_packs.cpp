#include "repo.h"
#include <qt_windows.h>

namespace farm::repository {
namespace {
constexpr qint64 MaxTotal=24LL*1024*1024*1024;

// The legacy .fmpack schema is a ZIP with exactly manifest.json and one
// files/<sha> member per distinct payload. Extract only known, flat names.
QByteArray seven(const Context &c,const Keys &args,const Str &directory={},qint64 limit=IndexLimit)
{
    const auto folder=c.assets+"/7zip/";
    static const thread_local bool checked=[&] {
        if (digest(folder+"7z.exe")!="dc0493429fe28136fcb177a0e77c9875cbb3b0bff5f2f8eeba4df302e98cef76" ||
            digest(folder+"7z.dll")!="500db9eb17f3c21b729ba41dd02ecfe1823da05028c7e4ba129084cc74cc364e")
            fail("7-Zip 组件校验未通过。");
        return true;
    }();
    Q_UNUSED(checked)
    QProcess proc;
    proc.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *a){a->flags|=CREATE_NO_WINDOW;});
    proc.setStandardInputFile(QProcess::nullDevice());
    proc.setStandardErrorFile(QProcess::nullDevice());
    proc.setWorkingDirectory(directory.isEmpty()?folder:directory);
    proc.start(folder+"7z.exe",args);
    if (!proc.waitForStarted()) fail("无法启动资源包工具。");
    QElapsedTimer timer;
    timer.start();
    QByteArray out;
    do {
        proc.waitForReadyRead(250);
        out+=proc.readAllStandardOutput();
        if (out.size()>limit || timer.elapsed()>1800000 || c.stop->load()) {
            proc.kill();
            proc.waitForFinished();
            fail("资源包内容超限、操作超时或已取消。");
        }
    } while (proc.state()!=QProcess::NotRunning);
    if (proc.exitStatus()!=QProcess::NormalExit || proc.exitCode()!=0)
        fail("无法读取或创建资源包，请检查文件、磁盘空间及访问权限。");
    return out;
}

// Several 7-Zip processes inspect and extract the same file. Keep it open
// read-only throughout the import so it cannot be swapped after inspection.
class PackageLease {
public:
    explicit PackageLease(const Str &path) {
        Str native=QDir::toNativeSeparators(path);
        if (native.size()>245 && native.at(1)==':') native="\\\\?\\"+native;
        handle=CreateFileW(reinterpret_cast<LPCWSTR>(native.utf16()),GENERIC_READ,FILE_SHARE_READ,
                           nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
        if (handle==INVALID_HANDLE_VALUE) fail("资源包无法读取或仍在写入，请重试。");
    }
    ~PackageLease() { CloseHandle(handle); }
    Q_DISABLE_COPY(PackageLease)
private:
    HANDLE handle;
};

Obj inspect(const Context &c,const Str &path,QMap<Str,qint64> *sizes=nullptr)
{
    if (!QFileInfo(path).isFile() || QFileInfo(path).isSymLink()) fail("请选择普通资源包文件。");
    auto list=seven(c,{"l","-tzip","-slt","-ba","-sccUTF-8","-p-","--",path});
    const auto blocks=Str::fromUtf8(list).remove('\r').split("\n\n",Qt::SkipEmptyParts);
    if (blocks.isEmpty() || blocks.size()>10000) fail("资源包条目数量异常。");
    static const QRegularExpression member("^(?:manifest\\.json|files/[a-f0-9]{64})$");
    static const QRegularExpression shaPattern("^[a-f0-9]{64}$");
    QSet<Str> names;
    qint64 total=0;
    for (const auto &block : blocks) {
        QMap<Str,Str> fields;
        for (const auto &line : block.split('\n',Qt::SkipEmptyParts)) {
            const auto pos=line.indexOf(" = ");
            if (pos<=0 || fields.contains(line.left(pos))) fail("资源包条目信息异常。");
            fields.insert(line.left(pos),line.mid(pos+3));
        }
        const Str name=QDir::fromNativeSeparators(fields.value("Path"));
        bool valid=false;
        const auto size=fields.value("Size").toLongLong(&valid);
        const auto flags=fields.value("Attributes");
        if (!member.match(name).hasMatch() || names.contains(name) || !valid || size<1
                || size>(name=="manifest.json" ? IndexLimit : 3LL*1024*1024*1024)
                || (total+=size)>MaxTotal || fields.value("Folder")!="-" || fields.value("Encrypted")!="-"
                || fields.contains("Symbolic Link") || fields.contains("Hard Link")
                || flags.startsWith('l') || flags.contains(" l") || flags.section(' ',0,0).contains('L'))
            fail("资源包包含不安全条目或体积超限。");
        names.insert(name);
        if (sizes && name.startsWith("files/")) sizes->insert(name.mid(6),size);
    }
    if (!names.remove("manifest.json")) fail("资源包缺少清单。");
    const auto raw=seven(c,{"x","-tzip","-so","-p-","--",path,"manifest.json"});
    const auto info=QJsonDocument::fromJson(raw).object();
    if (info["format"]!="farmmods/1" || info["catalog"]!=digest(c.assets+"/catalog.json"))
        fail("资源包版本或内置清单不匹配。");
    const auto files=info["files"].toObject();
    if (files.isEmpty() || !info["reuse"].isArray() || !info["custom"].isArray())
        fail("资源包校验清单异常。");
    QSet<Str> expected;
    for (const auto &value : files) {
        if (!shaPattern.match(value.toString()).hasMatch()) fail("资源包校验码无效。");
        expected.insert("files/"+value.toString());
    }
    for (const auto &value : info["reuse"].toArray())
        if (!expected.remove("files/"+value.toString())) fail("资源包增量清单异常。");
    if (names!=expected) fail("资源包缺少文件或包含额外条目。");
    return info;
}

Obj portable(const Obj &pin)
{
    Obj out;
    for (const auto &k : Keys{"version","bytes","fileName","sha256","updateFileId","updateTarget","updateRequires"})
        if (pin.contains(k)) out[k]=pin[k];
    out["key"]=blobKey(pin);
    out["updateSource"]="S3";
    return out;
}

Obj fileMap(const Arr &rows,bool all)
{
    Obj files;
    for (const auto &value : rows) {
        const auto e=value.toObject();
        Str key=token(e);
        if (all && e.contains("updateSource")) key="history:"+key+":"+text(e,"sha256");
        files[key]=e["sha256"];
    }
    return files;
}

Obj uniqueEntries(const Arr &rows)
{
    Obj entries;
    for (const auto &value : rows) {
        const auto e=value.toObject();
        const auto hash=text(e,"sha256");
        if (entries.contains(hash)) {
            const auto old=entries[hash].toObject();
            if (old["bytes"]!=e["bytes"] || blobKey(old)!=blobKey(e)) fail("同一归档的格式或大小不一致。");
        } else entries[hash]=e;
    }
    return entries;
}

Arr historyRows(const Context &c,const Obj &history,bool portableOnly)
{
    const Obj records=validatedHistory(history)["packages"].toObject();
    Arr rows;
    for (auto i=records.constBegin();i!=records.constEnd();++i) {
        const auto base=c.entries.value(i.key()).toObject();
        if (base.isEmpty() || base["unavailable"].toBool() || base["sha256"]!=i.value().toObject()["base"])
            fail("版本历史与原始清单不匹配 "+i.key());
        for (auto value:i.value().toObject()["versions"].toArray()) {
            const auto pin=value.toObject();
            if (compareVersion(text(pin,"version"),text(base,"version"))<=0)
                fail("版本历史早于或等于初始版 "+i.key());
            if (portableOnly && pin["key"]!=blobKey(pin)) fail("资源包不能指定外部归档地址。");
            rows.append(merge(base,pin));
        }
    }
    return rows;
}

Obj issue(const Context &c,const Str &mode,const Arr &rows,QJsonValue recipe,Obj history)
{
    const auto files=fileMap(rows,recipe.isNull());
    Arr extras;
    QSet<Str> ids;
    for (const QJsonValue row:rows) {
        const auto key=token(row.toObject());
        if (row["custom"].toBool() && !ids.contains(key)) {
            extras.append(customEntry(c.entries.value(key).toObject()));
            ids.insert(key);
        }
    }
    Obj info{{"format","farmmods/1"},{"catalog",digest(c.assets+"/catalog.json")},{"mode",mode},
             {"files",files},{"recipe",recipe},{"custom",extras},{"reuse",Arr{}}};
    if (!history["packages"].toObject().isEmpty()) info["history"]=history;
    return info;
}

Obj selection(Context &c,const Str &mode,const Str &name,Arr &rows,bool exporting)
{
    if (mode=="all") {
        Obj records;
        QSet<Str> omit;
        const auto history=c.history["packages"].toObject();
        for (auto it=history.constBegin();it!=history.constEnd();++it) {
            auto rec=it.value().toObject();
            Arr versions;
            for (const auto &v:rec["versions"].toArray()) versions.append(portable(v.toObject()));
            rec["versions"]=versions;
            records[it.key()]=rec;
            if (exporting && rec.value("defaultSha256")!=rec["base"] && c.entries.contains(it.key())
                    && !verifyArchive(c,c.entries.value(it.key()).toObject())) omit.insert(it.key());
        }
        for (const QJsonValue row:std::as_const(c.rows))
            if (!row["unavailable"].toBool() && !omit.contains(token(row.toObject()))) rows.append(row);
        for (const auto &row:historyRows(c,c.history,false)) rows.append(row);
        return issue(c,mode,rows,QJsonValue::Null,{{"format",1},{"packages",records}});
    }
    Plan p;
    if (mode=="profile") {
        const auto saved=current(c,name);
        p=plan(c,strings(saved["roots"]),saved["chinese"].toBool(),{},saved["overrides"].toObject(),true);
        Obj installed;
        for (const QJsonValue e:p.packages) installed[token(e.toObject())]=e["version"];
        if (installed!=saved["packages"]) fail("请先应用已变化的前置规则。");
    } else if (mode=="preset") {
        for (const QJsonValue preset:std::as_const(c.presets)) {
            if (preset["key"]==name || preset["name"]==name) {
                p=plan(c,strings(preset["roots"]),true);
                break;
            }
        }
    } else fail("未知的资源包导出范围。");
    rows=p.files();
    if (rows.isEmpty()) fail("配置为空或预设不存在。");
    Obj pins;
    for (auto it=p.overrides.constBegin();it!=p.overrides.constEnd();++it) pins[it.key()]=portable(it.value().toObject());
    return issue(c,mode,rows,Obj{{"roots",array(p.roots)},{"chinese",p.chinese},{"overrides",pins}},{});
}

Obj exportPack(Context &c,const Obj &data,Obj info,const Obj &unique)
{
    const auto path=localPath(text(data,"path"));
    if (QFileInfo::exists(path) || QFileInfo(path).isSymLink() || !path.endsWith(".fmpack",Qt::CaseInsensitive))
        fail("请选择新的 .fmpack 文件名。");
    Arr reuse;
    if (!text(data,"base").isEmpty()) {
        const auto base=inspect(c,localPath(text(data,"base")));
        for (const auto &v:base["files"].toObject()) if (unique.contains(v.toString()) && !reuse.contains(v)) reuse.append(v);
    }
    info["reuse"]=reuse;
    const auto parent=QFileInfo(path).absolutePath();
    if (!QDir().mkpath(parent)) fail("无法创建导出目录。");
    QTemporaryDir dir(parent+"/.pack-XXXXXX");
    if (!dir.isValid() || !QDir().mkpath(dir.filePath("payload/files"))) fail("无法创建导出暂存目录。");
    const auto body=QJsonDocument(info).toJson(QJsonDocument::Compact);
    if (body.size()>IndexLimit) fail("导出清单过大。");
    writeBytes(dir.filePath("payload/manifest.json"),body);
    qint64 total=0;
    int count=0;
    for (auto it=unique.constBegin();it!=unique.constEnd();++it) {
        if (reuse.contains(it.key())) continue;
        const auto e=it.value().toObject();
        if ((total+=e["bytes"].toInteger())>MaxTotal-IndexLimit) fail("请分批导出。");
        c.log(Str("导出 %1/%2  ").arg(++count).arg(unique.size()-reuse.size())+text(e,"name"));
        const auto source=obtain(c,e,dir.filePath("incoming"));
        const auto target=dir.filePath("payload/files/"+it.key());
        const bool copied=s3(c.storage)?QFile::rename(source,target):QFile::copy(source,target);
        if (!copied || digest(target)!=it.key()) fail("复制或校验归档失败。");
    }
    const auto tmp=dir.filePath("new.fmpack");
    Keys args{"a","-tzip","-mx=0","-bd","-bb0","--",tmp,"manifest.json"};
    if (count>0) args<<"files/*";
    seven(c,args,dir.filePath("payload"));
    seven(c,{"t","-tzip","-p-","-bd","--",tmp});
    if (inspect(c,tmp)!=info || !QFile::rename(tmp,path)) fail("资源包校验失败或目标文件已存在。");
    return {{"message",Str("已导出 %1 个文件到 ").arg(count)+path},{"count",count}};
}

Obj importPack(Context &c,const Obj &data,const Str &path,const Obj &info,const QMap<Str,qint64> &sizes)
{
    if (data["stamp"]!=stamp(info)) fail("资源包已变化，请重新预览。");
    const auto name=text(data,"create").trimmed();
    if (!name.isEmpty() && QFileInfo::exists(profilePath(c,name))) fail("已有同名配置。");
    Context dest=c;
    const auto extras=mergeCustom({},info["custom"].toArray());
    loadCatalog(dest,mergeCustom(loadExtras(dest,true),extras));
    const auto files=info["files"].toObject();
    const bool all=info["recipe"].isNull();
    Arr rows;
    Obj records;
    Plan chosen;
    if (all) {
        if (!name.isEmpty() || info["mode"]!="all") fail("全库包不含配置配方，请从预设库新建配置。");
        const auto history=info.contains("history")?info["history"].toObject():emptyHistory();
        records=history["packages"].toObject();
        for (const QJsonValue row:std::as_const(dest.rows))
            if (!row["unavailable"].toBool() && files.contains(token(row.toObject()))) rows.append(row);
        for (const auto &h:historyRows(dest,history,true)) rows.append(h);
        for (auto i=records.constBegin();i!=records.constEnd();++i)
            if (i.value().toObject()["base"]==i.value().toObject()["defaultSha256"] && !files.contains(i.key()))
                fail("资源包缺少默认版本的初始归档。");
    } else {
        const auto recipe=info["recipe"].toObject();
        if ((info["mode"]!="profile" && info["mode"]!="preset") || info.contains("history")
                || !recipe["roots"].isArray() || !recipe["chinese"].isBool() || !recipe["overrides"].isObject())
            fail("资源包配置内容无效。");
        for (const auto &root:recipe["roots"].toArray()) if (!dest.entries.contains(root.toString())) fail("配置包含未知模组。");
        const auto pins=recipe["overrides"].toObject();
        chosen=plan(dest,strings(recipe["roots"]),recipe["chinese"].toBool(),{},pins,true);
        if (chosen.overrides!=pins) fail("资源包包含配方之外的版本。");
        rows=chosen.files();
        for (auto it=pins.constBegin();it!=pins.constEnd();++it)
            records[it.key()]=Obj{{"base",dest.entries.value(it.key())["sha256"]},{"versions",Arr{it.value()}}};
        historyRows(dest,{{"format",1},{"packages",records}},true);
    }
    if (fileMap(rows,all)!=files) fail("资源包与模组版本或依赖不符。");
    QSet<Str> ids;
    for (const QJsonValue e:std::as_const(rows)) {
        if (e["unavailable"].toBool()) fail("资源包缺少新增模组记录。");
        ids.insert(token(e.toObject()));
    }
    for (const auto &e:extras) if (!ids.contains(token(e.toObject()))) fail("存在未声明的附加模组。");
    c.history=loadHistory(c,true);
    const auto currentRecords=c.history["packages"].toObject();
    QSet<Str> keepBase;
    for (auto i=records.constBegin();i!=records.constEnd();++i)
        if (!currentRecords.contains(i.key()) && verifyArchive(c,dest.entries.value(i.key()).toObject()))
            keepBase.insert(i.key());
    mergeHistory(c.history,records,true,keepBase);
    QTemporaryDir dir;
    if (!dir.isValid()) fail("无法创建导入目录。");
    const auto unique=uniqueEntries(rows);
    Obj legacy;
    const auto reuse=info["reuse"].toArray();
    QMap<Str,Str> sources;
    for (auto i=sizes.constBegin();i!=sizes.constEnd();++i)
        if (unique.value(i.key())["bytes"].toInteger()!=i.value()) fail("包内文件大小不符。");
    if (reuse.size()<unique.size()) {
        // -e flattens entries. Only the previously enumerated, hexadecimal
        // payload names are used. User-supplied directory trees are ignored.
        seven(c,{"e","-y","-tzip","-p-","-bd","-bb0","-o"+dir.filePath("payload"),"--",path,"files/*"});
    }
    int n=0;
    for (auto it=unique.constBegin();it!=unique.constEnd();++it) {
        auto e=it.value().toObject();
        c.log(Str("校验 %1/%2  ").arg(++n).arg(unique.size())+text(e,"name"));
        Str source;
        if (reuse.contains(it.key())) {
            for (const QJsonValue p:currentRecords[token(e)]["versions"].toArray())
                if (p["sha256"]==it.key()) e["key"]=p["key"];
            try { source=obtain(c,e,dir.filePath("base")); }
            catch (const Str &) { fail("增量包需要先导入基包，缺少 "+text(e,"name")); }
            if (all) legacy[it.key()]=e;
        } else source=safeJoin(dir.filePath("payload"),it.key());
        if (QFileInfo(source).size()!=e["bytes"].toInteger() || digest(source)!=it.key())
            fail("包内文件大小或 SHA-256 不符。");
        sources.insert(it.key(),source);
    }
    int count=0;
    n=0;
    for (auto i=sources.constBegin();i!=sources.constEnd();++i) {
        const auto e=legacy.value(i.key()).toObject(unique.value(i.key()).toObject());
        c.log(Str("入库 %1/%2  ").arg(++n).arg(unique.size())+text(e,"name"));
        if (putArchive(c,e,i.value())) ++count;
    }
    publishCustom(c,extras);
    importHistory(c,records,keepBase);
    if (!name.isEmpty()) {
        try { createProfile(c,name,chosen); }
        catch (const Str &error) { fail("资源已入库，创建独立配置失败。"+error); }
    }
    return {{"message",Str("已入库 %1 个新文件。").arg(count)+(!name.isEmpty()?"已新建配置「"+name+"」。":"")},
            {"count",count},{"refresh",true}};
}
}

Obj packs(Context &c,const Str &op,const Obj &data)
{
    if (op=="repo.inspect" || op=="repo.import") {
        const auto path=localPath(text(data,"path"));
        const PackageLease lease(path);
        QMap<Str,qint64> sizes;
        const auto info=inspect(c,path,&sizes);
        if (op=="repo.import") return importPack(c,data,path,info,sizes);
        const auto hashes=info["files"].toObject();
        QSet<Str> distinct;
        for (const auto &hash:hashes) distinct.insert(hash.toString());
        return {{"stamp",stamp(info)},{"recipe",info["recipe"].isObject()},
                {"message",QFileInfo(path).fileName()+Str("  ·  共 %1 个文件，需复用 %2 个。")
                    .arg(distinct.size()).arg(info["reuse"].toArray().size())}};
    }
    if (op!="repo.audit" && op!="repo.estimate" && op!="repo.export") fail("未知仓库操作。");
    Context source=c;
    if (op!="repo.estimate") {
        loadCatalog(source,loadExtras(source,true));
        source.history=loadHistory(source,true);
    }
    Arr rows;
    const bool audit=op=="repo.audit";
    auto info=selection(source,audit?Str("all"):text(data,"scope"),text(data,"name"),rows,op=="repo.export");
    qint64 total=0;
    if (audit) {
        int n=0,good=0,missing=0,damaged=0;
        QTemporaryDir tmp;
        if (!tmp.isValid()) fail("无法创建校验目录。");
        for (const QJsonValue v:std::as_const(rows)) {
            const auto e=v.toObject();
            c.log(Str("检查 %1/%2  ").arg(++n).arg(rows.size())+text(e,"name"));
            try {
                if (!verifyArchive(source,e)) { ++missing; continue; }
                if (s3(c.storage)) QFile::remove(obtain(source,e,tmp.path()));
                ++good;
                total+=e["bytes"].toInteger();
            } catch (const Str &msg) {
                if (msg.contains("校验失败") || msg.contains("归档大小或摘要不同")) ++damaged;
                else throw;
            }
        }
        return {{"message",Str("已校验 %1 个包，共 %2 MB。缺少 %3 个，损坏 %4 个。")
                    .arg(good).arg(double(total)/1e6,0,'f',1).arg(missing).arg(damaged)},{"refresh",true}};
    }
    const auto unique=uniqueEntries(rows);
    if (op=="repo.export") return exportPack(source,data,info,unique);
    for (const QJsonValue e:unique) total+=e["bytes"].toInteger();
    return {{"message",Str("共 %1 个文件，约 %2 MiB。").arg(unique.size()).arg(double(total)/1048576,0,'f',1)},
            {"count",unique.size()},{"bytes",total}};
}
}
