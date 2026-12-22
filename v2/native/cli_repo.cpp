#include "repo.h"
#include <qt_windows.h>
#include <io.h>

namespace farm {
namespace {
Str absolute(const Str &input)
{
    if (input.trimmed().isEmpty()) fail("请填写文件或目录路径。");
    if (input.startsWith("file:",Qt::CaseInsensitive)) return localPath(input);
    return QDir::cleanPath(QFileInfo(QDir::fromNativeSeparators(input)).absoluteFilePath());
}

bool within(const Str &path, const Str &parent)
{
    return !path.compare(parent,Qt::CaseInsensitive)
        || path.startsWith(parent.endsWith('/')?parent:parent+"/",Qt::CaseInsensitive);
}
bool overlap(const Str &a,const Str &b) { return within(a,b) || within(b,a); }

// Link checks must also cover ancestors of the roots selected by the user.
void plain(Str path)
{
    for (;;) {
        safeJoin(path,".check");
        const auto parent=QFileInfo(path).absolutePath();
        if (parent==path || QDir(path).isRoot()) return;
        path=parent;
    }
}

bool emptyHome(const Str &home)
{
    plain(home);
    if (!QFileInfo::exists(home)) return false;
    const QDir folder(home);
    if (!folder.isReadable() || !folder.isEmpty(QDir::AllEntries|QDir::NoDotAndDotDot|QDir::Hidden|QDir::System))
        fail("安装版已有数据，不能覆盖或合并。请在首次启动前导入到空目录。");
    return true;
}

struct Entry {
    Str source;
    qint64 size=-1;
    QDateTime modified;
    bool operator==(const Entry &) const =default;
};
struct Migration {
    QMap<Str,Entry> entries;
    Str profiles,repository;
    bool operator==(const Migration &) const =default;
};

Migration inventoryPortable(const Str &source,const Str &home)
{
    const auto local=safeJoin(source,"local");
    Migration result;
    auto &entries=result.entries;
    auto add=[&](const Str &key,const Str &path,bool folder) {
        const QFileInfo info(path);
        if (!info.exists()) return;
        if (!info.isReadable() || !(folder?info.isDir():info.isFile())) fail("无法读取便携版数据 "+path);
        const Entry entry{path,folder?-1:info.size(),folder?QDateTime{}:info.lastModified()};
        if (entries.contains(key) && entries.value(key)!=entry) fail("便携版的自定义目录存在冲突。");
        entries.insert(key,entry);
    };
    auto tree=[&](const Str &key,const Str &path) {
        add(key,path,true);
        if (!QFileInfo::exists(path)) return;
        QDirIterator it(path,QDir::AllEntries|QDir::Hidden|QDir::System|QDir::NoDotAndDotDot,QDirIterator::Subdirectories);
        while (it.hasNext()) {
            const auto file=it.next();
            const auto relative=QDir(path).relativeFilePath(file);
            add(key+"/"+relative,safeJoin(path,relative),it.fileInfo().isDir());
        }
    };
    for (const auto &name:Keys{"selection.json","paths.json","repository.json","added-mods.json","update-settings.json"})
        add(name,safeJoin(local,name),false);
    for (const auto &name:Keys{"profiles","repository","backups","save-links","exports"})
        tree(name,safeJoin(local,name));
    for (const auto &key:Keys{"cache/catalog","cache/versions"}) {
        const auto path=safeJoin(local,key);
        if (!QFileInfo::exists(path)) continue;
        add(key,path,true);
        for (const auto &name:QDir(path).entryList({"*.json"},QDir::AllEntries|QDir::Hidden|QDir::System|QDir::NoDotAndDotDot))
            add(key+"/"+name,safeJoin(path,name),false);
    }
    if (entries.isEmpty()) fail("没有找到可导入的便携版数据，请选择包含 local 的 FarmMods 程序目录。");
    add("relationships.json",safeJoin(source,"relationships.json"),false);

    Context old;
    old.home=local;
    old.folder=local+"/profiles";
    if (entries.contains("selection.json"))
        profilePath(old,read(local+"/selection.json").value("profile").toString());
    if (entries.contains("paths.json")) {
        const auto value=read(local+"/paths.json").value("profiles");
        if (!value.isNull()) {
            if (!value.isString() || !QDir::isAbsolutePath(value.toString())) fail("便携版 Profile 目录无效。");
            old.folder=localPath(value.toString());
            result.profiles=old.folder;
        }
    }
    const auto repository=QDir::cleanPath(text(loadStorage(old),"folder"));
    if (overlap(old.folder,repository)) fail("Profile 和仓库目录不能相互包含。");
    auto relocate=[&](const Str &path,const Str &name) {
        plain(path);
        if (overlap(path,home) || within(source,path) || !path.compare(local,Qt::CaseInsensitive))
            fail("Profile 或仓库位置与程序目录或安装版数据目录重叠。");
        if (QFileInfo::exists(path) && !QFileInfo(path).isDir()) fail("请选择有效的数据目录。");
        if (name=="profiles" && !QFileInfo::exists(path) && path!=local+"/profiles")
            fail("请连接保存 Profile 的磁盘后重试。");
        if (!within(path,source)) return path; // External data stays where it is.
        Str key="portable-"+name;
        if (within(path,local)) {
            key=QDir(local).relativeFilePath(path);
            if (Keys{"build","build-deps","release","pyinstaller","cache","tmp"}.contains(key.section('/',0,0).toLower()))
                fail("请先将 Profile 或仓库移动到独立的数据目录。");
        }
        if (entries.contains(key)) {
            if (entries.value(key).source!=path || entries.value(key).size>=0)
                fail("便携版的自定义目录存在冲突。");
        } else tree(key,path);
        return safeJoin(home,key);
    };
    if (!result.profiles.isEmpty()) result.profiles=relocate(old.folder,"profiles");
    if (entries.contains("repository.json")) result.repository=relocate(repository,"repository");
    if (overlap(result.profiles.isEmpty()?home+"/profiles":result.profiles,
                result.repository.isEmpty()?home+"/repository":result.repository))
        fail("导入后的 Profile 和仓库目录重叠，请先调整位置。");
    return result;
}

void migratePortable(Context &c,const Str &source)
{
    const auto home=localPath(c.home);
    if (c.readonly || overlap(home,source) || QDir(home).isRoot())
        fail("请选择可写的独立数据目录，不能与便携版程序目录重叠。");
    plain(source);
    const Str local=safeJoin(source,"local");
    if (!QFileInfo(local).isDir()) fail("请选择包含 local 的 FarmMods 便携版程序目录。");
    emptyHome(home);
    QFile lease(safeJoin(local,"savelink.running"));
    if (lease.exists() && !lease.open(QIODevice::ReadOnly)) fail("请先退出游戏，再导入便携版数据。");
    QFile guard(safeJoin(local,"manager.lock"));
    OVERLAPPED lock{};
    if (guard.exists() && (!guard.open(QIODevice::ReadWrite)
          || !LockFileEx(reinterpret_cast<HANDLE>(_get_osfhandle(guard.handle())),
                        LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY,0,1,0,&lock)))
        fail("便携版正在使用，请关闭旧程序后重试。");

    const auto plan=inventoryPortable(source,home);
    const auto parent=QFileInfo(home).absolutePath();
    if (!QDir().mkpath(parent)) fail("无法创建安装版数据目录。");
    QTemporaryDir stage(parent+"/.farmmods-import-XXXXXX");
    if (!stage.isValid()) fail("无法创建导入暂存目录。");
    qint64 size=0;
    for (const auto &item:plan.entries) if (item.size>0) size+=item.size;
    const QStorageInfo disk(stage.path());
    if (disk.isReady() && disk.bytesAvailable()>=0 && disk.bytesAvailable()<size)
        fail(Str("导入空间不足，至少需要 %1 GiB。").arg(double(size)/1073741824,0,'f',2));

    int n=0;
    for (auto i=plan.entries.constBegin();i!=plan.entries.constEnd();++i) {
        if (c.stop->load()) fail("已取消导入。");
        if (!(n++%200)) c.log(Str("复制便携版数据 %1/%2").arg(n).arg(plan.entries.size()));
        const auto dest=safeJoin(stage.path(),i.key());
        const auto &item=i.value();
        safeJoin(source,QDir(source).relativeFilePath(item.source));
        if (item.size<0) {
            if (!QDir().mkpath(dest)) fail("无法创建暂存目录。");
            continue;
        }
        if (!QDir().mkpath(QFileInfo(dest).absolutePath()) || !QFile::copy(item.source,dest)
                || QFileInfo(dest).size()!=item.size || digest(item.source)!=digest(dest))
            fail("导入文件校验失败 "+i.key());
    }
    if (inventoryPortable(source,home)!=plan) fail("导入期间便携版数据发生变化，请关闭旧程序后重试。");
    auto rewrite=[&](const Str &name,const Str &field,const Str &path) {
        if (path.isEmpty()) return;
        auto file=stage.filePath(name);
        auto data=read(file);
        data[field]=QDir::toNativeSeparators(path);
        write(file,data);
    };
    rewrite("paths.json","profiles",plan.profiles);
    rewrite("repository.json","folder",plan.repository);

    // Both directories are siblings. Never merge with a concurrent first launch.
    const bool existed=emptyHome(home);
    if (existed && !QDir().rmdir(home)) fail("安装版数据目录已被占用。");
    if (!QDir().rename(stage.path(),home)) {
        if (existed) QDir().mkpath(home);
        fail("无法发布导入数据，便携版原目录已保留。");
    }
    stage.setAutoRemove(false);
}
}

int cliRepo(Context &c,const Str &cmd,Keys args)
{
    QTextStream out(stdout);
    out.setEncoding(QStringConverter::Utf8);
    if (args.contains("--help") || args.contains("-h")) {
        out<<"sdv repository [show|refresh|verify]\n"
              "sdv pack <文件.fmpack> [--preset 预设 | -p/--profile 配置] [--base 基包.fmpack]\n"
              "sdv import-pack <文件.fmpack> [--create 配置]\n"
              "sdv migrate-portable <包含 local 的便携版目录>\n";
        return 0;
    }
    auto call=[&](const Str &op,Obj data={}) {
        data["revision"]=stamp(c.storage);
        return dispatch(c,"repo."+op,data);
    };
    if (cmd=="repository") {
        const auto action=args.value(0,"show");
        if (args.size()>1 || !Keys{"show","refresh","verify"}.contains(action))
            fail("用法  sdv repository [show|refresh|verify]");
        if (action=="refresh") { call("refresh"); c.stock=inventory(c); }
        out<<repository::label(c.storage)<<" "<<c.stock.size()<<" 个包\n";
        if (action=="verify") out<<text(call("audit"),"message")<<"\n";
        else if (action=="show" && !c.warning.isEmpty()) out<<c.warning<<"\n";
        return 0;
    }
    if (cmd=="migrate-portable") {
        if (args.size()!=1) fail("用法  sdv migrate-portable <包含 local 的便携版目录>");
        migratePortable(c,absolute(args.first()));
        out<<"已导入便携版数据 "<<QDir::toNativeSeparators(c.home)<<"\n";
        return 0;
    }

    const bool exporting=cmd=="pack";
    if (!exporting && cmd!="import-pack") fail("未知仓库命令。");
    const Keys allowed=exporting?Keys{"--preset","--profile","--base"}:Keys{"--create"};
    QMap<Str,Str> options;
    Str path;
    bool positional=false;
    while (!args.isEmpty()) {
        const auto arg=args.takeFirst();
        if (!positional && arg=="--") { positional=true; continue; }
        if (!positional && arg.startsWith('-')) {
            auto key=arg.section('=',0,0);
            if (key=="-p") key="--profile";
            if (!allowed.contains(key) || options.contains(key)) fail("未知或重复的参数 "+key);
            Str value;
            if (arg.contains('=')) value=arg.section('=',1);
            else if (!args.isEmpty() && !args.first().startsWith('-')) value=args.takeFirst();
            if (value.trimmed().isEmpty()) fail("请指定参数值 "+key);
            options.insert(key,value);
        } else {
            if (!path.isEmpty()) fail("请只指定一个资源包路径。");
            path=absolute(arg);
        }
    }
    if (path.isEmpty()) fail("请指定 .fmpack 文件路径。");
    Obj data{{"path",path}};
    if (exporting) {
        if (options.contains("--preset") && options.contains("--profile")) fail("--preset 和 --profile 只能指定其中一个。");
        Str scope="all";
        if (options.contains("--preset")) scope="preset";
        if (options.contains("--profile")) scope="profile";
        data["scope"]=scope;
        data["name"]=options.value("--"+scope);
        if (options.contains("--base")) data["base"]=absolute(options.value("--base"));
        const auto result=call("export",data);
        out<<"导出文件数 "<<result["count"].toInteger()<<"\n";
    } else {
        data["stamp"]=call("inspect",data).value("stamp");
        data["create"]=options.value("--create");
        const auto result=call("import",data);
        out<<"新入库文件数 "<<result["count"].toInteger()<<"\n";
    }
    return 0;
}
}
