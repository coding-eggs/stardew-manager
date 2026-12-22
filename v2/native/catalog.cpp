#include "core.h"

namespace farm {
static const QSet<int> manual{21735,18263,29832,30159,38359,47938};
static const QHash<Str,Str> aliases{{"sve","3753"},{"es","5787"},{"esr","5787"},{"eastscarp","5787"},
    {"rsv","7286"},{"speed","2736"},{"移速","2736"},{"东斯卡普","5787"},{"gmcm","5098"},{"cp","1915"},
    {"sword","12369"},{"祖祖城","8587"},{"ui","7098"},{"ui2","7098"},{"ftm","3231"}};
const QHash<Str,Str> &cliAliases(){return aliases;}
Obj sections(const Context &c){
    Obj result;
    const auto groups=c.rules["groups"].toObject();
    for(auto owner=groups.begin();owner!=groups.end();++owner){
        if(!c.entries.contains(owner.key())||c.hidden.contains(owner.key()))fail("分组主模组无效。");
        QSet<Str> titles;
        for(auto value:owner.value().toArray()){
            auto part=value.toObject();
            const auto title=text(part,"title");
            if(title.isEmpty()||titles.contains(title)||!part["single"].isBool())fail("子模组分组无效。");
            titles.insert(title);
            part.insert("parent",owner.key());
            for(const auto &key:strings(part["items"])){
                if(result.contains(key)||groups.contains(key)||c.hidden.contains(key)||!c.entries.contains(key))
                    fail("子模组重复或不存在 "+key);
                result.insert(key,part);
            }
        }
    }
    return result;
}
Arr collisions(const Context &c){
    auto groups=c.rules["conflicts"].toArray();
    for(auto group:{Arr{"10021","20599"},Arr{"7000","8265"},Arr{"f135999","f136000","f136001"}})
        if(!groups.contains(group)) groups.append(group);
    const auto all=c.rules["groups"].toObject();
    for(auto families:all)for(QJsonValue part:families.toArray())
        if(part["single"].toBool()&&!groups.contains(part["items"]))groups.append(part["items"]);
    return groups;
}
void loadCatalog(Context &c,const Arr &extras){
    const auto file=c.assets+"/catalog.json";
    if(digest(file)!="cebedf61ad5ea396f5e8a47e04a5a90eebffce559aa45609d31220d033696f4e")fail("内置归档索引校验失败。");
    c.rows=document(file).array();
    c.info={}; c.entries={}; c.order.clear(); c.hidden.clear();
    c.presets=document(c.assets+"/presets.json").array();
    const auto customRules=safeJoin(c.home,"relationships.json");
    c.rules=read(QFileInfo::exists(customRules)?customRules:c.assets+"/relationships.json");
    if(!c.rules["groups"].isObject()||!c.rules["hidden"].isArray()||!c.rules["extra"].isObject()||
       !c.rules["conflicts"].isArray()||!c.rules["risky"].isArray())fail("relationships.json 缺少分组或依赖信息。");
    for(const auto &k:strings(c.rules["hidden"]))c.hidden.insert(k);
    QHash<Str,Str> ids;
    QSet<Str> fileIds,modIds;
    auto index=[&](const Obj &e){
        const Str key=token(e), group=text(e,"group");
        c.entries[key]=e;
        modIds.insert(text(e,"modId"));
        if(!text(e,"fileId").isEmpty())fileIds.insert(text(e,"fileId"));
        if(group=="dependency"||group=="loader")c.hidden.insert(key);
        if(group=="optional"||group=="loader"||group=="zh-CN")return;
        for(QJsonValue component:e["components"].toArray())
            ids.insert(component["uniqueId"].toString().toCaseFolded(),key);
    };
    for(auto r:c.rows)index(r.toObject());
    auto guide=Str::fromUtf8(bytes(c.assets+"/guide.txt"));
    if(guide.startsWith(QChar::ByteOrderMark))guide.remove(0,1);
    for(auto line:guide.split('\n',Qt::SkipEmptyParts)){
        auto parts=line.trimmed().split('|');
        if(parts.size()!=5)continue;
        Str key=parts.takeFirst();
        c.info[key]=array(parts);
        if(c.entries.contains(key)&&key!="2400")c.order.append(key);
    }
    Arr added;
    auto add=[&](const Obj &raw,bool retained){
        auto row=customEntry(raw);
        const auto key=token(row);
        if(modIds.contains(key)||fileIds.contains(text(row,"fileId")))fail("重复的 Nexus 编号或文件 "+key);
        for(QJsonValue item:row["components"].toArray())
            if(ids.contains(item["uniqueId"].toString().toCaseFolded()))fail("组件已由其他模组提供。"+key);
        if(retained)row["unavailable"]=true;
        index(row);
        added.append(row);
    };
    for(auto raw:extras)add(raw.toObject(),false);
    Obj legacy;
    auto legacyFile=safeJoin(c.home,"added-mods.json");
    if(QFileInfo::exists(legacyFile)) for(auto raw:document(legacyFile).array())legacy[token(raw.toObject())]=raw;
    for(const auto &name:names(c)){
        try {
            const auto saved=current(c,name), custom=saved["customCatalog"].toObject();
            for(const auto &key:saved["packages"].toObject().keys()){
                if(c.entries.contains(key))continue;
                Obj e=custom.value(key).toObject(legacy.value(key).toObject());
                if(token(e)!=key||(!saved["overrides"].toObject().contains(key)&&e["sha256"]!=saved["hashes"][key]))continue;
                add(e,true);
            }
        }catch(const Str &){ /* One damaged release must not hide other profiles. */ }
    }
    for(auto raw:added){
        auto e=raw.toObject();
        const auto key=token(e);
        Arr deps{2400}; Keys missing;
        for(auto uid:strings(e["requiredIds"])){
            auto dep=ids.value(uid.toCaseFolded());
            if(dep.isEmpty()){missing<<uid;continue;}
            if(dep!=key&&!deps.contains(dep.toInt()))deps.append(dep.toInt());
        }
        e["requiresModIds"]=deps;
        e["missing"]=array(missing);
        c.info[key]=Arr{e["name"],e["name"],e["description"],"请按作者说明配置。"};
        c.order.append(key);
        c.rows.append(e);c.entries[key]=e;
    }
    sections(c);
}
Str resolve(const Context &c,const Str &key){
    const auto query=key.trimmed().toCaseFolded();
    const auto id=aliases.value(query,query);
    if(id=="2400")fail("SMAPI 由游戏目录提供。");
    if(!id.startsWith('z')&&c.entries.contains(id))return id;
    Keys found;
    for(const auto &k:c.order){
        if(query==label(c,k).toCaseFolded()||query==c.info[k][1].toString().section(" · ",0,0).toCaseFolded()
            ||query==c.entries[k]["name"].toString().toCaseFolded())found<<k;
    }
    if(found.size()!=1)fail("找不到唯一的模组「"+key+"」，请核对名称或编号。");
    return found.first();
}
static Obj defaultPin(const Context &c,const Obj &base){
    const auto record=c.history["packages"][token(base)].toObject();
    if(record.isEmpty()||(!base.contains("updateSource")&&record["base"]!=base["sha256"]))return {};
    const auto list=record["versions"].toArray();
    for(auto i=list.size();i>0;--i){
        auto entry=list.at(i-1).toObject();
        if(record.contains("defaultSha256")&&record["defaultSha256"]!=entry["sha256"])continue;
        if(compareVersion(text(entry,"version"),text(base,"version"))>0 && entry["sha256"]!=base["sha256"])return entry;
        break;
    }
    return {};
}
Obj latest(const Context &c,const Obj &base){return merge(base,defaultPin(c,base));}
static Obj overlay(const Obj &e,const Obj &pin){
    if(pin.isEmpty())return e;
    const auto source=text(pin,"updateSource");
    static const QSet<Str> allowed{"key","fileName","bytes","version","sha256","updateFileId","updateSource","asset","updateRequires","updateTarget"};
    for(auto k:pin.keys())if(!allowed.contains(k))fail("无效版本字段 "+k);
    const Str filename=text(pin,"fileName");
    if(!text(pin,"sha256").contains(QRegularExpression("^[a-f0-9]{64}$"))||
       filename.isEmpty()||filename.contains('/')||filename.contains('\\')||!pin.contains("updateFileId")||
       pin["bytes"].toInteger()<=0||pin["bytes"].toInteger()>3LL*1024*1024*1024||
       compareVersion(text(pin,"version"),text(e,"version"))<=0)
        fail("无效版本记录 "+token(e));
    if(source=="S3"){
        if(!text(pin,"key").startsWith("archives/"))fail("版本对象路径无效。");
    }else if((source!="GitHub"&&source!="Nexus")||source.toLower()!=text(e,"source")||pin["updateFileId"].toInteger()<=0)
        fail("版本来源无效。");
    if(text(pin,"key").contains("..")||text(pin,"key").contains(':'))fail("版本对象路径无效。");
    return merge(e,pin);
}
Plan plan(const Context &c,const Keys &roots,bool chinese,const Obj &saved,const Obj &overrides,bool exact){
    Obj pins=exact?overrides:merge(saved["overrides"].toObject(),overrides);
    const auto hashes=saved["hashes"].toObject(), installed=saved["packages"].toObject();
    const auto sectionsByKey=sections(c);
    const auto extra=c.rules["extra"].toObject();
    Keys notes;
    if(!exact)for(auto i=c.entries.begin();i!=c.entries.end();++i){
        auto key=i.key();
        if(hashes.contains(key)||installed.contains(key)||pins.contains(key))continue;
        auto pin=defaultPin(c,i.value().toObject());
        if(!pin.isEmpty())pins[key]=pin;
    }
    for(;;){
        Plan result; result.chinese=chinese;
        for(auto k:roots){k=resolve(c,k); if(!result.roots.contains(k))result.roots.append(k);}
        QSet<Str> seen,visiting;
        Obj targets;
        std::function<void(const Str &)> add;
        auto selected=[&](const Str &key){
            auto base=c.entries.value(key).toObject();
            if(base.isEmpty())fail("缺少依赖 "+key);
            if(pins.contains(key))result.overrides[key]=pins.value(key);
            return overlay(base,pins.value(key).toObject());
        };
        auto deps=[&](const Obj &row,const Str &skip){
            for(auto field:{"requiresModIds","updateRequires"})for(const auto &dep:strings(row[field]))
                if(dep!=skip)add(dep);
        };
        add=[&](const Str &key){
            if(key=="2400"||seen.contains(key))return;
            if(visiting.contains(key))fail("存在循环依赖 "+key);
            if(key=="20236")fail("图片素材需手动安装。");
            if(key.startsWith('z')||!c.entries.contains(key))fail("缺少前置模组 "+key);
            visiting.insert(key);
            const auto row=selected(key);
            deps(row,{});
            if(sectionsByKey.contains(key))add(sectionsByKey[key]["parent"].toString());
            for(auto k:strings(extra.value(key)))add(k);
            if((key.startsWith('f')||Keys{"10021","20599","7000","8265"}.contains(key))&&!text(row,"note").isEmpty())result.warnings<<text(row,"note");
            if(chinese){
                Keys files=strings(row["translationInstallOrder"]);
                if(files.isEmpty())files=strings(row["translationFileIds"]);
                if(row["preferredTranslationFileId"].toInteger())files=Keys{text(row,"preferredTranslationFileId")};
                for(auto id:files){
                    const auto z=selected("z"+id);
                    if(z["targetFileId"]!=row["fileId"])fail("汉化对应版本错误。");
                    if(manual.contains(z["modId"].toInt())){
                        result.overrides.remove("z"+id);
                        result.warnings<<label(c,key)+" 的汉化需手动处理。";
                        continue;
                    }
                    // A translation may reference the Nexus ID of an earlier language pack.
                    // Its position in translationInstallOrder determines patch order.
                    for(const auto &dep:strings(z["requiresModIds"]))
                        if(dep!=text(z,"target")&&c.entries.contains(dep))add(dep);
                    for(const auto &dep:strings(z["updateRequires"]))if(dep!=key)add(dep);
                    if(!z["versionLabelMatch"].toBool())result.warnings<<label(c,key)+" 汉化版本标注不同，仅取中文资源。";
                    result.patches.append(z);
                }
            }
            targets[text(row,"fileId")]=row;
            result.packages.append(row);
            seen.insert(key);visiting.remove(key);
        };
        for(auto k:result.roots)add(k);
        for(auto group:collisions(c)){
            Keys mix;
            for(const auto &k:strings(group))if(seen.contains(k))mix<<label(c,k);
            if(mix.size()>1)fail("请选择其中一种方案  "+mix.join("、"));
        }
        bool retry=false;
        for(const auto row:result.files()){
            const auto e=row.toObject();
            if(!e.contains("updateTarget")&&!e.contains("targetSha256"))continue;
            const auto target=targets[text(e,"targetFileId")].toObject();
            const bool wrongFile=e["updateTarget"].toInteger()>0 && e["updateTarget"]!=(target.contains("updateFileId")?target["updateFileId"]:target["fileId"]);
            const bool wrongHash=!text(e,"targetSha256").isEmpty() && e["targetSha256"]!=target["sha256"];
            if(!wrongFile&&!wrongHash)continue;
            const auto key=token(wrongHash?target:e);
            if(exact||!pins.contains(key)||hashes.contains(key)||overrides.contains(key))fail("配套汉化或补丁锁定了其他本体版本。"+label(c,key));
            pins.remove(key);retry=true;notes<<label(c,key)+" 已使用兼容的初始版本。";break;
        }
        if(retry)continue;
        result.warnings+=notes;result.warnings.removeDuplicates();
        return result;
    }
}
static Str translation(const Context &c,const Obj &entry){
    const auto status=text(entry,"zhStatus");
    const auto ids=strings(entry["translationFileIds"]);
    bool any=false,automatic=false;
    for(auto id:ids)if(c.stock.contains("z"+id)){
        any=true;automatic|=!manual.contains(c.entries["z"+id]["modId"].toInt());
    }
    if(status.contains("embedded"))return any?"内置＋独立":"内置中文";
    if(any)return automatic?"独立汉化":"手动汉化";
    if(!ids.isEmpty())return "未入库";
    return status=="no-player-text-found"?"未见文本":"未检测到";
}
static Arr catalog(const Context &c,QSet<Str> visible){
    const auto groups=c.rules["groups"].toObject(), parts=sections(c);
    for(auto key:visible.values())if(parts.contains(key))visible.insert(parts[key]["parent"].toString());
    QMap<Str,Str> categories;
    const auto categoriesMap=c.rules["categories"].toObject();
    for(auto i=categoriesMap.begin();i!=categoriesMap.end();++i)for(auto k:strings(i.value()))categories[k]=i.key();
    std::function<Obj(const Str &)> row=[&](const Str &key){
        const auto base=c.entries[key].toObject(), e=latest(c,base), part=parts[key].toObject();
        const auto info=c.info[key].toArray();
        const auto original=info.at(1).toString().split(" · ");
        Keys deps{"SMAPI"};
        try{
            for(auto item:plan(c,{key},true,{}, {},true).packages){
                auto dep=token(item.toObject());
                if(c.hidden.contains(dep))deps<<label(c,dep);
            }
        }catch(const Str &){}
        auto group=text(base,"group");
        Str category=categories.value(key,group=="visual"?"外观美化":group=="expansion"||group=="optional"?"大型扩展":"实用功能");
        double size=e["bytes"].toDouble();
        Arr children;
        for(QJsonValue p:groups[key].toArray())for(auto k:strings(p["items"]))if(visible.contains(k))children.append(row(k));
        return Obj{{"key",key},{"name",label(c,key)},{"id",text(base,"modId")},{"original",original.value(0)},{"aliases",original.mid(1).join(' ')},
                   {"description",info.at(2).toString()},{"usage",info.at(3).toString()},{"category",category},{"version",text(e,"version")},
                   {"translation",translation(c,base)},{"size",size<1000000?Str::number(size/1000,'f',1)+" KB":Str::number(size/1e6,'f',2)+" MB"},
                   {"dependencies",array(deps)},{"available",c.stock.contains(key)},{"manual",key=="20236"},{"parentKey",text(part,"parent")},
                   {"groupTitle",text(part,"title")},{"single",part["single"].toBool()},{"children",children}};
    };
    Arr out;
    for(const auto &key:c.order)if(!c.hidden.contains(key)&&!parts.contains(key)&&visible.contains(key))out.append(row(key));
    return out;
}
Obj snapshot(Context &c){
    refresh(c);
    Arr profiles;
    auto visible=c.stock;
    for(const auto &name:names(c)){
        try{
            const auto st=state(c,name), saved=current(c,name), packages=saved["packages"].toObject();
            for(auto k:packages.keys())visible.insert(k);
            profiles.append(Obj{{"name",name},{"revision",st["current"]},{"previous",text(st,"previous")},{"roots",saved["roots"]},
                 {"chinese",saved["chinese"]},{"versions",packages},{"translations",saved["translations"].toArray().size()},
                 {"path",QDir::toNativeSeparators(releasePath(c,name,text(st,"current"))+"/Mods")}});
        }catch(const Str &err){c.warning+="\n跳过异常配置「"+name+"」。"+err;}
    }
    Obj hidden;
    for(const auto &k:c.hidden)hidden[k]=label(c,k);
    return Obj{{"home",QDir::toNativeSeparators(c.home)},{"folder",QDir::toNativeSeparators(c.folder)},
        {"storage",c.storage["mode"]=="s3"?"S3 私有库":"本地仓库"},{"count",int(c.stock.size())},{"online",c.online},{"warning",c.warning},
        {"game",QDir::toNativeSeparators(c.game)},{"active",active(c)},{"profiles",profiles},{"catalog",catalog(c,visible)},
        {"hidden",hidden},{"conflicts",collisions(c)},{"presets",c.presets}};
}
}
