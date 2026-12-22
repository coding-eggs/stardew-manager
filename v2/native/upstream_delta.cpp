#include "upstream.h"

// The translation recipes use indices into the original, insertion-ordered
// dictionaries. QJsonObject sorts object keys, so retain the source order here.
namespace farm::upstream {
namespace {

QByteArray literal(const Str &s) {
    const auto encoded=QJsonDocument(Arr{s}).toJson(QJsonDocument::Compact);
    return encoded.mid(1,encoded.size()-2);
}
struct Value {
    char type='{';
    QByteArray scalar;
    Keys keys;
    QList<Value> items;
    QHash<Str,qsizetype> index;

    void set(const Str &k,const Value &value) {
        const auto i=index.value(k,-1);
        if (i>=0) items[i]=value;
        else {
            index[k]=items.size();
            keys.append(k);
            items.append(value);
        }
    }
    const Value &get(const Str &k) const {
        const auto i=index.value(k,-1);
        if (i<0) fail("语言文件缺少必需字段。");
        return items.at(i);
    }
    const Value &at(qsizetype i) const {
        if (i<0 || i>=items.size()) fail("汉化规则的序号与语言文件不一致。");
        return items.at(i);
    }
    Str string() const {
        return QJsonDocument::fromJson("["+scalar+"]").array().at(0).toVariant().toString();
    }
    void render(QByteArray &dest,int depth=0) const {
        if (!type) {dest+=scalar;return;}
        dest+=type;
        if (!items.isEmpty()) {
            const QByteArray indent(depth*2,' ');
            for (qsizetype i=0;i<items.size();++i) {
                if (i) dest+=',';
                dest+='\n';
                dest+=indent;
                dest+="  ";
                if (type=='{') dest+=literal(keys[i])+": ";
                items[i].render(dest,depth+1);
            }
            dest+='\n';
            dest+=indent;
        }
        dest+=type=='{'?'}':']';
    }
};

// SMAPI accepts comments, trailing commas, BOMs, and raw line breaks in text.
class Reader {
    QByteArray data;
    qsizetype pos=0;
    char ch() const { return pos<data.size()?data[pos]:'\0'; }
    bool take(char c) { if (ch()!=c) return false; ++pos; return true; }
    [[noreturn]] static void invalid() { fail("无法解析待补全的语言文件。"); }
    void space() {
        for (;;) {
            while (ch()==' ' || ch()=='\r' || ch()=='\t' || ch()=='\n') ++pos;
            if (!take('/')) return;
            if (take('/')) {while(ch() && ch()!='\n' && ch()!='\r') ++pos;}
            else if (take('*')) {
                pos=data.indexOf("*/",pos);
                if (pos<0) invalid();
                pos+=2;
            } else invalid();
        }
    }
    Str string() {
        if (!take('"')) invalid();
        QByteArray s="[\"";
        while (!take('"')) {
            if (!ch()) invalid();
            const char c=data[pos++];
            if (c=='\\') {
                if (!ch()) invalid();
                s+='\\';s+=data[pos++];
            } else if (static_cast<unsigned char>(c)<32) s+="\\u00"+QByteArray(1,c).toHex();
            else s+=c;
        }
        const auto value=QJsonDocument::fromJson(s+"\"]").array().at(0);
        if (!value.isString()) invalid();
        return value.toString();
    }
    Value parse(int depth=0) {
        if (depth>64) invalid();
        space();
        Value value;
        if (ch()=='{' || ch()=='[') {
            value.type=data[pos++];
            const char end=value.type=='{'?'}':']';
            space();
            while (!take(end)) {
                if (value.type=='{') {
                    const auto k=string();
                    space();
                    if (!take(':')) invalid();
                    value.set(k,parse(depth+1));
                } else value.items.append(parse(depth+1));
                space();
                if (take(end)) break;
                if (!take(',')) invalid();
                space();
            }
        } else {
            value.type=0;
            if (ch()=='"') value.scalar=literal(string());
            else {
                const auto start=pos;
                while (ch() && !QByteArray(" \t\r\n,]}/").contains(ch())) ++pos;
                value.scalar=data.mid(start,pos-start);
                if (QJsonDocument::fromJson("["+value.scalar+"]").array().size()!=1) invalid();
            }
        }
        return value;
    }
public:
    explicit Reader(const QByteArray &raw):data(raw) {
        if (data.startsWith("\xef\xbb\xbf")) pos=3;
    }
    Value load() {
        auto value=parse();
        space();
        if (pos!=data.size() || value.type!='{') invalid();
        return value;
    }
};

Value mergeLanguage(Value base,const Value &rule) {
    if (rule.index.contains("desertName")) {
        auto locations=base.get("locations");
        auto first=locations.at(0);
        first.set("displayname",rule.get("desertName"));
        locations.items[0]=first;
        base.set("locations",locations);
        return base;
    }
    if (rule.index.contains("aliases")) {
        const Value before=base;
        const auto &aliases=rule.get("aliases");
        for (const auto &k:aliases.keys) base.set(k,before.at(aliases.get(k).scalar.toInt()));
    }
    if (rule.index.contains("add")) {
        const auto &added=rule.get("add");
        for (const auto &k:added.keys) base.set(k,added.get(k));
    }
    if (!rule.index.contains("order")) return base;
    Value sorted;
    for (const auto &v:rule.get("order").items) {
        const auto i=v.scalar.toInt();
        const auto &item=base.at(i);
        sorted.set(base.keys[i],item);
    }
    return sorted;
}

quint32 crc32(const QByteArray &data) {
    quint32 crc=~quint32(0);
    for (unsigned char byte:data) {
        crc^=byte;
        for (int b=0;b<8;++b) crc=(crc>>1) ^ ((crc&1)?0xedb88320u:0u);
    }
    return ~crc;
}
void word(QByteArray &a,quint32 v) {a+=char(v&255);a+=char((v>>8)&255);}
void number(QByteArray &a,quint32 v) {word(a,v);word(a,v>>16);}

// Canonical, DOS format ZIP with fixed timestamp, no extra fields, deflate 6.
struct Archive {
    QByteArray data,central;
    quint32 count=0;
    void append(const Str &path,const QByteArray &raw) {
        const auto name=path.toUtf8();
        const auto compressed=qCompress(raw,6);
        if (compressed.size()<=10) fail("汉化压缩失败。");
        // Remove qCompress's big-endian length, zlib header and Adler32.
        const auto packed=compressed.mid(6,compressed.size()-10);
        QByteArray common;
        for (int x:{20, path==Str::fromLatin1(name)?0:0x800,8,0,33}) word(common,x);
        number(common,crc32(raw));
        number(common,quint32(packed.size()));number(common,quint32(raw.size()));
        word(common,quint32(name.size()));word(common,0);
        number(central,0x02014b50);
        word(central,20);
        central+=common;
        word(central,0);word(central,0);word(central,0);
        number(central,0600u<<16);number(central,quint32(data.size()));
        central+=name;
        number(data,0x04034b50);
        data+=common;data+=name;data+=packed;
        ++count;
    }
    QByteArray finish() {
        const auto start=quint32(data.size());
        data+=central;
        number(data,0x06054b50);number(data,0);
        word(data,count);word(data,count);
        number(data,quint32(central.size()));number(data,start);word(data,0);
        return data;
    }
};
Value rules(const Str &path) {
    const auto raw=bytes(path);
    if (sha(raw)!="defe6d62bde1ab6ad4ef992ef2dc0ee4eb4e1b38afe7dcaa97ee72573278bbd2")
        fail("汉化规则校验失败，未生成汉化。");
    auto doc=Reader(raw).load();
    if (doc.get("catalog").string()!="cebedf61ad5ea396f5e8a47e04a5a90eebffce559aa45609d31220d033696f4e" ||
        doc.get("format").scalar!="1") fail("汉化规则与清单不匹配。");
    return doc.get("patches");
}
}

QByteArray translation(Context &c,const Obj &entry,const Obj &verified) {
    const auto recipes=rules(c.assets+"/zh-deltas.json");
    const auto &rule=recipes.get(text(entry,"fileId"));
    const auto &inputs=rule.get("inputs");
    for (const auto &id:inputs.keys)
        if (text(verified[id].toObject(),"sha256")!=inputs.get(id).string())
            fail("缺少匹配的原包或原汉化（文件 "+id+"），请重试同步。");
    if (inputs.get(text(entry,"targetFileId")).string()!=text(entry,"targetSha256"))
        fail("本体版本与汉化规则不一致。");
    Archive output;
    for (const auto &change:rule.get("files").items) {
        const auto path=change.get("path").string();
        Value base;
        if (change.index.contains("from")) {
            QTemporaryDir temp;
            if (!temp.isValid()) fail("无法创建汉化目录。");
            const auto id=change.get("from").string();
            if (!inputs.index.contains(id)) fail("未声明的汉化来源。");
            const auto archive=obtain(c,verified[id].toObject(),temp.path());
            const auto dest=temp.filePath("language");
            unpack(c,archive,dest);
            const auto file=safeJoin(dest,path);
            if (QFileInfo(file).size()>2097152) fail("语言文件过大。");
            base=Reader(bytes(file)).load();
        }
        QByteArray json;
        mergeLanguage(base,change).render(json);
        output.append(path,json+'\n');
    }
    const auto result=output.finish();
    if (result.size()!=entry["bytes"].toInteger() || sha(result)!=text(entry,"sha256"))
        fail("生成的汉化与清单不匹配，未写入仓库。");
    return result;
}
} // namespace farm::upstream
