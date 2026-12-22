#include "cli.h"
#include <qt_windows.h>

namespace farm {
namespace {
void line(const Str &s){QTextStream(stdout)<<s<<Qt::endl;}
int result(const Obj &o){
    if(!text(o,"message").isEmpty())line(text(o,"message"));
    for(auto s:strings(o["warnings"]))line("提示  "+s);
    return 0;
}
void showFiles(const Arr &files){
    for(QJsonValue v:files){
        const auto e=v.toObject();
        line(token(e)+"  "+text(e,"name")+"  "+text(e,"version"));
    }
}
void guide(const Str &destination){
    Context c;
    QTemporaryDir temp;
    if(!temp.isValid())fail("无法生成指南。");
    c.home=temp.path();c.folder=c.home+"/profiles";c.assets=QCoreApplication::applicationDirPath()+"/data";
    loadCatalog(c,{});
    Str html=R"(<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FarmMods · 模组指南</title><style>
body{max-width:960px;margin:40px auto;padding:0 5%;background:#f4f5eb;color:#193b30;font:16px/1.7 system-ui}
article{margin:24px 0;background:#fff;padding:12px 28px;border-left:4px solid #38865e}
a{color:#135d45}h2{margin:.5em 0}small{font-weight:400;color:#62776c}</style><h1>FarmMods · 模组指南</h1>
<p>以下为内置目录，实际库存及版本请在仓库中查看。可按 Ctrl + F 搜索名称或编号。</p>)";
    for(auto key:c.order){
        const auto e=c.entries.value(key).toObject();
        const auto info=strings(c.info.value(key));
        auto url=text(e,"url");
        if(text(e,"source")=="nexus")url="https://www.nexusmods.com/stardewvalley/mods/"+text(e,"modId");
        html+="<article><h2>"+label(c,key).toHtmlEscaped()+" <small>"+info.value(1).toHtmlEscaped()+"</small></h2>";
        html+="ID "+text(e,"modId").toHtmlEscaped()+" · "+key.toHtmlEscaped()+" · "+text(e,"version").toHtmlEscaped();
        if(url.startsWith("https://"))html+=" · <a href=\""+url.toHtmlEscaped()+"\">原下载页 ↗</a>";
        html+="<p>"+info.value(2).toHtmlEscaped()+"</p><p><b>使用方法</b>　"+info.value(3).toHtmlEscaped()+"</p></article>\n";
    }
    writeBytes(QFileInfo(destination).absoluteFilePath(),(html+"</html>").toUtf8());
}
int help(){
    line(R"(FarmMods 2 · sdv
  profiles | use 名称 | create 名称 [--clone 源配置 | --preset 预设] | presets [名称]
  list [--all | --installed | --missing] [-p 配置] | search 关键词 | path
  plan 模组... | install 编号或网址... | fetch 模组... | remove 模组... [--no-zh] [--offline]
  launch [--dry-run] [--allow-missing] [--default | --vanilla] | rollback | reinstall 模组...或 --all
  updates [--s3-only] [--prepare | --apply] | check-update | doctor [--s3]
  saves [--all-steam] | bind 存档 | unbind 存档 | clone-save 存档 | backup 存档
  repository [show | refresh | verify] | pack 文件 [--base 基包] [-p 配置 | --preset 预设]
  import-pack 文件 [--create 名称] | migrate-portable 目录 | export 模组...
  nexus [status | verify | set | clear] | add 编号或网址 [--file-id 编号] [--archive 文件]
  completion powershell [--install | --uninstall]
  可用 -p 名称指定 Profile。list、path、plan、install、launch 可用 --default 指向游戏 Mods。
  install 支持 --file-id、--archive、--downloads 目录、--timeout 秒。)");
    return 0;
}
struct Options {
    Keys values;
    Obj flags;
    explicit Options(const Str &cmd,const Keys &args){
        const QHash<Str,Keys> legal{
            {"create",{"clone","preset","no-zh","offline"}},{"presets",{"no-zh"}},{"export",{"offline"}},
            {"reinstall",{"profile","all"}},{"updates",{"profile","s3-only","prepare","apply"}},
            {"saves",{"profile","all-steam"}},{"bind",{"profile"}},{"clone-save",{"profile"}},
            {"doctor",{"s3"}},{"list",{"profile","default","all","installed","missing"}},
            {"launch",{"profile","default","vanilla","allow-missing","dry-run"}},
            {"path",{"profile","default"}},{"rollback",{"profile"}},{"add",{"file-id","archive"}}
        };
        auto supported=legal.value(cmd);
        if(Keys{"plan","install","remove","fetch"}.contains(cmd))supported={"profile","offline","zh","no-zh"};
        if(cmd=="plan"||cmd=="install")supported<<"default";
        if(cmd=="install")supported<<"file-id"<<"archive"<<"downloads"<<"timeout";
        const Keys named{"clone","preset","file-id","archive","downloads","timeout","profile"};
        for(int i=0;i<args.size();++i){
            auto a=args[i];
            if(!a.startsWith('-')||a.contains(QRegularExpression("^-[0-9]+$"))){values<<a;continue;}
            if(a=="-p")a="--profile";
            auto k=a.mid(2).section('=',0,0);
            if(!a.startsWith("--")||!supported.contains(k)||flags.contains(k))fail("无效或重复的选项 "+a);
            if(named.contains(k)){
                auto v=a.contains('=')?a.section('=',1):args.value(++i);
                if(v.isEmpty()||v.startsWith('-'))fail("未提供有效的选项值 "+a);
                flags[k]=v;
            }else if(a.contains('='))fail("此选项不需要填写值。"+a);
            else flags[k]=true;
        }
        for(auto group:{Keys{"clone","preset"},Keys{"default","profile","vanilla"},Keys{"zh","no-zh"},Keys{"all","installed","missing"}}){
            int count=0;for(const auto &k:group)if(has(k))++count;
            if(count>1)fail("以下选项互斥  "+group.join("、"));
        }
        const auto n=values.size();
        if(Keys{"create","use","bind","unbind","clone-save","backup","add"}.contains(cmd)){
            if(n!=1)fail("请提供一个名称或编号。");
        }else if(Keys{"presets","search","nexus"}.contains(cmd)){
            if(n>1)fail("只接受一个参数。");
        }else if(Keys{"plan","install","remove","fetch","export"}.contains(cmd)){
            if(!n)fail("请指定模组编号或名称。");
        }else if(cmd=="reinstall"){
            if(bool(n)==has("all"))fail("请指定已安装的模组，或单独使用 --all。");
        }else if(n)fail("此命令不接受额外参数。");
        if(has("file-id")&&(get("file-id").toLongLong()<=0||get("file-id").toLongLong()>4294967295LL))fail("无效的文件编号。");
        if(has("timeout")&&get("timeout").toInt()<1)fail("等待时间应为正整数。");
    }
    bool has(const Str &k)const{return flags.contains(k);}
    Str get(const Str &k)const{return text(flags,k);}
    Str arg()const{return values.value(0);}
    InstallOptions installation()const{
        return {get("file-id").toLongLong(),has("archive")?QFileInfo(get("archive")).absoluteFilePath():Str{},
            get("downloads"),has("timeout")?get("timeout").toInt():600};
    }
};
int account(Context &c,const Str &action){
    if(action.isEmpty()||action=="status"){
        auto source=nexusSource();
        line("Nexus  "+(source.isEmpty()?Str("未设置密钥"):source));return 0;
    }
    Obj input{{"revision",stamp(c.storage)}};
    if(action=="verify")return result(dispatch(c,"repo.verifyAccount",input));
    if(action=="clear"){
        input["confirm"]=true;return result(dispatch(c,"repo.forgetAccount",input));
    }
    if(action!="set")fail("请选择 status、verify、set 或 clear。");
    HANDLE h=GetStdHandle(STD_INPUT_HANDLE);DWORD mode=0,count=0;
    if(!GetConsoleMode(h,&mode)||!SetConsoleMode(h,(mode|ENABLE_LINE_INPUT)&~ENABLE_ECHO_INPUT))fail("请在交互式终端输入密钥。");
    auto restore=qScopeGuard([&]{SetConsoleMode(h,mode);});
    line("请输入 Nexus API Key，输入时不回显");
    wchar_t key[1024]{};
    if(!ReadConsoleW(h,key,1023,&count,nullptr))fail("读取密钥失败。");
    input["key"]=Str::fromWCharArray(key,count).trimmed();
    SecureZeroMemory(key,sizeof key);
    if(text(input,"key").isEmpty())fail("未输入密钥。");
    return result(dispatch(c,"repo.saveAccount",input));
}
int listMods(Context &c,const Str &name,const Options &opt,bool search){
    const auto saved=name.isEmpty()?Obj{}:current(c,name);
    const auto installed=saved["packages"].toObject();
    const auto roots=strings(saved["roots"]);
    const auto byProfile=opt.has("installed")||(opt.has("profile")&&!opt.has("all")&&!opt.has("missing"));
    if(!search)line("Profile "+(name.isEmpty()?"（未创建）":name));
    if(byProfile){
        for(const auto &k:installed.keys())
            line(k+"  "+label(c,k)+"  "+text(installed,k)+(roots.contains(k)?"  已选择":"  前置"));
        line("汉化文件 ID  "+strings(saved["translations"]).join(" "));
        return 0;
    }
    if(!c.online&&!search)fail(c.warning);
    if(opt.has("missing")){
        int n=0;
        for(auto v:c.rows){
            auto e=v.toObject();auto k=token(e);
            if(!c.stock.contains(k)){++n;line(k+"  "+text(e,"name")+"  "+text(e,"fileName"));}
        }
        line(Str("缺少 %1 个包").arg(n));return 0;
    }
    int count=0;
    for(auto k:c.order){
        const auto e=latest(c,c.entries.value(k).toObject());
        const auto names=strings(c.info.value(k));
        if(search){
            if(!(k+" "+names.join(' ')+" "+text(e,"name")).contains(opt.arg(),Qt::CaseInsensitive))continue;
        }else if(c.hidden.contains(k)||!c.stock.contains(k))continue;
        line((installed.contains(k)?"[已安装] ":"[      ] ")+k+"  "+label(c,k)+"  "+names.value(1)+"  "+text(e,"version")+
             (installed.contains(k)&&installed.value(k)!=e["version"]?"  当前 "+text(installed,k):""));
        ++count;
    }
    line(Str("%1 个模组").arg(count));return 0;
}
int saves(Context &c,const Str &cmd,const Obj &base,const Options &opt){
    const auto list=dispatch(c,"saves.list",base);
    const auto name=text(base,"name");
    for(QJsonValue v:list["rows"].toArray()){
        const auto row=v.toObject();
        if(cmd=="saves"){
            if(!opt.has("all-steam")&&row["readonly"].toBool())continue;
            if(opt.has("profile")&&row["linked"]!=name)continue;
            line(text(row,"slot")+"  "+text(row,"farm")+"  "+text(row,"label")+"  "+
                 (text(row,"linked").isEmpty()?"未分配":text(row,"linked"))+"  "+text(row,"status")+(row["readonly"].toBool()?"  只读":""));
        }else if(row["slot"]==opt.arg()&&!row["readonly"].toBool()){
            auto task=merge(base,{{"key",row["key"]},{"account",row["account"]},{"stamp",row["stamp"]},
                {"target",name},{"targetRevision",base["expected"]}});
            return result(dispatch(c,cmd=="clone-save"?"saves.clone":"saves."+cmd,task));
        }
    }
    if(cmd!="saves")fail("当前账号找不到可操作的存档。");
    return 0;
}
int updates(Context &c,Obj data,const Options &o){
    data["prepare"]=o.has("prepare")||o.has("apply");data["s3Only"]=o.has("s3-only");
    auto status=dispatch(c,"mods.check",data);
    while(status["running"].toBool()){
        QThread::msleep(200);status=dispatch(c,"mods.status",data);
    }
    line(text(status,"summary"));
    for(auto v:status["changes"].toArray()){
        auto e=v.toObject();
        line(text(e,"name")+"  "+text(e,"old")+" → "+text(e,"new")+"  "+text(e,"status")+"  "+text(e,"reason"));
    }
    for(auto issue:strings(status["issues"]))line(issue);
    if(!text(status,"notice").isEmpty())line(text(status,"notice"));
    if(o.has("apply")&&status["ready"].toInt()>0){
        data["ticket"]=status["ticket"];return result(dispatch(c,"mods.apply",data));
    }
    return status["issues"].toArray().isEmpty()?0:1;
}
}

int cli(Context &c,Keys args){
    if(args.isEmpty()||args.contains("-h")||args.contains("--help"))return help();
    const auto cmd=args.takeFirst();
    if(cmd=="-V"||cmd=="--version"){line("FarmMods "+QCoreApplication::applicationVersion());return 0;}
    if(cmd=="--guide"&&args.size()==1){guide(args.first());return 0;}
    if(cmd=="completion"&&args.contains("--uninstall"))return completion(c,args);
    initialize(c);
    if(cmd=="migrate-portable")return cliRepo(c,cmd,args);
    if(Keys{"repository","pack","import-pack"}.contains(cmd)){
        refresh(c);return cliRepo(c,cmd,args);
    }
    if(cmd=="completion"){
        loadCatalog(c,loadExtras(c,false));return completion(c,args);
    }
    Options o(cmd,args);
    c.offline=o.has("offline");
    bool remote=cmd=="install"||cmd=="fetch"||cmd=="add"||cmd=="export"||
        (cmd=="list"&&!o.has("installed")&&!o.has("default")&&(!o.has("profile")||o.has("all")||o.has("missing")))||
        (cmd=="doctor"&&o.has("s3"));
    if(remote&&!c.offline){
        refresh(c);
        if(!c.online)fail(c.warning);
    }else{
        loadCatalog(c,loadExtras(c,false));c.history=loadHistory(c,false);
    }
    auto profile=o.has("profile")?o.get("profile"):active(c);
    if(cmd=="profiles"){
        for(const auto &n:names(c)){
            try{const auto saved=current(c,n);
                line((n==profile?"* ":"  ")+n+Str("  %1 个模组，%2 个汉化包").arg(saved["packages"].toObject().size()).arg(saved["translations"].toArray().size()));
            }catch(const Str &err){line(n+"  "+err);}
        }
        return 0;
    }
    if(cmd=="doctor"){
        line(QDir::toNativeSeparators(c.home)+"\nProfile  "+QDir::toNativeSeparators(c.folder));
        line("仓库  "+text(c.storage,"mode")+(c.online?Str("  %1 个包").arg(c.stock.size()):Str()));
        line("游戏目录  "+(c.game.isEmpty()?"未找到":QDir::toNativeSeparators(c.game)));
        line(QFileInfo(c.game+"/StardewModdingAPI.exe").isFile()?"已找到 SMAPI":"未找到 SMAPI");
        return 0;
    }
    if(cmd=="presets"){
        for(QJsonValue v:c.presets){
            auto preset=v.toObject();
            if(o.arg().isEmpty())line(text(preset,"key")+"  "+text(preset,"name")+"  "+text(preset,"summary"));
            else if(v["key"]==o.arg()||v["name"]==o.arg()){
                auto p=plan(c,strings(v["roots"]),!o.has("no-zh"));showFiles(p.files());return 0;
            }
        }
        if(!o.arg().isEmpty())fail("预设不存在。");
        return 0;
    }
    if(cmd=="nexus")return account(c,o.arg());
    if(cmd=="check-update")return result(dispatch(c,"app.check",{}));
    if(cmd=="add"){
        auto opts=o.installation();
        return result(dispatch(c,"repo.add",{{"revision",stamp(c.storage)},{"value",o.arg()},
            {"fileId",opts.file},{"path",opts.archive}}));
    }
    if(cmd=="create"){
        Obj d{{"target",o.arg()},{"preset",o.get("preset")},{"chinese",!o.has("no-zh")},{"keepSelection",true}};
        if(o.has("clone")){
            const auto from=o.get("clone");
            d["name"]=from;d["expected"]=state(c,from)["current"];d["clone"]=true;
        }
        return result(dispatch(c,"create",d));
    }
    if(cmd=="use"){
        dispatch(c,"use",{{"target",o.arg()},{"targetRevision",state(c,o.arg())["current"]}});
        line("Profile "+o.arg());return 0;
    }
    const bool game=o.has("default")||o.has("vanilla");
    if(game&&(cmd=="list"||cmd=="path"||cmd=="launch"))return result(cliGame(c,o.has("vanilla")?"vanilla":cmd,{},true,o.has("dry-run")));
    if(cmd=="list"||cmd=="search")return listMods(c,profile,o,cmd=="search");
    if(cmd=="fetch"){
        c.history=loadHistory(c,!c.offline);
        const auto p=plan(c,o.values,!o.has("no-zh"));
        for(QJsonValue v:p.files()){
            QTemporaryDir temp;
            if(!temp.isValid())fail("无法创建临时目录。");
            obtain(c,v.toObject(),temp.path());line("已校验  "+text(v.toObject(),"name"));
        }
        return 0;
    }
    if(!game&&profile.isEmpty()&&cmd=="install"){
        dispatch(c,"create",{{"target","默认"}});
        profile="默认";
    }
    if(!game&&profile.isEmpty()&&cmd!="saves")fail("请先使用 sdv create 名称 创建配置。");
    Obj base;
    if(!game&&!profile.isEmpty())base={{"name",profile},{"expected",state(c,profile)["current"]}};
    if(Keys{"saves","bind","unbind","backup","clone-save"}.contains(cmd))return saves(c,cmd,base,o);
    if(cmd=="path"){line(QDir::toNativeSeparators(releasePath(c,profile)+"/Mods"));return 0;}
    if(cmd=="updates")return updates(c,base,o);
    if(cmd=="rollback"||cmd=="launch"){
        auto preview=dispatch(c,cmd+"Plan",base);
        result(preview);
        base["ticket"]=preview["ticket"];
        if(cmd=="launch"){
            base["dry"]=o.has("dry-run");
            if(!preview["warnings"].toArray().isEmpty()&&!o.has("dry-run")&&!o.has("allow-missing"))
                fail("请核对存档风险，确认后使用 --allow-missing。");
        }
        return result(dispatch(c,cmd,base));
    }
    if(cmd=="export"||cmd=="reinstall"){
        Keys keys;
        for(auto k:o.values)keys<<resolve(c,k);
        keys.removeDuplicates();
        if(cmd=="export"){
            for(auto k:keys)result(dispatch(c,"mods.export",merge(base,{{"key",k}})));
            return 0;
        }
        base["key"]=keys.value(0);
        base["keys"]=array(keys);
        base["action"]=o.has("all")?"repairAll":"repair";
        auto review=dispatch(c,"mods.inspect",base);
        if(!text(review,"warning").isEmpty())fail(text(review,"warning"));
        base["ticket"]=review["ticket"];
        return result(dispatch(c,"mods.reinstall",base));
    }
    if(!Keys{"install","remove","plan"}.contains(cmd))fail("未识别的命令，请使用 sdv --help。");
    const auto saved=game?Obj{}:current(c,profile);
    auto options=o.installation();
    Keys keys;
    if(cmd=="install")keys=installKeys(c,o.values,options);
    else for(auto k:o.values)keys<<resolve(c,k);
    const bool zh=o.has("zh")||(!o.has("no-zh")&&saved["chinese"].toBool(true));
    if(game){
        if(cmd=="install"){
            const auto preview=dispatch(c,"game.preview",{{"cli",true},{"keys",array(keys)},{"chinese",zh}});
            collectMissing(c,preview["files"].toArray(),{},options);
        }
        return result(cliGame(c,cmd,keys,zh,false));
    }
    Keys roots=strings(saved["roots"]);
    for(auto k:keys){
        if(cmd=="remove"){
            if(!roots.removeAll(k))fail(label(c,k)+" 未被直接选择，不能移除自动前置。");
        }else if(!roots.contains(k))roots<<k;
    }
    base["roots"]=array(roots);base["chinese"]=zh;base["offline"]=c.offline;
    const auto preview=dispatch(c,"plan",base);
    line(Str("本体及前置 %1  汉化包 %2").arg(preview["packages"].toInt()).arg(preview["translations"].toInt()));
    result(preview);
    const auto files=preview["files"].toArray();
    if(cmd=="plan"){showFiles(files);return 0;}
    if(cmd=="install")collectMissing(c,files,saved,options);
    if(roots==strings(saved["roots"])&&zh==saved["chinese"].toBool()&&
       preview["unchanged"].toInt()==files.size()&&files.size()==saved["hashes"].toObject().size()){
        line("已是目标配置。");return 0;
    }
    base["ticket"]=preview["ticket"];
    return result(dispatch(c,"apply",base));
}
}
