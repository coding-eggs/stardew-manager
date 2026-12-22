#include "core.h"
#include <qt_windows.h>
#include <iostream>
using namespace farm;
namespace {
void require(bool ok,const Str &message){if(!ok)fail("Failed: "+message);}
// Exercise the actual Windows process boundary without touching a game or save.
// One copy plays the GUI's pipe-connected worker, another plays SMAPI.
int consoleTest(const Str &mode,const Str &folder){
    const auto exe=QCoreApplication::applicationFilePath();
    const auto marker=folder+"/console.json";
    if(mode=="--test-game"){
        DWORD flags=0;
        bool console=true;
        for(DWORD channel:{STD_INPUT_HANDLE,STD_OUTPUT_HANDLE,STD_ERROR_HANDLE})
            if(!GetConsoleMode(GetStdHandle(channel),&flags))console=false;
        std::cout<<"[INFO SMAPI] test output"<<std::endl;
        std::cerr<<"[WARN SMAPI] test error"<<std::endl;
        write(marker,{{"console",console}});
        return 0;
    }
    if(mode=="--test-worker"){
        QProcess game;
        game.setProgram(exe);
        game.setWorkingDirectory(folder);
        game.setArguments({"--test-game",folder});
        startGameProcess(game);
        std::cout<<"{\"ok\":true}"<<std::endl;
        QDeadlineTimer timeout(8000);
        while(!QFileInfo::exists(marker)&&!timeout.hasExpired())QThread::msleep(20);
        return QFileInfo::exists(marker)?0:1;
    }
    QProcess worker;
    worker.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *p){p->flags|=CREATE_NO_WINDOW;});
    worker.start(exe,{"--test-worker",folder});
    require(worker.waitForFinished(12000)&&worker.exitCode()==0,"game probe did not complete");
    const auto out=worker.readAllStandardOutput().trimmed(),err=worker.readAllStandardError().trimmed();
    const bool console=read(marker)["console"].toBool();
    qInfo()<<"Game console:"<<console<<"worker stdout:"<<out<<"stderr:"<<err;
    require(out=="{\"ok\":true}"&&err.isEmpty(),"game output leaked into worker pipes");
    require(console,"game needs independent console input, output and error streams");
    return 0;
}
template<class F> void rejects(F f,const Str &label){
    try { f(); }catch(const Str &){return;}
    fail("Expected rejection: "+label);
}
Obj profile(const Context &c,const Str &name){
    return {{"name",name},{"expected",state(c,name)["current"]}};
}
Obj slot(Context &c,const Str &key){
    for(QJsonValue row:dispatch(c,"saves.list",{{"name","A"}})["rows"].toArray())
        if(row["key"]==key)return row.toObject();
    fail("Missing test save");
}
void exercise(Context &c){
    const auto s=snapshot(c);
    require(s["online"].toBool()&&names(c).isEmpty()&&s["catalog"].toArray().isEmpty(),"empty local warehouse");
    require(c.presets.size()==8,"presets");
    for(QJsonValue v:c.presets){
        auto p=plan(c,strings(v["roots"]),true);
        require(!p.packages.isEmpty()&&p.files().size()>=p.roots.size(),"preset plan");
        require(plan(c,p.roots,false).patches.isEmpty(),"no-zh");
    }
    auto p=plan(c,{"5787"},true);
    Keys ids;
    for(QJsonValue patch:p.patches)ids<<text(patch.toObject(),"fileId");
    require(ids.indexOf("169581")>=0&&ids.indexOf("169581")<ids.indexOf("-169442"),"East Scarp patch order");
    rejects([&]{plan(c,{"f136000","f136001"},true);},"single-choice map");
    auto multi=plan(c,{"f136001","7000","f127365"},true);
    require(multi.roots.size()==3,"multi-choice");
    dispatch(c,"create",{{"target","A"}});
    dispatch(c,"create",{{"target","B"}});
    auto data=profile(c,"A");
    data["roots"]=Arr{};data["chinese"]=false;
    auto review=dispatch(c,"plan",data);
    data["ticket"]="stale";
    rejects([&]{dispatch(c,"apply",data);},"stale ticket");
    data["ticket"]=review["ticket"];
    dispatch(c,"apply",data);
    rejects([&]{dispatch(c,"apply",data);},"stale revision");
    c.readonly=true;
    rejects([&]{dispatch(c,"use",{{"target","A"},{"dry",true}});},"read-only");
    c.readonly=false;
    const Str account=c.saves+"/steam_autocloud.vdf",name="Demo_123456789",folder=c.saves+"/"+name;
    writeBytes(account,"\"accountid\" \"12345\"");
    const QByteArray original="<SaveGame><uniqueIDForThisGame>123456789</uniqueIDForThisGame></SaveGame>";
    writeBytes(folder+"/"+name,original);
    writeBytes(folder+"/SaveGameInfo","<Farmer><name>Demo</name><farmName>Farm</farmName></Farmer>");
    auto action=[&](const Str &target){
        return merge(merge(slot(c,name),profile(c,"A")),{{"target",target},{"targetRevision",state(c,target)["current"]}});
    };
    auto request=action("A");
    dispatch(c,"saves.bind",request);
    require(slot(c,name)["linked"]=="A","bind");
    rejects([&]{dispatch(c,"saves.unbind",request);},"stale save link");
    dispatch(c,"saves.backup",action("A"));
    require(!QDir(c.home+"/backups/A").entryList({"*.zip"},QDir::Files).isEmpty(),"backup");
    const auto clone=text(dispatch(c,"saves.clone",action("B")),"selected");
    require(clone!=name&&slot(c,clone)["linked"]=="B","clone link");
    require(bytes(c.saves+"/"+clone+"/"+clone).contains(clone.section('_',-1).toLatin1()),"new save id");
    request=action("A");
    writeBytes(account,"\"accountid\" \"54321\"");
    rejects([&]{dispatch(c,"saves.unbind",request);},"changed Steam account");
    require(slot(c,name)["linked"]=="","different account");
    writeBytes(account,"\"accountid\" \"12345\"");
    dispatch(c,"saves.unbind",action("A"));
    require(slot(c,name)["linked"]==""&&bytes(folder+"/"+name)==original,"unchanged original");
    const auto old=c.folder;
    dispatch(c,"relocate",{{"path",c.home+"/moved"}});
    require(QFileInfo::exists(old+"/A/state.json")&&current(c,"A")["chinese"]==false,"relocate");
}
void restoreSaves(Context &c){
    const Str name="Clover_987654321",uid="1234567890",folder=c.saves+"/"+name,main=folder+"/"+name;
    const Str account=c.saves+"/steam_autocloud.vdf";
    const Str cache=c.steamRootOverride+"/userdata/"+uid+"/413150/ac/WinAppDataRoaming/StardewValley/Saves/"+name+"/"+name;
    const QByteArray marker="\"accountid\" \"1234567890\"";
    const QByteArray info="<Farmer><name>RobinTest</name><farmName>Clover</farmName><yearForSaveGame>4</yearForSaveGame>"
                          "<seasonForSaveGame>0</seasonForSaveGame><dayOfMonthForSaveGame>23</dayOfMonthForSaveGame></Farmer>";
    const QByteArray source="<SaveGame><player><name>RobinTest</name><farmName>Clover</farmName></player>"
                            "<uniqueIDForThisGame>987654321</uniqueIDForThisGame><year>4</year>"
                            "<currentSeason>spring</currentSeason><dayOfMonth>23</dayOfMonth></SaveGame>";
    const QByteArray old=QByteArray(source).replace(">23<",">22<");
    writeBytes(account,marker);
    writeBytes(folder+"/SaveGameInfo",info);
    writeBytes(main+"_old",old);
    writeBytes(folder+"/JsonAssets/state.json","{}");
    require(QDir().mkpath(main),"empty directory occupying the main file");
    writeBytes(cache,source);
    auto request=[&](){
        const auto row=slot(c,name);
        return merge(profile(c,"A"),{{"key",name},{"account",row["account"]},{"stamp",row["stamp"]}});
    };
    auto intact=[&](const Str &path){
        return bytes(path+"/SaveGameInfo")==info && bytes(path+"/"+name+"_old")==old
            && bytes(path+"/JsonAssets/state.json")=="{}";
    };
    auto blocked=[&](const Obj &data,const Str &reason){
        const auto original=bytes(cache);
        rejects([&]{dispatch(c,"saves.restore",data);},reason);
        require(QFileInfo(main).isDir()&&intact(folder)&&bytes(cache)==original,"unchanged after "+reason);
    };
    const auto row=slot(c,name);
    require(row["recoverable"].toBool()&&row["readonly"].toBool()&&!row["complete"].toBool(),"restore-only row");
    const auto initial=request();
    c.readonly=true;
    blocked(initial,"read-only mode");
    c.readonly=false;
    blocked(merge(initial,{{"stamp","stale"}}),"stale restore ticket");
    writeBytes(account,"\"accountid\" \"1234567891\"");
    blocked(initial,"Steam account switched");
    const auto foreign=slot(c,"cache:"+uid+":"+name);
    require(!slot(c,name)["recoverable"].toBool()&&!foreign["recoverable"].toBool(),"cross-account cache disabled");
    blocked(merge(foreign,profile(c,"A")),"cache-only row");
    writeBytes(account,marker);
    const auto beforeSync=request();
    writeBytes(cache,source+"\n");
    blocked(beforeSync,"cache changed after confirmation");
    for(const auto &bad:QList<QByteArray>{source.chopped(2),QByteArray(source).replace("987654321","987654322"),
            QByteArray(source).replace("RobinTest","other"),QByteArray(source).replace(">Clover<",">other<"),
            QByteArray(source).replace(">23<",">22<")}){
        writeBytes(cache,bad);
        blocked(request(),"invalid or mismatched cached save");
    }
    writeBytes(cache,source);
    writeBytes(main+"/keep","important");
    blocked(request(),"non-empty placeholder");
    require(bytes(main+"/keep")=="important"&&QFile::remove(main+"/keep"),"placeholder contents preserved");
    // No archiver available: never replace a file before a successful backup.
    Context noZip=c;
    noZip.assets=c.home+"/missing-tools";
    const auto valid=request();
    rejects([&]{dispatch(noZip,"saves.restore",valid);},"backup failed");
    require(QFileInfo(main).isDir()&&intact(folder),"backup failure leaves original in place");

    // A change to a nested file may leave the slot folder timestamp intact.
    // Simulate a sync during backup, before publication of the restored file.
    const auto log=c.log;
    auto backupCount=[&]{return QDir(c.home+"/backups/_unassigned").entryList({"*steam-restore*.zip"},QDir::Files).size();};
    const auto existingBackups=backupCount();
    bool changed=false;
    c.log=[&](const Str &){
        if(!changed&&backupCount()>existingBackups){
            writeBytes(folder+"/JsonAssets/state.json","newer");
            changed=true;
        }
    };
    rejects([&]{dispatch(c,"saves.restore",request());},"save changed during recovery");
    c.log=log;
    require(changed&&QFileInfo(main).isDir()&&bytes(folder+"/JsonAssets/state.json")=="newer","keep sync changes");
    writeBytes(folder+"/JsonAssets/state.json","{}");

    const auto result=dispatch(c,"saves.restore",request());
    const auto archive=text(result,"backup");
    require(result["selected"]==name&&QDir::isAbsolutePath(archive)&&QFileInfo(archive).isFile(),"returned backup");
    const auto extract=c.home+"/check-restore-archive",saved=extract+"/Saves/"+name;
    unpack(c,archive,extract);
    require(intact(saved)&&QFileInfo(saved+"/"+name).isDir()&&QDir(saved+"/"+name).isEmpty(),
            "archive contains the original tree, including the empty placeholder");
    require(bytes(main)==source&&intact(folder)&&bytes(cache)==source,"restore only the main file");
    const auto restored=slot(c,name);
    require(restored["complete"].toBool()&&!restored["readonly"].toBool()&&!restored["recoverable"].toBool(),
            "restored save is usable");
    rejects([&]{dispatch(c,"saves.restore",request());},"healthy main file");
    require(bytes(main)==source,"healthy main file preserved");

    // A missing main file also qualifies. Its pre-existing profile link must survive.
    dispatch(c,"saves.bind",merge(request(),{{"target","A"},{"targetRevision",state(c,"A")["current"]}}));
    require(QFile::remove(main)&&slot(c,name)["recoverable"].toBool(),"missing main file");
    const auto second=dispatch(c,"saves.restore",request());
    require(text(second,"backup")!=archive&&QFileInfo(archive).isFile()&&QFileInfo(text(second,"backup")).isFile(),
            "separate backup for every recovery");
    require(slot(c,name)["linked"]=="A"&&bytes(main)==source&&intact(folder)&&bytes(cache)==source,
            "preserve association and auxiliary data");

    dispatch(c,"saves.backup",request());
    const Str sample=c.home+"/smapi-source",other="Other_7654321";
    copyTree(folder,sample+"/"+name);
    writeBytes(sample+"/"+name+"/"+name,QByteArray(source).replace("</SaveGame>","<map>Custom_Ridgeside_Test</map></SaveGame>"));
    writeBytes(sample+"/"+other+"/SaveGameInfo",info);
    writeBytes(sample+"/"+other+"/"+other,source); // wrong world ID
    const auto multi=c.game+"/save-backups/test-smapi.zip";
    zip(c,sample,multi);
    auto history=dispatch(c,"saves.history",{})["rows"].toArray();
    Obj manual,smapi,wrong,incomplete;
    for(auto value:history){
        auto record=merge(value.toObject(),{{"target","B"},{"name","A"}});
        if(record["slot"]==other)wrong=record;
        if(record["slot"]!=name)continue;
        if(record["smapi"].toBool())smapi=record;
        else if(record.contains("problem"))incomplete=record;
        else manual=record;
    }
    require(smapi["count"]==2&&smapi["progress"].toString().contains("23")&&!manual.isEmpty()&&!incomplete.isEmpty(),"history sources and slots");
    auto inspect=[&](const Obj &row){return dispatch(c,"saves.inspectBackup",row);};
    auto restore=[&](const Obj &row,const Obj &review,bool copy){
        return dispatch(c,"saves.restoreBackup",merge(row,{{"ticket",review["ticket"]},{"asCopy",copy}}));
    };
    rejects([&]{inspect(wrong);},"wrong backup identity");
    rejects([&]{inspect(incomplete);},"missing backup main");
    auto preflight=inspect(smapi);
    require(preflight["canReplace"].toBool()&&preflight["canCopy"].toBool()
            &&text(preflight,"warning").contains(label(c,"7286")),"detect missing expansion");
    c.readonly=true;
    rejects([&]{restore(smapi,preflight,true);},"readonly restore");
    rejects([&]{dispatch(c,"saves.deleteBackup",smapi);},"readonly delete");
    c.readonly=false;
    auto originalTree=treeSignature(folder);
    const auto copy=text(restore(smapi,preflight,true),"selected");
    require(copy!=name&&slot(c,copy)["linked"]=="B"&&treeSignature(folder)==originalTree&&
            bytes(c.saves+"/"+copy+"/"+copy).contains("Custom_Ridgeside_Test"),"independent backup copy");
    auto check=inspect(manual);
    require(check["profile"]=="A"&&check["canReplace"].toBool(),"read archived link");
    writeBytes(account,"\"accountid\" \"98765\"");
    require(!inspect(manual)["canCopy"].toBool(),"foreign account");
    rejects([&]{restore(manual,check,false);},"foreign account restore");
    writeBytes(account,marker);
    writeBytes(folder+"/JsonAssets/state.json","newer");
    rejects([&]{restore(manual,check,false);},"stale confirmation");
    const auto before=treeSignature(folder);
    auto outcome=restore(manual,inspect(manual),false);
    auto originalBackup=text(outcome,"backup");
    unpack(c,originalBackup,c.home+"/restore-before",true);
    require(treeSignature(c.home+"/restore-before/Saves/"+name)==before&&treeSignature(folder)==originalTree&&
            slot(c,name)["linked"]=="A"&&!QFileInfo::exists(c.saves+"/"+other),"verified rollback and single-slot restore");
    auto exported=c.home+"/exported.zip";
    auto exportData=merge(smapi,{{"path",exported}});
    dispatch(c,"saves.exportBackup",exportData);
    require(digest(exported)==digest(multi),"export whole ZIP");
    rejects([&]{dispatch(c,"saves.exportBackup",exportData);},"no export overwrite");
    rejects([&]{dispatch(c,"saves.deleteBackup",smapi);},"explicit delete confirmation");
    const auto deletion=merge(smapi,{{"confirmFile",smapi["file"]}});
    writeBytes(multi,"changed");
    rejects([&]{dispatch(c,"saves.deleteBackup",deletion);},"stale delete");
    rejects([&]{restore(smapi,preflight,false);},"replaced archive");
    require(treeSignature(folder)==originalTree&&bytes(multi)=="changed","no mutation on stale archive");
    if(QCoreApplication::arguments().contains("--test-recycle")){
        writeBytes(multi,bytes(exported));
        dispatch(c,"saves.deleteBackup",deletion);
        require(!QFileInfo::exists(multi)&&QFileInfo::exists(exported)&&treeSignature(folder)==originalTree,"recycle only selected ZIP");
    }
}
// Optional compatibility check. Both inputs are read-only. The operation
// and its verified ZIP are confined to the temporary test context.
void recoverySample(Context &c,const Str &source,const Str &cachedFile){
    const auto name=QFileInfo(source).fileName();
    require(QFileInfo(cachedFile).fileName()==name,"sample slot name");
    const auto local=safeJoin(c.saves,name);
    const auto cache=safeJoin(c.steamRootOverride,"userdata/12345/413150/ac/WinAppDataRoaming/StardewValley/Saves/"+name+"/"+name);
    const auto before=treeSignature(source);
    const auto hash=digest(cachedFile);
    copyTree(source,local);
    writeBytes(c.saves+"/steam_autocloud.vdf","\"accountid\" \"12345\"");
    writeBytes(cache,bytes(cachedFile));
    snapshot(c);
    const auto row=slot(c,name);
    require(row["recoverable"].toBool(),"recoverable sample");
    auto result=dispatch(c,"saves.restore",{{"key",name},{"stamp",row["stamp"]},{"account",row["account"]}});
    const auto extract=c.home+"/verify";
    unpack(c,text(result,"backup"),extract,true);
    require(treeSignature(extract+"/Saves/"+name)==before,"sample backup");
    auto expected=before;
    expected[name]=hash;
    require(treeSignature(local)==expected&&slot(c,name)["complete"].toBool(),"only the sample main file changed");
    require(treeSignature(source)==before&&digest(cachedFile)==hash&&digest(cache)==hash,"unchanged source data");
    qInfo()<<"Isolated restore, backup, source and cache checks OK";
}
void historySample(Context &c,const Str &zipPath,const Str &name){
    const auto hash=digest(zipPath);
    const auto archive=safeJoin(c.game,"save-backups/sample.zip");
    writeBytes(archive,bytes(zipPath));
    const auto extract=c.home+"/test-source";
    unpack(c,archive,extract,true);
    auto folder=safeJoin(c.saves,name);
    copyTree(safeJoin(extract,name),folder);
    const auto before=treeSignature(folder);
    snapshot(c);
    dispatch(c,"create",{{"target","A"}});
    for(QJsonValue row:dispatch(c,"saves.history",{})["rows"].toArray()){
        if(row["slot"]!=name)continue;
        auto request=merge(row.toObject(),{{"target","A"}});
        const auto check=dispatch(c,"saves.inspectBackup",request);
        require(check["canCopy"].toBool()&&check["canReplace"].toBool(),"sample preview");
        request["ticket"]=check["ticket"];
        request["asCopy"]=true;
        auto clone=text(dispatch(c,"saves.restoreBackup",request),"selected");
        require(clone!=name&&slot(c,clone)["complete"].toBool()&&treeSignature(folder)==before,"sample copy");
        writeBytes(folder+"/test-only.txt","before restore");
        const auto changed=treeSignature(folder);
        request["ticket"]=dispatch(c,"saves.inspectBackup",request)["ticket"];
        request["asCopy"]=false;
        auto result=dispatch(c,"saves.restoreBackup",request);
        unpack(c,text(result,"backup"),c.home+"/verified",true);
        require(treeSignature(c.home+"/verified/Saves/"+name)==changed&&treeSignature(folder)==before&&
                digest(zipPath)==hash,"sample rollback, restored slot and original ZIP");
        qInfo()<<"Isolated archive, copy, restore and rollback checks OK";
        return;
    }
    fail("No sample record");
}
void privateTest(Context &c){
    qputenv("FARMMODS_READ_ONLY_S3","1");
    // Explicit opt-in only. The only copied file contains encrypted settings.
    const auto source=qEnvironmentVariable("LOCALAPPDATA")+"/FarmMods/repository.json";
    require(QFileInfo::exists(source)&&read(source)["mode"]=="s3","existing S3 settings");
    auto settings=read(source);
    write(safeJoin(c.home,"repository.json"),settings);
    auto initial=snapshot(c);
    require(initial["online"].toBool()&&names(c).isEmpty()&&c.stock.contains("2736")&&c.stock.contains("169"),"S3 inventory");
    const Str name="IsolatedTest";
    dispatch(c,"create",{{"target",name}});
    auto change=[&](Arr roots){
        auto input=merge(profile(c,name),{{"roots",roots},{"chinese",true}});
        auto preview=dispatch(c,"plan",input);
        input["ticket"]=preview["ticket"];
        const auto response=dispatch(c,"apply",input);
        qInfo().noquote()<<text(response,"message")<<"unchanged"<<preview["unchanged"].toInt();
        verifyLaunch(c,name);
    };
    change({"2736"});
    const auto a=current(c,name);
    require(a["packages"].toObject().contains("2736")&&!a["translations"].toArray().isEmpty(),"installed Movement Speed with Chinese");
    change({"2736","169"});
    require(current(c,name)["packages"].toObject().contains("169"),"TimeSpeed");
    auto input=profile(c,name);
    input["ticket"]=dispatch(c,"rollbackPlan",input)["ticket"];
    dispatch(c,"rollback",input);
    verifyLaunch(c,name);
    require(a["hashes"]==current(c,name)["hashes"],"restore manifest");
    dispatch(c,"launchPlan",profile(c,name));
    auto history=dispatch(c,"mods.inspect",merge(profile(c,name),{{"action","history"},{"key","2736"}}));
    require(!history["packages"].toArray().isEmpty(),"history");
    require(read(source)==settings,"original settings");
    qInfo()<<"S3 read-only inventory"<<initial["count"].toInt()<<"incremental apply / rollback / history OK";
}
}
int main(int argc,char **argv){
    QCoreApplication app(argc,argv);
    QTemporaryDir temp;
    if(!temp.isValid()||argc<2)return 2;
    Context c;
    c.home=temp.filePath("home");c.saves=temp.filePath("roaming/Saves");
    c.assets=app.arguments().at(1)+"/data";
    c.log=[](const Str &s){qInfo().noquote()<<s;};
    try{
        if(app.arguments().at(1)=="--test-worker"||app.arguments().at(1)=="--test-game")
            return consoleTest(app.arguments().at(1),app.arguments().at(2));
        if(app.arguments().at(1)=="--test-console")return consoleTest({},temp.path());
        if(argc==3&&app.arguments().at(2)=="--private-s3")privateTest(c);
        else{
            c.game=temp.filePath("game");
            c.steamRootOverride=temp.filePath("Steam");
            c.offline=true;
            if(argc==5&&app.arguments().at(2)=="--sample-history"){
                historySample(c,app.arguments().at(3),app.arguments().at(4));
                return 0;
            }
            if(argc==5&&app.arguments().at(2)=="--sample-save"){
                recoverySample(c,app.arguments().at(3),app.arguments().at(4));
                return 0;
            }
            exercise(c);
            restoreSaves(c);
        }
        return 0;
    }catch(const Str &s){qCritical().noquote()<<s;return 1;}
}
