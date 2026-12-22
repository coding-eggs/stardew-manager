#pragma once
#include "core.h"
namespace farm {
int cliRepo(Context &,const Str &,Keys);
int completion(Context &,Keys);
Obj cliGame(Context &,const Str &,const Keys &,bool,bool);
struct InstallOptions {
    qint64 file=0;
    Str archive,downloads;
    int timeout=600;
    QHash<Str,qint64> requested;
    QHash<Str,Str> authorization;
    Str archiveKey;
};
bool matchesDownload(const Str &name,const Obj &entry);
Str receiveDownload(Context &,const Obj &,const InstallOptions &,QTemporaryDir &,
                    const std::function<bool(const Str &)> &openPage);
Keys installKeys(Context &,const Keys &,InstallOptions &);
void collectMissing(Context &,const Arr &,const Obj &,const InstallOptions &);
}
