#include "deploy.h"

namespace farm {
namespace {
void checkBases(const Context &c, const Obj &saved)
{
    const auto pins = saved.value("overrides").toObject();
    for (const auto &key : saved.value("packages").toObject().keys()) {
        const auto entry = c.entries.value(key).toObject();
        if (!entry.value("custom").toBool()) continue;
        auto baseHash = saved["customCatalog"][key]["sha256"].toString();
        if (baseHash.isEmpty() && !pins.contains(key))
            baseHash = saved["hashes"][key].toString();
        if (!baseHash.isEmpty() && baseHash != text(entry, "sha256"))
            fail("当前仓库中的同编号模组原包不同，请切回原仓库。" + key);
    }
}

Obj keyedValues(const Arr &entries, const Str &field)
{
    Obj result;
    for (const auto &value : entries) result.insert(token(value.toObject()), value[field]);
    return result;
}

void checkRestore(const Obj &data, const Plan &p)
{
    if (data.value("roots") != array(p.roots) || data.value("chinese") != p.chinese
        || !data.value("translations").isArray()
        || data.value("hashes") != keyedValues(p.files(), "sha256")
        || data.value("packages") != keyedValues(p.packages, "version"))
        fail("历史清单的哈希或前置规则已变化，无法按原版本重建。");
}

// Retire only a known, recoverable release. Never remove the manifest, the
// current payload, or any sibling of the managed Mods directory.
void prune(Context &c, const Str &name, const Str &rev)
{
    const auto releases = QFileInfo(releasePath(c, name, rev)).absoluteDir();
    for (const auto &item : releases.entryInfoList(QDir::Dirs | QDir::NoDotAndDotDot | QDir::NoSymLinks)) {
        const auto old = item.fileName();
        if (old.compare(rev, Qt::CaseInsensitive) == 0 || old.startsWith('.')) continue;
        try {
            const auto path = releasePath(c, name, old);
            if (path != item.absoluteFilePath()) continue;
            const auto retired = safeJoin(path, "Mods");
            if (!QFileInfo::exists(retired)) continue;
            const auto data = read(safeJoin(path, "profile.json"));
            checkBases(c, data);
            checkRestore(data, plan(c, strings(data["roots"]), data["chinese"].toBool(), {},
                                    data["overrides"].toObject(), true));
            staging::inventoryOf(retired);
            const auto activeRoot = releasePath(c, name, rev);
            if (text(state(c, name), "current") != rev
                || !QFileInfo(safeJoin(activeRoot, "profile.json")).isFile()
                || !QFileInfo(safeJoin(activeRoot, "Mods")).isDir())
                return;
            if (!QDir(retired).removeRecursively()) c.log("部分历史文件被占用，已保留 " + old);
        } catch (const Str &reason) {
            c.log("跳过历史目录 " + old + "，" + reason);
        }
    }
}

Obj archivePins(const Obj &pins, const Obj &prepared)
{
    Obj result = pins;
    for (const auto &key : prepared.keys()) {
        if (!pins.contains(key)) continue;
        auto pin = pins.value(key).toObject();
        pin.remove("asset");
        if (text(pin, "updateSource") != "S3") {
            pin["key"] = blobKey(pin);
            pin["updateSource"] = "S3";
        }
        result[key] = pin;
    }
    return result;
}

void checkRepository(const Context &c)
{
    if (c.readonly) fail("只读模式不能修改配置。");
    if (c.storage != loadStorage(c)) fail("仓库已切换，请刷新后重试。");
    if (c.stop && c.stop->load()) fail("本次安装已取消。");
}

// The player may switch Steam accounts while a long update is being
// published. The backup must still belong to the account being switched.
Str saveAccountMarker(const Context &c)
{
    if (c.saves.isEmpty()) return {};
    const auto file = safeJoin(c.saves, "steam_autocloud.vdf");
    if (!QFileInfo::exists(file)) return {};
    if (QFileInfo(file).size() > 65536) fail("Steam 存档账号标记异常。");
    return digest(file);
}
} // namespace

Obj deploy(Context &c, const Str &name, const Plan &p, const Str &expected, const Str &action,
           const Str &clone, const QSet<Str> &force, const Obj &prepared,
           const std::function<void()> &publish)
{
    checkRepository(c);
    const bool existing = !expected.isEmpty();
    const bool rollback = action == "rollback";
    if ((existing && !clone.isEmpty()) || (rollback && !existing))
        fail("无效的配置操作。");

    const auto profile = profilePath(c, name);
    const auto pointer = safeJoin(profile, "state.json");
    const auto before = existing ? state(c, name) : Obj{};
    const auto account = existing ? saveAccountMarker(c) : Str{};
    const auto source = clone.isEmpty() ? name : clone;
    const auto baseline = clone.isEmpty() ? expected : text(state(c, clone), "current");
    auto guardState = [&] {
        if (existing && account != saveAccountMarker(c)) fail("Steam 存档账号已切换，请刷新后重试。");
        if ((existing && state(c, name) != before)
            || (!existing && QFileInfo::exists(pointer))
            || (!baseline.isEmpty() && text(state(c, source), "current") != baseline))
            fail("配置已经变化，请刷新后重试。");
    };
    guardState();
    if (!baseline.isEmpty()) checkIdle(c);
    Obj saved;
    Str live;
    if (!baseline.isEmpty()) {
        const auto old = releasePath(c, source, baseline);
        saved = read(safeJoin(old, "profile.json"));
        checkBases(c, saved);
        live = safeJoin(old, "Mods");
    }

    // A previous manifest-only release can be rehydrated in place. For a
    // legacy payload use a new directory, so failure never destroys a backup.
    Obj target;
    const auto previous = text(before, "previous");
    bool reuse = false;
    if (rollback) {
        if (previous.isEmpty() || previous == expected) fail("此配置没有可用的上一版。");
        const auto old = releasePath(c, name, previous);
        target = read(safeJoin(old, "profile.json"));
        checkBases(c, target);
        checkRestore(target, p);
        reuse = !QFileInfo::exists(safeJoin(old, "Mods"));
    }
    const auto releases = safeJoin(profile, "releases");
    if (!QDir().mkpath(releases)) fail("无法创建配置目录 " + releases);
    staging::ensureFolder(releases);
    const auto rev = reuse ? previous : staging::id().left(12);
    const auto dest = releasePath(c, name, rev);
    const auto mods = safeJoin(dest, "Mods");
    const auto created = reuse ? mods : dest;
    if (!QDir().mkdir(created)) fail("无法创建临时版本目录 " + created);
    auto discard = qScopeGuard([&] {
        const QFileInfo dir(created);
        if (dir.isDir() && !dir.isSymLink() && !dir.isJunction()
            && dir.canonicalFilePath().compare(created, Qt::CaseInsensitive) == 0)
            QDir(created).removeRecursively();
    });
    if (!reuse && !QDir().mkdir(mods)) fail("无法创建模组目录。");
    QTemporaryDir tmp(releases + "/.patch-XXXXXX");
    if (!tmp.isValid()) fail("无法创建临时工作目录。");

    auto warnings = p.warnings;
    staging::Delta delta(c, p, saved, live, mods, !clone.isEmpty(), rollback);
    const auto applied = delta.stage(force, prepared, tmp.path(), warnings);
    delta.restoreConfigs(action == "reinstall");
    staging::installSaveLink(c, mods);
    const auto detected = components(mods);
    staging::checkDependencies(detected);
    staging::requireComponents(p.packages, detected);

    Obj custom;
    for (const auto &item : p.packages) {
        const auto key = token(item.toObject());
        if (item.toObject().value("custom").toBool()) custom[key] = customEntry(c.entries.value(key).toObject());
    }
    if (action == "version" || action == "reinstall" || !p.overrides.isEmpty()
        || !prepared.isEmpty() || !custom.isEmpty()) {
        runtimeCheck(c, detected);
        if (applied.size() != p.patches.size()) fail("无法完整应用汉化，已保留原配置。");
    }
    if (rollback && target.value("translations").toArray() != applied)
        fail("无法恢复上一版的汉化组合，当前配置未切换。");

    const auto versions = keyedValues(p.packages, "version");
    Obj data{{"roots", array(p.roots)}, {"chinese", p.chinese}, {"components", array(detected.keys())},
             {"translations", applied}, {"packages", versions}, {"warnings", array(warnings)},
             {"hashes", keyedValues(p.files(), "sha256")}};
    if (!p.overrides.isEmpty()) data.insert("overrides", archivePins(p.overrides, prepared));
    if (!custom.isEmpty()) data.insert("customCatalog", custom);
    if (!reuse) write(safeJoin(dest, "profile.json"), data);

    checkRepository(c);
    guardState();
    if (existing) {
        delta.checkRecovery();
        checkIdle(c);
        const auto notes = saveWarnings(c, name, versions.keys());
        if (!notes.isEmpty() && (action == "version" || action == "update"))
            fail("存在未解决的存档兼容问题。\n" + notes.join('\n'));
        for (const auto &note : notes) c.log("存档提醒  " + note);
        beforeChange(c, name, rollback ? "rollback" : "apply");
        delta.carrySidecars(safeJoin(c.home, "backups/" + name + "/mod-data"));
    }
    checkRepository(c);
    guardState();
    if (publish) publish();

    // This is the only operation that makes the new tree live. Failures up
    // to this point leave state.json and the former release untouched.
    try {
        checkRepository(c);
        guardState();
        if (!baseline.isEmpty()) checkIdle(c);
        write(pointer, {{"current", rev}, {"previous", existing ? QJsonValue(expected) : QJsonValue::Null}});
    } catch (const Str &reason) {
        if (publish) fail("仓库已同步，但配置切换失败，请重新应用。" + reason);
        throw;
    }
    discard.dismiss();
    if (existing) {
        try { prune(c, name, rev); }
        catch (const Str &reason) { c.log("历史目录暂未清理。" + reason); }
    }
    const auto message = (rollback ? Str("已回滚。") : Str("已应用更改。")) + delta.report() + "。";
    c.log(message);
    return {{"refresh", true}, {"message", message}, {"revision", rev},
            {"warnings", array(warnings.mid(p.warnings.size()))}};
}
} // namespace farm
