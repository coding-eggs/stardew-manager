#include "preview.h"
#include "bridge.h"
#include "rendering.h"

#include <QGuiApplication>
#include <QFileInfo>
#include <QIcon>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QTimer>
#include <QUrl>

int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName("FarmMods2");
    QCoreApplication::setApplicationVersion(FARMMODS_VERSION);
    QGuiApplication::setWindowIcon(QIcon(":/FarmMods.ico"));
    QQuickStyle::setStyle("Basic");
    QQuickWindow::setTextRenderType(QQuickWindow::QtTextRendering);

    const auto args = app.arguments();
    const int index = args.indexOf("--capture");
    const int home = args.indexOf("--home");
    const bool demo = args.contains("--demo") || (index > 0 && !args.contains("--read-only") && home < 0);
    const bool readOnly = args.contains("--read-only") || index > 0;
    Preview session(nullptr, demo);
    Bridge bridge(&session, !demo, readOnly, home > 0 ? args.value(home+1) : QString{});
    configureRendering(bridge.hardwareAcceleration());
    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("session", &session);
    engine.rootContext()->setContextProperty("bridge", &bridge);
    const QString pack = args.size()==2 && args.last().endsWith(".fmpack", Qt::CaseInsensitive)
        ? QFileInfo(args.last()).absoluteFilePath() : QString{};
    engine.rootContext()->setContextProperty("startupPack", pack);
    engine.load(QUrl("qrc:/qml/Main.qml"));
    if (engine.rootObjects().isEmpty())
        return 2;

    // Capture the rendered Qt window, including popups, for design review.
    if (index > 0 && index+1 < args.size()) {
        auto window = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
        if (!window) return 3;
        window->resize(qBound(920, args.value(index+2, "1440").toInt(), 2200),
                       qBound(580, args.value(index+3, "900").toInt(), 1400));
        auto render = [=] {
            QTimer::singleShot(260, window, [=] {
                const auto scene = args.value(index+4);
                if (!scene.isEmpty())
                    QMetaObject::invokeMethod(window, "previewScene", Q_ARG(QVariant, scene));
            });
            QTimer::singleShot(1650, window, [=] {
                const auto shot = window->grabWindow();
                QCoreApplication::exit(!shot.isNull() && shot.save(args.at(index+1)) ? 0 : 4);
            });
        };
        if (demo) render();
        else {
            QObject::connect(&bridge, &Bridge::completed, window, [=](const QString &op, const QVariantMap &) {
                if (op == "snapshot") render();
            });
            QObject::connect(&bridge, &Bridge::failed, window, [](const QString &op, const QString &) {
                if (op == "snapshot") QCoreApplication::exit(6);
            });
            QTimer::singleShot(90000, window, [] { QCoreApplication::exit(5); });
        }
    }
    if (!demo) QTimer::singleShot(0, &bridge, [&] { bridge.run("snapshot", {}); });
    return app.exec();
}
