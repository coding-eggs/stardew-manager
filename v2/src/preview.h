#pragma once

#include <QHash>
#include <QObject>
#include <QStringList>
#include <QVariantList>

// The same in-memory drafts power the live UI and the isolated demo. Only
// the bridge may commit them, after the engine has checked the revision.
class Preview : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QVariantList catalog READ catalog NOTIFY catalogChanged)
    Q_PROPERTY(QVariantList presets READ presets NOTIFY catalogChanged)
    Q_PROPERTY(QStringList profiles READ profiles NOTIFY changed)
    Q_PROPERTY(int current READ current NOTIFY changed)
    Q_PROPERTY(QString profileName READ profileName NOTIFY changed)
    Q_PROPERTY(QStringList selected READ selected NOTIFY changed)
    Q_PROPERTY(QStringList added READ added NOTIFY changed)
    Q_PROPERTY(QStringList removed READ removed NOTIFY changed)
    Q_PROPERTY(QStringList conflicts READ conflicts NOTIFY changed)
    Q_PROPERTY(bool chinese READ chinese WRITE setChinese NOTIFY changed)
    Q_PROPERTY(bool chineseChanged READ chineseChanged NOTIFY changed)
    Q_PROPERTY(QString revision READ revision NOTIFY changed)
    Q_PROPERTY(QVariantMap savedInfo READ savedInfo NOTIFY changed)
    Q_PROPERTY(bool pending READ pending NOTIFY changed)
    Q_PROPERTY(bool dirty READ dirty NOTIFY changed)

public:
    explicit Preview(QObject *parent = nullptr, bool demo = true);
    void sync(const QVariantMap &info);
    QString revision() const { return savedInfo().value("revision").toString(); }
    QVariantMap savedInfo() const { return active().info; }
    bool pending() const;
    QString revisionOf(const QString &name) const;

    QVariantList catalog() const { return m_catalog; }
    QVariantList presets() const { return m_presets; }
    QStringList profiles() const;
    int current() const { return m_current; }
    QString profileName() const { return active().name; }
    QStringList selected() const { return active().draft; }
    QStringList added() const;
    QStringList removed() const;
    QStringList conflicts() const;
    bool chinese() const { return active().chinese; }
    void setChinese(bool enabled);
    bool chineseChanged() const { return active().chinese != active().savedChinese; }
    bool dirty() const;

    Q_INVOKABLE void switchTo(int index);
    Q_INVOKABLE void toggle(QString key);
    Q_INVOKABLE QVariantMap childProgress(const QVariantList &children, const QStringList &selected,
                                          const QStringList &savedRoots) const;
    Q_INVOKABLE void selectChildren(const QString &parentKey);
    Q_INVOKABLE QVariantMap entry(QString key) const;
    Q_INVOKABLE QVariantMap presetEntry(const QString &key) const;
    Q_INVOKABLE void revert();
    Q_INVOKABLE void apply();
    Q_INVOKABLE QString create(QString name, int presetIndex);

signals:
    void changed();
    void catalogChanged();

private:
    struct Profile {
        QString name;
        QStringList saved;
        QStringList draft;
        bool savedChinese = true;
        bool chinese = true;
        QVariantMap info;
    };

    Profile &active() { return m_profiles.isEmpty() ? m_blank : m_profiles[m_current]; }
    const Profile &active() const { return m_profiles.isEmpty() ? m_blank : m_profiles.at(m_current); }

    QVariantList m_catalog;
    QVariantList m_presets;
    QHash<QString, QVariantMap> m_entries;
    QList<QStringList> m_exclusions;
    QList<Profile> m_profiles;
    Profile m_blank;
    int m_current = 0;
};
