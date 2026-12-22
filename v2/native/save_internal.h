#pragma once
#include "core.h"
#include <qt_windows.h>

namespace farm::save_detail {
struct Slot{
    Str name,uid,folder,profile,status,hint;
    Obj packages;
    Str cachedMain,cacheHash;
    Obj original;
    bool live=true,cached=false;
    qint64 modified=0;
    Str key()const{return live?name:"cache:"+uid+":"+name;}
    bool readonly()const{return !live||cached||uid=="?";}
    bool recoverable()const{return live&&cached&&!cacheHash.isEmpty()&&!uid.isEmpty()&&uid!="?";}
    Str ticket()const{
        Arr state{name,uid,profile,packages,status,modified};
        if(recoverable())state.append(Arr{cachedMain,cacheHash,original});
        return stamp(state);
    }
};


Str nativePath(const Str &path);
// Keep the confirmed source and account marker stable while Steam may be
// synchronising. Sharing is read-only until the main file is published.
class SaveReadLock {
    HANDLE handle;
public:
    explicit SaveReadLock(const Str &path){
        const auto native=nativePath(path);
        handle=CreateFileW(reinterpret_cast<LPCWSTR>(native.utf16()),GENERIC_READ,FILE_SHARE_READ,
                           nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT,nullptr);
        if(handle==INVALID_HANDLE_VALUE)fail("存档文件不可读或正在写入，请等待同步完成后刷新。");
    }
    Q_DISABLE_COPY(SaveReadLock)
    ~SaveReadLock(){CloseHandle(handle);}
};


Str account(const Context &c);
void ensure(const Context &c,const Str &uid);
Str link(const Context &c,const Str &name,const Str &uid);
QList<Slot> scan(const Context &c,bool includeCache);
QMap<Str,Str> xmlFields(const QByteArray &raw,const Keys &keys,const Str &root={},bool readPlayer=false);
void validateSave(const Slot &s,const QByteArray &raw,const QByteArray &summary);
Obj listSaves(const Context &c,const Str &name);
Str backup(const Context &c,const QList<Slot> &items,const Str &name,const Str &reason);
Str cloneSlot(const Context &c,const Slot &s,const Str &name);
Obj manageBackups(Context &c,const Str &op,const Obj &data);
}
