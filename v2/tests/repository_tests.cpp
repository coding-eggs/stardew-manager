#include "repo.h"
#include <qt_windows.h>

using namespace farm;

namespace {
void check(bool ok,const Str &what)
{
    if (!ok) fail("仓库测试失败  "+what);
}

template<class F>
void rejects(F action,const Str &what)
{
    try { action(); } catch (const Str &) { return; }
    fail("应拒绝此操作  "+what);
}

Obj call(Context &c,const Str &op,Obj args={})
{
    args["revision"]=stamp(c.storage);
    return dispatch(c,"repo."+op,args);
}

void cli(const Str &bin,const Str &home,const Keys &args,bool success=true)
{
    auto env=QProcessEnvironment::systemEnvironment();
    env.insert("SDV_HOME",home);
    QProcess proc;
    proc.setProcessEnvironment(env);
    proc.setWorkingDirectory(bin);
    proc.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *p){p->flags|=CREATE_NO_WINDOW;});
    proc.start(bin+"/sdv.exe",args);
    check(proc.waitForStarted() && proc.waitForFinished(20000) && proc.exitStatus()==QProcess::NormalExit,
          "启动 sdv "+args.first());
    check(proc.exitCode()==(success?0:1),args.join(" ")+" "+Str::fromUtf8(proc.readAllStandardError()));
}

void portable(const Str &bin,const Str &root)
{
    const Str old=root+"/旧 FarmMods",local=old+"/local",home=root+"/installed";
    QDir().mkpath(home);
    QDir().mkpath(local+"/moved/fields/empty");
    write(local+"/moved/fields/冬日/state.json",{{"current","0123456789ab"}});
    write(local+"/selection.json",{{"profile","冬日"}});
    write(local+"/paths.json",{{"profiles",QDir::toNativeSeparators(local+"/moved/fields")}});
    write(local+"/repository.json",{{"mode","local"},{"folder",QDir::toNativeSeparators(old+"/mod repo")},
           {"endpoint",""},{"bucket",""},{"sealed","sealed-placeholder"}});
    writeBytes(old+"/mod repo/one.zip","copy");
    QDir().mkpath(local+"/cache/catalog");
    write(local+"/cache/versions/scope.json",{{"items",Arr{}}});
    writeBytes(local+"/cache/downloads/ignore.zip","skip");
    writeBytes(local+"/release/ignore.exe","skip");
    cli(bin,home,{"migrate-portable",old});
    check(QFileInfo(home+"/moved/fields/empty").isDir() && QFileInfo(home+"/moved/fields/冬日/state.json").isFile(),
          "复制自定义 Profile 和空目录");
    check(read(home+"/paths.json").value("profiles")==QDir::toNativeSeparators(home+"/moved/fields"),"重定位 Profile");
    const auto storage=read(home+"/repository.json");
    check(storage["folder"]==QDir::toNativeSeparators(home+"/portable-repository")
        && storage["sealed"]=="sealed-placeholder" && bytes(home+"/portable-repository/one.zip")=="copy","重定位仓库");
    check(QFileInfo(home+"/cache/catalog").isDir() && QFileInfo(home+"/cache/versions/scope.json").isFile()
        && !QFileInfo(home+"/cache/downloads").exists() && !QFileInfo(home+"/release").exists(),"保留索引并忽略下载缓存");
    check(!QFileInfo(local+"/manager.lock").exists() && bytes(old+"/mod repo/one.zip")=="copy","原目录未修改");
    writeBytes(home+"/portable-repository/one.zip","changed");
    cli(bin,home,{"migrate-portable",old},false);
    check(bytes(home+"/portable-repository/one.zip")=="changed" && bytes(old+"/mod repo/one.zip")=="copy","禁止合并或覆盖");
    cli(bin,local+"/nested",{"migrate-portable",old},false);
    auto external=root+"/outside";
    write(external+"/state.json",{});
    write(local+"/paths.json",{{"profiles",QDir::toNativeSeparators(external)}});
    cli(bin,root+"/external",{"migrate-portable",old});
    check(read(root+"/external/paths.json").value("profiles")==QDir::toNativeSeparators(external),"外部目录保留引用");
}

void packages(const Str &bin,const Str &root)
{
    auto context=[&](const Str &name){
        Context c;
        c.home=root+"/"+name;
        c.assets=bin+"/data";
        refresh(c);
        check(c.online && c.stock.isEmpty(),"空仓库不能把内置清单计入库存");
        return c;
    };
    auto source=context("source");
    auto target=context("target");
    const auto initial=stamp(source.storage);
    call(source,"configure",{{"mode","local"},{"folder",source.home+"/仓库"}});
    rejects([&]{dispatch(source,"repo.refresh",{{"revision",initial}});},"过期仓库设置");
    rejects([&]{call(source,"configure",{{"mode","local"},{"folder",source.folder}});},"仓库与配置重叠");
    const Str archive=root+"/one.zip";
    writeBytes(archive,"fixture");
    const auto entry=customEntry({{"name","Fixture"},{"version","1.0"},{"modId",987654},{"fileId",11223344},
        {"fileName","Fixture.zip"},{"sha256",digest(archive)},{"bytes",QFileInfo(archive).size()},
        {"components",Arr{Obj{{"uniqueId","test.Unique"},{"version","1.0"}}}},{"requiredIds",Arr{}}});
    check(!verifyArchive(source,entry) && putArchive(source,entry,archive)
        && !putArchive(source,entry,archive) && verifyArchive(source,entry),"归档仅写入一次");
    publishCustom(source,{entry});
    const QSet<Str> expected{"987654"};
    check(inventory(source)==expected,"仅列出已入库的文件");
    const auto profile=source.folder+"/Fixture";
    write(profile+"/state.json",{{"current","0123456789ab"}});
    write(profile+"/releases/0123456789ab/profile.json",{{"roots",Arr{"987654"}},{"chinese",true},
              {"packages",Obj{{"987654","1.0"}}},{"hashes",Obj{{"987654",entry["sha256"]}}}});
    const Str full=root+"/配方.fmpack",delta=root+"/增量.fmpack";
    const auto estimate=call(source,"estimate",{{"scope","profile"},{"name","Fixture"}});
    check(estimate["count"]==1 && estimate["bytes"]==entry["bytes"],"配方大小");
    cli(bin,source.home,{"pack",full,"--profile","Fixture"});
    cli(bin,source.home,{"pack",delta,"-p","Fixture","--base="+full});
    cli(bin,source.home,{"pack",root+"/bad.fmpack","--profile","Fixture","--preset","other"},false);
    auto args=call(target,"inspect",{{"path",full}});
    check(args.value("recipe").toBool(),"完整配方");
    args["path"]=full;
    rejects([&]{call(target,"import",{{"path",full},{"stamp","stale"}});},"预览后清单变化");
    auto diff=call(target,"inspect",{{"path",delta}});
    diff["path"]=delta;
    rejects([&]{call(target,"import",diff);},"增量包缺少基包");
    check(call(target,"import",args).value("count")==1 && call(target,"import",diff).value("count")==0,
        "导入基包后复用全部文件");
    cli(bin,target.home,{"import-pack",delta});
    cli(bin,target.home,{"repository","verify"});
    check(inventory(target)==expected && names(target).isEmpty(),"不创建配置时只入库");
    const auto stored=obtain(target,entry,{});
    writeBytes(stored,"altered");
    rejects([&]{verifyArchive(target,entry);},"同大小归档摘要损坏");
    check(putArchive(target,entry,archive) && verifyArchive(target,entry),"修复本地损坏副本");

    Obj pin{{"version","1.0.0.1+zh"},{"fileName","updated.zip"},{"sha256",sha("update")},{"bytes",6},
             {"updateFileId",11223344},{"updateSource","S3"}};
    pin["key"]=blobKey(pin);
    Obj records{{"987654",Obj{{"base",entry["sha256"]},{"versions",Arr{pin}}}}};
    publishVersions(source,records);
    check(loadHistory(source,true).value("packages")==records,"版本持久化");
    bool guard=false;
    rejects([&]{publishVersions(source,records,[&](const Obj &){guard=true;fail("changed");});},"审核条件已变化");
    check(guard,"发布前重新检查");
    pin["fileName"]="another-name.zip";
    publishVersions(source,{{"987654",Obj{{"base",entry["sha256"]},{"versions",Arr{pin}}}}});
    check(loadHistory(source,true).value("packages")==records,"同一版本保留首次审批的元数据");
    pin["sha256"]=sha("tamper");
    pin["key"]=blobKey(pin);
    rejects([&]{publishVersions(source,{{"987654",Obj{{"base",entry["sha256"]},{"versions",Arr{pin}}}}});},
            "同一版本不能替换为其他文件");

    // No request is made. The encrypted credential must be scoped to exactly one bucket.
    const QByteArray scope=repository::entropy({{"endpoint","http://127.0.0.1/"},{"bucket","test-bucket"}});
    auto encrypted=protect("test-only",scope,false);
    check(protect(encrypted,scope,true)=="test-only","Windows 密文回读");
    rejects([&]{protect(encrypted,scope+"changed",true);},"不同桶不能复用密文");
}
}

int main(int argc,char **argv)
{
    QCoreApplication app(argc,argv);
    try {
        check(app.arguments().size()==2,"缺少 sdv 所在目录");
        const auto bin=QDir(app.arguments().at(1)).absolutePath();
        QTemporaryDir temp;
        check(temp.isValid(),"临时目录");
        const auto root=temp.path();
        for (const auto &name:Keys{"NEXUS_API_KEY","SDV_S3_ACCESS_KEY","SDV_S3_SECRET_KEY","LIVE_S3"})
            qunsetenv(name.toLatin1().constData());
        for (const auto &name:Keys{"LOCALAPPDATA","APPDATA","SDV_GAME","SDV_CREDENTIALS","SDV_HOME"})
            qputenv(name.toLatin1().constData(),temp.filePath(name).toLocal8Bit());
        packages(bin,root);
        portable(bin,root);
        return 0;
    } catch (const Str &message) {
        QTextStream(stderr)<<message<<"\n";
        return 1;
    }
}
