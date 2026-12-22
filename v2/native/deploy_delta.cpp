#include "deploy.h"

namespace farm::staging {
namespace {
Str patchKey(const QJsonValue &id)
{
    return "z" + Str::number(id.toInteger());
}

bool setting(const Str &path)
{
    const auto parts = path.toCaseFolded().split('/');
    return parts.last() == "config.json" && !parts.contains("i18n");
}

Str settingDigest(const Str &path)
{
    // Match the v1 canonical JSON fingerprint including its ASCII escapes.
    // Parse failures are still compared as exact bytes.
    if (QFileInfo(path).size() <= 8 * 1024 * 1024) {
        const auto doc = QJsonDocument::fromJson(bytes(path));
        if (!doc.isNull()) {
            const auto canonical = Str::fromUtf8(doc.toJson(QJsonDocument::Compact));
            QByteArray encoded;
            for (const auto &ch : canonical) {
                if (ch.unicode() <= 0x7e) encoded += ch.toLatin1();
                else encoded += "\\u" + QByteArray::number(ch.unicode(), 16).rightJustified(4, '0');
            }
            return "json:" + sha(encoded);
        }
    }
    return digest(path);
}

Obj readIndex(const Str &mods)
{
    if (mods.isEmpty() || !QFileInfo::exists(mods)) return {};
    ensureFolder(mods);
    const auto path = safeJoin(mods, IndexName);
    if (!QFileInfo::exists(path)) return {};
    try {
        const auto data = read(path);
        if (data.value("format").toInt() == 1 && data.value("packages").isObject()
            && data.value("patches").isObject()) return data;
    } catch (const Str &) {
        // A corrupted file manifest cannot safely be treated as an old v1 install.
    }
    return {{"invalid", true}};
}

bool checkOutputs(const Obj &record, const Str &digest, const Str &key, QSet<Str> &remove)
{
    const auto outputs = record.value("outputs").toArray();
    if (text(record, "sha256") != digest || outputs.isEmpty()) return false;
    for (const auto &value : outputs) {
        const auto row = value.toArray();
        if (row.size() != 4 || !row.at(3).isBool()) return false;
        const auto path = row.at(1).toString();
        if (!path.startsWith(key + "/")) return false;
        const auto relative = path.mid(key.size() + 1);
        // Only the original archive can recover a file overwritten by a patch.
        if (row.at(3).toBool() && !remove.contains(relative)) return false;
        remove.insert(relative);
    }
    return true;
}

void cancelPoint(const Context &c)
{
    if (c.stop && c.stop->load()) fail("本次安装已取消。");
}
} // namespace

Delta::Delta(Context &context, const Plan &input, const Obj &old, const Str &previousMods,
             const Str &stagedMods, bool cloning, bool restoring)
    : c(context), p(input), saved(old), live(previousMods), mods(stagedMods),
      clone(cloning), rollback(restoring), index(readIndex(previousMods))
{
    for (const auto &fid : saved.value("translations").toArray()) {
        const auto key = patchKey(fid);
        const auto z = c.entries.value(key).toObject();
        if (text(z, "group") != "zh-CN") {
            index = {{"invalid", true}};
            break;
        }
        oldPatches[patchOwner(c, z)].append(key);
    }
    for (const auto &item : p.patches) {
        const auto z = item.toObject();
        newPatches[patchOwner(c, z)].append(token(z));
    }
    if (!live.isEmpty() && index.isEmpty() && !saved.value("packages").toObject().isEmpty())
        index = legacyIndex();
}

Obj Delta::legacyIndex()
{
    // Older managers stored only archive hashes. Rebuild a per-file baseline
    // exclusively from fingerprints pinned to this bundled catalog.
    Obj known;
    try {
        QTemporaryDir temp;
        if (!temp.isValid()) return {};
        unpack(c, c.assets + "/catalog_files.json.gz", temp.path());
        known = read(temp.filePath("catalog_files.json"));
        if (text(known, "catalog") != digest(c.assets + "/catalog.json")) return {};
    } catch (const Str &) {
        return {};
    }
    Obj originals, translations;
    const auto hashes = saved.value("hashes").toObject();
    for (const auto &k : saved.value("packages").toObject().keys()) {
        auto baseline = known.value("packages").toObject().value(k).toObject();
        if (baseline.isEmpty() || baseline.value("sha256") != hashes.value(k)) continue;
        auto files = baseline.value("files").toObject();
        bool valid = true;
        for (const auto &z : oldPatches.value(k)) {
            const auto patch = known.value("patches").toObject().value(z).toObject();
            if (patch.isEmpty() || patch.value("sha256") != hashes.value(z)) { valid = false; break; }
            translations.insert(z, patch);
            for (const auto &o : patch.value("outputs").toArray()) {
                const auto dest = o.toArray().at(1).toString();
                if (!dest.startsWith(k + "/")) fail("汉化指纹与目标目录不符。");
                files.insert(dest.mid(k.size() + 1), o.toArray().at(2));
            }
        }
        if (valid) {
            baseline.insert("files", files);
            originals.insert(k, baseline);
        }
    }
    return {{"packages", originals}, {"patches", translations}};
}

const Inventory &Delta::previous(const Str &key)
{
    auto it = formerFiles.constFind(key);
    if (it != formerFiles.constEnd()) return it.value();
    return formerFiles.insert(key, inventoryOf(safeJoin(live, key))).value();
}

bool Delta::reuse(const Obj &entry, const QSet<Str> &force)
{
    const auto key = token(entry);
    const auto oldHashes = saved.value("hashes").toObject();
    const auto prior = index.value("packages").toObject().value(key).toObject();
    if (live.isEmpty() || force.contains(key) || prior.isEmpty()
        || oldHashes.value(key) != entry.value("sha256") || prior.value("sha256") != entry.value("sha256")
        || saved.value("packages").toObject().value(key) != entry.value("version")
        || !prior.value("defaults").isObject()) return false;

    const auto &before = previous(key);
    const auto root = live + "/" + key;
    const auto dest = mods + "/" + key;
    auto files = prior.value("files").toObject();
    const auto defaults = prior.value("defaults").toObject();
    if (files.isEmpty() || before.files.isEmpty()) return false;

    const auto old = oldPatches.value(key);
    const auto incoming = newPatches.value(key);
    const auto records = index.value("patches").toObject();
    bool keep = old == incoming.mid(0, old.size());
    if (keep && !old.isEmpty()) {
        for (const auto &item : p.patches) {
            const auto z = item.toObject();
            const auto id = token(z);
            if (old.contains(id) && (oldHashes.value(id) != z.value("sha256") || force.contains(id)))
                keep = false;
        }
    }
    QSet<Str> remove;
    auto detach = [&] {
        keep = false;
        remove.clear();
        for (const auto &id : old)
            if (!checkOutputs(records.value(id).toObject(), text(oldHashes, id), key, remove)) return false;
        return true;
    };
    if (!keep && !detach()) return false;

    try {
        for (auto it = files.constBegin(); it != files.constEnd(); ++it) {
            const auto name = it.key();
            if (defaults.contains(name)) return false;
            if (remove.contains(name)) continue;
            if (before.files.contains(name) && digest(root + "/" + name) == it.value().toString()) continue;
            // If the only damaged files were introduced by a translation we can
            // repair them independently, without downloading the entire base.
            if (!keep || !detach() || !remove.contains(name)) return false;
        }
        for (auto it = defaults.begin(); it != defaults.end(); ++it) {
            const auto name = it.key();
            if (!setting(name) || (!it.value().toString().isEmpty() && !before.files.contains(name))) return false;
            if (rollback && (!before.files.contains(name) || settingDigest(root + "/" + name) != it.value().toString()))
                return false;
        }
    } catch (const Str &) {
        return false;
    }
    if (!QDir().mkdir(dest)) fail("无法创建临时模组目录 " + key);
    for (const auto &dir : before.folders)
        if (!QDir().mkpath(dest + "/" + dir)) fail("无法复用目录 " + dir);
    for (const auto &name : remove) files.remove(name);
    for (auto it = files.constBegin(); it != files.constEnd(); ++it) {
        const auto name = it.key();
        copyFile(root + "/" + name, dest + "/" + name, !clone);
    }
    if (rollback) {
        for (const auto &name : defaults.keys())
            copyFile(root + "/" + name, dest + "/" + name);
    }
    if (keep) {
        for (const auto &id : old) {
            carried.insert(id);
            if (records.contains(id)) patches.insert(id, records.value(id));
        }
    }
    packages.insert(key, Obj{{"sha256", entry.value("sha256")}, {"files", files}, {"defaults", defaults}});
    return true;
}

bool Delta::replay(const Obj &entry, const Str &target)
{
    if (live.isEmpty()) return false;
    const auto record = index.value("patches").toObject().value(token(entry)).toObject();
    if (record.value("sha256") != entry.value("sha256") || !record.value("complete").toBool()) return false;
    QList<QPair<Str, Str>> inputs;
    try {
        for (const auto &item : record.value("outputs").toArray()) {
            const auto row = item.toArray();
            if (row.size() != 4) return false;
            const auto from = safeJoin(live, row.at(1).toString());
            const auto to = safeJoin(target, row.at(0).toString());
            if (!from.endsWith(".json", Qt::CaseInsensitive) || !to.endsWith(".json", Qt::CaseInsensitive)
                || digest(from) != row.at(2).toString()) return false;
            inputs.append(qMakePair(from, to));
        }
    } catch (const Str &) {
        return false;
    }
    if (inputs.isEmpty()) return false;
    for (const auto &pair : inputs) copyFile(pair.first, pair.second);
    return true;
}

void Delta::extract(const Obj &entry, const Str &to, const Obj &prepared, const Str &temp)
{
    const auto key = token(entry);
    Str archive;
    if (prepared.contains(key)) {
        archive = text(prepared, key);
        if (!QFileInfo(archive).isFile() || QFileInfo(archive).size() != entry.value("bytes").toInteger()
            || digest(archive) != text(entry, "sha256"))
            fail("已准备的更新包发生变化 " + text(entry, "name"));
        ++preparedCount;
    } else {
        archive = obtain(c, entry, temp + "/archives");
        ++fetched;
    }
    unpack(c, archive, to);
}

void Delta::recordPackage(const Obj &entry)
{
    const auto key = token(entry);
    const auto root = mods + "/" + key;
    Obj files, defaults;
    const auto inventory = inventoryOf(root);
    for (const auto &name : inventory.files) {
        const auto path = root + "/" + name;
        if (setting(name)) defaults.insert(name, settingDigest(path));
        else files.insert(name, digest(path));
    }
    packages.insert(key, Obj{{"sha256", entry.value("sha256")}, {"files", files}, {"defaults", defaults}});
}

void Delta::recordTranslation(const Obj &entry, const Arr &outputs, bool complete)
{
    const auto owner = patchOwner(c, entry);
    if (!packages.contains(owner)) fail("汉化包缺少目标组件 " + owner);
    auto package = packages.value(owner).toObject();
    auto files = package.value("files").toObject();
    for (const auto &item : outputs) {
        const auto row = item.toArray();
        const auto dst = row.at(1).toString();
        if (!dst.startsWith(owner + "/")) fail("汉化清单与目标不匹配 " + owner);
        files.insert(dst.mid(owner.size() + 1), row.at(2));
    }
    package.insert("files", files);
    packages.insert(owner, package);
    patches.insert(token(entry), Obj{{"sha256", entry.value("sha256")}, {"outputs", outputs}, {"complete", complete}});
}

Arr Delta::stage(const QSet<Str> &force, const Obj &prepared, const Str &temp, Keys &warnings)
{
    for (const auto &item : p.packages) {
        cancelPoint(c);
        const auto entry = item.toObject();
        const auto key = token(entry);
        const auto path = safeJoin(mods, key);
        if (entry.value("unavailable").toBool() && !saved.value("packages").toObject().contains(key))
            fail("当前仓库缺少 " + label(c, key) + "，请导入或切回原仓库。");
        const auto missing = strings(entry.value("missing"));
        if (!missing.isEmpty()) fail("缺少前置 " + missing.join("、"));
        const bool reused = !prepared.contains(key) && reuse(entry, force);
        if (!reused) {
            c.log("解包  " + label(c, key));
            extract(entry, path, prepared, temp);
        } else {
            c.log("复用  " + label(c, key));
        }
        correctContent(entry, path, p.chinese);
        if (!reused || key == "18176" || key == "20599") {
            // Recompute the corrected file's hash, but never adopt extra files
            // from a previous deployment into the trusted index.
            if (!reused) {
                recordPackage(entry);
            } else {
                const auto correction = key == "18176"
                    ? Str("[NPC] Nora the Herpetologist v.2.9.2 ESR/[CP] The Herpetologist/content.json")
                    : Str("PolyamorySweet/[CP] Polyamory Sweet/content.json");
                auto record = packages.value(key).toObject();
                auto hashes = record.value("files").toObject();
                if (hashes.contains(correction)) {
                    hashes.insert(correction, digest(path + "/" + correction));
                    record.insert("files", hashes);
                    packages.insert(key, record);
                }
            }
        }
    }
    copyTools(c, mods);

    Arr applied;
    for (const auto &item : p.patches) {
        cancelPoint(c);
        const auto z = item.toObject();
        const auto key = token(z);
        if (!carried.contains(key) || force.contains(key) || prepared.contains(key)) {
            const auto dest = safeJoin(temp, key);
            if (prepared.contains(key) || force.contains(key) || !replay(z, dest)) extract(z, dest, prepared, temp);
            int inputs = 0;
            const auto outputs = applyTranslation(z, dest, safeJoin(mods, archiveTarget(c, z)), mods, inputs);
            if (outputs.isEmpty()) {
                warnings.append(text(z, "name") + " 无法安全定位语言文件，已跳过。");
                continue;
            }
            recordTranslation(z, outputs, outputs.size() == inputs);
        }
        applied.append(z.value("fileId"));
    }
    write(mods + "/" + IndexName, {{"format", 1}, {"packages", packages}, {"patches", patches}});
    return applied;
}

void Delta::restoreConfigs(bool strict)
{
    if (live.isEmpty() || rollback) return;
    for (const auto &key : saved.value("packages").toObject().keys()) {
        const auto &inventory = previous(key);
        for (const auto &name : inventory.files) {
            if (!setting(name)) continue;
            const auto src = live + "/" + key + "/" + name;
            const auto dst = safeJoin(mods, key + "/" + name);
            if (!QFileInfo(dst).absoluteDir().exists() || QFileInfo(src).size() > 8 * 1024 * 1024) {
                if (strict) fail("无法保留模组设置，已取消重装 " + name);
                continue;
            }
            writeBytes(dst, bytes(src));
        }
    }
}

void Delta::checkRecovery()
{
    QSet<Str> wanted;
    const auto prior = saved.value("hashes").toObject();
    const auto overrides = saved.value("overrides").toObject();
    const auto installed = saved.value("packages").toObject();
    QSet<Str> translated;
    for (const auto &fid : saved.value("translations").toArray()) translated.insert(patchKey(fid));
    for (auto it = prior.begin(); it != prior.end(); ++it) {
        const auto key = it.key();
        // A v1 plan could contain a translation that was skipped during
        // deployment. Such a package never contributed to the live tree.
        if (!installed.contains(key) && !translated.contains(key)) continue;
        const auto record = (packages.contains(key) ? packages : patches).value(key).toObject();
        if (record.value("sha256") != it.value()) {
            wanted.insert(key);
            continue;
        }
        const auto defaults = record.value("defaults").toObject();
        for (auto d = defaults.begin(); d != defaults.end(); ++d) {
            const auto path = safeJoin(mods, key + "/" + d.key());
            if (!QFileInfo::exists(path) || settingDigest(path) != d.value().toString()) {
                wanted.insert(key);
                break;
            }
        }
    }
    for (auto it = patches.constBegin(); it != patches.constEnd(); ++it) {
        const auto patch = it.value().toObject();
        if (prior.value(it.key()) == patch.value("sha256")) continue;
        for (const auto &item : patch.value("outputs").toArray()) {
            const auto out = item.toArray();
            if (out.at(3).toBool()) wanted.insert(out.at(1).toString().section('/', 0, 0));
        }
    }
    for (const auto &key : wanted) {
        if (!prior.contains(key)) continue;
        const auto entry = merge(c.entries.value(key).toObject(), overrides.value(key).toObject());
        c.log("核对回滚包  " + label(c, key));
        if (entry.value("sha256") != prior.value(key) || !verifyArchive(c, entry))
            fail("无法保证回滚，当前配置已保留。请先补齐旧版 " + label(c, key));
    }
}

void Delta::carrySidecars(const Str &backupRoot)
{
    // Files not supplied by the archive are never implicitly trusted as code.
    static const QSet<Str> dataTypes{"json","jsonl","xml","txt","ini","yaml","yml","toml","csv","db","sqlite"};
    QTemporaryDir spare;
    if (!spare.isValid()) fail("无法创建附加数据备份目录。");
    bool hasBackup = false;
    const auto prior = saved.value("hashes").toObject();
    for (const auto &key : saved.value("packages").toObject().keys()) {
        const auto old = index.value("packages").toObject().value(key).toObject();
        const auto managed = old.value("files").toObject();
        const auto configs = old.value("defaults").toObject();
        const bool match = old.value("sha256") == prior.value(key) && !managed.isEmpty();
        const bool stable = packages.value(key).toObject().value("sha256") == prior.value(key);
        const auto &inventory = previous(key);
        for (const auto &name : inventory.files) {
            if (setting(name) || (match && (managed.contains(name) || configs.contains(name)))) continue;
            const auto rel = key + "/" + name;
            const auto src = live + "/" + rel;
            const auto dst = safeJoin(mods, rel);
            if (match && stable && !rollback && !QFileInfo::exists(dst)
                && name.section('/', -1).toLower() != "manifest.json"
                && dataTypes.contains(QFileInfo(name).suffix().toLower())) {
                copyFile(src, dst);
            } else if (match) {
                copyFile(src, spare.filePath(rel));
                hasBackup = true;
            }
        }
    }
    if (hasBackup) {
        const auto path = safeJoin(backupRoot, id() + ".zip");
        zip(c, spare.path(), path);
        c.log("已备份模组附加文件 " + path);
    }
}

Str Delta::report() const
{
    Str result = Str("复用 %1 个包，新取 %2 个包")
        .arg(p.files().size() - fetched - preparedCount).arg(fetched);
    if (preparedCount) result += Str("，使用已准备的更新包 %1 个").arg(preparedCount);
    return result;
}
} // namespace farm::staging
