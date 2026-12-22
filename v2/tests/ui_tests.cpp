#include "preview.h"
#include "bridge.h"
#include "rendering.h"

#include <QColor>
#include <QGuiApplication>
#include <QImage>
#include <QJSValue>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickItem>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QSettings>
#include <QTest>
#include <QTemporaryDir>
#include <QFile>
#include <QDir>
#include <cmath>

namespace {

// ListView delegates and the popup overlay belong to the visual tree. Revisit
// that tree for each action because filtering can recycle or destroy delegates.
QQuickItem *findVisible(QQuickItem *item, const QString &name)
{
    if (!item->isVisible() || item->opacity() < 0.98)
        return nullptr;
    if (item->objectName() == name && item->width() > 0 && item->height() > 0) {
        const auto center = item->mapToScene(item->boundingRect().center());
        for (auto *parent = item->parentItem(); parent; parent = parent->parentItem()) {
            if (parent->clip() && !parent->contains(parent->mapFromScene(center)))
                return nullptr;
        }
        return item;
    }
    const auto children = item->childItems();
    for (auto *child : children)
        if (auto *match = findVisible(child, name))
            return match;
    return nullptr;
}

bool click(QQuickWindow *window, const QString &name)
{
    QPoint pos;
    const bool ready = QTest::qWaitFor([&] {
        auto *target = findVisible(window->contentItem(), name);
        if (!target || !target->isEnabled())
            return false;
        pos = target->mapToScene(target->boundingRect().center()).toPoint();
        return QRect(QPoint(), window->size()).contains(pos);
    }, 5500);
    if (ready)
        QTest::mouseClick(window, Qt::LeftButton, Qt::NoModifier, pos);
    return ready;
}

QString focusedKey(QQuickWindow *window)
{
    auto value = window->property("focused");
    if (value.metaType() == QMetaType::fromType<QJSValue>())
        value = value.value<QJSValue>().toVariant();
    return value.toMap().value("key").toString();
}

double luminance(const QColor &color)
{
    const auto linear = [](double v) {
        return v <= 0.04045 ? v / 12.92 : std::pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * linear(color.redF()) + 0.7152 * linear(color.greenF()) + 0.0722 * linear(color.blueF());
}

// Read the actual controls, so a static light field in a dark window fails too.
bool searchHasDarkContrast(QQuickWindow *window)
{
    auto *search = findVisible(window->contentItem(), "search");
    auto *field = search ? search->property("background").value<QQuickItem *>() : nullptr;
    if (!field)
        return false;
    const auto ink = search->property("color").value<QColor>();
    const auto fill = field->property("color").value<QColor>();
    return ink.isValid() && fill.isValid() && luminance(fill) < 0.15
        && (luminance(ink) + 0.05) / (luminance(fill) + 0.05) >= 4.5;
}

bool primaryInkMatches(QQuickWindow *window, const QColor &expected)
{
    const auto matches = [&](const QString &name, const char *property) {
        auto *item = findVisible(window->contentItem(), name);
        return item && item->property(property).value<QColor>() == expected;
    };
    return matches("launchButton", "foreground") && matches("review", "foreground")
        && matches("tick-3753", "ink") && matches("tick-7286", "ink");
}

QString selectionGlyph(QQuickWindow *window, const QString &key)
{
    auto *mark = findVisible(window->contentItem(), "tick-" + key);
    return mark ? mark->property("glyph").toString() : QString{};
}

// A bound glyph can still render as a blank square. Check for ink inside
// the filled box, away from its border, at the window's actual pixel ratio.
bool hasSelectionInk(QQuickWindow *window, const QString &key)
{
    auto *mark = findVisible(window->contentItem(), "tick-" + key);
    if (!mark) return false;
    const auto center = mark->mapToScene(mark->boundingRect().center());
    const auto frame = window->grabWindow();
    // A raster grab can return physical pixels with a default image DPR.
    const auto scale = qreal(frame.width()) / window->width();
    const auto area = QRectF((center - QPointF(6, 6)) * scale, QSizeF(12, 12) * scale).toRect();
    if (frame.isNull() || !frame.rect().contains(area)) return false;
    int ink = 0;
    const auto fill = luminance(frame.pixelColor(area.topLeft()));
    for (int y = area.top(); y <= area.bottom(); ++y)
        for (int x = area.left(); x <= area.right(); ++x)
            if (std::abs(luminance(frame.pixelColor(x, y)) - fill) > 0.25)
                ++ink;
    return ink >= 5;
}

bool sveIdsAligned(QQuickWindow *window)
{
    // Grandpa's Farm has its own file key but shares SVE's Nexus mod ID.
    auto *mainId = findVisible(window->contentItem(), "modId-3753");
    auto *farmId = findVisible(window->contentItem(), "modId-f136000");
    for (auto *id : {mainId, farmId})
        if (!id || id->property("text").toString() != "3753" || id->property("truncated").toBool())
            return false;
    return std::abs(mainId->mapToScene(mainId->boundingRect().center()).x()
                    - farmId->mapToScene(farmId->boundingRect().center()).x()) < 1.0;
}

} // namespace

#define CHECK(expr) do { if (!(expr)) { qCritical() << "Failed" << #expr << __LINE__; return 1; } } while (0)
#define WAIT(expr) CHECK(QTest::qWaitFor([&] { return (expr); }, 8000))

int main(int argc, char **argv)
{
    QGuiApplication app(argc, argv);
    QQuickStyle::setStyle("Basic");
    QQuickWindow::setTextRenderType(QQuickWindow::QtTextRendering);
    const bool live = app.arguments().value(1) == "--live";
    QTemporaryDir temp;
    CHECK(temp.isValid());
    if (live) {
        qputenv("APPDATA", temp.path().toLocal8Bit());
        qputenv("LOCALAPPDATA", temp.path().toLocal8Bit());
        qputenv("SDV_GAME", (temp.path() + "/game").toLocal8Bit());
        QFile prefs(temp.filePath("update-settings.json"));
        CHECK(prefs.open(QIODevice::WriteOnly));
        prefs.write(R"({"startup":false,"hours":0,"prepare":false,"upstream":false})");
        prefs.close();
    }
    Preview session(nullptr, !live);
    Bridge bridge(&session, live, false, temp.path(), app.arguments().value(2));
    CHECK(bridge.hardwareAcceleration());
    configureRendering(bridge.hardwareAcceleration());
    QObject::connect(&bridge, &Bridge::failed, &app,
                     [](const QString &op, const QString &error){ qWarning() << op << error; });
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("bridge", &bridge);
    engine.rootContext()->setContextProperty("session", &session);
    engine.rootContext()->setContextProperty("startupPack", QString{});
    engine.load(QUrl("qrc:/qml/Main.qml"));
    CHECK(!engine.rootObjects().isEmpty());
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
    CHECK(window);
    window->resize(1320, 840);
    CHECK(QTest::qWaitForWindowExposed(window));
#ifdef Q_OS_WIN
    if (qEnvironmentVariableIsEmpty("QT_QUICK_BACKEND") && qEnvironmentVariableIsEmpty("QSG_RHI_BACKEND"))
        CHECK(window->rendererInterface()->graphicsApi() != QSGRendererInterface::Software);
#endif
    if (live) {
        CHECK(bridge.run("snapshot", {}));
        CHECK(QTest::qWaitFor([&] { return bridge.loaded() && !bridge.busy(); }, 15000));
        CHECK(session.profiles().isEmpty() && session.catalog().isEmpty());
    }
    const auto originalColor = window->color();
    CHECK(!window->property("darkMode").toBool() && luminance(originalColor) > 0.5);
    if (app.arguments().contains("--hover")) {
        // Use the offscreen platform so desktop mouse input cannot replace test moves.
        auto *create = findVisible(window->contentItem(), "newProfile");
        auto *launch = findVisible(window->contentItem(), "launchButton");
        CHECK(create && launch);
        for (int i = 0; i < 16; ++i) {
            auto *target = (i % 2) ? launch : create;
            auto *other = (i % 2) ? create : launch;
            QTest::mouseMove(window, target->mapToScene(target->boundingRect().center()).toPoint());
            QTest::qWait(25);
            CHECK(target->property("hovered").toBool() && !other->property("hovered").toBool());
            CHECK(window->isExposed() && window->color() == originalColor && !session.dirty());
        }
        return 0;
    }
    CHECK(click(window, "settingsButton"));
    if (live) {
        WAIT(findVisible(window->contentItem(), "hardwareToggle"));
        auto *toggle = findVisible(window->contentItem(), "hardwareToggle");
        CHECK(toggle && toggle->property("text").toString() == "已开启");
        const auto api = window->rendererInterface()->graphicsApi();
        CHECK(click(window, "hardwareToggle"));
        CHECK(!bridge.hardwareAcceleration() && toggle->property("text").toString() == "已关闭");
        CHECK(window->rendererInterface()->graphicsApi() == api);
        CHECK(click(window, "hardwareToggle"));
        CHECK(bridge.preference("hardwareAcceleration", false));
    }
    CHECK(click(window, "darkModeToggle"));
    WAIT(window->property("darkMode").toBool() && luminance(window->color()) < 0.15);
    WAIT(searchHasDarkContrast(window));
    const QSettings preferences(temp.filePath("qt-ui.ini"), QSettings::IniFormat);
    CHECK(preferences.contains("dark") == live);
    CHECK(preferences.value("dark", false).toBool() == live);
    CHECK(bridge.preference("dark", false) == live);
    CHECK(click(window, "darkModeToggle"));
    WAIT(!window->property("darkMode").toBool() && window->color() == originalColor);
    CHECK(!bridge.preference("dark", false));
    QTest::keyClick(window, Qt::Key_Escape);
    WAIT(window->property("panelsClosed").toBool());
    CHECK(!session.dirty());
    // Clicking the chevron only reveals the recipe, including when the live
    // repository is empty. A separate action chooses it for a new profile.
    const auto before = session.selected();
    window->resize(1320, 900);
    CHECK(click(window, "presets"));
    CHECK(click(window, "presetArrow-light"));
    WAIT(findVisible(window->contentItem(), "usePreset-light"));
    for (const auto &key : QStringList{"239", "541", "7098", "2736"}) {
        auto *name = findVisible(window->contentItem(), "presetName-" + key);
        CHECK(name && !name->property("text").toString().isEmpty() && name->property("text").toString()!=key);
        auto *id = findVisible(window->contentItem(), "presetId-" + key);
        CHECK(id && id->property("text").toString()=="ID "+key);
        CHECK(bool(findVisible(window->contentItem(), "presetMissing-" + key))==live);
    }
    CHECK(click(window, "preset-auto"));
    WAIT(findVisible(window->contentItem(), "usePreset-auto") && !findVisible(window->contentItem(), "usePreset-light"));
    CHECK(click(window, "presetArrow-auto"));
    WAIT(!findVisible(window->contentItem(), "usePreset-auto"));
    CHECK(click(window, "presetArrow-grandpa"));
    WAIT(findVisible(window->contentItem(), "usePreset-grandpa"));
    auto *farm = findVisible(window->contentItem(), "presetName-f136000");
    CHECK(farm && farm->property("text").toString()=="爷爷的农场");
    CHECK(window->property("view").toString()=="presets" && session.selected()==before && !session.dirty());
    CHECK(click(window, "usePreset-grandpa"));
    WAIT(findVisible(window->contentItem(), "createName"));
    CHECK(findVisible(window->contentItem(), "createName")->property("text").toString()=="爷爷的农场");
    CHECK(click(window, "choosePreset"));
    WAIT(findVisible(window->contentItem(), "presetArrow-triple"));
    CHECK(click(window, "presetArrow-triple"));
    WAIT(findVisible(window->contentItem(), "usePreset-triple"));
    for (const auto &key : session.presets().last().toMap().value("roots").toStringList())
        CHECK(findVisible(window->contentItem(), "presetName-" + key));
    if (app.arguments().value(1) == "--capture-presets") {
        window->setProperty("darkMode", true);
        QTest::qWait(250);
        CHECK(window->grabWindow().save(app.arguments().value(2)));
        return 0;
    }
    QTest::keyClick(window, Qt::Key_Escape);
    WAIT(window->property("panelsClosed").toBool());
    window->resize(1320, 840);
    CHECK(session.selected()==before && !session.dirty());
    if (live) CHECK(session.catalog().isEmpty());
    if (live) {
        CHECK(click(window, "newProfile"));
        WAIT(findVisible(window->contentItem(), "createName"));
        auto *field = findVisible(window->contentItem(), "createName");
        CHECK(field->setProperty("text", "测试配置"));
        CHECK(click(window, "createConfirm"));
        WAIT(!bridge.busy() && session.profileName() == "测试配置");
        const auto revision = session.revision();
        CHECK(!revision.isEmpty() && session.chinese());
        CHECK(QFile::exists(temp.filePath("profiles/测试配置/state.json")));
        // A user click while the low-priority update poll is running must
        // be executed exactly once and after the poll's own reply.
        CHECK(bridge.run("mods.status", {}));
        CHECK(bridge.run("plan", {{"roots", QStringList{}}, {"chinese", false}}));
        CHECK(!bridge.run("plan", {}));
        WAIT(!bridge.busy());
        CHECK(click(window, "zhToggle"));
        WAIT(session.dirty());
        CHECK(click(window, "review"));
        CHECK(click(window, "applyDraft"));
        CHECK(QTest::qWaitFor([&] { return !bridge.busy() && session.revision()!=revision; }, 15000));
        CHECK(!session.dirty() && !session.chinese());
        CHECK(click(window, "summary"));
        CHECK(click(window, "rollback"));
        CHECK(click(window, "rollbackConfirm"));
        CHECK(QTest::qWaitFor([&] { return !bridge.busy() && session.chinese(); }, 15000));
        CHECK(click(window, "summary"));
        CHECK(click(window, "clone"));
        CHECK(click(window, "createConfirm"));
        WAIT(!bridge.busy() && session.profiles().size()==2);
        CHECK(session.profileName()=="测试配置 副本");
        CHECK(click(window, "profile-0"));
        WAIT(!bridge.busy() && session.profileName()=="测试配置");
        // A real worker and a disposable two-farm SMAPI archive. No game data
        // or external archive is opened by this test.
        const auto root=temp.filePath("StardewValley/Saves");
        for (const auto &id : QStringList{"12345","12346"}) {
            const auto folder=root+"/Clover_"+id;
            CHECK(QDir().mkpath(folder));
            QFile main(folder+"/Clover_"+id),info(folder+"/SaveGameInfo");
            CHECK(main.open(QIODevice::WriteOnly)&&info.open(QIODevice::WriteOnly));
            main.write("<SaveGame><player><name>Demo</name><farmName>Clover</farmName></player>"
                       "<uniqueIDForThisGame>"+id.toUtf8()+"</uniqueIDForThisGame><year>4</year>"
                       "<currentSeason>spring</currentSeason><dayOfMonth>23</dayOfMonth><map>Custom_Ridgeside_Test</map></SaveGame>");
            info.write("<Farmer><name>Demo</name><farmName>Clover</farmName><yearForSaveGame>4</yearForSaveGame>"
                       "<seasonForSaveGame>0</seasonForSaveGame><dayOfMonthForSaveGame>23</dayOfMonthForSaveGame></Farmer>");
        }
        const auto archive=temp.filePath("game/save-backups/SMAPI - Stardew Valley.zip");
        CHECK(QDir().mkpath(QFileInfo(archive).absolutePath()));
        QProcess zip;
        zip.setWorkingDirectory(root);
        zip.start(app.arguments().value(2)+"/data/7zip/7z.exe",{"a","-tzip",archive,"."});
        CHECK(zip.waitForFinished() && zip.exitCode()==0);
        window->resize(920,580);
        window->setProperty("darkMode",true);
        CHECK(QMetaObject::invokeMethod(window,"previewScene",Q_ARG(QVariant,QString("saves"))));
        WAIT(!bridge.busy());
        CHECK(click(window,"backupHistoryButton"));
        auto *history=window->findChild<QObject *>("backupHistory");
        CHECK(history);
        WAIT(!bridge.busy()&&history->property("valid").toBool());
        WAIT(findVisible(window->contentItem(),"copyFromBackup"));
        if (app.arguments().size()==4) {
            QTest::qWait(220);
            CHECK(window->grabWindow().save(app.arguments().value(3)));
        }
        for (const auto &action:QStringList{"deleteBackup","exportBackup","replaceFromBackup"}) {
            CHECK(click(window,action));
            CHECK(click(window,"cancelBackupAction"));
            CHECK(QFileInfo::exists(archive));
        }
        CHECK(click(window,"copyFromBackup"));
        CHECK(click(window,"confirmBackupAction"));
        WAIT(!bridge.busy()&&!history->property("visible").toBool());
        CHECK(QDir(root).entryList(QDir::Dirs|QDir::NoDotAndDotDot).size()==3);
        return 0;
    }
    WAIT(focusedKey(window) == "3753");
    WAIT(primaryInkMatches(window, Qt::white));
    const auto sveGlyph = [&] { return selectionGlyph(window, "3753"); };
    WAIT(sveGlyph() == "minus" && selectionGlyph(window, "7286") == "check");
    CHECK(hasSelectionInk(window, "3753") && hasSelectionInk(window, "7286"));

    CHECK(click(window, "row-5787"));
    WAIT(focusedKey(window) == "5787");
    CHECK(!session.dirty());
    CHECK(click(window, "pick-169"));
    WAIT(session.added() == QStringList{"169"});
    CHECK(session.selected().contains("169"));

    // Switching appearance while editing a draft must preserve the selection.
    CHECK(click(window, "themeShortcut"));
    WAIT(window->property("darkMode").toBool() && searchHasDarkContrast(window));
    WAIT(primaryInkMatches(window, QColor("#09291d")));
    CHECK(hasSelectionInk(window, "3753") && hasSelectionInk(window, "7286"));
    CHECK(session.dirty() && session.added() == QStringList{"169"});
    CHECK(click(window, "themeShortcut"));
    WAIT(window->color() == originalColor);
    WAIT(primaryInkMatches(window, Qt::white));
    CHECK(session.dirty() && session.added() == QStringList{"169"});

    CHECK(click(window, "profile-1"));
    WAIT(session.current() == 1);
    CHECK(!session.dirty() && !session.selected().contains("169"));
    CHECK(click(window, "profile-0"));
    WAIT(session.current() == 0 && session.added() == QStringList{"169"});

    CHECK(click(window, "review"));
    WAIT(window->property("view").toString() == "changes");
    CHECK(session.dirty());
    CHECK(click(window, "applyDraft"));
    WAIT(!session.dirty() && session.selected().contains("169"));
    WAIT(!findVisible(window->contentItem(), "applyDraft"));

    CHECK(click(window, "search"));
    for (char digit : QByteArray("7286"))
        QTest::keyClick(window, digit);
    WAIT(focusedKey(window) == "7286");
    WAIT(!findVisible(window->contentItem(), "row-3753"));
    QTest::keyClick(window, Qt::Key_Escape);
    CHECK(click(window, "expand-3753"));
    WAIT(sveIdsAligned(window));
    WAIT(findVisible(window->contentItem(), "mode-f136000"));
    CHECK(findVisible(window->contentItem(), "mode-f136000")->property("single").toBool());
    WAIT(findVisible(window->contentItem(), "mode-f127365"));
    CHECK(!findVisible(window->contentItem(), "mode-f127365")->property("single").toBool());

    // Select all fills an empty radio group with its first available option.
    // The detail action remains an explicit removal, even for a partial group.
    const auto sveComplete = [&](const QString &farm) {
        QStringList expected{"f127365", "7000", "5969", "9372", farm};
        auto actual = session.added();
        expected.sort();
        actual.sort();
        return sveGlyph() == "check" && actual == expected && session.removed().isEmpty();
    };
    WAIT(sveGlyph() == "minus");
    CHECK(click(window, "detailToggle"));
    WAIT(sveGlyph() == "plus" && session.removed() == QStringList{"3753"});
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "minus" && !session.dirty());
    CHECK(click(window, "pick-3753"));
    WAIT(sveComplete("f135999"));
    CHECK(hasSelectionInk(window, "3753"));
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "plus" && session.added().isEmpty() && session.removed() == QStringList{"3753"});
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "minus" && !session.dirty());

    // Filtering to one selected child must not hide the missing multi-select
    // options from the aggregate mark or limit the parent's action.
    CHECK(click(window, "pick-f136000"));
    CHECK(click(window, "pick-9372"));
    WAIT(session.selected().contains("f136000") && session.selected().contains("9372") && sveGlyph() == "minus");
    CHECK(click(window, "search"));
    for (char digit : QByteArray("9372"))
        QTest::keyClick(window, digit);
    WAIT(findVisible(window->contentItem(), "row-9372")
         && !findVisible(window->contentItem(), "row-f136000") && sveGlyph() == "minus");
    CHECK(click(window, "pick-3753"));
    WAIT(sveComplete("f136000"));
    CHECK(click(window, "search"));
    QTest::keyClick(window, Qt::Key_Escape);
    // Clearing the only farm makes the parent partial again. A new
    // select-all chooses Frontier Farm, not the previously cleared map.
    CHECK(click(window, "pick-f136000"));
    WAIT(sveGlyph() == "minus" && session.added().size() == 4 && !session.selected().contains("f136000"));
    CHECK(click(window, "pick-3753"));
    WAIT(sveComplete("f135999"));
    CHECK(click(window, "pick-f136001"));
    WAIT(sveComplete("f136001"));
    CHECK(click(window, "pick-7000"));
    WAIT(sveGlyph() == "minus");
    CHECK(click(window, "pick-3753"));
    WAIT(sveComplete("f136001"));
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "plus" && session.added().isEmpty() && session.removed() == QStringList{"3753"});
    session.revert();
    WAIT(sveGlyph() == "minus" && !session.dirty());

    CHECK(click(window, "row-f136000"));
    WAIT(focusedKey(window) == "f136000");
    CHECK(!session.dirty());
    window->resize(920, 660);
    WAIT(window->width() == 920 && sveIdsAligned(window));
    CHECK(click(window, "expand-3753"));
    WAIT(!findVisible(window->contentItem(), "row-f136000"));
    CHECK(session.selected().contains("169"));

    // A collapsed group with no radio choices follows the same two clicks.
    CHECK(click(window, "pick-5787"));
    WAIT(selectionGlyph(window, "5787") == "check" && session.added().size() == 6);
    CHECK(click(window, "pick-5787"));
    WAIT(selectionGlyph(window, "5787") == "plus" && session.added().isEmpty()
         && session.removed() == QStringList{"5787"});
    session.revert();
    WAIT(!session.dirty() && selectionGlyph(window, "5787") == "minus");

    // The game-directory picker has a separate draft and a flat list.
    auto *game = window->findChild<QObject *>("gamePanel");
    CHECK(game && game->setProperty("adding", true));
    QVariantList rows{session.entry("169"), session.entry("3753")};
    rows.append(session.entry("3753").value("children").toList());
    for (auto &value : rows) {
        auto row = value.toMap();
        row["code"] = row.value("key");
        row["source"] = row.value("original");
        value = row;
    }
    CHECK(game->setProperty("snapshot", QVariantMap{{"rows", rows}}));
    const auto gameToggle = [game](const QString &key) {
        return QMetaObject::invokeMethod(game, "toggle", Q_ARG(QVariant, key));
    };
    const auto gameKeys = [game]() {
        auto value = game->property("selected");
        if (value.metaType() == QMetaType::fromType<QJSValue>())
            value = value.value<QJSValue>().toVariant();
        return value.toStringList();
    };
    const auto gameComplete = [&](const QString &farm) {
        QStringList expected{"169", "3753", "f127365", "7000", "5969", "9372", farm};
        auto actual = gameKeys();
        expected.sort();
        actual.sort();
        return actual == expected;
    };
    CHECK(gameToggle("169") && gameToggle("f136000") && gameToggle("3753"));
    CHECK(gameComplete("f136000"));
    CHECK(gameToggle("f136000") && gameKeys().size() == 6 && !gameKeys().contains("f136000"));
    CHECK(gameToggle("3753") && gameComplete("f135999"));
    CHECK(gameToggle("3753") && gameKeys() == QStringList{"169"});
    CHECK(gameToggle("3753") && gameKeys().size() == 2 && gameKeys().contains("3753"));
    CHECK(gameToggle("3753") && gameComplete("f135999"));
    CHECK(!session.dirty());

    // A legacy profile can have a child as its only root. Manual-only
    // files and files unavailable in this profile must not prevent completion.
    auto parent = session.entry("3753");
    auto missingFarm = session.entry("f135999");
    auto manual = session.entry("7000");
    auto absent = session.entry("5969");
    missingFarm["available"] = false;
    manual["manual"] = true;
    absent["available"] = false;
    parent["children"] = QVariantList{missingFarm, session.entry("f136000"), manual, absent, session.entry("f127365")};
    const QVariantMap legacy{{"name", "legacy"}, {"roots", QStringList{"f136000"}}};
    session.sync({{"catalog", QVariantList{parent}}, {"profiles", QVariantList{legacy}}});
    WAIT(sveGlyph() == "minus");
    CHECK(!session.dirty() && session.selected() == QStringList{"f136000"});
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "check" && session.selected().contains("f136000")
         && session.selected().contains("f127365") && !session.selected().contains("7000")
         && !session.selected().contains("5969"));
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "plus" && session.selected().isEmpty());
    // When the first listed map is unavailable, skip to the first usable one.
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "minus" && session.selected() == QStringList{"3753"});
    CHECK(click(window, "pick-3753"));
    WAIT(sveGlyph() == "check" && session.selected().size() == 3
         && session.selected().contains("f136000") && session.selected().contains("f127365")
         && !session.selected().contains("f135999"));

    // Only exercise the display text in the demo. Activating an option in
    // a live window would persist the new schedule.
    CHECK(QMetaObject::invokeMethod(window, "previewScene", Q_ARG(QVariant, QString("dark-updates"))));
    WAIT(findVisible(window->contentItem(), "updateInterval"));
    auto *interval = findVisible(window->contentItem(), "updateInterval");
    auto *label = interval->property("contentItem").value<QQuickItem *>();
    auto *arrows = interval->property("indicator").value<QQuickItem *>();
    CHECK(label && arrows && interval->property("count").toInt() == 6);
    CHECK(label->property("horizontalAlignment").toInt() == Qt::AlignHCenter);
    CHECK(label->property("leftPadding").toReal() == label->property("rightPadding").toReal());
    CHECK(label->x() + label->width() <= arrows->x() + 1);
    for (int i = 0; i < interval->property("count").toInt(); ++i) {
        CHECK(interval->setProperty("currentIndex", i));
        WAIT(!label->property("text").toString().isEmpty()
             && label->property("text") == interval->property("currentText")
             && !label->property("truncated").toBool());
    }
    QTest::keyClick(window, Qt::Key_Escape);
    WAIT(window->property("panelsClosed").toBool());
    CHECK(QMetaObject::invokeMethod(window, "previewScene", Q_ARG(QVariant, QString("saves"))));
    auto *saves = window->findChild<QObject *>("saveManager");
    CHECK(saves && saves->property("visible").toBool());
    QVariantMap record{{"key","Demo_12345"},{"slot","Demo_12345"},{"account","67890"},{"stamp","one"},
                       {"live",true},{"cached",true},{"readonly",true},{"recoverable",true},{"complete",false},
                       {"farm","Clover · Demo"},{"label","Steam · 7890"},{"progress","第 4 年  春 23 日"},
                       {"linked",""},{"missing",QVariantList{}},{"modified","2026-01-01 12:00"},
                       {"status","主档在缓存"},{"hint","本地主档不可用，已找到同账号的 Steam 缓存。"}};
    const auto showSlot = [&] {
        bridge.completed("saves.list", {{"profiles",session.profiles()},{"rows",QVariantList{record}},
                                        {"current","Steam · 7890"},{"revisions",QVariantMap{}}});
    };
    showSlot();
    WAIT(saves->property("canRecover").toBool() && !saves->property("writable").toBool());
    CHECK(click(window, "restoreSaveButton"));
    WAIT(findVisible(window->contentItem(), "confirmRestoreSave"));
    if (app.arguments().value(1) == "--capture-recovery") {
        QTest::qWait(250);
        CHECK(window->grabWindow().save(app.arguments().value(2)));
    }
    CHECK(click(window, "cancelRestoreSave"));
    WAIT(!findVisible(window->contentItem(), "confirmRestoreSave"));
    CHECK(click(window, "restoreSaveButton"));
    record["stamp"] = "changed";
    showSlot();
    CHECK(click(window, "confirmRestoreSave"));
    WAIT(saves->property("notice").toString().contains("重新确认"));
    record["live"] = false;
    record["recoverable"] = false;
    showSlot();
    WAIT(!findVisible(window->contentItem(), "restoreSaveButton") && !saves->property("canRecover").toBool());
    return 0;
}
