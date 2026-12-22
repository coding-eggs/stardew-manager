#include "deploy.h"

namespace farm {
namespace {
struct GameInventory {
    const Str root;
    Obj manifests, folders;

    explicit GameInventory(const Str &mods) : root(mods) {
        if (QFileInfo::exists(root)) scan(root);
    }

    void scan(const Str &folder)
    {
        staging::ensureFolder(folder);
        const auto file = safeJoin(folder, "manifest.json");
        if (QFileInfo::exists(file)) {
            if (folder == root || !QFileInfo(file).isFile()) fail("请检查异常清单 " + file);
            const auto data = manifest(file);
            const auto uid = text(data, "uniqueid").trimmed().toCaseFolded();
            if (uid.isEmpty() || manifests.contains(uid)) fail("组件 ID 缺失或重复 " + uid + " " + folder);
            manifests.insert(uid, data);
            folders.insert(uid, QDir(root).relativeFilePath(folder));
            return; // SMAPI does not search further inside a component.
        }
        for (const auto &dir : QDir(folder).entryInfoList(QDir::Dirs | QDir::NoDotAndDotDot | QDir::Hidden)) {
            if (!dir.fileName().startsWith('.')) scan(safeJoin(folder, dir.fileName()));
        }
    }

    Obj rows(const Arr &items) const
    {
        return {{"rows", items}, {"path", root}, {"folder", QFileInfo(root).isDir() ? root : Str{}}};
    }

    Obj list() const
    {
        QList<Obj> result;
        for (auto it = manifests.begin(); it != manifests.end(); ++it) {
            const auto data = it.value().toObject();
            const auto name = text(data, "name");
            result.append(Obj{{"key", it.key()}, {"name", name.isEmpty() ? it.key() : name},
                              {"version", text(data, "version")}, {"code", text(data, "uniqueid")},
                              {"source", folders.value(it.key())}});
        }
        std::sort(result.begin(), result.end(), [](const Obj &a, const Obj &b) {
            return text(a, "name").compare(text(b, "name"), Qt::CaseInsensitive) < 0;
        });
        Arr items;
        for (const auto &row : result) items.append(row);
        return rows(items);
    }

    QSet<Str> installed(const Context &c) const
    {
        const auto ids = manifests.keys();
        const QSet<Str> present(ids.begin(), ids.end());
        QSet<Str> packages;
        for (auto it = c.entries.begin(); it != c.entries.end(); ++it) {
            const auto needed = staging::componentIds(it.value().toObject());
            if (!needed.isEmpty() && present.contains(needed)) packages.insert(it.key());
        }
        return packages;
    }

    void requireDll(const Str &uid) const
    {
        const auto dll = text(manifests.value(uid).toObject(), "entrydll");
        if (dll.isEmpty()) return;
        const auto path = safeJoin(root, text(folders, uid) + "/" + dll);
        if (!QFileInfo(path).isFile()) fail("已有组件缺少文件，请先修复 " + uid);
    }

    Str revision(const Plan &p) const
    {
        Arr records;
        for (const auto &value : p.files()) {
            const auto e = value.toObject();
            records.append(Arr{token(e), e["sha256"]});
        }
        return stamp(Arr{root, manifests, folders, records, p.chinese});
    }
};

Obj available(Context &c, const GameInventory &game, const QSet<Str> &existing)
{
    const auto parts = sections(c);
    const auto groups = c.rules.value("groups").toObject();
    const auto inStock = inventory(c);
    Arr items;
    auto add = [&](const Str &key) {
        if (!inStock.contains(key) || existing.contains(key) || c.hidden.contains(key) || key == "20236") return;
        const auto part = parts.value(key).toObject();
        const auto entry = latest(c, c.entries.value(key).toObject());
        auto words = strings(c.info.value(key)).join(' ');
        if (!part.isEmpty()) words += " " + label(c, text(part, "parent"));
        items.append(Obj{{"key", key}, {"name", label(c, key)}, {"code", key}, {"source", entry["name"]},
                         {"version", entry["version"]}, {"words", words},
                         {"parentKey", text(part, "parent")}, {"groupTitle", text(part, "title")},
                         {"single", part.value("single").toBool()}});
    };
    for (const auto &k : c.order) {
        if (parts.contains(k)) continue;
        add(k);
        for (const auto &part : groups.value(k).toArray())
            for (const auto &child : strings(part.toObject().value("items"))) add(child);
    }
    return game.rows(items);
}

// Reuse entire packages only. Files already present in the game's Mods
// folder, including their manuals and translations, belong to the player.
Plan additions(Context &c, const GameInventory &game, const QSet<Str> &existing, const Obj &request)
{
    const auto keys = strings(request.value("keys"));
    if (keys.isEmpty()) fail("请选择要安装的模组。");
    const bool cli = request.value("cli").toBool();
    for (const auto &k : keys)
        if (!c.entries.contains(k) || k == "20236" || k == "2400" || k.startsWith('z')
            || (!cli && (!c.order.contains(k) || c.hidden.contains(k) || existing.contains(k))))
            fail("请选择尚未安装的仓库模组，目录变化后请刷新。");
    auto p = plan(c, keys, request.value("chinese").toBool(true));
    QSet<Str> added;
    Arr packages, patches;
    for (const auto &item : std::as_const(p.packages)) {
        const auto e = item.toObject();
        const auto key = token(e);
        const auto ids = staging::componentIds(e);
        if (existing.contains(key)) {
            for (const auto &uid : ids) game.requireDll(uid);
            c.log("沿用游戏目录已有模组  " + label(c, key));
            continue;
        }
        for (const auto &uid : ids)
            if (game.manifests.contains(uid)) fail("已有部分同名组件，为避免覆盖已停止安装 " + uid);
        for (const auto &uid : strings(e.value("missing")))
            if (!game.manifests.contains(uid.toCaseFolded())) fail("缺少前置 " + uid);
        if (e.value("unavailable").toBool()) fail("当前仓库缺少 " + label(c, key));
        added.insert(key);
        packages.append(e);
    }
    if (packages.isEmpty() && !cli) fail("所选组件已存在，请刷新游戏目录。");
    for (const auto &group : collisions(c)) {
        const auto members = strings(group);
        bool incoming = false;
        Keys other;
        for (const auto &key : members) {
            if (added.contains(key)) incoming = true;
            if (existing.contains(key)) other << label(c, key);
        }
        if (incoming && !other.isEmpty()) fail("与游戏目录中的模组冲突 " + other.join("、"));
    }
    for (const auto &item : std::as_const(p.patches)) {
        const auto z = item.toObject();
        if (!added.contains(staging::archiveTarget(c, z))) continue;
        if (!added.contains(staging::patchOwner(c, z)))
            fail("汉化需要修改已有模组，请关闭自动汉化后重试。");
        patches.append(z);
    }
    p.packages = packages;
    p.patches = patches;
    return p;
}

Obj install(Context &c, const GameInventory &game, const Plan &p)
{
    if (c.readonly) fail("只读模式不能修改游戏目录。");
    if (!QFileInfo(c.game + "/StardewModdingAPI.exe").isFile())
        fail("未找到 SMAPI，请核对游戏目录。");
    checkIdle(c);
    QTemporaryDir scratch(c.game + "/.farmmods-XXXXXX");
    if (!scratch.isValid()) fail("无法在游戏目录创建临时文件。");
    const auto batch = scratch.filePath("batch");
    if (!QDir().mkdir(batch)) fail("无法创建临时目录。");
    auto extract = [&](const Obj &entry, const Str &to) {
        if (c.stop && c.stop->load()) fail("本次安装已取消。");
        c.log("解包  " + text(entry, "name"));
        unpack(c, obtain(c, entry, scratch.filePath("archives")), to);
    };
    QSet<Str> staged;
    for (const auto &item : p.packages) {
        const auto e = item.toObject();
        const auto folder = safeJoin(batch, token(e));
        extract(e, folder);
        staging::correctContent(e, folder, p.chinese);
        staged.insert(token(e));
    }
    for (const auto &item : p.patches) {
        const auto z = item.toObject();
        const auto source = safeJoin(scratch.path(), token(z));
        extract(z, source);
        const auto base = safeJoin(batch, staging::archiveTarget(c, z));
        const auto outputs = mergeTranslation(z, source, base, batch);
        if (outputs.isEmpty()) fail("无法安全应用汉化，请检查版本或关闭自动汉化。" + text(z, "name"));
        for (const auto &out : outputs)
            if (!staged.contains(out.toArray().at(1).toString().section('/', 0, 0)))
                fail("汉化需要修改已有模组，已取消安装。");
    }
    const auto detected = components(batch);
    const auto ids = detected.keys();
    for (const auto &uid : ids)
        if (game.manifests.contains(uid)) fail("已有相同组件，已取消安装 " + uid);
    staging::requireComponents(p.packages, detected);
    runtimeCheck(c, merge(game.manifests, detected), QSet<Str>(ids.begin(), ids.end()));

    const auto destination = safeJoin(game.root, "FarmMods-" + token(p.packages.last().toObject())
                                      + "-" + staging::id().left(8));
    checkIdle(c);
    if (c.storage != loadStorage(c) || GameInventory(game.root).revision(p) != game.revision(p))
        fail("游戏目录或仓库已变化，请刷新后重试。");
    if (c.stop && c.stop->load()) fail("本次安装已取消。");
    // Publish the whole batch with one same-volume rename, outside a Profile.
    if (!QDir().mkpath(game.root)) fail("无法创建游戏 Mods 目录。");
    staging::ensureFolder(game.root);
    if (QFileInfo::exists(destination) || !QDir().rename(batch, destination))
        fail("无法发布到游戏 Mods 目录，请检查权限。");
    auto reply = GameInventory(game.root).list();
    reply.insert("message", "已安装到 " + destination);
    reply.insert("destination", destination);
    return reply;
}
} // namespace

Obj gameHandle(Context &c, const Str &op, const Obj &data)
{
    if (c.game.isEmpty() || !QFileInfo(c.game).isDir()) fail("未找到游戏，请先核对游戏目录。");
    const GameInventory game(safeJoin(c.game, "Mods"));
    if (op == "game.list") return game.list();
    if (c.storage != loadStorage(c)) fail("仓库已切换，请先刷新。");
    const auto existing = game.installed(c);
    c.history = loadHistory(c, !c.offline);
    if (op == "game.available") return available(c, game, existing);
    if (op != "game.preview" && op != "game.install") fail("未知游戏目录操作。");
    const auto p = additions(c, game, existing, data);
    const auto revision = game.revision(p);
    if (op == "game.preview") {
        Keys names;
        for (const auto &item : p.packages) {
            const auto e = item.toObject();
            names << (label(c, token(e)) + " " + text(e, "version"));
        }
        return {{"stamp", revision}, {"warnings", array(p.warnings)}, {"translations", p.patches.size()},
                {"additions", array(names)}, {"files", p.files()}};
    }
    if (text(data, "stamp") != revision) fail("游戏目录或仓库版本已变化，请刷新后重新预览。");
    if (p.packages.isEmpty()) return {{"message", "游戏目录已有所选组件，未覆盖任何文件。"}};
    return install(c, game, p);
}
} // namespace farm
