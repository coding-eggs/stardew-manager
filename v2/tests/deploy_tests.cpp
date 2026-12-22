#include "deploy.h"
#include "cli.h"

#include <iostream>

namespace {
using namespace farm;

void require(bool pass, const Str &reason)
{
    if (!pass) fail("Check failed: " + reason);
}

template<typename F> void expectFailure(F run, const Str &reason)
{
    try { run(); }
    catch (const Str &) { return; }
    fail("Unexpected success: " + reason);
}

// Use only the shipped file-name index. No original mod archive or remote
// repository is required. Synthesize the manifest and locale directories that
// participate in matching, then compare every destination against v1.
void verifyBundledMappings(Context c)
{
    loadCatalog(c, {});
    const auto root = c.home + "/mapping";
    unpack(c, c.assets + "/catalog_files.json.gz", root);
    const auto index = read(root + "/catalog_files.json");
    require(text(index, "catalog") == digest(c.assets + "/catalog.json"), "fingerprint index");
    const auto group = sections(c);
    require(group["f135999"]["single"].toBool() && !group["f127365"]["single"].toBool(),
            "SVE farm and add-on modes");
    expectFailure([&] { plan(c, {"f135999", "f136000"}, false); }, "two SVE farms");
    const auto content = plan(c, {"f127365", "7000"}, false);
    require(content.packages.size() >= 3, "SVE multi-select with parent");
    const auto patches = index["patches"].toObject();
    require(!patches.isEmpty(), "empty mapping index");
    int count = 0;
    for (auto it = patches.begin(); it != patches.end(); ++it) {
        const auto translation = c.entries.value(it.key()).toObject();
        const auto key = staging::archiveTarget(c, translation);
        const auto mods = root + "/" + it.key() + "/Mods";
        const auto base = mods + "/" + key;
        const auto source = root + "/" + it.key() + "/source";
        const auto existing = index["packages"][key]["files"].toObject();
        for (const auto &path : existing.keys()) {
            if (path.section('/', -1).toLower() == "manifest.json")
                write(safeJoin(base, path), {});
            else if (path.contains("/i18n/", Qt::CaseInsensitive))
                require(QDir().mkpath(QFileInfo(safeJoin(base, path)).absolutePath()), "locale directory");
        }
        Obj expected, actual;
        for (const auto &out : it.value().toObject().value("outputs").toArray()) {
            const auto row = out.toArray();
            const auto from = row.at(0).toString(), dest = row.at(1).toString();
            expected.insert(from, dest);
            Obj payload{{"source", from}};
            if (translation.value("modId").toInt() == -21264) {
                write(safeJoin(base, from), {{"locations", Arr{Obj{{"displayname", "Desert"}}}}});
                payload = {{"locations", Arr{Obj{{"displayname", "卡利科沙漠"}}}}};
            }
            write(safeJoin(source, from), payload);
        }
        for (const auto &out : mergeTranslation(translation, source, base, mods)) {
            const auto row = out.toArray();
            actual.insert(row.at(0).toString(), row.at(1));
        }
        require(actual == expected, "translation destinations for " + it.key());
        count += int(actual.size());
    }
    std::cout << "Checked " << patches.size() << " translation mappings (" << count << " outputs)\n";
}

Str stored(const Context &c, const Str &key)
{
    return safeJoin(text(c.storage, "folder"), blobKey(c.entries.value(key).toObject()));
}

void addArchive(Context &c, const Str &input, Obj entry)
{
    const auto k = token(entry);
    const auto file = c.home + "/fixtures/" + k + ".zip";
    zip(c, input, file);
    entry["fileName"] = k + ".zip";
    entry["bytes"] = QFileInfo(file).size();
    entry["sha256"] = digest(file);
    require(putArchive(c, entry, file), "publish local archive " + k);
    require(verifyArchive(c, entry), "verify local archive " + k);
    c.rows.append(entry);
    c.entries[k] = entry;
}

void fixtures(Context &c)
{
    c.rules = Obj{{"groups", Obj{{"11", Arr{
        Obj{{"items", Arr{"12", "13"}}, {"title", "one"}, {"single", true}},
        Obj{{"items", Arr{"14", "15"}}, {"title", "many"}, {"single", false}}}}}}};
    for (int n = 11; n <= 15; ++n) {
        const auto k = Str::number(n);
        const auto input = c.home + "/input/" + k;
        const auto dir = input + "/Test" + k;
        writeBytes(dir + "/manifest.json", "{/*comment*/\"UniqueID\":\"Test." + k.toUtf8()
                   + "\",\"Name\":\"Test " + k.toUtf8() + "\",\"Version\":\"1.0\",}");
        write(dir + "/i18n/default.json", {{"hello", "Hello"}});
        if (n == 11) writeBytes(dir + "/" + Str(202, 'a') + "/test.txt", "long path");
        Obj entry{{"name", "Fixture " + k}, {"modId", n}, {"fileId", n + 100}, {"version", "1.0"},
                  {"components", Arr{Obj{{"uniqueId", "Test." + k}}}}};
        if (n == 11) entry["translationFileIds"] = Arr{901};
        addArchive(c, input, entry);
        c.info[k] = Arr{"Test " + k, "Original", "About", "Usage"};
        c.order << k;
    }
    write(c.home + "/input/zh/Test11/i18n/zh.json", {{"hello", "你好"}});
    addArchive(c, c.home + "/input/zh", {{"modId", 9010}, {"fileId", 901}, {"group", "zh-CN"},
               {"targetFileId", 111}, {"name", "Locale"}, {"versionLabelMatch", true}});
}

void profiles(Context &c)
{
    const Str a = "A", b = "B";
    const auto base = plan(c, {"11"}, true);
    createProfile(c, a, base);
    verifyLaunch(c, a);
    const auto first = text(state(c, a), "current");
    const auto old = releasePath(c, a, first);
    const Str locale = "/Mods/11/Test11/i18n/zh.json";
    require(QFileInfo(old + locale).isFile(), "first translation");
    require(state(c, a).value("previous").isNull(), "previous is null");
    require(QFileInfo(old + "/Mods/FarmMods.SaveLink/FarmMods.SaveLink.dll").isFile(), "save link");
    write(old + "/Mods/11/Test11/config.json", {{"setting", "user"}});
    write(old + "/Mods/11/Test11/extra.json", {{"extra", "sidecar"}});
    writeBytes(old + "/Mods/11/Test11/extra.dll", "Not an executable");
    const QByteArray slot = "Test_1111";
    writeBytes(c.saves + "/Test_1111/Test_1111", "<SaveGame/>");
    writeBytes(c.saves + "/Test_1111/SaveGameInfo", "<Farmer/>");
    write(c.home + "/save-links/" + sha(slot) + ".json",
          {{"slot", "Test_1111"}, {"steamAccount", ""}, {"profile", a}, {"packages", Obj{}}});

    const auto combo = plan(c, {"11", "12", "14", "15"}, true);
    require(combo.packages.size() == 4, "multiple additions");
    expectFailure([&] { plan(c, {"11", "12", "13"}, true); }, "single selection");
    // The two unchanged archives cannot be fetched. Success requires using
    // only their verified files from the previous deployment.
    const auto original = stored(c, "11"), translation = stored(c, "z901");
    require(QFile::rename(original, original + ".away"), "hide base");
    require(QFile::rename(translation, translation + ".away"), "hide translation");
    deploy(c, a, combo, first);
    const auto second = text(state(c, a), "current");
    const auto newer = releasePath(c, a, second);
    require(!QFileInfo(old + "/Mods").exists() && QFileInfo(old + "/profile.json").exists(), "retired payload");
    require(QFileInfo(newer + "/Mods/11/Test11/config.json").isFile(), "preserved config");
    require(QFileInfo(newer + "/Mods/11/Test11/extra.json").isFile(), "preserved extra data");
    require(!QFileInfo(newer + "/Mods/11/Test11/extra.dll").exists(), "unknown DLL excluded");
    require(QDir(c.home + "/backups/A/mod-data").entryList(QDir::Files).size() == 1, "unknown DLL backup");
    require(QDir(c.home + "/backups/A").entryList(QDir::Files).size() == 1, "save backup");
    expectFailure([&] { deploy(c, a, base, first); }, "outdated revision");

    dispatch(c, "create", {{"name", a}, {"target", b}, {"expected", second}, {"clone", true}});
    const auto clone = releasePath(c, b);
    QFile copy(clone + locale);
    require(copy.open(QFile::WriteOnly) && copy.write("damaged") == 7, "tamper clone");
    copy.close();
    require(read(newer + locale).value("hello").toString() == "你好", "clone independent");
    require(QFile::rename(translation + ".away", translation), "restore translation");
    deploy(c, b, combo, text(state(c, b), "current"));
    require(bytes(releasePath(c, b) + locale) == bytes(newer + locale), "repair translation alone");
    bool published = false;
    expectFailure([&] {
        deploy(c, a, base, second, "apply", {}, {}, {}, [&] { published = true; fail("publish failed"); });
    }, "failed publication");
    require(published && text(state(c, a), "current") == second, "publication failure kept live files");
    const auto marker = c.saves + "/steam_autocloud.vdf";
    expectFailure([&] {
        deploy(c, a, base, second, "apply", {}, {}, {}, [&] {
            writeBytes(marker, "\"accountid\" \"123\"");
        });
    }, "Steam account changed during publication");
    require(QFile::remove(marker) && text(state(c, a), "current") == second, "account switch kept live files");
    deploy(c, a, base, second, "rollback");
    require(text(state(c, a), "current") == first, "restore previous revision");
    require(!QFileInfo(old + "/Mods/11/Test11/config.json").isFile(), "rollback default settings");
    require(!QFileInfo(newer + "/Mods").exists(), "retire after rollback");
    deploy(c, a, plan(c, {"11"}, false), first);
    require(!QFileInfo(releasePath(c, a) + locale).exists(), "remove translation");
    require(QFile::rename(original + ".away", original), "restore base");
    verifyLaunch(c, a);
    verifyLaunch(c, b);
    const auto manifestPath = releasePath(c, b) + "/Mods/11/Test11/manifest.json";
    require(QFile::rename(manifestPath, manifestPath + ".away"), "hide manifest");
    expectFailure([&] { verifyLaunch(c, b); }, "missing component manifest at launch");
    require(QFile::rename(manifestPath + ".away", manifestPath), "restore manifest");
}

void gameDirectory(Context &c, const Str &bin)
{
    // Only inspect file version metadata. Never launch a process or rely on
    // the user's copy of SMAPI or Stardew Valley.
    Str runtime = bin + "/Qt6Core.dll";
    if (!QFileInfo(runtime).isFile()) runtime = QLibraryInfo::path(QLibraryInfo::BinariesPath) + "/Qt6Core.dll";
    for (const auto &file : {"StardewModdingAPI.dll", "Stardew Valley.dll"})
        staging::copyFile(runtime, c.game + "/" + file);
    writeBytes(c.game + "/StardewModdingAPI.exe", "fake");
    const auto options = gameHandle(c, "game.available", {}).value("rows").toArray();
    require(options.size() == 5 && options.at(1)["single"].toBool() && !options.at(3)["single"].toBool(),
            "game selection fields");
    Obj request{{"keys", Arr{"12", "14", "15"}}};
    const auto preview = gameHandle(c, "game.preview", request);
    expectFailure([&] { gameHandle(c, "game.install", request); }, "stamp missing");
    request["stamp"] = preview.value("stamp");
    const auto installed = gameHandle(c, "game.install", request);
    require(installed.value("rows").toArray().size() == 4, "game install with parent");
    expectFailure([&] { gameHandle(c, "game.preview", {{"keys", Arr{"13"}}}); }, "conflict with installed sibling");
    require(text(cliGame(c, "list", {}, false, false), "message").contains("Test.12"), "CLI list");
    cliGame(c, "install", {"11"}, true, false);
    require(gameHandle(c, "game.list", {}).value("rows").toArray().size() == 4, "CLI skips existing mod");
}
} // namespace

int main(int argc, char **argv)
{
    QCoreApplication app(argc, argv);
    try {
        require(argc == 2, "provide the sdv.exe directory");
        QTemporaryDir temp;
        require(temp.isValid(), "temporary directory");
        const auto bin = QFileInfo(app.arguments().at(1)).absoluteFilePath();
        Context c;
        c.home = temp.path();
        c.folder = temp.filePath("profiles");
        c.game = temp.filePath("game");
        c.saves = temp.filePath("saves");
        c.assets = bin + "/data";
        c.storage = loadStorage(c);
        require(c.storage.value("mode").toString() == "local", "isolated repository");
        verifyBundledMappings(c);
        fixtures(c);
        profiles(c);
        gameDirectory(c, bin);
        std::cout << "PASS native deployment\n";
    } catch (const Str &reason) {
        std::cerr << reason.toUtf8().constData() << std::endl;
        return 1;
    }
    return 0;
}
