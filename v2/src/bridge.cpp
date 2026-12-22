#include "bridge.h"
#include "preview.h"

#include <QCoreApplication>
#include <QDesktopServices>
#include <QDir>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSettings>
#include <QWindow>
#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <dwmapi.h>
#endif

namespace {
const auto runKey = QStringLiteral("HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run");
bool installed() {
    return QFileInfo(QCoreApplication::applicationDirPath()+"/farmmods.install").isFile();
}
QString startupName() { return installed() ? "FarmMods" : "FarmMods2"; }
}

Bridge::Bridge(Preview *session, bool live, bool readOnly, QString home, QString engineRoot)
    : m_session(session), m_live(live), m_readOnly(readOnly)
{
    m_engineRoot = engineRoot.isEmpty() ? QCoreApplication::applicationDirPath() : engineRoot;
    if (engineRoot.isEmpty() && installed()) m_engineRoot += "/bin";
    if (home.isEmpty()) home = qEnvironmentVariable("SDV_HOME");
    if (home.isEmpty() && QFileInfo(m_engineRoot+"/farmmods.portable").isFile())
        home = m_engineRoot+"/local";
    if (home.isEmpty()) {
        const auto appData = qEnvironmentVariable("LOCALAPPDATA", QDir::homePath() + "/AppData/Local");
        home = appData + "/FarmMods";
    }
    m_home = QDir::toNativeSeparators(QDir(home).absolutePath());
    m_info.insert("home", m_home);
    connect(&m_process, &QProcess::readyReadStandardOutput, this, &Bridge::readOutput);
    connect(&m_process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart)
            fail("无法启动本地引擎，请检查 sdv.exe 和 data 目录是否完整。安装版请查看 bin 目录。");
    });
    connect(&m_process, &QProcess::finished, this, [this] {
        m_loaded = false;
        fail("本地引擎已退出。请重新加载仓库，核对操作结果后再继续。");
    });
}

Bridge::~Bridge()
{
    m_process.disconnect(this);
    if (m_process.state() != QProcess::NotRunning) {
        m_process.closeWriteChannel();
        m_process.waitForFinished(2500);
    }
}

void Bridge::start()
{
    auto env = QProcessEnvironment::systemEnvironment();
    env.insert("SDV_HOME", m_home);
    env.remove("LIVE_S3");
    m_process.setProcessEnvironment(env);
    const auto &root = m_engineRoot;
    m_process.setWorkingDirectory(root);
    m_process.setStandardErrorFile(QProcess::nullDevice());
#ifdef Q_OS_WIN
    m_process.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments *args) {
        args->flags |= CREATE_NO_WINDOW;
    });
#endif
    QStringList args{"--worker"};
    if (m_readOnly) args.append("--read-only");
    m_process.start(root + "/sdv.exe", args);
}

bool Bridge::run(const QString &op, QVariantMap params)
{
    if (!m_live || op.isEmpty() || (!m_loaded && op != "snapshot"))
        return false;
    if (busy()) {
        // The worker executes requests in order. A short automatic status poll
        // must never swallow a click on Preview, Apply or a profile switch.
        if (!m_poll.isEmpty() || (m_op != "mods.status" && m_op != "mods.check")
            || op.startsWith("mods.")) return false;
        m_poll = m_op;
    }
    if (op == "use")
        params.insert("targetRevision", m_session->revisionOf(params.value("target").toString()));
    if (!params.contains("name")) params.insert("name", m_session->profileName());
    if (!params.contains("expected")) params.insert("expected", m_session->revision());
    m_op = op;
    m_status = op == "snapshot" ? "正在读取配置与仓库…" : "正在处理，请稍候…";
    emit stateChanged();
    emit progress();
    if (m_process.state() == QProcess::NotRunning) start();
    if (!busy()) return false;
    const QJsonObject request{{"op", op}, {"data", QJsonObject::fromVariantMap(params)}};
    if (m_process.write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n') < 0) {
        fail("无法连接本地引擎，请重新加载。");
        return false;
    }
    return true;
}

void Bridge::cancel()
{
    if (m_op == "repo.sync") {
        m_process.write("{\"op\":\"cancel\"}\n");
        m_status = "正在停止同步…";
        emit progress();
    }
}

void Bridge::fail(const QString &message)
{
    const auto op = m_op;
    m_poll.clear();
    if (op == "snapshot") m_loaded = false;
    m_op.clear();
    m_status = message;
    emit progress();
    emit stateChanged();
    emit failed(op, message);
}

void Bridge::readOutput()
{
    while (m_process.canReadLine()) {
        const auto reply = QJsonDocument::fromJson(m_process.readLine()).object();
        if (reply.contains("progress")) {
            m_status = reply.value("progress").toString();
            emit progress();
            continue;
        }
        if (!m_poll.isEmpty()) {
            const auto poll = m_poll;
            m_poll.clear();
            if (reply.value("ok").toBool())
                emit completed(poll, reply.value("result").toObject().toVariantMap());
            else
                emit failed(poll, reply.value("error").toString());
            continue;
        }
        if (!reply.value("ok").toBool()) {
            fail(reply.value("error").toString("本地引擎响应无效。"));
            continue;
        }
        const auto op = m_op;
        auto data = reply.value("result").toObject().toVariantMap();
        if (op == "snapshot") {
            m_session->sync(data);
            for (const auto key : {"catalog","presets","profiles","hidden","conflicts"})
                data.remove(key);
            m_info = data;
            m_loaded = true;
            if (!m_queueKey.isEmpty() && !m_session->selected().contains(m_queueKey))
                m_session->toggle(m_queueKey);
            m_queueKey.clear();
            emit infoChanged();
        } else if (op == "use") {
            m_session->switchTo(int(m_session->profiles().indexOf(data.value("target").toString())));
        }
        m_op.clear();
        m_status.clear();
        if (data.value("refresh").toBool()) {
            m_queueKey = data.value("queueKey").toString();
            run("snapshot", {});
        } else {
            emit stateChanged();
            emit progress();
        }
        emit completed(op, data);
    }
}

QString Bridge::localPath(const QUrl &url) const
{
    return QDir::toNativeSeparators(url.toLocalFile());
}

bool Bridge::preference(const QString &name, bool fallback) const
{
    if (!m_live) return fallback;
    return QSettings(m_home + "/qt-ui.ini", QSettings::IniFormat).value(name, fallback).toBool();
}

void Bridge::setPreference(const QString &name, bool value)
{
    if (m_live && !m_readOnly)
        QSettings(m_home + "/qt-ui.ini", QSettings::IniFormat).setValue(name, value);
}

void Bridge::applyWindowTheme(QObject *object, bool dark) const
{
#ifdef Q_OS_WIN
    if (auto *window = qobject_cast<QWindow *>(object)) {
        const BOOL active = dark;
        DwmSetWindowAttribute(reinterpret_cast<HWND>(window->winId()), DWMWA_USE_IMMERSIVE_DARK_MODE,
                              &active, sizeof(active));
    }
#else
    Q_UNUSED(object)
    Q_UNUSED(dark)
#endif
}

bool Bridge::openGuide()
{
    const auto path = QCoreApplication::applicationDirPath() + "/index.html";
    return QFileInfo(path).isFile() && QDesktopServices::openUrl(QUrl::fromLocalFile(path));
}

bool Bridge::openFolder(const QString &path)
{
    return QDir::isAbsolutePath(path) && QFileInfo(path).isDir()
        && QDesktopServices::openUrl(QUrl::fromLocalFile(path));
}

bool Bridge::openHome(const QUrl &url)
{
    if (!m_live || !url.isLocalFile()) return false;
    const QDir dir(url.toLocalFile());
    if (!dir.exists("repository.json") && !dir.exists("selection.json") && !dir.exists("profiles"))
        return false;
    QStringList args{"--home", dir.absolutePath()};
    if (m_readOnly) args.append("--read-only");
    return QProcess::startDetached(QCoreApplication::applicationFilePath(), args);
}

QString Bridge::startupCommand() const
{
    if (installed() && QDir::cleanPath(QDir::fromNativeSeparators(m_home)).compare(
            QDir::cleanPath(QDir::fromNativeSeparators(qEnvironmentVariable("LOCALAPPDATA"))+"/FarmMods"),Qt::CaseInsensitive)==0)
        return "\"" + QDir::toNativeSeparators(QCoreApplication::applicationFilePath()) + "\"";
    return "\"" + QDir::toNativeSeparators(QCoreApplication::applicationFilePath())
           + "\" --home \"" + m_home + "\"";
}

bool Bridge::autoStart() const
{
    if (!m_live) return false;
    QSettings settings(runKey, QSettings::NativeFormat);
    return settings.value(startupName()).toString() == startupCommand();
}

bool Bridge::setAutoStart(bool enable)
{
    if (m_readOnly || !m_live) return false;
    QSettings settings(runKey, QSettings::NativeFormat);
    if (settings.contains(startupName()) && !autoStart()) return false;
    if (enable) settings.setValue(startupName(), startupCommand());
    else settings.remove(startupName());
    settings.sync();
    emit infoChanged();
    return settings.status() == QSettings::NoError && autoStart() == enable;
}
