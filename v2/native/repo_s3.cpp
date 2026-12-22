#include "repo.h"
#include <QtNetwork>
#include <QMessageAuthenticationCode>
#include <QXmlStreamReader>
#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <wincrypt.h>
#endif

namespace farm {
QByteArray protect(const QByteArray &plain, const QByteArray &scope, bool decrypt)
{
#ifdef Q_OS_WIN
    DATA_BLOB in{DWORD(plain.size()), reinterpret_cast<BYTE *>(const_cast<char *>(plain.constData()))};
    DATA_BLOB salt{DWORD(scope.size()), reinterpret_cast<BYTE *>(const_cast<char *>(scope.constData()))};
    DATA_BLOB out{};
    constexpr DWORD flags = CRYPTPROTECT_UI_FORBIDDEN;
    const BOOL ok = decrypt ? CryptUnprotectData(&in,nullptr,&salt,nullptr,nullptr,flags,&out)
                            : CryptProtectData(&in,nullptr,&salt,nullptr,nullptr,flags,&out);
    if (!ok) fail(decrypt ? "Windows 无法解密这组密钥，请重新填写并保存。" : "Windows 无法加密密钥，设置未保存。");
    const QByteArray result(reinterpret_cast<const char *>(out.pbData), out.cbData);
    SecureZeroMemory(out.pbData,out.cbData);
    LocalFree(out.pbData);
    return result;
#else
    Q_UNUSED(plain); Q_UNUSED(scope); Q_UNUSED(decrypt);
    fail("加密保存密钥需要 Windows，也可使用环境变量。");
#endif
}

namespace repository {
void validatePair(const Str &id, const Str &secret)
{
    for (const auto &s : {id, secret}) {
        if (s.isEmpty() || s.size()>4096)
            fail("请同时填写 Access Key 和 Secret Key。");
        for (QChar ch : s)
            if (!ch.isPrint() || ch.isSpace()) fail("密钥包含空白或控制字符。");
    }
}

QPair<QByteArray,QByteArray> credentials(const Obj &s)
{
    Str id, secret;
    if (!text(s,"sealed").isEmpty()) {
        auto cipher = QByteArray::fromBase64(text(s,"sealed").toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
        const auto values = QJsonDocument::fromJson(protect(cipher,entropy(s),true)).array();
        if (values.size()!=2) fail("已保存的 S3 密钥无效，请重新填写。");
        id = values[0].toString();
        secret = values[1].toString();
    } else {
        id = qEnvironmentVariable("SDV_S3_ACCESS_KEY").trimmed();
        secret = qEnvironmentVariable("SDV_S3_SECRET_KEY").trimmed();
        if (id.isEmpty() || secret.isEmpty()) {
            QFile legacy(qEnvironmentVariable("SDV_CREDENTIALS", QDir::homePath()+"/Desktop/Nexus"));
            if (!legacy.open(QIODevice::ReadOnly) || legacy.size()>65536)
                fail("未找到本机密钥，请在仓库中填写 Access Key 和 Secret Key。");
            Keys lines;
            for (const Str &line : Str::fromUtf8(legacy.readAll()).split('\n'))
                if (!line.trimmed().isEmpty()) lines.append(line.trimmed());
            id = lines.value(1).section(':',1).trimmed();
            secret = lines.value(2).section(':',1).trimmed();
        }
    }
    validatePair(id,secret);
    return {id.toUtf8(),secret.toUtf8()};
}

void Response::check(const Str &action) const
{
    if (status>=200 && status<300) return;
    Str detail;
    switch (status) {
    case 0: detail="请检查网络、服务地址和 HTTPS 证书"; break;
    case 401: case 403: detail="请检查密钥、桶权限和本机时间"; break;
    case 404: detail="没有找到指定的桶或文件"; break;
    case 409: case 412: detail="仓库内容已变化，请刷新后重试"; break;
    default: detail="HTTP "+Str::number(status);
    }
    fail("S3 "+action+"失败，"+detail+"。");
}

namespace {
QByteArray hmac(const QByteArray &key, const QByteArray &data)
{
    return QMessageAuthenticationCode::hash(data,key,QCryptographicHash::Sha256);
}

// AWS SigV4. Use path-style URLs for private S3-compatible stores. Only
// service-selected headers are signed. Never follow a redirect with credentials.
QNetworkRequest signedRequest(const Obj &s, const QByteArray &method,
                              const Str &key, const QByteArray &query, QByteArray hash,
                              const QByteArray &condition, const QByteArray &region)
{
    const auto [id,secret] = credentials(s);
    const QUrl endpoint(baseUrl(s));
    const auto host = endpoint.authority(QUrl::FullyEncoded).toLatin1();
    const auto uri = "/" + text(s,"bucket").toUtf8()
        + (key.isEmpty() ? QByteArray{} : "/stardewvalley/" + QUrl::toPercentEncoding(key,"/"));
    const auto url = QUrl::fromEncoded(endpoint.scheme().toLatin1()+"://"+host+uri+
                                        (query.isEmpty()?QByteArray{}:"?"+query), QUrl::StrictMode);
    if (!url.isValid()) fail("S3 地址无效。");
    QNetworkRequest request(url);
    request.setAttribute(QNetworkRequest::RedirectPolicyAttribute,QNetworkRequest::ManualRedirectPolicy);
    request.setAttribute(QNetworkRequest::Http2AllowedAttribute,false);
    request.setAttribute(QNetworkRequest::CookieLoadControlAttribute,QNetworkRequest::Manual);
    request.setAttribute(QNetworkRequest::CookieSaveControlAttribute,QNetworkRequest::Manual);
    request.setRawHeader("Accept-Encoding","identity");

    auto timestamp = QDateTime::currentDateTimeUtc().toString("yyyyMMdd'T'HHmmss'Z'").toLatin1();
    auto date = timestamp.left(8);
    if (hash.isEmpty()) hash=sha({}).toLatin1();
    QMap<QByteArray,QByteArray> headers{{"host",host},{"x-amz-content-sha256",hash},{"x-amz-date",timestamp}};
    if (method=="PUT") {
        if (key.startsWith("archives/")) {
            request.setRawHeader("Content-Type","application/octet-stream");
            headers.insert("x-amz-meta-sha256",hash);
        } else request.setRawHeader("Content-Type","application/json");
        if (!condition.isEmpty()) {
            if (condition.contains('\r') || condition.contains('\n')) fail("无效的仓库版本标记。");
            request.setRawHeader(condition=="*" ? "If-None-Match":"If-Match",condition);
        }
    }
    QByteArray lines;
    const auto names = headers.keys().join(';');
    for (auto it=headers.constBegin();it!=headers.constEnd();++it) {
        request.setRawHeader(it.key(),it.value());
        lines+=it.key()+":"+it.value()+"\n";
    }
    auto canonical=method+"\n"+uri+"\n"+query+"\n"+lines+"\n"+names+"\n"+hash;
    auto scope=date+"/"+region+"/s3/aws4_request";
    auto signing="AWS4-HMAC-SHA256\n"+timestamp+"\n"+scope+"\n"+sha(canonical).toLatin1();
    auto signingKey=hmac(hmac(hmac(hmac("AWS4"+secret,date),region),"s3"),"aws4_request");
    request.setRawHeader("Authorization","AWS4-HMAC-SHA256 Credential="+id+"/"+scope+
                         ", SignedHeaders="+names+", Signature="+hmac(signingKey,signing).toHex());
    return request;
}
}

Response request(const Context &c, const QByteArray &verb, const Str &key, qint64 limit,
                 QIODevice *destination, QIODevice *source, const QByteArray &payloadHash,
                 const QByteArray &condition, const QByteArray &query, bool probe)
{
    if((c.readonly||qEnvironmentVariableIsSet("FARMMODS_READ_ONLY_S3"))&&verb=="PUT")fail("已禁止写入 S3。");
    if(c.offline)fail("离线模式无法访问 S3，请使用本地仓库或取消 --offline。");
    QByteArray region="us-east-1";
    QNetworkAccessManager network;
    network.setProxy(QNetworkProxy::NoProxy);
    network.setTransferTimeout(probe?8000:45000);
    for (int pass=0; pass<2; ++pass) {
        auto req=signedRequest(c.storage,verb,key,query,payloadHash,condition,region);
        if (source) {
            if (!source->seek(0)) fail("无法读取上传文件。");
            req.setHeader(QNetworkRequest::ContentLengthHeader,source->size());
        }
        QNetworkReply *reply = verb=="HEAD"?network.head(req):verb=="PUT"?network.put(req,source):network.get(req);
        reply->setReadBufferSize(1024*1024);
        Response result;
        QEventLoop loop;
        qint64 copied=0;
        Str problem;
        auto drain = [&] {
            if (!problem.isEmpty()) return;
            const bool success=reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt()==200;
            while (reply->bytesAvailable()>0) {
                const auto data=reply->read(512*1024);
                if (data.isEmpty()) break;
                copied+=data.size();
                if (copied>(success?limit:262144)) problem="S3 返回的数据超出大小限制。";
                else if (destination && success) {
                    if (destination->write(data)!=data.size()) problem="无法保存仓库文件。";
                } else result.body+=data;
                if (!problem.isEmpty()) { reply->abort(); return; }
            }
        };
        QObject::connect(reply,&QNetworkReply::readyRead,&loop,drain);
        QObject::connect(reply,&QNetworkReply::finished,&loop,&QEventLoop::quit);
        QTimer timer;
        QObject::connect(&timer,&QTimer::timeout,&loop,[&] {
            if (c.stop && c.stop->load()) { problem="已取消操作。"; reply->abort(); }
        });
        timer.start(200);
        if (!reply->isFinished()) loop.exec();
        timer.stop();
        drain();
        if (!problem.isEmpty()) fail(problem);
        result.status=reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        if (reply->error()!=QNetworkReply::NoError && result.status<400) result.status=0;
        result.etag=reply->rawHeader("ETag");
        result.hash=reply->rawHeader("x-amz-meta-sha256");
        bool valid=false;
        const auto size=reply->rawHeader("Content-Length").toLongLong(&valid);
        if (valid) result.length=size;
        const auto suggested=reply->rawHeader("x-amz-bucket-region");
        const bool retry=(result.status==301 || result.status==400 || result.status==403)
                && pass==0 && suggested!=region &&
                QRegularExpression("^[a-z0-9-]{2,63}$").match(Str::fromLatin1(suggested)).hasMatch();
        delete reply;
        if (!retry) return result;
        region=suggested;
    }
    fail("无法确定 S3 服务区域。");
}

QSet<Str> remoteInventory(const Context &c,const QMap<Str,QPair<Str,qint64>> &candidates)
{
    QSet<Str> found, seen;
    Str cursor;
    do {
        QByteArray query="list-type=2&prefix=stardewvalley%2Farchives%2F";
        if (!cursor.isEmpty()) query="continuation-token="+QUrl::toPercentEncoding(cursor)+"&"+query;
        auto page=request(c,"GET","",IndexLimit,nullptr,nullptr,{},{},query);
        if (page.status==403) {
            // Object read permission need not include ListBucket.
            for (auto it=candidates.cbegin(); it!=candidates.cend(); ++it) {
                auto [k,size]=it.value();
                if (found.contains(k)) continue;
                auto head=request(c,"HEAD",it.key());
                if (head.missing()) continue;
                head.check("查询文件");
                if (head.length==size) found.insert(k);
            }
            return found;
        }
        page.check("读取库存");
        QXmlStreamReader reader(page.body);
        bool truncated=false, valid=false;
        cursor.clear();
        const Str prefix="stardewvalley/";
        while (!reader.atEnd()) {
            reader.readNext();
            if (!reader.isStartElement()) continue;
            if (reader.name()==u"ListBucketResult") valid=true;
            else if (reader.name()==u"IsTruncated") truncated=reader.readElementText()=="true";
            else if (reader.name()==u"NextContinuationToken") cursor=reader.readElementText();
            else if (reader.name()==u"Contents") {
                Str name;
                qint64 length=-1;
                while (reader.readNextStartElement()) {
                    if (reader.name()==u"Key") name=reader.readElementText();
                    else if (reader.name()==u"Size") length=reader.readElementText().toLongLong();
                    else reader.skipCurrentElement();
                }
                if (!name.startsWith(prefix)) continue;
                const auto it=candidates.constFind(name.mid(prefix.size()));
                if (it!=candidates.cend() && it.value().second==length) found.insert(it.value().first);
            }
        }
        if (!valid || reader.hasError() || (truncated && (cursor.isEmpty() || seen.contains(cursor))))
            fail("S3 库存清单无效。");
        if (!truncated) break;
        seen.insert(cursor);
    } while (seen.size()<10000);
    return found;
}
}
}
