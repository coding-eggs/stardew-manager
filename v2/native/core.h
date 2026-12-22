#pragma once
#include <QtCore>
#include <functional>
#include <atomic>
namespace farm {
using Obj = QJsonObject;
using Arr = QJsonArray;
using Str = QString;
using Keys = QStringList;
struct Plan {
    Keys roots;
    bool chinese = true;
    Arr packages, patches; // resolved entries with overlays
    Keys warnings;
    Obj overrides;
    Arr files() const { Arr r=packages; for(auto p:patches)r.append(p); return r; }
};
struct Context {
    Str home, folder, game, assets, saves; // absolute / separated, assets points to resources directory
    Str steamRootOverride; // In-process fixtures only. Never accepted from worker requests.
    Obj storage, history, rules, entries, info; // entries ALL incl z + loader keyed by token, info[key] = [中文,EN,说明,使用]
    Arr rows, presets; // all base entries, presets with key, name, summary, note, roots
    QSet<Str> stock, hidden;
    Keys order;
    bool readonly=false, online=false, offline=false;
    Str warning;
    std::function<void(Str)> log=[](Str){};
    std::shared_ptr<std::atomic_bool> stop=std::make_shared<std::atomic_bool>(false);
};
[[noreturn]] void fail(const Str &message); // throws QString
Str token(const Obj &entry);
Str label(const Context &c,const Str &key);
Obj merge(Obj base,const Obj &extra);
Str sha(const QByteArray &bytes);
Str digest(const Str &path);
Obj treeSignature(const Str &root);
Str stamp(const QJsonValue &value);
Obj read(const Str &path);  // strict json object
QJsonDocument document(const Str &path);
void write(const Str &path,const Obj &data);
void writeBytes(const Str &path,const QByteArray &bytes);
QByteArray bytes(const Str &path);
Str safeJoin(const Str &base,const Str &relative); // reject links, absolute, ..
Str localPath(const Str &url);
void unpack(const Context &c,const Str &archive,const Str &dest,bool keepMetadata=false);
Keys unpackSummaries(const Context &c,const Str &archive,const Str &dest);
void zip(const Context &c,const Str &dir,const Str &dest); // zip dir CONTENTS
int compareVersion(const Str &first,const Str &second); // negative,0,positive
Keys strings(const QJsonValue &v);
inline Arr array(const Keys &s){return Arr::fromStringList(s);}
inline Str text(const Obj &o,const Str &k){return o.value(k).toVariant().toString();}
Str profilePath(const Context &c,const Str &name);
Obj state(const Context &c,const Str &name);
Str releasePath(const Context &c,const Str &name,Str rev={});
Obj current(const Context &c,const Str &name);
Keys names(const Context &c);
Str active(const Context &c);
Plan plan(const Context &c,const Keys &roots,bool chinese,const Obj &saved={},const Obj &overrides={},bool exact=false);
// above: using c.history for new entries, saved pins retained; exact=true uses ONLY overrides
Obj latest(const Context &c,const Obj &base); // merged base+default pin (returns base if none)
Obj sections(const Context &c);
Arr collisions(const Context &c);
void loadCatalog(Context &c,const Arr &extras); // sets rows/entries/info/hidden/order, handles customCatalog
void createProfile(Context &c,const Str &name,const Plan &plan);
void beforeChange(Context &c,const Str &name,const Str &action); // save backup & idle guard
void checkIdle(const Context &c);
Keys saveWarnings(const Context &c,const Str &name,const Keys &packageKeys);
Obj savesHandle(Context &c,const Str &op,const Obj &data);
void initialize(Context &c);
Obj snapshot(Context &c);
Str resolve(const Context &c,const Str &key);
void refresh(Context &c);
void copyTree(const Str &source,const Str &target,bool verify=true);
Obj dispatch(Context &c,const Str &op,const Obj &data); // global home + legacy lock on mutations here

// native_repo implements
QByteArray protect(const QByteArray &,const QByteArray &,bool);
bool verifyArchive(Context &c,const Obj &entry);
QJsonDocument repoIndex(Context &c);
Obj customEntry(const Obj &raw);
Obj loadStorage(const Context &c);
Arr loadExtras(Context &c,bool remote); // cache/local or remote
Obj loadHistory(Context &c,bool remote);
QSet<Str> inventory(Context &c); // uses c.rows,c.history
Str blobKey(const Obj &e);
Str obtain(Context &c,const Obj &entry,const Str &temp); // verified local path, repo only
bool putArchive(Context &c,const Obj &entry,const Str &path); // true if uploaded
void publishCustom(Context &c,const Arr &entries); // merge custom-index
void publishVersions(Context &c,const Obj &records); // merge versions.json packages object
void publishVersions(Context &c,const Obj &records,const std::function<void(const Obj &)> &guard);
Obj repoSettings(const Context &c); // includes revision, account, presets
Obj repoHandle(Context &c,const Str &op,const Obj &data);

// native_upstream implements
Str nexusSource(); // account source
Obj upstreamHandle(Context &c,const Str &op,const Obj &data);
void shutdownUpdates();

// native_deploy implements. caller holds lock. create=empty expected, clone=source name
Obj deploy(Context &c,const Str &name,const Plan &p,const Str &expected,
           const Str &action="apply",const Str &clone={},const QSet<Str> &force={},
           const Obj &prepared={},const std::function<void()> &publish={});
// prepared[token]=local archive path; publish() after checks and backup before state switch. return message + refresh:true
Obj gameHandle(Context &c,const Str &op,const Obj &data);
void verifyLaunch(Context &c,const Str &name); // integrity & SaveLink
void startGameProcess(QProcess &game);
void validateMods(const Context &c,const Str &mods); // manifest + runtime compatibility
}
