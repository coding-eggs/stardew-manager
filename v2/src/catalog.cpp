#include "catalog.h"

#include <QFile>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSet>
#include <QStringList>

namespace farm {
namespace {

QByteArray readResource(const QString &name)
{
    QFile file(":/data/" + name);
    if (!file.open(QIODevice::ReadOnly)) {
        qWarning("Missing bundled catalog resource: %s", qPrintable(name));
        return {};
    }
    return file.readAll();
}

QString sizeLabel(qint64 bytes)
{
    if (bytes < 1000)
        return QString::number(bytes) + " B";
    if (bytes < 1000000)
        return QString::number(bytes / 1000.0, 'f', 1) + " KB";
    return QString::number(bytes / 1000000.0, 'f', 2) + " MB";
}

// Same manual-only translations as manager.NO_AUTO in the Windows client.
const QSet<int> manualTranslations{21735, 18263, 29832, 30159, 38359, 47938};

struct Catalog {
    QStringList order;
    QHash<QString, QStringList> guide;
    QHash<QString, QJsonObject> packages;
    QHash<int, QJsonObject> translations;
    QSet<QString> hidden;
    QHash<QString, QString> categories;
    QHash<QString, QString> parents;
    QJsonObject groups;
    QJsonObject extra;

    void read()
    {
        const auto lines = QString::fromUtf8(readResource("guide.txt")).split('\n', Qt::SkipEmptyParts);
        for (const auto &line : lines) {
            auto parts = line.trimmed().split('|');
            if (parts.size() != 5)
                continue;
            const auto key = parts.takeFirst();
            order.append(key);
            guide.insert(key, parts);
        }

        const auto rows = QJsonDocument::fromJson(readResource("catalog.json")).array();
        for (const auto &row : rows) {
            const auto item = row.toObject();
            const auto group = item["group"].toString();
            if (group == "zh-CN") {
                translations.insert(item["fileId"].toInt(), item);
                continue;
            }
            // An optional file can share its Nexus ID with its parent.
            const auto key = group == "optional" ? "f" + QString::number(item["fileId"].toInt())
                                                  : QString::number(item["modId"].toInt());
            packages.insert(key, item);
            if (group == "dependency" || group == "loader")
                hidden.insert(key);
            if (group == "expansion" || group == "optional")
                categories.insert(key, "大型扩展");
            else if (group == "visual")
                categories.insert(key, "外观美化");
            else
                categories.insert(key, "实用功能");
        }

        const auto rules = QJsonDocument::fromJson(readResource("relationships.json")).object();
        for (const auto &key : rules["hidden"].toArray())
            hidden.insert(key.toString());
        const auto overrides = rules["categories"].toObject();
        for (auto it = overrides.begin(); it != overrides.end(); ++it)
            for (const auto &key : it.value().toArray())
                categories.insert(key.toString(), it.key());

        extra = rules["extra"].toObject();
        groups = rules["groups"].toObject();
        for (auto it = groups.constBegin(); it != groups.constEnd(); ++it)
            for (const auto &group : it.value().toArray())
                for (const auto &child : group.toObject()["items"].toArray())
                    parents.insert(child.toString(), it.key());
    }

    QString translationLabel(const QJsonObject &item) const
    {
        const auto status = item["zhStatus"].toString();
        const auto files = item["translationFileIds"].toArray();
        if (status.contains("embedded"))
            return files.isEmpty() ? "内置中文" : "内置＋独立";
        if (files.isEmpty())
            return status == "no-player-text-found" ? "未见文本" : "未检测到";
        for (const auto &id : files)
            if (!manualTranslations.contains(translations.value(id.toInt())["modId"].toInt()))
                return "独立汉化";
        return "手动汉化";
    }

    // Show the technical dependencies of the default Chinese selection, including
    // those contributed by parent mods, indirect frameworks and translations.
    void collectDependencies(const QString &key, QSet<QString> &seen, QStringList &names) const
    {
        if (seen.contains(key) || !packages.contains(key))
            return;
        seen.insert(key);
        const auto item = packages.value(key);
        for (const auto &id : item["requiresModIds"].toArray())
            collectDependencies(QString::number(id.toInt()), seen, names);
        if (parents.contains(key))
            collectDependencies(parents.value(key), seen, names);
        for (const auto &id : extra[key].toArray())
            collectDependencies(id.toString(), seen, names);

        const auto preferred = item["preferredTranslationFileId"];
        const auto files = preferred.isDouble() ? QJsonArray{preferred} : item["translationFileIds"].toArray();
        for (const auto &id : files) {
            const auto patch = translations.value(id.toInt());
            if (manualTranslations.contains(patch["modId"].toInt()))
                continue;
            for (const auto &dep : patch["requiresModIds"].toArray())
                if (dep.toInt() != patch["target"].toInt())
                    collectDependencies(QString::number(dep.toInt()), seen, names);
        }
        if (hidden.contains(key))
            names.append(guide.value(key).value(0, key));
    }

    QVariantMap entry(const QString &key, const QJsonObject &section = {}) const
    {
        const auto item = packages.value(key);
        const auto info = guide.value(key);
        const auto names = info.value(1).split(" · ");
        QStringList dependencies{"SMAPI"};
        QSet<QString> seen{"2400"};
        collectDependencies(key, seen, dependencies);

        QVariantList children;
        for (const auto &value : groups[key].toArray()) {
            const auto group = value.toObject();
            for (const auto &child : group["items"].toArray())
                children.append(entry(child.toString(), group));
        }

        return {
            {"key", key},
            {"id", QString::number(item["modId"].toInt())},
            {"name", info.value(0)},
            {"original", names.value(0, item["name"].toString())},
            {"aliases", names.mid(1).join(' ')},
            {"version", item["version"].toString()},
            {"category", categories.value(key)},
            {"description", info.value(2)},
            {"usage", info.value(3)},
            {"translation", translationLabel(item)},
            {"size", sizeLabel(item["bytes"].toInteger())},
            {"dependencies", dependencies},
            {"parentKey", parents.value(key)},
            {"groupTitle", section["title"].toString()},
            {"single", section["single"].toBool()},
            {"manual", key == "20236"},
            {"children", children}
        };
    }
};

} // namespace

QVariantList loadCatalog()
{
    Catalog catalog;
    catalog.read();
    QVariantList result;
    for (const auto &key : catalog.order) {
        if (catalog.packages.contains(key) && !catalog.hidden.contains(key) && !catalog.parents.contains(key))
            result.append(catalog.entry(key));
    }
    return result;
}

} // namespace farm
