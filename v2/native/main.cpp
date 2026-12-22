#include "core.h"
#include <qt_windows.h>
#include <io.h>
#include <fcntl.h>
#include <iostream>
#include <thread>
#include <condition_variable>
#include <mutex>
#include <deque>
#include <QNetworkProxyFactory>
namespace farm {
int cli(Context &,Keys);
static Str redact(Str s){
    static const QRegularExpression link(R"((?:nxm|https?)://\S+)",QRegularExpression::CaseInsensitiveOption);
    return s.replace(link,"[链接]").left(1800);
}
static void reply(const Obj &data){
    static std::mutex writer;
    std::lock_guard guard(writer);
    auto json=QJsonDocument(data).toJson(QJsonDocument::Compact);
    std::cout.write(json.constData(),json.size())<<'\n'<<std::flush;
}
static int worker(bool readonly){
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
    Context c;c.readonly=readonly;
    c.log=[](const Str &msg){reply({{"progress",redact(msg)}});};
    std::mutex lock;
    std::condition_variable signal;
    std::shared_ptr<std::atomic_bool> stop;
    std::deque<std::pair<Obj,std::shared_ptr<std::atomic_bool>>> queue;
    bool done=false;
    std::thread input([&]{
        std::string raw;
        while(std::getline(std::cin,raw)){
            auto item=QJsonDocument::fromJson(QByteArray::fromStdString(raw)).object();
            if(item["op"]=="cancel"){if(stop)*stop=true;continue;}
            stop=std::make_shared<std::atomic_bool>(false);
            std::lock_guard guard(lock);
            queue.emplace_back(item,stop);signal.notify_one();
        }
        std::lock_guard guard(lock);done=true;signal.notify_one();
    });
    for(;;){
        std::unique_lock guard(lock);
        signal.wait(guard,[&]{return !queue.empty()||done;});
        if(queue.empty())break;
        auto [item,flag]=queue.front();queue.pop_front();guard.unlock();
        c.stop=flag;
        try{
            auto result=dispatch(c,text(item,"op"),item["data"].toObject());
            reply({{"ok",true},{"result",result}});
        }catch(const Str &msg){reply({{"ok",false},{"error",redact(msg)}});}
         catch(...){reply({{"ok",false},{"error","原生引擎无法完成操作。请核对配置及仓库。"}});}
    }
    input.join();
    return 0;
}
}
int main(int argc,char **argv){
    QCoreApplication app(argc,argv);
    app.setApplicationName("sdv");
    app.setApplicationVersion(FARMMODS_VERSION);
    SetConsoleOutputCP(CP_UTF8);
    QNetworkProxyFactory::setUseSystemConfiguration(false);
    auto args=app.arguments().mid(1);
    const auto shutdown=qScopeGuard([]{farm::shutdownUpdates();});
    try{
        if(args.value(0)=="--worker")return farm::worker(args.contains("--read-only"));
        farm::Context c;
        c.log=[](const QString &s){std::cerr<<s.toUtf8().constData()<<std::endl;};
        return farm::cli(c,args);
    }catch(const QString &error){std::cerr<<farm::redact(error).toUtf8().constData()<<std::endl;return 1;}
     catch(...){std::cerr<<"FarmMods operation failed."<<std::endl;return 2;}
}
