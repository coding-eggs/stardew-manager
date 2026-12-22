#pragma once
#include "core.h"
namespace farm::repository {
constexpr qint64 IndexLimit = 12LL * 1024 * 1024;
inline bool s3(const Obj &s) { return s["mode"] == "s3"; }
inline Str label(const Obj &s) { return s3(s) ? "S3 私有库" : "本地仓库"; }
inline Obj emptyHistory() { return {{"format",1}, {"packages",Obj{}}}; }
inline Str baseUrl(const Obj &s) {
    Str ep = text(s, "endpoint");
    while (ep.endsWith('/')) ep.chop(1);
    return ep;
}
inline QByteArray entropy(const Obj &s) {
    return ("FarmMods/S3/v1\n" + baseUrl(s).toLower() + "\n" + text(s,"bucket")).toUtf8();
}
void validatePair(const Str &id, const Str &secret);
QPair<QByteArray,QByteArray> credentials(const Obj &s);

struct Response {
    int status=0;
    QByteArray body, etag, hash;
    qint64 length=-1;
    bool missing() const { return status==404; }
    void check(const Str &action) const;
};
// Object keys are relative to stardewvalley/. Empty key means the bucket.
Response request(const Context &c, const QByteArray &verb, const Str &key,
                 qint64 limit=IndexLimit, QIODevice *destination=nullptr,
                 QIODevice *source=nullptr, const QByteArray &payloadHash={},
                 const QByteArray &condition={}, const QByteArray &query={}, bool probe=false);
QSet<Str> remoteInventory(const Context &c, const QMap<Str,QPair<Str,qint64>> &candidates);
Arr mergeCustom(const Arr &a, const Arr &b);
Obj validatedHistory(const Obj &raw);
Obj mergeHistory(const Obj &current, const Obj &records, bool preserve, const QSet<Str> &base);
void importHistory(Context &c, const Obj &records, const QSet<Str> &base);
Obj packs(Context &c, const Str &op, const Obj &data);
}
