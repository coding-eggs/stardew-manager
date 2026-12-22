#include "cli.h"
#include <qt_windows.h>
using namespace farm;

namespace {
void require(bool result,const Str &message) { if (!result) fail(message); }

void filenames()
{
    const Obj unknown{{"modId",1234}};
    const Str name="Flower Pack-5-Colors 1234 1.2.3 2026-12-14T11-00Z xyz (1).zip";
    require(matchesDownload(name,unknown),"new Nexus timestamp format");
    require(!matchesDownload(name,{{"modId",12}}) && !matchesDownload(name,{{"modId",5}}),"avoid title or timestamp digits");
    require(matchesDownload("Flower-1234-1-2-3-211111 (2).7z",unknown),"legacy duplicate suffix");
    require(!matchesDownload("Flower-3456-1234-2.zip",unknown),"do not mistake a version for a mod ID");
    require(!matchesDownload("Flower-1234-1-2.zip.crdownload",unknown)
        && !matchesDownload("Flower-1234-1-2.part.zip",unknown),"unfinished download");
    const Obj known{{"modId",1234},{"fileName","Flower-1234-1-2.rar"}};
    require(matchesDownload("Flower-1234-1-2 (1).RAR",known) && !matchesDownload("Flower-1234-1-3.rar",known),
        "known file match");
}

void downloadFolder(const Str &root)
{
    Context c;
    QTemporaryDir temp;
    InstallOptions options;
    options.downloads=root+"/downloads";
    options.timeout=5;
    const auto dir=options.downloads+"/";
    const Obj entry{{"modId",1234},{"fileId",56},{"bytes",4},{"sha256",sha("done")}};
    writeBytes(dir+"old-1234-1.zip","old!");
    const auto fresh=dir+"Flower 1234 1.0 2026-12-14T11-00Z abc (1).zip";
    const auto copy=receiveDownload(c,entry,options,temp,[&](const Str &url) {
        require(url=="https://www.nexusmods.com/stardewvalley/mods/1234?tab=files&file_id=56",
                "only open the official download page");
        writeBytes(dir+"partial-1234-1.zip","part");
        writeBytes(dir+"partial-1234-1.zip.crdownload","downloading");
        writeBytes(dir+"Other-999-1234.zip","skip");
        writeBytes(fresh,"done");
        return true;
    });
    require(copy!=fresh && bytes(copy)=="done" && bytes(fresh)=="done","copy only a completed new download");
    bool rejected=false;
    try {
        receiveDownload(c,entry,options,temp,[&](const Str &) {
            writeBytes(dir+"One-1234-v2.zip","done");
            writeBytes(dir+"Two-1234-v2.zip","done");
            return true;
        });
    } catch (const Str &s) { rejected=s.contains("多个候选包"); }
    require(rejected,"refuse ambiguous downloads");
}

void exercise(const Str &bin,const Str &root)
{
    Context c;
    c.home=root+"/local";
    c.assets=bin+"/data";
    c.game=root+"/game";
    c.saves=root+"/roaming/StardewValley/Saves";
    c.offline=true;
    QDir().mkpath(c.game);
    QDir().mkpath(c.saves);
    for (const auto &file:Keys{"Stardew Valley.dll","StardewModdingAPI.dll"})
        require(QFile::copy(c.assets+"/7zip/7z.dll",c.game+"/"+file),"fake game version resources");
    auto cli=[&](Keys args,bool success=true) {
        auto env=QProcessEnvironment::systemEnvironment();
        env.insert("SDV_HOME",c.home);
        env.insert("SDV_GAME",c.game);
        env.insert("APPDATA",root+"/roaming");
        env.insert("LOCALAPPDATA",root+"/app");
        env.insert("SDV_CREDENTIALS",root+"/no-secrets");
        for (const auto &name:Keys{"NEXUS_API_KEY","SDV_S3_ACCESS_KEY","SDV_S3_SECRET_KEY","LIVE_S3"}) env.remove(name);
        if(args.first()!="reinstall")args.append("--offline"); // Synthetic local warehouse only.
        QProcess proc;
        proc.setProcessEnvironment(env);
        proc.setWorkingDirectory(bin);
        proc.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *p){p->flags|=CREATE_NO_WINDOW;});
        proc.start(bin+"/sdv.exe",args);
        require(proc.waitForStarted() && proc.waitForFinished(20000) && proc.exitStatus()==QProcess::NormalExit,
                "sdv process timeout");
        require(proc.exitCode()==(success?0:1),args.join(" ")+" "+Str::fromUtf8(proc.readAllStandardError()));
    };
    const Str key="98765431";
    auto package=[&](const Str &version) {
        const auto folder=root+"/mock/"+version;
        write(folder+"/Test/manifest.json",{{"Name","Test"},{"UniqueID","Synthetic.Download"},
            {"Version",version},{"UpdateKeys",Arr{"Nexus:"+key}}});
        const auto path=root+"/Fixture-"+key+"-"+version+".zip";
        zip(c,folder,path);
        return path;
    };
    const auto first=package("1.0.0"),second=package("1.1.0");
    cli({"install",key,"--archive",first});
    refresh(c);
    require(active(c)=="默认" && current(c,"默认")["packages"].toObject().contains(key),"first install creates default profile");
    cli({"create","A"});
    cli({"install",key,"-p","A"});
    const auto firstRev=state(c,"A").value("current");
    cli({"reinstall",key,"2736","-p","A"},false);
    require(firstRev==state(c,"A").value("current"),"invalid batch repair cannot partially modify profile");
    cli({"reinstall",key,"-p","A"});
    require(firstRev!=state(c,"A").value("current"),"repair publishes new manifest");
    refresh(c);
    const auto base=c.entries.value(key).toObject();
    require(base["sha256"]==digest(first) && base["fileId"].isNull(),"manual import has no unverified file ID");
    require(current(c,"A").value("hashes")[key]==base["sha256"],"offline install");
    // The early 'already installed' return must not hide a mismatched --archive.
    cli({"install",key,"--archive",second,"-p","A"},false);
    Obj pin{{"version","1.1.0"},{"fileName",QFileInfo(second).fileName()},{"updateSource","S3"},
            {"sha256",digest(second)},{"bytes",QFileInfo(second).size()},{"updateFileId",87654321}};
    pin["key"]=blobKey(pin);
    putArchive(c,merge(base,pin),second);
    publishVersions(c,{{key,Obj{{"base",base["sha256"]},{"versions",Arr{pin}}}}});
    cli({"install",key,"--archive",first,"-p","A"});
    cli({"install",key,"--file-id","87654321","-p","A"},false);
    cli({"create","B"});
    cli({"install","https://www.nexusmods.com/stardewvalley/mods/"+key+"?tab=files&file_id=87654321","-p","B"});
    require(current(c,"A").value("hashes")[key]==base["sha256"] &&
            current(c,"B").value("hashes")[key]==pin["sha256"],"preserve old Profile and use published version for new Profile");
    cli({"install",key,"--archive",first,"-p","B"},false);
    cli({"install",key,"--file-id","87654320","-p","B"},false);
    require(verifyArchive(c,base) && verifyArchive(c,merge(base,pin)),"both versions retained");
}
}

int main(int argc,char **argv)
{
    QCoreApplication app(argc,argv);
    try {
        require(app.arguments().size()==2,"missing binary directory");
        QTemporaryDir temp;
        require(temp.isValid(),"temporary directory");
        filenames();
        downloadFolder(temp.path());
        exercise(QDir(app.arguments().at(1)).absolutePath(),temp.path());
        return 0;
    } catch (const Str &message) {
        QTextStream(stderr)<<message<<"\n";
        return 1;
    }
}
