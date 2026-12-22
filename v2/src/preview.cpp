#include "preview.h"
#include "catalog.h"

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSet>

namespace {

QVariantList builtInPresets()
{
    QFile data(":/data/presets.json");
    if (!data.open(QIODevice::ReadOnly))
        return {};
    return QJsonDocument::fromJson(data.readAll()).array().toVariantList();
}

QHash<QString, QVariantMap> indexCatalog(const QVariantList &catalog)
{
    QHash<QString, QVariantMap> entries;
    for (const auto &row : catalog) {
        const auto owner = row.toMap();
        entries.insert(owner.value("key").toString(), owner);
        const auto children = owner.value("children").toList();
        for (const auto &child : children) {
            const auto item = child.toMap();
            entries.insert(item.value("key").toString(), item);
        }
    }
    return entries;
}

QStringList difference(const QStringList &left, const QStringList &right)
{
    QStringList result;
    for (const auto &key : left)
        if (!right.contains(key))
            result.append(key);
    return result;
}

bool canAdd(const QVariantMap &item, const QStringList &saved)
{
    return !item.value("manual").toBool()
        && (item.value("available", true).toBool() || saved.contains(item.value("key").toString()));
}

} // namespace

Preview::Preview(QObject *parent, bool demo) : QObject(parent)
{
    if (!demo)
        return;
    m_catalog = farm::loadCatalog();
    m_presets = builtInPresets();
    m_entries = indexCatalog(m_catalog);

    QFile rules(":/data/relationships.json");
    if (rules.open(QIODevice::ReadOnly)) {
        const auto data = QJsonDocument::fromJson(rules.readAll()).object();
        for (const auto &group : data["conflicts"].toArray()) {
            QStringList keys;
            for (const auto &value : group.toArray())
                keys.append(value.toString());
            m_exclusions.append(keys);
        }
    }

    for (int index : {7, 6, 0}) {
        if (index >= m_presets.size()) continue;
        const auto item = m_presets.at(index).toMap();
        const auto roots = item.value("roots").toStringList();
        m_profiles.append(Profile{item.value("name").toString(), roots, roots});
    }
}

void Preview::sync(const QVariantMap &info)
{
    const auto old = m_profiles;
    m_profiles.clear();
    m_exclusions.clear();
    m_catalog = info.value("catalog").toList();
    m_presets = info.value("presets").toList();
    m_entries = indexCatalog(m_catalog);
    const auto hidden = info.value("hidden").toMap();
    for (auto i = hidden.cbegin(); i != hidden.cend(); ++i)
        m_entries.insert(i.key(), {{"key", i.key()}, {"name", i.value()}, {"version", ""}, {"hidden", true}});
    for (const auto &group : info.value("conflicts").toList())
        m_exclusions.append(group.toStringList());
    m_current = 0;
    for (const auto &value : info.value("profiles").toList()) {
        const auto data = value.toMap();
        const auto name = data.value("name").toString();
        const auto roots = data.value("roots").toStringList();
        const bool zh = data.value("chinese").toBool();
        Profile incoming{name, roots, roots, zh, zh, data};
        for (const auto &p : old) {
            if (p.name == name && p.info.value("revision") == data.value("revision")) {
                incoming.draft = p.draft;
                incoming.chinese = p.chinese;
                break;
            }
        }
        if (name == info.value("active").toString())
            m_current = int(m_profiles.size());
        m_profiles.append(incoming);
    }
    emit catalogChanged();
    emit changed();
}

QString Preview::revisionOf(const QString &name) const
{
    for (const auto &p : m_profiles)
        if (p.name == name)
            return p.info.value("revision").toString();
    return {};
}

bool Preview::pending() const
{
    for (const auto &p : m_profiles)
        if (p.savedChinese != p.chinese || p.saved.size() != p.draft.size()
            || !difference(p.draft, p.saved).isEmpty())
            return true;
    return false;
}

QStringList Preview::profiles() const
{
    QStringList names;
    for (const auto &profile : m_profiles)
        names.append(profile.name);
    return names;
}

QStringList Preview::added() const
{
    return difference(active().draft, active().saved);
}

QStringList Preview::removed() const
{
    return difference(active().saved, active().draft);
}

QStringList Preview::conflicts() const
{
    QStringList result;
    for (const auto &group : m_exclusions) {
        QStringList names;
        for (const auto &key : group)
            if (active().draft.contains(key))
                names.append(entry(key).value("name").toString());
        if (names.size() > 1)
            result.append(names.join(" 与 ") + " 不兼容");
    }
    return result;
}

bool Preview::dirty() const
{
    // Removing and reselecting a mod may change order without changing the set.
    return chineseChanged() || active().draft.size() != active().saved.size() || !added().isEmpty();
}

void Preview::setChinese(bool enabled)
{
    if (m_profiles.isEmpty() || chinese() == enabled)
        return;
    active().chinese = enabled;
    emit changed();
}

void Preview::switchTo(int index)
{
    if (index == m_current || index < 0 || index >= m_profiles.size())
        return;
    m_current = index;
    emit changed();
}

QVariantMap Preview::entry(QString key) const
{
    return m_entries.value(key);
}

QVariantMap Preview::presetEntry(const QString &key) const
{
    if (m_entries.contains(key))
        return m_entries.value(key);
    // Keep unavailable mods out of the selectable catalog, but name them in presets.
    static const auto reference = indexCatalog(farm::loadCatalog());
    auto item = reference.value(key);
    item.insert("available", false);
    return item;
}

void Preview::toggle(QString key)
{
    const auto item = entry(key);
    if (m_profiles.isEmpty() || item.isEmpty() || item.value("manual").toBool())
        return;

    auto &draft = active().draft;
    const auto parent = item.value("parentKey").toString();
    // v1 can have a child as its only explicit root. Treat its parent as
    // selected without rewriting the saved roots on startup.
    bool removed = draft.removeOne(key);
    if (parent.isEmpty()) {
        const auto children = item.value("children").toList();
        for (const auto &child : children)
            removed |= draft.removeOne(child.toMap().value("key").toString());
    } else if (removed && !draft.contains(parent)) {
        draft.append(parent);
    }
    if (!removed) {
        if (!canAdd(item, active().saved))
            return;
        if (!parent.isEmpty() && !draft.contains(parent))
            draft.append(parent);
        if (item.value("single").toBool()) {
            const auto siblings = entry(parent).value("children").toList();
            for (const auto &sibling : siblings) {
                const auto other = sibling.toMap();
                if (other.value("groupTitle") == item.value("groupTitle"))
                    draft.removeOne(other.value("key").toString());
            }
        }
        draft.append(key);
    }
    emit changed();
}

// Both pickers use the same plan for the tri-state mark and the click.
// Inspect all current choices first so a later radio option wins over the
// first available entry in catalog order.
QVariantMap Preview::childProgress(const QVariantList &children, const QStringList &selected,
                                   const QStringList &savedRoots) const
{
    QSet<QString> groups;
    QStringList missing, defaults;
    int count = 0;
    for (const auto &value : children) {
        const auto child = value.toMap();
        if (!selected.contains(child.value("key").toString())) continue;
        if (child.value("single").toBool()) {
            const auto title = child.value("groupTitle").toString();
            if (groups.contains(title)) continue;
            groups.insert(title);
        }
        ++count;
    }
    for (const auto &value : children) {
        const auto child = value.toMap();
        const auto key = child.value("key").toString();
        if (selected.contains(key) || !canAdd(child, savedRoots)) continue;
        if (child.value("single").toBool()) {
            const auto title = child.value("groupTitle").toString();
            if (groups.contains(title)) continue;
            groups.insert(title);
            defaults.append(child.value("name", key).toString());
        }
        missing.append(key);
    }
    return {{"count", count}, {"total", count + missing.size()}, {"any", count > 0},
            {"missing", missing}, {"grouped", !groups.isEmpty()}, {"defaults", defaults}};
}

void Preview::selectChildren(const QString &parentKey)
{
    if (m_profiles.isEmpty()) return;
    const auto parent = entry(parentKey);
    const auto children = parent.value("children").toList();
    auto &profile = active();
    const auto additions = childProgress(children, profile.draft, profile.saved).value("missing").toStringList();
    if (additions.isEmpty()) return;
    // A legacy draft can already include the parent implicitly via a child.
    if (!profile.draft.contains(parentKey)) profile.draft.append(parentKey);
    profile.draft.append(additions);
    emit changed();
}

void Preview::revert()
{
    auto &profile = active();
    profile.draft = profile.saved;
    profile.chinese = profile.savedChinese;
    emit changed();
}

void Preview::apply()
{
    if (!conflicts().isEmpty())
        return;
    auto &profile = active();
    profile.saved = profile.draft;
    profile.savedChinese = profile.chinese;
    emit changed();
}

QString Preview::create(QString name, int presetIndex)
{
    name = name.trimmed();
    static const QRegularExpression valid(R"(^[\p{L}\p{N}_][\p{L}\p{N}_ .-]{0,47}$)");
    static const QRegularExpression reserved(
        R"(^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$)", QRegularExpression::CaseInsensitiveOption);
    if (name.isEmpty())
        return "请输入配置名称。";
    if (!valid.match(name).hasMatch() || name.endsWith('.') ||
        reserved.match(name.section('.', 0, 0).trimmed()).hasMatch())
        return "名称请用 1–48 个汉字、字母、数字、空格或短横线，不能包含路径或系统保留名称。";
    if (profiles().contains(name, Qt::CaseInsensitive))
        return "此配置名称已存在，请换一个名称。";
    if (presetIndex < -2 || presetIndex >= m_presets.size())
        return "请选择有效的预设。";

    QStringList roots;
    bool translate = true;
    if (presetIndex == -2) {
        if (!conflicts().isEmpty())
            return "请先解决当前配置中的模组冲突。";
        roots = selected();
        translate = chinese();
    } else if (presetIndex >= 0) {
        roots = m_presets.at(presetIndex).toMap().value("roots").toStringList();
    }
    m_current = static_cast<int>(m_profiles.size());
    m_profiles.append(Profile{name, roots, roots, translate, translate});
    emit changed();
    return {};
}
