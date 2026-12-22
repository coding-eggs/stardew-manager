#include "deploy.h"

#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <winver.h>
#endif

namespace farm {
namespace {

#ifdef Q_OS_WIN
Str nativeFile(const Str &path)
{
    Str result = QDir::toNativeSeparators(QFileInfo(path).absoluteFilePath());
    if (result.startsWith("\\\\?\\")) return result;
    if (result.startsWith("\\\\")) return "\\\\?\\UNC\\" + result.mid(2);
    return "\\\\?\\" + result;
}
#endif

// Ignore comments only outside JSON strings. A comma followed by a comment
// before the closing bracket is still a trailing comma.
QByteArray smapiJson(QByteArray raw)
{
    bool quoted = false;
    qsizetype comma = -1;
    if (raw.startsWith("\xef\xbb\xbf")) raw.remove(0, 3);
    for (qsizetype i = 0; i < raw.size(); ++i) {
        const auto ch = raw.at(i);
        if (quoted) {
            if (ch == '\\') ++i;
            else if (ch == '"') quoted = false;
            continue;
        }
        if (ch == '/' && i + 1 < raw.size()) {
            const auto next = raw.at(i + 1);
            if (next == '/') {
                while (i < raw.size() && raw.at(i) != '\n' && raw.at(i) != '\r') raw[i++] = ' ';
                continue;
            }
            if (next == '*') {
                const auto end = raw.indexOf("*/", i + 2);
                if (end < 0) break;
                std::fill(raw.begin() + i, raw.begin() + end + 2, ' ');
                i = end + 1;
                continue;
            }
        }
        if (ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t') continue;
        if (ch == '"') quoted = true;
        if ((ch == '}' || ch == ']') && comma >= 0) raw[comma] = ' ';
        comma = ch == ',' ? i : -1;
    }
    return raw;
}

Obj caseFolded(const Obj &input)
{
    Obj result;
    for (auto it = input.begin(); it != input.end(); ++it)
        result.insert(it.key().toCaseFolded(), it.value());
    return result;
}

Str fileVersion(const Str &path)
{
#ifdef Q_OS_WIN
    auto wide = nativeFile(path).toStdWString();
    DWORD ignored = 0;
    const auto size = GetFileVersionInfoSizeW(wide.c_str(), &ignored);
    if (!size || size > 16 * 1024 * 1024) return {};
    QByteArray data(size, Qt::Uninitialized);
    if (!GetFileVersionInfoW(wide.c_str(), 0, size, data.data())) return {};
    void *ptr = nullptr;
    UINT length = 0;
    if (!VerQueryValueW(data.data(), L"\\", &ptr, &length) || length < sizeof(VS_FIXEDFILEINFO))
        return {};
    const auto info = static_cast<const VS_FIXEDFILEINFO *>(ptr);
    if (!info || info->dwSignature != VS_FFI_SIGNATURE) return {};
    return Str("%1.%2.%3").arg(HIWORD(info->dwFileVersionMS))
                           .arg(LOWORD(info->dwFileVersionMS)).arg(HIWORD(info->dwFileVersionLS));
#else
    Q_UNUSED(path)
    return {};
#endif
}

bool numericVersion(const Str &v)
{
    static const QRegularExpression valid(R"(^[vV]?\d{1,8}(?:\.\d{1,8}){0,3}(?:\+[\w.-]+)?$)");
    return valid.match(v.trimmed()).hasMatch();
}

bool versionApplies(const Str &spec, const Str &installed)
{
    if (spec.isEmpty() || spec.toLower() == "default" || !numericVersion(installed))
        return true;
    if (!spec.contains('~'))
        return numericVersion(spec) && compareVersion(spec, installed) == 0;
    const auto low = spec.section('~', 0, 0).trimmed(), high = spec.section('~', 1).trimmed();
    return (!numericVersion(low) || compareVersion(low, installed) <= 0)
        && (!numericVersion(high) || compareVersion(high, installed) >= 0);
}

void requireVersion(const Str &uid, const Str &dependency, const Str &actual, const Str &needed)
{
    if (needed.isEmpty()) return;
    if (!numericVersion(needed) || !numericVersion(actual) || compareVersion(actual, needed) < 0)
        fail(uid + " 要求 " + dependency + " ≥ " + needed + "，检测到 " + (actual.isEmpty() ? Str("未知") : actual));
}

void dependencies(const Obj &allMods, const Str &uid, const Obj &data, bool minimums)
{
    auto deps = data.value("dependencies").toArray();
    if (data.value("contentpackfor").isObject()) deps.append(data.value("contentpackfor"));
    for (const auto &row : deps) {
        const auto dep = caseFolded(row.toObject());
        const auto target = text(dep, "uniqueid").trimmed().toCaseFolded();
        if (target.isEmpty()) fail(uid + " 包含无效的前置声明。");
        if (!allMods.contains(target)) {
            if (dep.value("isrequired").toBool(true)) fail(uid + " 缺少前置 " + target);
        } else if (minimums) {
            requireVersion(uid, target, text(allMods.value(target).toObject(), "version"), text(dep, "minimumversion"));
        }
    }
}

void inspect(const Str &path, Obj &result)
{
    const auto data = manifest(path);
    const auto uid = text(data, "uniqueid").trimmed().toCaseFolded();
    if (uid.isEmpty() || result.contains(uid)) fail("组件 ID 缺失或重复 " + uid + " " + path);
    const auto dll = text(data, "entrydll");
    if (!dll.isEmpty()) {
        const auto entry = safeJoin(QFileInfo(path).absolutePath(), QDir::fromNativeSeparators(dll));
        if (!QFileInfo(entry).isFile()) fail(uid + " 缺少组件文件 " + dll);
    }
    result.insert(uid, data);
}
} // namespace

Obj manifest(const Str &path)
{
    if (QFileInfo(path).size() > 16 * 1024 * 1024) fail("模组清单过大 " + path);
    const auto doc = QJsonDocument::fromJson(smapiJson(bytes(path)));
    if (!doc.isObject()) fail("无法解析模组清单 " + path);
    return caseFolded(doc.object());
}

namespace staging {
void ensureRegular(const QFileInfo &file)
{
    if (file.isSymLink() || file.isJunction() || (!file.isDir() && !file.isFile()))
        fail("模组目录含链接或无法访问的文件 " + file.filePath());
}

void ensureFolder(const Str &path)
{
    const QFileInfo dir(path);
    if (!dir.isDir() || !dir.isReadable()) fail("无法访问模组目录 " + path);
    ensureRegular(dir);
    if (QDir::cleanPath(dir.canonicalFilePath()).compare(QDir::cleanPath(dir.absoluteFilePath()),
                                                         Qt::CaseInsensitive) != 0)
        fail("模组目录指向外部路径 " + path);
}

void copyFile(const Str &from, const Str &to, bool link)
{
    if (!QDir().mkpath(QFileInfo(to).absolutePath())) fail("无法创建文件目录 " + to);
#ifdef Q_OS_WIN
    if (link && CreateHardLinkW(nativeFile(to).toStdWString().c_str(),
                                nativeFile(from).toStdWString().c_str(), nullptr))
        return;
#else
    Q_UNUSED(link)
#endif
    if (!QFile::copy(from, to)) fail("无法复制模组文件 " + to);
}

Inventory inventoryOf(const Str &folder)
{
    Inventory result;
    if (folder.isEmpty() || !QFileInfo::exists(folder)) return result;
    ensureFolder(folder);
    QDirIterator iterator(folder, QDir::AllEntries | QDir::NoDotAndDotDot | QDir::Hidden | QDir::System,
                          QDirIterator::Subdirectories);
    while (iterator.hasNext()) {
        const auto entry = iterator.nextFileInfo();
        ensureRegular(entry);
        const auto rel = entry.filePath().mid(folder.size() + 1);
        if (rel.isEmpty() || rel.startsWith('/')) fail("无效模组文件名 " + rel);
        if (entry.isDir()) {
            if (!entry.isReadable()) fail("无法读取模组目录 " + entry.filePath());
            result.folders.append(rel);
        } else {
            result.files.insert(rel);
        }
    }
    return result;
}

QSet<Str> componentIds(const Obj &entry)
{
    QSet<Str> result;
    for (const auto &v : entry.value("components").toArray())
        result.insert(text(v.toObject(), "uniqueId").trimmed().toCaseFolded());
    return result;
}

void requireComponents(const Arr &entries, const Obj &detected)
{
    for (const auto &v : entries) {
        const auto ids = componentIds(v.toObject());
        if (ids.isEmpty()) fail("归档没有组件声明 " + text(v.toObject(), "name"));
        for (const auto &uid : ids)
            if (!detected.contains(uid)) fail("缺少组件 " + uid);
    }
}

void checkDependencies(const Obj &allMods)
{
    for (auto it = allMods.begin(); it != allMods.end(); ++it)
        dependencies(allMods, it.key(), it.value().toObject(), false);
}

void installSaveLink(const Context &c, const Str &mods)
{
    const auto folder = safeJoin(mods, "FarmMods.SaveLink");
    if (!QDir().mkpath(folder)) fail("无法创建存档关联插件目录。");
    for (const auto &filename : {"manifest.json", "FarmMods.SaveLink.dll"}) {
        const auto source = bytes(safeJoin(c.assets, Str("SaveLink/") + filename));
        const auto dest = safeJoin(folder, filename);
        if (QFileInfo(dest).isFile() && QFileInfo(dest).size() == source.size() && bytes(dest) == source)
            continue;
        writeBytes(dest, source);
    }
}

void copyTools(const Context &c, const Str &mods)
{
    if (c.game.isEmpty()) return;
    for (const Str name : {"SaveBackup", "ConsoleCommands"}) {
        const auto src = c.game + "/Mods/" + name;
        if (!QFileInfo(src + "/manifest.json").isFile()) continue;
        ensureFolder(src);
        const auto mf = safeJoin(src, "manifest.json");
        if (text(manifest(mf), "uniqueid").toLower() != "smapi." + name.toLower()) continue;
        copyFile(mf, mods + "/" + name + "/manifest.json");
        copyFile(safeJoin(src, name + ".dll"), mods + "/" + name + "/" + name + ".dll");
    }
}
} // namespace staging

Obj components(const Str &folder)
{
    Obj result;
    const auto inventory = staging::inventoryOf(folder);
    for (const auto &path : inventory.files)
        if (path.section('/', -1).compare("manifest.json", Qt::CaseInsensitive) == 0)
            inspect(folder + "/" + path, result);
    return result;
}

Obj runtimeVersions(const Context &c)
{
    if (c.game.isEmpty()) return {};
    return {{"api", fileVersion(c.game + "/StardewModdingAPI.dll")},
            {"game", fileVersion(c.game + "/Stardew Valley.dll")}};
}

void runtimeCheck(const Context &c, const Obj &allMods, const QSet<Str> &only)
{
    if (c.game.isEmpty()) fail("未找到游戏，无法核对 SMAPI 与游戏兼容性。");
    const auto runtime = runtimeVersions(c);
    const auto api = text(runtime, "api");
    const auto game = text(runtime, "game");
    if (api.isEmpty() || game.isEmpty()) fail("无法验证游戏或 SMAPI 版本，已停止安装。");

    QSet<Str> blocked;
    QMap<Str, Obj> metadata;
    for (const auto &file : {"blacklist.json", "blacklist-updated.json", "metadata.json"}) {
        const auto path = c.game + "/smapi-internal/" + file;
        if (!QFileInfo(path).isFile()) continue;
        const auto data = manifest(path);
        for (const auto &value : data.value("blacklist").toArray())
            blocked.insert(text(value.toObject(), "Id").toCaseFolded());
        const auto items = data.value("moddata").toObject();
        for (const auto &value : items) {
            const auto row = value.toObject();
            metadata.insert(text(row, "Id").toCaseFolded(), row);
        }
    }
    for (auto it = allMods.begin(); it != allMods.end(); ++it) {
        const auto uid = it.key();
        if (!only.isEmpty() && !only.contains(uid)) continue;
        const auto data = it.value().toObject();
        if (blocked.contains(uid)) fail(uid + " 被本机 SMAPI 禁用。");
        const auto fields = metadata.value(uid);
        for (auto field = fields.begin(); field != fields.end(); ++field) {
            auto spec = field.key().split('|');
            const auto status = field.value().toString();
            if (spec.takeLast().trimmed() != "Status" || (status != "AssumeBroken" && status != "Obsolete"))
                continue;
            if (std::all_of(spec.cbegin(), spec.cend(), [&](const Str &s) {
                    return versionApplies(s.trimmed(), text(data, "version"));
                }))
                fail(uid + " 在本机 SMAPI 兼容性记录中不可用。");
        }
        requireVersion(uid, "SMAPI", api, text(data, "minimumapiversion"));
        requireVersion(uid, "星露谷物语", game, text(data, "minimumgameversion"));
        dependencies(allMods, uid, data, true);
    }
}

void validateMods(const Context &c, const Str &mods)
{
    runtimeCheck(c, components(mods));
}

void verifyLaunch(Context &c, const Str &name)
{
    const auto saved = current(c, name);
    const auto mods = safeJoin(releasePath(c, name), "Mods");
    staging::ensureFolder(mods);
    const auto indexPath = safeJoin(mods, staging::IndexName);
    Obj records;
    if (QFileInfo::exists(indexPath)) {
        const auto index = read(indexPath);
        if (index.value("format").toInt() != 1 || !index.value("packages").isObject()
            || !index.value("patches").isObject())
            fail("模组文件索引损坏，请先重装。");
        records = index.value("packages").toObject();
    }
    const auto hashes = saved.value("hashes").toObject();
    for (const auto &key : saved.value("packages").toObject().keys()) {
        const auto root = safeJoin(mods, key);
        staging::ensureFolder(root);
        const auto entry = c.entries.value(key).toObject();
        const auto record = records.value(key).toObject();
        Obj found;
        if (!record.isEmpty() && record.value("sha256") == hashes.value(key)) {
            for (const auto &path : record.value("files").toObject().keys())
                if (path.section('/', -1).compare("manifest.json", Qt::CaseInsensitive) == 0)
                    inspect(safeJoin(root, path), found);
        } else {
            found = components(root);
        }
        const auto keys = found.keys();
        if (keys.isEmpty() || QSet<Str>(keys.begin(), keys.end()) != staging::componentIds(entry))
            fail("组件清单异常，请先重装 " + label(c, key));
    }
    if (!c.readonly) staging::installSaveLink(c, mods);
}
} // namespace farm
