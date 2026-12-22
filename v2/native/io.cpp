#include "core.h"
#include <qt_windows.h>

namespace farm {
[[noreturn]] void fail(const Str &message) { throw message; }
Str token(const Obj &entry) {
    const auto group=text(entry,"group");
    if(group=="optional"||group=="zh-CN")
        return (group=="optional"?"f":"z")+text(entry,"fileId");
    return text(entry,"modId");
}
Str label(const Context &c,const Str &key) {
    const auto name=c.info.value(key).toArray().at(0).toString(text(c.entries.value(key).toObject(),"name"));
    return name.isEmpty()?key:name;
}
Obj merge(Obj base,const Obj &extra) {
    for(auto i=extra.begin();i!=extra.end();++i) base.insert(i.key(),i.value());
    return base;
}
Keys strings(const QJsonValue &v) {
    Keys out;
    for(auto e:v.toArray())out.append(e.toVariant().toString());
    return out;
}
Str sha(const QByteArray &data) { return Str::fromLatin1(QCryptographicHash::hash(data,QCryptographicHash::Sha256).toHex()); }
Str stamp(const QJsonValue &v) { return sha(QJsonDocument(Arr{v}).toJson(QJsonDocument::Compact)); }
Str digest(const Str &path) {
    QFile file(path);
    QCryptographicHash h(QCryptographicHash::Sha256);
    if(!file.open(QFile::ReadOnly)||!h.addData(&file)) fail("无法校验文件 "+path);
    return Str::fromLatin1(h.result().toHex());
}
QByteArray bytes(const Str &path) {
    QFile f(path);
    if(!f.open(QFile::ReadOnly)) fail("无法读取 "+path);
    auto data=f.readAll();
    if(f.error()!=QFile::NoError)fail("读取文件失败 "+path);
    return data;
}
QJsonDocument document(const Str &path) {
    QJsonParseError err;
    auto doc=QJsonDocument::fromJson(bytes(path),&err);
    if(doc.isNull())fail("无法解析 "+QFileInfo(path).fileName()+"，偏移 "+Str::number(err.offset));
    return doc;
}
Obj read(const Str &path) {
    auto d=document(path);
    if(!d.isObject())fail("清单格式不正确 "+path);
    return d.object();
}
void writeBytes(const Str &path,const QByteArray &data) {
    const auto parent=QFileInfo(path).absolutePath();
    QSaveFile f(path);
    if(!QDir().mkpath(parent)||!f.open(QFile::WriteOnly)||f.write(data)!=data.size()||!f.commit())
        fail("写入失败，原文件保留。"+path);
}
void write(const Str &path,const Obj &data) { writeBytes(path,QJsonDocument(data).toJson()); }

static bool linked(const Str &path) {
    const auto p=QDir::toNativeSeparators(path);
    const auto native=p.size()>245 && p.size()>2 && p.at(1)==':'?Str("\\\\?\\")+p:p;
    const auto attr=GetFileAttributesW(reinterpret_cast<LPCWSTR>(native.utf16()));
    return attr!=INVALID_FILE_ATTRIBUTES && (attr&FILE_ATTRIBUTE_REPARSE_POINT);
}
static Keys components(const Str &relative) {
    static const QRegularExpression bad(R"re([<>:"|?*\x00-\x1f]|[ .]$|^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$))re",QRegularExpression::CaseInsensitiveOption);
    auto parts=QDir::fromNativeSeparators(relative).split('/');
    for(const auto &part:parts)
        if(part.isEmpty()||part.size()>255||part.contains(bad))fail("不安全的相对路径 "+relative.left(150));
    return parts;
}
Str safeJoin(const Str &base,const Str &relative) {
    if(base.isEmpty()||!QDir::isAbsolutePath(base)||linked(base))fail("目录不可用或包含链接。"+base);
    Str path=QDir::cleanPath(base);
    for(const auto &part:components(relative)){
        if(!path.endsWith('/'))path+='/';
        path+=part;
        if(linked(path))fail("路径中含目录链接或重解析点。"+path);
    }
    if(path.size()>=32760) fail("路径过长，请缩短配置目录。");
    return path;
}
Str localPath(const Str &url) {
    Str path=url.startsWith("file:",Qt::CaseInsensitive)?QUrl(url).toLocalFile():QDir::fromNativeSeparators(url);
    if(path.isEmpty()||!QDir::isAbsolutePath(path))fail("请选择完整路径。");
    return QDir::cleanPath(path);
}
Obj treeSignature(const Str &root){
    if(!QFileInfo(root).isDir()||linked(root))fail("无法校验目录 "+root);
    Obj found;
    QDirIterator it(root,QDir::AllEntries|QDir::Hidden|QDir::System|QDir::NoDotAndDotDot,QDirIterator::Subdirectories);
    while(it.hasNext()){
        auto path=it.next(),rel=QDir(root).relativeFilePath(path);
        safeJoin(root,rel);
        found[rel]=it.fileInfo().isDir()?Str("dir"):digest(path);
    }
    return found;
}
void copyTree(const Str &source,const Str &target,bool verify) {
    if(!QFileInfo(source).isDir()||linked(source)||linked(target)||!QDir().mkpath(target))
        fail("无法安全复制目录 "+source);
    QDirIterator it(source,QDir::AllEntries|QDir::Hidden|QDir::System|QDir::NoDotAndDotDot,QDirIterator::Subdirectories);
    while(it.hasNext()){
        const auto src=it.next();
        if(linked(src))fail("不能复制链接。"+src);
        auto dst=safeJoin(target,QDir(source).relativeFilePath(src));
        if(it.fileInfo().isDir()){
            if(!QDir().mkpath(dst)) fail("无法创建目录 "+dst);
        }else if(!it.fileInfo().isFile()||!QFile::copy(src,dst)||(verify&&digest(src)!=digest(dst)))
            fail("复制或校验失败 "+src);
    }
}
int compareVersion(const Str &a,const Str &b) {
    static const QRegularExpression rx(R"(^[vV]?([0-9]{1,8}(?:\.[0-9]{1,8}){0,3})(?:\+[\w.-]+)?$)");
    auto left=rx.match(a.trimmed()),right=rx.match(b.trimmed());
    if(!left.hasMatch()||!right.hasMatch())return 0;
    return QVersionNumber::compare(QVersionNumber::fromString(left.captured(1)).normalized(),
                                   QVersionNumber::fromString(right.captured(1)).normalized());
}
static QByteArray seven(const Context &c,Keys args,const Str &cwd={}) {
    const auto folder=c.assets+"/7zip/";
    static const thread_local bool checked=[&](){
        if(digest(folder+"7z.exe")!="dc0493429fe28136fcb177a0e77c9875cbb3b0bff5f2f8eeba4df302e98cef76"||
           digest(folder+"7z.dll")!="500db9eb17f3c21b729ba41dd02ecfe1823da05028c7e4ba129084cc74cc364e")
            fail("7-Zip 组件校验未通过。");
        return true;
    }();
    Q_UNUSED(checked)
    QProcess proc;
    proc.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *a){a->flags|=CREATE_NO_WINDOW;});
    proc.setWorkingDirectory(cwd.isEmpty()?folder:cwd);
    proc.setStandardInputFile(QProcess::nullDevice());
    proc.start(folder+"7z.exe",args);
    if(!proc.waitForStarted()||!proc.waitForFinished(600000)||proc.exitStatus()!=QProcess::NormalExit||proc.exitCode()!=0)
        fail("7-Zip 操作失败，请核对压缩包、空间及访问权限。"+Str::fromUtf8(proc.readAllStandardError()).left(250));
    return proc.readAllStandardOutput();
}
static Keys extract(const Context &c,const Str &archive,const Str &dest,bool keepMetadata,bool summaries) {
    if(QFileInfo::exists(dest)&&(!QDir(dest).isEmpty()||linked(dest)))fail("解压目录必须为空。");
    if(!QDir().mkpath(dest))fail("无法创建解压目录。");
    const Str source=QFileInfo(archive).absoluteFilePath();
    auto raw=seven(c,{"l","-slt","-ba","-sccUTF-8","-p-","--",source});
    if(raw.size()>128*1024*1024)fail("压缩包目录过大。");
    const auto blocks=Str::fromUtf8(raw).remove('\r').split("\n\n",Qt::SkipEmptyParts);
    QHash<Str,qint64> manifest;
    Keys files;
    qint64 total=0;
    for(const auto &block:blocks){
        QMap<Str,Str> fields;
        for(const auto &line:block.split('\n',Qt::SkipEmptyParts)){
            auto at=line.indexOf(" = ");
            if(at<0||fields.contains(line.left(at)))fail("压缩包目录包含异常字段。");
            fields.insert(line.left(at),line.mid(at+3));
        }
        auto path=QDir::fromNativeSeparators(fields.value("Path"));
        auto attr=fields.value("Attributes");
        // RAR5 includes empty link fields even on regular files.
        if(!fields.value("Symbolic Link").isEmpty()||!fields.value("Hard Link").isEmpty()||
           !fields.value("Copy Link").isEmpty()||fields.value("Alternate Stream")=="+"||
           attr.contains(" lr")||
           attr.startsWith('l')||attr.section(' ',0,0).contains('L')||fields.value("Encrypted")=="+")
            fail("拒绝加密条目或目录链接。"+path.left(120));
        if(path.endsWith('/'))path.chop(1);
        components(path);
        if(fields.value("Folder")=="+"||attr.startsWith('D'))continue;
        bool ok=false;
        const auto size=fields.value("Size").toLongLong(&ok);
        if(!ok||size<0||size>qint64(4)*1024*1024*1024 || (total+=size)>qint64(16)*1024*1024*1024 ||
           manifest.size()>=250000||manifest.contains(path.toCaseFolded()))fail("归档大小超限或含同名文件。"+path.left(160));
        manifest.insert(path.toCaseFolded(),size);
        if(summaries)files.append(path);
    }
    if(manifest.isEmpty())fail("压缩包中没有可用文件。");
    Keys args{"x","-y","-aoa","-p-","-bd","-bb0","-o"+dest};
    if(summaries){
        args<<"-ir!SaveGameInfo";
        for(auto it=manifest.begin();it!=manifest.end();){
            if(it.key().section('/',-1)!="savegameinfo")it=manifest.erase(it);
            else{
                if(it.value()>8*1024*1024)fail("备份摘要过大。");
                ++it;
            }
        }
        if(manifest.isEmpty())return files;
    }
    seven(c,args<< "--" << source);
    QDirIterator it(dest,QDir::AllEntries|QDir::Hidden|QDir::System|QDir::NoDotAndDotDot,QDirIterator::Subdirectories);
    while(it.hasNext()){
        auto full=it.next();
        if(linked(full))fail("拒绝压缩包中的链接。");
        if(it.fileInfo().isDir())continue;
        const auto name=QDir(dest).relativeFilePath(full);
        const auto k=name.toCaseFolded();
        if(!manifest.contains(k)||manifest.take(k)!=it.fileInfo().size())fail("解压结果不匹配。"+name);
        if(!keepMetadata&&(name.split('/').contains("__MACOSX")||it.fileName().startsWith("._")||it.fileName()==".DS_Store"))
            QFile::remove(full);
    }
    if(!manifest.isEmpty())fail("归档未解压完整。");
    return files;
}
void unpack(const Context &c,const Str &archive,const Str &dest,bool keepMetadata){
    extract(c,archive,dest,keepMetadata,false);
}
Keys unpackSummaries(const Context &c,const Str &archive,const Str &dest){
    return extract(c,archive,dest,true,true);
}
void zip(const Context &c,const Str &dir,const Str &dest) {
    if(QFileInfo::exists(dest)||!QFileInfo(dir).isDir())fail("目标文件已存在或源目录不可用。");
    if(!QDir().mkpath(QFileInfo(dest).absolutePath()))fail("无法创建导出目录。");
    const Str temp=dest+"."+QUuid::createUuid().toString(QUuid::Id128)+".zip";
    const auto clean=qScopeGuard([&]{QFile::remove(temp);});
    seven(c,{"a","-tzip","-mx=3","-mcu=on","-bd","-bb0","--",temp,"."},dir);
    seven(c,{"t","-p-","-bd","--",temp});
    if(!QFile::rename(temp,dest))fail("无法保存压缩包。");
}
}
