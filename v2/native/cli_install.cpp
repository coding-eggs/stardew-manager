#include "cli.h"
#include "upstream.h"
#include <qt_windows.h>
#include <shellapi.h>
#include <optional>

namespace farm {
bool matchesDownload(const Str &name,const Obj &entry)
{
    const QFileInfo file(name);
    if (!Keys{"7z","zip","rar"}.contains(file.suffix().toLower())) return false;
    static const QRegularExpression suffix(R"( \([0-9]+\)$)");
    auto stem=file.completeBaseName();
    const Str expected=text(entry,"fileName");
    if (!expected.isEmpty() && !expected.compare(name,Qt::CaseInsensitive)) return true;
    stem.remove(suffix);
    if (!expected.isEmpty()) return !expected.compare(stem+"."+file.suffix(),Qt::CaseInsensitive);

    // In the modern format the first -number- may be the month of the
    // download timestamp or part of the mod title. Parse that format first.
    static const QRegularExpression partial(R"(\.(?:part|partial|crdownload|download|tmp)$)",QRegularExpression::CaseInsensitiveOption);
    static const QRegularExpression date(R"(\s+\d{4}-\d\d-\d\dT\d\d-\d\dZ\s+\S+$)");
    static const QRegularExpression modern(R"(\s([0-9]+)\s+\S+$)");
    static const QRegularExpression old(R"(-([0-9]+)-(?=.))");
    if (partial.match(stem).hasMatch()) return false;
    auto match=date.match(stem);
    const auto id=match.hasMatch()?modern.match(stem.left(match.capturedStart())):old.match(stem);
    return id.hasMatch() && id.capturedStart()>0 && id.captured(1)==text(entry,"modId");
}

namespace {
struct FileIdentity {
    quint64 volume,index,created,modified,size;
    bool operator==(const FileIdentity &) const =default;
};
using Files=QMap<Str,FileIdentity>;

std::optional<FileIdentity> identity(const Str &path)
{
    Str native=QDir::toNativeSeparators(path);
    if (native.size()>245 && native.at(1)==':') native="\\\\?\\"+native;
    const auto handle=CreateFileW(reinterpret_cast<LPCWSTR>(native.utf16()),FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT,nullptr);
    if (handle==INVALID_HANDLE_VALUE) return {};
    const auto close=qScopeGuard([&]{CloseHandle(handle);});
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(handle,&info) || info.nNumberOfLinks>1 ||
        (info.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))) return {};
    auto pair=[](DWORD high,DWORD low){return (quint64(high)<<32)|quint64(low);};
    auto time=[&](FILETIME t){return pair(t.dwHighDateTime,t.dwLowDateTime);};
    const auto size=pair(info.nFileSizeHigh,info.nFileSizeLow);
    if (!size) return {};
    return FileIdentity{info.dwVolumeSerialNumber,pair(info.nFileIndexHigh,info.nFileIndexLow),
                        time(info.ftCreationTime),time(info.ftLastWriteTime),size};
}

Files downloads(const QDir &dir,const Obj &entry,bool initial=false)
{
    Files result;
    dir.refresh();
    const auto files=dir.entryInfoList(QDir::Files|QDir::NoSymLinks|QDir::Hidden);
    QSet<Str> incomplete;
    static const Keys suffixes{"part","crdownload","partial","download","tmp"};
    if (!initial) for (const auto &f:files)
        if (suffixes.contains(f.suffix().toLower())) incomplete.insert(f.completeBaseName().toCaseFolded());
    for (const auto &f:files) {
        if (incomplete.contains(f.fileName().toCaseFolded()) || !matchesDownload(f.fileName(),entry)) continue;
        const auto path=safeJoin(dir.absolutePath(),f.fileName());
        if (const auto sig=identity(path)) result.insert(path,*sig);
    }
    return result;
}

}

Str receiveDownload(Context &c,const Obj &entry,const InstallOptions &options,QTemporaryDir &temp,
                    const std::function<bool(const Str &)> &openPage)
{
    if (c.offline) fail("离线模式无法下载模组。");
    const Str folder=options.downloads.isEmpty()?QStandardPaths::writableLocation(QStandardPaths::DownloadLocation):options.downloads;
    QDir dir(folder);
    if (folder.isEmpty() || !dir.isReadable() || !temp.isValid()) fail("请用 --downloads 指定已有的下载文件夹。");
    const auto before=downloads(dir,entry,true);
    const auto url=upstream::website(entry["modId"].toInteger(),entry["fileId"].toInteger());
    c.log("请在浏览器确认下载，正在等待新文件 "+text(entry,"fileName")+"    "+QDir::toNativeSeparators(dir.absolutePath()));
    if (!openPage(url)) c.log("请手动打开 "+url);
    QElapsedTimer timer;
    timer.start();
    Files previous;
    int stable=0;
    while (timer.elapsed()<options.timeout*1000LL && !c.stop->load()) {
        QThread::msleep(500);
        auto files=downloads(dir,entry);
        for (auto it=files.begin();it!=files.end();) {
            if (before.value(it.key())==it.value()) it=files.erase(it);
            else ++it;
        }
        if (files.size()>1) fail("检测到多个候选包，请用 --archive 指定要安装的原包。");
        stable=(!files.isEmpty() && files==previous)?stable+1:0;
        previous=files;
        if (stable<2) continue;
        const auto sig=files.first();
        if (sig.size>quint64(upstream::MaxPackage)) fail("下载文件过大。");
        const auto expected=entry["bytes"].toInteger();
        if (expected>0 && quint64(expected)!=sig.size) {
            if (stable>=10 || sig.size>quint64(expected)) fail("下载文件大小与原站记录不同，请核对版本。");
            continue;
        }
        const auto path=files.firstKey();
        const auto copy=temp.filePath(QFileInfo(path).fileName());
        if (identity(path)!=sig || !QFile::copy(path,copy)) continue;
        if (identity(path)!=sig || quint64(QFileInfo(copy).size())!=sig.size) {
            QFile::remove(copy);
            continue;
        }
        if (!text(entry,"sha256").isEmpty() && digest(copy)!=entry["sha256"]) fail("下载文件的 SHA-256 与仓库不符。");
        return copy;
    }
    if (c.stop->load()) fail("操作已取消。");
    fail("等待浏览器下载超时。请用 --archive 指定已下载的文件。");
}

namespace {
Str waitForFile(Context &c,const Obj &entry,const InstallOptions &options,QTemporaryDir &temp)
{
    return receiveDownload(c,entry,options,temp,[](const Str &url) {
        return reinterpret_cast<INT_PTR>(ShellExecuteW(nullptr,L"open",reinterpret_cast<LPCWSTR>(url.utf16()),
                                                     nullptr,nullptr,SW_SHOWNORMAL))>32;
    });
}

bool needsManual(const Str &message)
{
    return message.contains("HTTP 401") || message.contains("HTTP 403") || message.contains("HTTP 429");
}

Obj choose(Context &c,const Arr &rows)
{
    if (rows.size()==1) return rows.first().toObject();
    for (bool primary:{true,false}) {
        Arr candidates;
        for (const QJsonValue row:rows)
            if (row["main"].toBool() && (!primary || row["primary"].toBool())) candidates.append(row);
        if (candidates.size()==1) return candidates.first().toObject();
        if (!candidates.isEmpty()) break;
    }
    for (const auto &row:rows) c.log(text(row.toObject(),"label"));
    fail("请通过 --file-id 指定一个安装文件。");
}

Str addUnknown(Context &c,const Str &value,qint64 mod,qint64 file,const InstallOptions &options)
{
    if (c.offline && options.archive.isEmpty()) fail("离线仓库未收录该模组，请用 --archive 指定原包。");
    Obj data{{"value",value},{"revision",stamp(c.storage)}};
    if (file) data["fileId"]=file;
    QTemporaryDir temp;
    Str path=options.archive;
    if (path.isEmpty()) {
        Obj selected{{"modId",mod},{"fileId",file}};
        if (!nexusSource().isEmpty()) {
            try {
                selected=choose(c,dispatch(c,"repo.resolve",data).value("choices").toArray());
                data["stamp"]=selected["stamp"];
                if (value.startsWith("nxm:",Qt::CaseInsensitive) || dispatch(c,"repo.verifyAccount",data).value("premium").toBool())
                    return text(dispatch(c,"repo.add",data),"key");
            } catch (const Str &error) {
                if (!needsManual(error)) throw;
                c.log("Nexus 未授权直接下载或达到限额，切换到原站手动下载。");
                data.remove("stamp");
            }
        }
        path=waitForFile(c,selected,options,temp);
        data["path"]=path;
        if (data.contains("stamp")) {
            try { return text(dispatch(c,"repo.add",data),"key"); }
            catch (const Str &error) { if (!needsManual(error)) throw; }
        }
    }
    // The offline importer checks SMAPI update keys or a Nexus-style filename.
    // Without matching API metadata a file ID supplied by the user is unverified.
    if (file) c.log("无法独立核对文件编号，本次仅登记模组编号与原包摘要。");
    return text(dispatch(c,"repo.add",{{"value",Str::number(mod)},{"path",path},{"revision",stamp(c.storage)}}),"key");
}

Str existing(const Context &c,const Str &mid,qint64 file)
{
    Str base;
    for (const QJsonValue v:c.rows) {
        auto e=v.toObject();
        if (text(e,"modId")!=mid) continue;
        if (file && e["fileId"].toInteger()==file) return token(e);
        if (file) {
            for (const QJsonValue pin:c.history["packages"][token(e)]["versions"].toArray())
                if (pin["updateFileId"].toInteger()==file) return token(e);
        }
        if (token(e)==mid) base=mid;
    }
    return base;
}
}

Keys installKeys(Context &c,const Keys &args,InstallOptions &options)
{
    Keys keys;
    if ((!options.archive.isEmpty() || options.file) && args.size()!=1) fail("指定文件时请每次安装一个模组。");
    if (c.offline && !options.archive.isEmpty() && c.storage["mode"]=="s3") fail("离线模式无法写入 S3。");
    for (const auto &raw:args) {
        Str key;
        if (raw.contains("://") || raw.contains(QRegularExpression("^[0-9]+$")) || options.file) {
            const auto value=raw.contains("://") || raw.toLongLong()>0?raw:text(c.entries.value(resolve(c,raw)).toObject(),"modId");
            const Obj input{{"value",value},{"fileId",options.file},{"revision",stamp(c.storage)}};
            const auto url=QUrl(text(dispatch(c,"repo.page",input),"url"));
            const auto mid=url.path().section('/',-1,-1,QString::SectionSkipEmpty);
            const auto file=QUrlQuery(url).queryItemValue("file_id").toLongLong();
            if (mid.toLongLong()<=0) fail("无法确认 Nexus 模组编号。");
            key=existing(c,mid,file);
            if (key.startsWith('z')) fail("这是汉化包，请安装对应的主模组并启用自动汉化。");
            if (key.isEmpty()) {
                key=addUnknown(c,value,mid.toLongLong(),file,options);
                refresh(c);
                if (!c.online) fail(c.warning);
                key=resolve(c,key);
                if (!keys.contains(key)) keys.append(key);
                continue;
            }
            key=resolve(c,key);
            if (file) {
                if (options.requested.value(key,file)!=file) fail("同一模组不能同时选择不同文件。");
                options.requested.insert(key,file);
            }
            if (raw.startsWith("nxm:",Qt::CaseInsensitive)) {
                const QUrlQuery auth{QUrl(raw)};
                if (auth.hasQueryItem("key"))
                    options.authorization.insert(key,"?key="+Str::fromLatin1(QUrl::toPercentEncoding(
                        auth.queryItemValue("key",QUrl::FullyDecoded)))+"&expires="+Str::number(auth.queryItemValue("expires").toLongLong()));
            }
        } else key=resolve(c,raw);
        if (!options.archive.isEmpty()) options.archiveKey=key;
        if (!keys.contains(key)) keys.append(key);
    }
    return keys;
}

void collectMissing(Context &c,const Arr &files,const Obj &saved,const InstallOptions &options)
{
    Obj verified;
    QSet<Str> visiting;
    std::optional<bool> premium;
    // Only the resolved plan knows the Profile's pinned versions. Check every
    // explicit file selection before receiving any payload or reusing stock.
    Obj manual;
    for (const auto &value:files) {
        const auto e=value.toObject();
        const auto key=token(e);
        const auto fid=e.value("updateFileId").toInteger(e["fileId"].toInteger());
        if (options.requested.contains(key) && options.requested.value(key)!=fid)
            fail("指定文件与当前配置版本不同，请使用「历史版本」选择。");
        if (key==options.archiveKey) manual=e;
    }
    if (!options.archiveKey.isEmpty()) {
        if (manual.isEmpty()) fail("目标中没有该模组需要安装的文件。");
        const auto path=options.archive;
        if (!QFileInfo(path).isFile() || QFileInfo(path).isSymLink()) fail("请提供普通归档文件。");
        putArchive(c,manual,path);
        verified[text(manual,"fileId")]=manual;
    }
    if (c.offline) return;
    std::function<void(const Obj&,bool)> collect;
    collect=[&](const Obj &e,bool exact){
        const auto key=token(e),id=text(e,"fileId"),src=text(e,"source");
        if (verified.contains(id) && verified.value(id).toObject()["sha256"]==e["sha256"]) return;
        if (!exact && (saved["hashes"][key]==e["sha256"] || (c.stock.contains(key)
            && latest(c,c.entries.value(key).toObject()).value("sha256")==e["sha256"]))) return;
        if (verifyArchive(c,e)) { verified[id]=e;return; }
        if (visiting.contains(key)) fail("汉化来源存在循环。");
        visiting.insert(key);
        QTemporaryDir temp;
        if (!temp.isValid()) fail("无法创建临时目录。");
        auto path=temp.filePath("mod.bin");
        c.log("正在补齐 "+text(e,"fileName"));
        if (src=="local") {
            const auto inputs=read(c.assets+"/zh-deltas.json").value("patches")[id]["inputs"].toObject();
            if (inputs.isEmpty()) fail("缺少汉化来源，请导入资源包或使用 --no-zh。");
            for (auto fid:inputs.keys())
                for (QJsonValue row:c.rows) if (text(row.toObject(),"fileId")==fid) collect(row.toObject(),true);
            writeBytes(path,upstream::translation(c,e,verified));
        } else if (src=="nexus" || src=="github") {
            const auto fid=e.value("updateFileId").toInteger(e["fileId"].toInteger());
            Obj file=merge(e,{{"updateFileId",fid},{"fileId",fid},{"updateSource",src=="github"?"GitHub":"Nexus"},
                                {"asset",e.value("asset").toString(text(e,"url"))}});
            if (src=="github") upstream::fetch(c,file,path);
            else {
                const auto auth=options.authorization.value(key);
                bool direct=false;
                if (fid>0 && !nexusSource().isEmpty()) {
                    try {
                        if (auth.isEmpty() && !premium.has_value())
                            premium=dispatch(c,"repo.verifyAccount",{{"revision",stamp(c.storage)}}).value("premium").toBool();
                        if (!auth.isEmpty() || premium.value_or(false)) {
                            upstream::fetch(c,file,path,{},auth);
                            direct=true;
                        }
                    } catch (const Str &error) {
                        if (!needsManual(error)) throw;
                        premium=false;
                        c.log("Nexus 未授权直接下载或达到限额，切换到原站手动下载。");
                    }
                }
                if (!direct) path=waitForFile(c,file,options,temp);
            }
        } else fail("请先导入对应资源包。"+text(e,"name"));
        putArchive(c,e,path);
        verified[id]=e;
        visiting.remove(key);
    };
    for (const auto &f:files) collect(f.toObject(),false);
}
}
