#pragma once
#include <QObject>
#include <QProcess>
#include <QVariantMap>
#include <QUrl>
class Preview;

class Bridge final : public QObject {
    Q_OBJECT
    Q_PROPERTY(bool live READ live CONSTANT)
    Q_PROPERTY(bool readOnly READ readOnly CONSTANT)
    Q_PROPERTY(bool busy READ busy NOTIFY stateChanged)
    Q_PROPERTY(bool loaded READ loaded NOTIFY stateChanged)
    Q_PROPERTY(QString status READ status NOTIFY progress)
    Q_PROPERTY(QString operation READ operation NOTIFY stateChanged)
    Q_PROPERTY(QVariantMap info READ info NOTIFY infoChanged)
    Q_PROPERTY(bool autoStart READ autoStart NOTIFY infoChanged)
public:
    explicit Bridge(Preview *session, bool live = false, bool readOnly = false, QString home = {}, QString engineRoot = {});
    ~Bridge() override;
    bool live() const { return m_live; }
    bool readOnly() const { return m_readOnly; }
    bool busy() const { return !m_op.isEmpty(); }
    bool loaded() const { return m_loaded; }
    QString status() const { return m_status; }
    QString operation() const { return m_op; }
    QVariantMap info() const { return m_info; }
    bool autoStart() const;
    Q_INVOKABLE bool run(const QString &op, QVariantMap params);
    Q_INVOKABLE void cancel();
    Q_INVOKABLE bool preference(const QString &name, bool fallback) const;
    Q_INVOKABLE bool hardwareAcceleration() const { return preference(QStringLiteral("hardwareAcceleration"), true); }
    Q_INVOKABLE void setPreference(const QString &name, bool value);
    Q_INVOKABLE void applyWindowTheme(QObject *window, bool dark) const;
    Q_INVOKABLE bool openGuide();
    Q_INVOKABLE bool openFolder(const QString &path);
    Q_INVOKABLE bool openHome(const QUrl &url);
    Q_INVOKABLE QString localPath(const QUrl &url) const;
    Q_INVOKABLE bool setAutoStart(bool enable);
signals:
    void stateChanged();
    void progress();
    void infoChanged();
    void completed(QString op, QVariantMap result);
    void failed(QString op, QString error);
private:
    void readOutput();
    void fail(const QString &message);
    void start();
    QString startupCommand() const;

    Preview *m_session;
    bool m_live, m_readOnly, m_loaded = false;
    QString m_home, m_engineRoot, m_op, m_status, m_queueKey, m_poll;
    QVariantMap m_info;
    QProcess m_process;
};
