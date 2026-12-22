#include "deploy.h"

namespace farm {
namespace {
bool bridgePatch(const Obj &entry)
{
    const int mid = entry.value("modId").toInt();
    return mid == -923 || mid == -963 || mid == -2697;
}

// Preserve the exact bytes appended by the 1.x overlay. A user may turn the
// translation off again from either version without reinstalling the mod.
QByteArray flowerFields()
{
    return QByteArray(",\r\n    ") + R"json({"Action": "EditData", "Target": "Data/Objects", "When": {"Language": "zh"}, "Fields": {"ApryllForever.CPPolyamorySweet_AineFlower": {"DisplayName": "安雅花", "Description": "相传这种花最早盛开在爱尔兰的安雅湖畔，得名于掌管夏日、爱情与情欲的女神安雅。送给配偶，可让对方主要负责照料家庭。也可以送给心爱的人。"}, "ApryllForever.CPPolyamorySweet_AineFlowerSeeds": {"DisplayName": "安雅花种子", "Description": "春、夏、秋三季均可播种，9天成熟。相传安雅花会在花舞节当天盛开。"}, "ApryllForever.CPPolyamorySweet_AphroditeFlower": {"DisplayName": "阿芙洛狄忒花", "Description": "以掌管爱情、情欲与战争的女神阿芙洛狄忒命名。送给心爱的人，表达想和对方一起养育孩子的心愿。"}, "ApryllForever.CPPolyamorySweet_AphroditeFlowerSeeds": {"DisplayName": "阿芙洛狄忒花种子", "Description": "像爱情一样，四季都能生长。播种后6天成熟。"}}})json" + "\r\n  ";
}

Keys componentFolders(const Str &base)
{
    Keys result;
    const auto tree = staging::inventoryOf(base);
    for (const auto &name : tree.files)
        if (name.section('/', -1).toLower() == "manifest.json")
            result << QFileInfo(base + "/" + name).absolutePath();
    return result;
}

Str localeDestination(const Keys &components, const Str &name)
{
    const auto parts = name.split('/');
    const auto folded = name.toCaseFolded().split('/');
    auto start = folded.indexOf("zh");
    if (start < 0) start = parts.size() - 1;
    auto parent = folded.mid(0, start);
    if (!parent.isEmpty() && parent.last() == "i18n") parent.removeLast();
    Keys candidates;
    for (auto i = parent.crbegin(); i != parent.crend(); ++i) {
        for (const auto &path : components)
            if (QFileInfo(path).fileName().toCaseFolded() == *i) candidates << path;
        if (!candidates.isEmpty()) break;
    }
    if (candidates.isEmpty()) {
        for (const auto &path : components)
            if (QFileInfo(path + "/i18n").isDir()) candidates << path;
    }
    if (candidates.isEmpty() && components.size() == 1) candidates = components;
    if (candidates.size() != 1) return {};
    return safeJoin(candidates.first(), "i18n/" + parts.mid(start).join('/'));
}

void checkBusPatch(const Str &target, const Str &src)
{
    auto old = read(target);
    auto locations = old.value("locations").toArray();
    if (locations.isEmpty() || !locations.first().isObject()) fail("沙漠线路本体格式错误。");
    auto row = locations.first().toObject();
    row.insert("displayname", "卡利科沙漠");
    locations[0] = row;
    old.insert("locations", locations);
    if (old != read(src)) fail("沙漠线路汉化与本体不匹配。");
}
} // namespace

namespace staging {
Str archiveTarget(const Context &c, const Obj &z)
{
    const auto wanted = z.value("targetFileId");
    if (wanted.isDouble()) {
        for (auto it = c.entries.begin(); it != c.entries.end(); ++it)
            if (it.value().toObject().value("fileId") == wanted) return it.key();
    }
    fail("汉化包缺少本体 " + text(z, "name"));
}

Str patchOwner(const Context &c, const Obj &z)
{
    return bridgePatch(z) ? Str("55734") : archiveTarget(c, z);
}

void correctContent(const Obj &entry, const Str &folder, bool chinese)
{
    const int mid = entry.value("modId").toInt(), fid = entry.value("fileId").toInt();
    if (mid == 18176 && fid == 155655) {
        const auto path = safeJoin(folder, "[NPC] Nora the Herpetologist v.2.9.2 ESR/[CP] The Herpetologist/content.json");
        if (!QFileInfo(path).isFile()) return;
        auto raw = bytes(path);
        if (sha(raw) != "a0258ede282d7e64c48fb13af4763cd1c6994678b68fdcf1bb3d6c6e209c4b6d") return;
        const QByteArray old = "\"Tori and Nora's House\"";
        if (raw.count(old) == 3)
            writeBytes(path, raw.replace(old, "\"{{i18n:MiniMap.House.Name}}\""));
    } else if (mid == 20599 && fid == 173541) {
        const auto path = safeJoin(folder, "PolyamorySweet/[CP] Polyamory Sweet/content.json");
        if (!QFileInfo(path).isFile()) return;
        const auto raw = bytes(path);
        const auto end = raw.lastIndexOf(']');
        if (end == -1) return;
        auto head = raw.left(end);
        const auto extra = flowerFields();
        if (head.endsWith(extra)) head.chop(extra.size());
        const auto original = head + raw.mid(end);
        if (sha(original) != "9b8b79da0fa036276a3397df70de7217241e4456c1c7be5781e13552ddb70d6f")
            return;
        const auto updated = chinese ? head + extra + raw.mid(end) : original;
        if (raw != updated) writeBytes(path, updated);
    }
}

Arr applyTranslation(const Obj &entry, const Str &source, const Str &base, const Str &mods, int &inputCount)
{
    inputCount = 0;
    Arr outputs;
    const auto folders = componentFolders(base);
    const auto inventory = inventoryOf(source);
    auto files = inventory.files.values();
    std::sort(files.begin(), files.end());
    for (const auto &name : files) {
        const auto lower = name.toCaseFolded();
        if (!lower.endsWith(".json")) continue;
        Str target;
        const auto src = source + "/" + name;
        if (bridgePatch(entry) && lower.startsWith("configmenuchinesebridge/dictionary/mods/")) {
            target = safeJoin(mods, "55734/" + name);
        } else if (entry.value("modId").toInt() == -21264 && lower == "buslocations/[bl] desert/content.json") {
            target = safeJoin(base, name);
            checkBusPatch(target, src);
        } else if (lower.split('/').contains("zh") || lower.section('/', -1) == "zh.json") {
            target = localeDestination(folders, name);
        } else {
            continue;
        }
        ++inputCount;
        if (target.isEmpty()) continue;
        const auto relative = QDir(mods).relativeFilePath(target);
        if (safeJoin(mods, relative).compare(target, Qt::CaseInsensitive) != 0)
            fail("汉化目标越界 " + name);
        // Replace the directory entry instead of modifying the inode that may
        // still back the active release.
        const bool existed = QFileInfo::exists(target);
        if (existed && !QFile::remove(target)) fail("无法替换汉化文件 " + name);
        copyFile(src, target);
        outputs.append(Arr{name, relative, digest(target), existed});
    }
    return outputs;
}
} // namespace staging

Arr mergeTranslation(const Obj &entry, const Str &source, const Str &base, const Str &mods)
{
    int count = 0;
    return staging::applyTranslation(entry, source, base, mods, count);
}
} // namespace farm
