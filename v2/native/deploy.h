#pragma once

#include "core.h"

namespace farm {

// On-disk manifest data has case-insensitive field names, comments and trailing commas.
Obj manifest(const Str &path);
Obj components(const Str &folder);
Obj runtimeVersions(const Context &c);
void runtimeCheck(const Context &c, const Obj &allMods, const QSet<Str> &only = {});
Arr mergeTranslation(const Obj &entry, const Str &source, const Str &base, const Str &mods);

namespace staging {

inline const Str IndexName = ".farmmods-files.json";
inline Str id() { return QUuid::createUuid().toString(QUuid::Id128); }
void ensureFolder(const Str &path);
void ensureRegular(const QFileInfo &file);
void copyFile(const Str &from, const Str &to, bool link = false);
struct Inventory {
    QSet<Str> files;
    Keys folders;
};
Inventory inventoryOf(const Str &folder);
Str archiveTarget(const Context &c, const Obj &z);
Str patchOwner(const Context &c, const Obj &z);
void correctContent(const Obj &entry, const Str &folder, bool chinese);
void installSaveLink(const Context &c, const Str &mods);
void copyTools(const Context &c, const Str &mods);
QSet<Str> componentIds(const Obj &entry);
void requireComponents(const Arr &entries, const Obj &detected);
void checkDependencies(const Obj &allMods);
Arr applyTranslation(const Obj &entry, const Str &source, const Str &base, const Str &mods, int &inputCount);

class Delta {
public:
    Delta(Context &c, const Plan &p, const Obj &saved, const Str &live,
          const Str &mods, bool clone, bool rollback);
    Arr stage(const QSet<Str> &force, const Obj &prepared, const Str &temp, Keys &warnings);
    void restoreConfigs(bool strict);
    void checkRecovery();
    void carrySidecars(const Str &backupRoot);
    Str report() const;
private:
    Context &c;
    const Plan &p;
    const Obj saved;
    const Str live, mods;
    bool clone, rollback;
    int fetched = 0, preparedCount = 0;
    Obj index, packages, patches;
    QSet<Str> carried;
    QMap<Str, Inventory> formerFiles;
    QMap<Str, Keys> oldPatches, newPatches;
    Obj legacyIndex();
    const Inventory &previous(const Str &key);
    bool reuse(const Obj &entry, const QSet<Str> &force);
    bool replay(const Obj &entry, const Str &target);
    void extract(const Obj &entry, const Str &to, const Obj &prepared, const Str &temp);
    void recordPackage(const Obj &entry);
    void recordTranslation(const Obj &entry, const Arr &outputs, bool complete);
};
} // namespace staging
} // namespace farm
