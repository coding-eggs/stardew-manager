#include "upstream_updates.h"
#include <iostream>
using namespace farm;

// These recipes depend only on catalog hashes and the published translation
// rules. The other ten require third-party original language archives.
static int recipes(Context &c) {
    auto rules=read(c.assets+"/zh-deltas.json")["patches"].toObject();
    Obj verified;
    for (const QJsonValue e:document(c.assets+"/catalog.json").array())
        verified[text(e.toObject(),"fileId")]=e;
    int total=0;
    for (const auto &id:rules.keys()) {
        bool complete=true;
        for (const QJsonValue f:rules.value(id).toObject()["files"].toArray())
            if (f.toObject().contains("from")) complete=false;
        if (!complete) continue;
        const auto entry=verified[id].toObject();
        const auto archive=upstream::translation(c,entry,verified);
        std::cout<<"sha-verified "<<id.toStdString()<<" "<<archive.size()<<std::endl;
        ++total;
    }
    return total;
}

static void lifecycle(Context &c);
int main(int argc,char **argv) {
    QCoreApplication app(argc,argv);
    if (app.arguments().size()!=2) return 2;
    QTemporaryDir temp;
    if (!temp.isValid()) return 2;
    Context c;
    c.assets=QDir(app.arguments()[1]).absoluteFilePath("data");
    c.home=temp.filePath("sandbox");
    c.folder=c.home+"/profiles";
    c.game=c.home+"/game";
    c.saves=c.home+"/saves";
    c.offline=true;
    c.log=[](const Str &msg){qInfo().noquote()<<msg;};
    try {
        if (!qputenv("LOCALAPPDATA",temp.path().toUtf8()) ||
            !qputenv("SDV_CREDENTIALS",temp.filePath("no-key").toUtf8()) ||
            (qEnvironmentVariableIsSet("NEXUS_API_KEY") && !qunsetenv("NEXUS_API_KEY")) ||
            !nexusSource().isEmpty()) fail("credential isolation");
        auto n=recipes(c);
        if (n!=5) fail("unexpected self-contained recipe count");
        std::cout<<"passed translation recipes "<<n<<std::endl;
        auto cleanup=qScopeGuard([] {shutdownUpdates();});
        lifecycle(c);
    } catch (const Str &s) {
        std::cerr<<s.toUtf8().constData()<<std::endl;return 1;
    }
    return 0;
}

static void lifecycle(Context &c) {
    auto assertTrue=[](bool ok,const Str &message){if(!ok)fail(message);};
    const Str orig=c.assets;
    QDir().mkpath(c.game);
    QDir().mkpath(c.saves);
    QDir().mkpath(c.folder);
    // Read version resources only. No game or third-party DLL is loaded.
    for (const auto &file:Keys{"Stardew Valley.dll","StardewModdingAPI.dll"}) staging::copyFile(orig+"/7zip/7z.dll",c.game+"/"+file);
    c.storage=loadStorage(c);
    c.history=loadHistory(c,true);
    loadCatalog(c,{});
    const auto summary=upstreamHandle(c,"repo.syncPlan",{});
    assertTrue(text(summary,"message").contains("183 个包"),"catalog count");
    assertTrue(text(upstreamHandle(c,"repo.syncPlan",{{"complete",false}}),"message").contains("168 个包"),"opt-out");
    const auto preset=upstreamHandle(c,"repo.syncPlan",{{"scope","light"}});
    assertTrue(text(preset,"message").contains("Nexus"),"preset");
    *c.stop=true;
    const auto stopped=upstreamHandle(c,"repo.sync",{});
    assertTrue(text(stopped,"message").contains("未执行 183"),"cancel during scan");
    *c.stop=false;
    {
        // Use three synthetic package blobs to exercise parallel transfers,
        // the shared verified-input map, then reuse without unpacking again.
        auto local=c;
        local.rows={};
        local.assets=c.home+"/private";
        for (const Str file:{"7z.exe","7z.dll"})
            staging::copyFile(orig+"/7zip/"+file,local.assets+"/7zip/"+file);
        for (int i=1;i<=3;++i) {
            const auto data=QByteArray::number(i);
            const auto hash=sha(data);
            writeBytes(c.home+"/blob/"+hash,data);
            local.rows.append(Obj{{"fileId",-i},{"source","local"},{"sha256",hash},{"name","mock"},
                                  {"bytes",data.size()},{"fileName",Str::number(i)+".zip"}});
        }
        zip(local,c.home+"/blob",local.assets+"/private-zh.zip");
        const Obj params{{"scope","translations"}};
        const auto first=upstreamHandle(local,"repo.sync",params);
        assertTrue(text(first,"message").contains("新增 3") && first["details"].toArray().isEmpty(),
                   "parallel sync "+text(first,"message")+strings(first["details"]).join(" / "));
        const auto second=upstreamHandle(local,"repo.sync",params);
        assertTrue(text(second,"message").contains("已存在 3"),"parallel reuse");
    }
    const Str profile="Demo",key="98765432";
    const auto inject=[&](Str version,Str marker) {
        auto src=c.home+"/fake/"+marker;
        write(src+"/Sandbox/manifest.json",{{"Name","Fake"},{"Version",version},{"UniqueID","Sandbox.Component"},
            {"UpdateKeys",Arr{"Nexus:"+key}}});
        write(src+"/Sandbox/i18n/zh.json",{{"title",marker}});
        const auto path=c.home+"/Fake-"+key+"-"+marker+".zip";
        zip(c,src,path);
        return path;
    };
    const auto initial=inject("1.0.0","a");
    const auto value="nxm://stardewvalley/mods/"+key+"/files/87654321?key=placeholder&expires=4102444800";
    const auto url=upstreamHandle(c,"repo.page",{{"value",value}});
    assertTrue(text(url,"url")==upstream::website(key.toLongLong(),87654321),"signed link redaction");
    auto add=upstreamHandle(c,"repo.add",{{"value",value},{"path",QUrl::fromLocalFile(initial).toString()},{"queue",true}});
    assertTrue(add["queueKey"]==key,"custom add");
    loadCatalog(c,loadExtras(c,true));
    const auto known=upstreamHandle(c,"repo.resolve",{{"value",key}});
    assertTrue(known["choices"].toArray().size()==1,"resolve from warehouse");
    const auto original=known["choices"].toArray().first().toObject();
    bool rejected=false;
    try {upstreamHandle(c,"repo.add",{{"value",value},{"stamp","stale"}});} catch (const Str &) {rejected=true;}
    assertTrue(rejected,"stale download choice");
    const auto duplicate=upstreamHandle(c,"repo.add",{{"value",value},{"stamp",original["stamp"]}});
    assertTrue(duplicate["key"]==key && duplicate["queueKey"]=="","warehouse reuse");
    createProfile(c,profile,plan(c,{key},true));
    const auto base=c.entries.value(key).toObject();
    const auto publish=[&](const Str &path,const Str &version,qint64 fid) {
        Obj pin{{"fileName",QFileInfo(path).fileName()},{"bytes",QFileInfo(path).size()},{"sha256",digest(path)},
            {"version",version},{"updateSource","S3"},{"updateFileId",fid}};
        pin["key"]=blobKey(pin);
        putArchive(c,merge(base,pin),path);
        publishVersions(c,{{key,Obj{{"base",base["sha256"]},{"versions",Arr{pin}}}}});
        return pin;
    };
    auto op=[&](Str operation,Obj input={}) {
        input["name"]=profile;
        input["expected"]=state(c,profile).value("current");
        auto reply=upstreamHandle(c,"mods."+operation,input);
        if(operation!="check" && !reply.value("running").toBool())
            std::cout<<operation.toStdString()<<" "<<text(reply,"message").toStdString()<<" "<<QJsonDocument(reply.value("changes").toArray()).toJson(QJsonDocument::Compact).toStdString()<<std::endl;
        return reply;
    };
    op("preferences",{{"options",Obj{{"startup",false},{"hours",0},{"upstream",false},{"prepare",true}}}});
    auto review=[&](bool prepare) {
        op("check",{{"prepare",prepare},{"s3Only",true}});
        for (int i=0;i<150;i++) {
            QThread::msleep(100);
            auto report=op("status");
            if (!report["running"].toBool()) return report;
        }
        fail("scan hung");
    };
    auto saved=current(c,profile);
    assertTrue(saved["hashes"].toObject()[key]==base["sha256"],"initial profile hash");
    const auto file=inject("1.1.0","b");
    Obj newer{{"fileName",QFileInfo(file).fileName()},{"bytes",QFileInfo(file).size()},{"sha256",digest(file)},
              {"version","1.1.0"},{"modId",base["modId"]},{"group",base["group"]},{"fileId",87654322}};
    newer["key"]=blobKey(newer);
    putArchive(c,newer,file);
    writeBytes(c.home+"/repository/index.json",QJsonDocument(Arr{newer}).toJson());
    auto report=review(false);
    assertTrue(report["ready"].toInt()==0 && report["total"].toInt()==1,"no prefetch");
    report=review(true);
    assertTrue(report["ready"].toInt()==1,"new version blocked");
    assertTrue(loadHistory(c,true).value("packages").toObject().isEmpty(),"premature publication");
    rejected=false;
    try {op("apply",{{"ticket","wrong"}});} catch (const Str &) {rejected=true;}
    assertTrue(rejected,"invalid ticket");
    op("apply",{{"ticket",report.value("ticket")}});
    assertTrue(current(c,profile).value("hashes").toObject()[key]==newer["sha256"],"new install");
    assertTrue(latest(c,base).value("sha256")==newer["sha256"],"published default");
    auto lang=publish(inject("1.1.0","c"),"1.1.0.1+zh",87654322);
    report=review(true);
    assertTrue(report["ready"].toInt()==1,"zh version blocked");
    const auto stale=op("inspect",{{"key",key},{"action","repair"}});
    const auto defaultHistory=loadHistory(c,true);
    auto revoked=defaultHistory;
    auto packages=revoked.value("packages").toObject();
    auto row=packages.value(key).toObject();
    row["defaultSha256"]=newer["sha256"];
    packages[key]=row;
    revoked["packages"]=packages;
    write(c.home+"/repository/versions.json",revoked);
    rejected=false;
    try {op("reinstall",{{"ticket",stale.value("ticket")}});} catch (const Str &) {rejected=true;}
    assertTrue(rejected,"stale review after repository switch");
    rejected=false;
    try {op("apply",{{"ticket",report.value("ticket")}});} catch (const Str &) {rejected=true;}
    assertTrue(rejected && current(c,profile).value("hashes").toObject()[key]==newer["sha256"],"revoked zh revision");
    write(c.home+"/repository/versions.json",defaultHistory);
    op("apply",{{"ticket",report.value("ticket")}});
    assertTrue(current(c,profile).value("hashes").toObject()[key]==lang["sha256"],"zh install");
    op("export",{{"key",key}});
    auto history=op("inspect",{{"key",key},{"action","history"}});
    op("install",{{"ticket",history.value("ticket")},{"key",key},{"sha",base["sha256"]}});
    assertTrue(current(c,profile).value("hashes").toObject()[key]==base["sha256"],"history install");
    auto repair=op("inspect",{{"key",key},{"action","repair"}});
    op("reinstall",{{"ticket",repair.value("ticket")}});
    assertTrue(current(c,profile).value("hashes").toObject()[key]==lang["sha256"],"repair default");
    publish(inject("1.1.0","d"),"1.1.0.2+zh",87654323);
    report=review(true);
    assertTrue(report["ready"].toInt()==0 && report["total"].toInt()==1,"unapproved same-version zh revision");
    std::cout<<"passed update lifecycle"<<std::endl;
}
