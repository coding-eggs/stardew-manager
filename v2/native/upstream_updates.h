#pragma once
#include "upstream.h"
#include "deploy.h"
#include "repo.h"

namespace farm::upstream {

struct PendingArchive {
    QTemporaryDir folder{QDir::tempPath()+"/farmmods-pending-XXXXXX"};
    Str path, hash;
};

struct Report {
    Str ticket=staging::id(), revision, runtime;
    Str checked, notice;
    int count=0;
    Keys issues;
    Arr changes;
    Obj pins, approved;
    QMap<Str,std::shared_ptr<PendingArchive>> ready;
    Str summary() const;
};
using Reports = QMap<Str,Report>;

inline QJsonValue fileId(const Obj &e) {
    return e.contains("updateFileId") ? e["updateFileId"] : e["fileId"];
}
inline Obj byToken(const Plan &p) {
    Obj rows;
    for (const auto item:p.files()) rows[token(item.toObject())]=item;
    return rows;
}
Obj archivePin(Obj pin);
bool approvedRevision(const Obj &history,const Obj &base,const Obj &old,const Obj &pin);
Plan installedPlan(const Context &c,const Obj &saved);
Reports scan(Context &c, const Keys &profiles, const Obj &options);
} // namespace farm::upstream
