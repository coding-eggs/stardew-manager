#pragma once

#include <QQuickWindow>

// Choose the scene graph once, before creating any QQuickWindow. Keep this
// local to the GUI so that sdv and the game inherit no renderer overrides.
inline void configureRendering(bool hardwareAcceleration)
{
#ifdef Q_OS_WIN
    if (!hardwareAcceleration && qEnvironmentVariableIsEmpty("QT_QUICK_BACKEND")
        && qEnvironmentVariableIsEmpty("QSG_RHI_BACKEND"))
        QQuickWindow::setSceneGraphBackend(QStringLiteral("software"));
#else
    Q_UNUSED(hardwareAcceleration)
#endif
}
