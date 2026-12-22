import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

Popup {
    id: panel
    required property var ui
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    focus: true
    padding: 22
    closePolicy: writing ? Popup.NoAutoClose : Popup.CloseOnEscape
    width: Math.min(ui.width - 40, updatesPage ? 788 : historyPage ? 700 : 550)
    height: Math.min(ui.height - 40, updatesPage ? 574 : historyPage ? 490 : 312)
    background: Rectangle { color: Theme.surface; radius: 17 }
    Overlay.modal: Rectangle { color: Theme.scrim }

    property string page: "updates"
    property string key
    property string error
    property var report: ({})
    property var review: ({})
    property bool started: false
    property string pending
    readonly property bool updatesPage: page === "updates"
    readonly property bool historyPage: page === "history"
    readonly property bool writing: ["apply", "install", "reinstall", "export"].includes(pending)
    readonly property int total: report.total || 0
    readonly property bool checking: !!report.running
    readonly property var options: report.options || ({})
    readonly property var current: (review.packages || [])[packages.currentIndex] || null
    readonly property var selection: current ? current.rows[versions.currentIndex] || null : null
    readonly property var intervals: [0, 6, 12, 24, 48, 168]
    readonly property var titles: ({updates:"模组更新", history:"历史版本", repair:"重新安装",
                                     repairAll:"全部重装", export:"导出原包与汉化"})

    function request(op, params) {
        if (bridge.busy || !bridge.run("mods." + op, params || {})) return false
        pending = op
        if (op !== "status") error = ""
        return true
    }
    function begin(mode, target) {
        if (bridge.busy) return
        page = mode
        key = target || ""
        error = ""
        review = {}
        if (updatesPage) {
            report = {running: checking, total: total}
            request("status")
        } else if (mode === "export") {
            request("export", {key:key})
        } else {
            request("inspect", {key:key, action:page})
        }
        if (!visible) open()
    }
    function showUpdates() { begin("updates", "") }
    function showVersion(key) { begin("history", key) }
    function reinstall(key) { begin("repair", key) }
    function reinstallAll() { begin("repairAll", "") }
    function showExport(key) { begin("export", key) }

    function setOption(field, value) {
        const next = Object.assign({}, options)
        next[field] = value
        request("preferences", {options:next})
    }
    function schedule(startup) {
        scheduleTimer.stop()
        const delay = startup && options.startup ? 2500 : options.hours * 3600000
        if (delay > 0) {
            scheduleTimer.interval = delay
            scheduleTimer.start()
        }
    }
    // Status queries never initiate a check. Only the normal live session
    // enables the startup and periodic timers.
    Timer {
        interval: 1000; repeat: true
        running: panel.ui.ready && !panel.started && panel.ui.panelsClosed
        onTriggered: if (!bridge.busy) panel.request("status")
    }
    Timer {
        id: scheduleTimer
        onTriggered: {
            if (!panel.ui.ready || panel.checking) return
            if (bridge.busy || !panel.ui.panelsClosed || !panel.request("check", {allProfiles:true})) {
                interval = 30000
                restart()
            }
        }
    }
    Timer {
        interval: panel.visible && panel.updatesPage ? 850 : 4500
        repeat: true; running: panel.checking
        onTriggered: if (!bridge.busy) panel.request("status")
    }
    Connections {
        target: bridge
        function onCompleted(op, result) {
            if (!op.startsWith("mods.")) return
            panel.pending = ""
            if (op === "mods.inspect") {
                panel.review = result
                packages.currentIndex = result.packages.length ? 0 : -1
                versions.selectInstalled()
            } else if (op === "mods.export" || result.refresh) {
                if (result.refresh) panel.report = Object.assign({}, panel.report, {total:0})
                panel.close()
                panel.ui.notify(result.message)
                if (result.folder) Qt.openUrlExternally(result.folder)
            } else {
                const finished = panel.checking && !result.running
                const initial = !panel.started
                panel.report = result
                panel.started = true
                if (result.running) scheduleTimer.stop()
                else if (finished || initial || op === "mods.preferences")
                    panel.schedule(initial && op === "mods.status")
                if (finished && !panel.visible && result.total > 0 && !result.notice)
                    panel.ui.notify("有 " + result.total + " 项模组更新可查看")
            }
        }
        function onFailed(op, message) {
            if (!op.startsWith("mods.")) return
            panel.pending = ""
            if (op === "mods.status" || op === "mods.check") {
                panel.started = true
                panel.report = Object.assign({}, panel.report, {running:false})
                panel.schedule(false)
            }
            if (panel.visible) panel.error = message
            else if (op !== "mods.status") panel.ui.notify(message)
        }
    }
    component Note: Type {
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        lineHeight: 1.3
        color: Theme.muted
        size: 13
    }
    component Choice: ComboBox {
        id: choice
        implicitHeight: 38
        font.family: S.face; font.pixelSize: 14
        contentItem: Type { text: choice.currentText; leftPadding: 5; rightPadding: 20 }
        background: Rectangle {
            radius: 8
            color: choice.enabled ? Theme.surface : Theme.paper
            border.color: choice.visualFocus ? Theme.green : Theme.line
        }
    }
    component Option: ActionButton {
        required property string option
        tinted: !!panel.options[option]
        glyph: tinted ? "check" : ""
        onClicked: panel.setOption(option, !tinted)
    }

    contentItem: ColumnLayout {
        spacing: 12
        RowLayout {
            spacing: 14
            Type { text: panel.titles[panel.page]; size: 21; strong: true }
            Type {
                Layout.fillWidth: true; color: Theme.muted
                text: session.profileName + "   ·   " + (panel.review.storage || bridge.info.storage || "")
            }
            ActionButton {
                glyph: "x"; flat: true; tip: "关闭"; implicitHeight: 30
                enabled: !panel.writing
                onClicked: panel.close()
            }
        }
        ColumnLayout {
            visible: panel.updatesPage
            Layout.fillWidth: true; Layout.fillHeight: true
            spacing: 12
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                enabled: !bridge.readOnly && !!panel.report.options && !panel.checking && !bridge.busy
                Option { option: "startup"; text: "启动时检查" }
                Option { option: "prepare"; text: "自动准备更新" }
                Option { option: "upstream"; text: "同时查 Nexus / GitHub" }
                Item { Layout.fillWidth: true }
                Choice {
                    id: intervalChoice
                    objectName: "updateInterval"
                    Layout.preferredWidth: 146
                    contentItem: Type {
                        text: intervalChoice.displayText
                        horizontalAlignment: Text.AlignHCenter
                    }
                    model: ["关闭定时", "每 6 小时", "每 12 小时", "每 24 小时", "每 2 天", "每 7 天"]
                    currentIndex: panel.intervals.indexOf(panel.options.hours)
                    onActivated: index => panel.setOption("hours", panel.intervals[index])
                }
            }
            Type {
                Layout.fillWidth: true; strong: true; color: Theme.deep
                text: panel.report.summary || "正在读取检查结果…"
            }
            ListView {
                id: changes
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true; spacing: 6
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { width: 6 }
                model: panel.report.changes || []
                delegate: Rectangle {
                    id: change
                    required property var modelData
                    width: changes.width - 9; height: body.implicitHeight + 20
                    radius: 9; color: Theme.paper
                    ColumnLayout {
                        id: body
                        x: 12; y: 10; width: parent.width - 24; spacing: 5
                        RowLayout {
                            spacing: 12
                            Type { Layout.fillWidth: true; strong: true; text: change.modelData.name }
                            Type {
                                Layout.maximumWidth: 200; latin: true
                                text: change.modelData.old + "  →  " + change.modelData.new
                            }
                            Type { text: change.modelData.source; color: Theme.muted; size: 13 }
                            Type {
                                text: change.modelData.status; strong: true
                                color: text === "待应用" ? Theme.green : Theme.warm
                            }
                            ActionButton {
                                visible: !!change.modelData.url; flat: true; glyph: "link"; tip: "原下载页"
                                implicitHeight: 26
                                onClicked: Qt.openUrlExternally(change.modelData.url)
                            }
                        }
                        Note { Layout.fillWidth: true; text: change.modelData.reason }
                    }
                }
                header: Note {
                    width: changes.width - 16; bottomPadding: text ? 8 : 0; color: Theme.warm
                    text: [panel.report.notice, ...(panel.report.issues || [])].filter(Boolean).join("\n")
                }
                footer: Note {
                    width: changes.width - 16; topPadding: 8
                    text: [panel.report.runtime, (panel.report.others || []).length ?
                           "还有更新待查看的配置   " + panel.report.others.join("、") : ""].filter(Boolean).join("\n")
                }
                Note {
                    visible: !changes.count && !panel.report.notice && !(panel.report.issues || []).length &&
                             !panel.report.runtime && !(panel.report.others || []).length
                    anchors.centerIn: parent; width: parent.width - 20
                    horizontalAlignment: Text.AlignHCenter
                    text: panel.checking ? "可以关闭此窗口，检查将在后台继续。" :
                          "自动检查涵盖所有配置。手动检查仅针对当前配置中已安装的模组。"
                }
            }
            Note {
                Layout.fillWidth: true
                text: "只应用通过兼容性检查的更新。确认后会同步到当前仓库，保留旧版和回滚清单。"
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 10
                ActionButton {
                    text: panel.checking ? "取消检查" : "检查新版"
                    enabled: !bridge.readOnly && !bridge.busy && !panel.report.stopping
                    onClicked: panel.request(panel.checking ? "cancel" : "check")
                }
                ActionButton {
                    text: "准备更新"; visible: (panel.report.changes || []).some(x => x.status === "发现新版")
                    enabled: !bridge.busy && !panel.checking
                    onClicked: panel.request("check", {prepare:true})
                }
                Item { Layout.fillWidth: true }
                ActionButton {
                    primary: true
                    text: "确认并应用" + (panel.report.ready ? " (" + panel.report.ready + ")" : "")
                    enabled: !bridge.busy && !session.dirty && !panel.checking && !!panel.report.ready
                    onClicked: panel.request("apply", {ticket:panel.report.ticket})
                }
            }
        }
        ColumnLayout {
            visible: panel.historyPage
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 11
            Choice {
                id: packages
                Layout.fillWidth: true
                model: panel.review.packages || []
                textRole: "label"
                enabled: count > 1 && !bridge.busy
                onActivated: versions.selectInstalled()
            }
            RowLayout {
                Layout.fillWidth: true; Layout.leftMargin: 14; Layout.rightMargin: 23; spacing: 10
                Type { text: "版本"; color: Theme.muted; Layout.fillWidth: true }
                Type { text: "状态"; color: Theme.muted; Layout.preferredWidth: 174 }
                Type { text: "文件 ID"; color: Theme.muted; Layout.preferredWidth: 100 }
                Type { text: "大小"; color: Theme.muted; Layout.preferredWidth: 90 }
            }
            ListView {
                id: versions
                Layout.fillHeight: true; Layout.fillWidth: true
                clip: true; spacing: 5
                model: panel.current ? panel.current.rows : []
                ScrollBar.vertical: ScrollBar { width: 6 }
                boundsBehavior: Flickable.StopAtBounds
                function selectInstalled() {
                    if (!panel.current) return
                    currentIndex = Math.max(0, panel.current.rows.findIndex(x => x.installed))
                    positionViewAtIndex(currentIndex, ListView.Contain)
                }
                delegate: AbstractButton {
                    id: version
                    required property var modelData
                    required property int index
                    width: versions.width - 9; height: 44
                    hoverEnabled: true; enabled: !panel.writing
                    leftPadding: 14; rightPadding: 14
                    Accessible.name: modelData.version + "  " + modelData.status
                    background: Rectangle {
                        radius: 8; color: version.ListView.isCurrentItem ? Theme.pale : version.hovered ? Theme.paper : Theme.surface
                        border.color: version.visualFocus ? Theme.green : "transparent"
                    }
                    contentItem: RowLayout {
                        spacing: 10
                        Type { Layout.fillWidth: true; text: version.modelData.version; latin: true; strong: true }
                        Type {
                            Layout.preferredWidth: 174; text: version.modelData.status
                            color: version.modelData.installed ? Theme.green : Theme.ink
                        }
                        Type { Layout.preferredWidth: 100; text: version.modelData.fileId; latin: true }
                        Type { Layout.preferredWidth: 90; text: version.modelData.size; latin: true }
                    }
                    onClicked: versions.currentIndex = index
                }
            }
            Type { Layout.fillWidth: true; text: panel.selection ? panel.selection.fileName : ""; color: Theme.muted }
            Note {
                Layout.fillWidth: true
                text: panel.review.warning || (panel.current && panel.current.missing ?
                      "请先补齐缺少的前置模组。" :
                      "安装指定版本只影响当前配置，自动补齐前置并保留回滚清单。仓库默认版本不变。")
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 8
                enabled: !bridge.busy
                ActionButton { text: "刷新"; onClicked: panel.showVersion(panel.key) }
                ActionButton { text: "导出原包与汉化"; enabled: !bridge.readOnly; onClicked: panel.showExport(panel.key) }
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "重新安装"; visible: !!panel.review.installed; enabled: !bridge.readOnly && !session.dirty
                    onClicked: panel.reinstall(panel.key)
                }
                ActionButton {
                    primary: true
                    text: panel.selection && panel.selection.installed ? "已安装" : "安装此版本"
                    enabled: !bridge.readOnly && !!panel.selection && !panel.selection.installed && !panel.current.missing &&
                             !panel.review.warning && !session.dirty
                    onClicked: panel.request("install", {key:panel.current.key,
                                            sha:panel.selection.sha, ticket:panel.review.ticket})
                }
            }
        }
        ColumnLayout {
            visible: !panel.historyPage && !panel.updatesPage
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 9
            Type {
                Layout.fillWidth: true; strong: true; size: 16
                text: panel.review.subject || ""
            }
            Note {
                visible: !!panel.review.ticket
                Layout.fillWidth: true; size: 14
                text: "将使用仓库默认版本替换所选范围内手动指定的版本，并重新获取已启用的配套汉化。"
                      + "\n\n保留模组设置、存档关联和回滚清单。请先退出游戏。"
            }
            Item { Layout.fillHeight: true }
            RowLayout {
                visible: !!panel.review.ticket
                Layout.alignment: Qt.AlignRight; spacing: 10
                enabled: !bridge.busy
                ActionButton { text: "取消"; onClicked: panel.close() }
                ActionButton {
                    primary: true; text: "确认重装"; enabled: !bridge.readOnly && !session.dirty
                    onClicked: panel.request("reinstall", {ticket:panel.review.ticket})
                }
            }
        }
        Note {
            visible: !!text
            Layout.fillWidth: true
            color: panel.error ? Theme.red : panel.writing ? Theme.green : Theme.warm
            maximumLineCount: 3; elide: Text.ElideRight
            text: panel.error || (panel.writing || panel.pending === "inspect" ?
                  (bridge.status || "正在读取仓库…") : session.dirty && panel.page !== "export" ?
                  "请先应用或撤销主界面中的更改，再修改此配置。" : "")
        }
    }
}
