pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

Popup {
    id: panel
    objectName: "saveManager"
    required property var ui
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    focus: true
    closePolicy: bridge.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    width: Math.min(ui.width - 40, 1020)
    height: Math.min(ui.height - 40, 654)
    padding: 22
    background: Rectangle { color: Theme.surface; radius: 17 }
    Overlay.modal: Rectangle { color: Theme.scrim }

    property var snapshot: ({})
    property string notice
    property bool failed: false
    property bool awaitingLoad: false
    property string action
    readonly property var rows: {
        const all = snapshot.rows || []
        const index = filter.currentIndex
        if (index === 1) return all.filter(r => r.live)
        if (index === 2) return all.filter(r => r.cached)
        if (index === 3) return all.filter(r => r.linked === session.profileName)
        const account = index >= 4 && snapshot.accounts ? snapshot.accounts[index - 4] : null
        return account ? all.filter(r => r.account === account.uid) : all
    }
    readonly property var selected: rows[list.currentIndex] || null
    readonly property var missing: selected && selected.missing[destination.currentIndex] || []
    readonly property bool writable: !!selected && !selected.readonly && !bridge.busy && !bridge.readOnly
    readonly property bool canAssign: writable && selected.complete && destination.currentIndex >= 0
    readonly property bool recoveryCandidate: selected?.recoverable === true && selected.live && selected.cached
    readonly property bool canRecover: recoveryCandidate && !bridge.busy && !bridge.readOnly
    readonly property string backupFolder: snapshot.backup
        ? snapshot.backup.replace(/[/\\][^/\\]+$/, "") : snapshot.backups || ""
    readonly property string warning: missing.length ? "目标配置缺少 " + missing.join("、") : ""

    function request(op, approved) {
        if (bridge.busy) return
        let args = {}
        if (op === "restore") {
            if (!canRecover || !approved || approved.key !== selected.key ||
                approved.account !== selected.account || approved.stamp !== selected.stamp) {
                failed = true
                notice = "存档或账号已变化，请刷新后重新确认。"
                return
            }
            args = {key: approved.key, stamp: approved.stamp, account: approved.account}
        } else if (op !== "list") {
            if (!writable) return
            args = {key:selected.key, stamp:selected.stamp, account:selected.account,
                    target:destination.currentText, targetRevision:snapshot.revisions[destination.currentText] || ""}
        }
        failed = false
        notice = ""
        if (!bridge.run("saves." + op, args)) {
            failed = true
            notice = "无法连接本地引擎，请重新加载仓库。"
        }
    }
    function ask(op) {
        action = op
        confirm.open()
    }
    BackupHistory {
        id: history
        ui: panel.ui
        profiles: panel.snapshot.profiles || []
        account: panel.snapshot.current || ""
    }
    onOpened: {
        snapshot = {}
        awaitingLoad = bridge.busy
        if (!awaitingLoad) request("list")
    }
    Connections {
        target: bridge
        function onStateChanged() {
            if (panel.visible && panel.awaitingLoad && !bridge.busy) {
                panel.awaitingLoad = false
                panel.request("list")
            }
        }
        function onCompleted(op, result) {
            if (!panel.visible || !op.startsWith("saves.")) return
            if (op === "saves.history" || op.endsWith("Backup") && op !== "saves.restoreBackup") return
            if (op === "saves.restoreBackup") history.close()
            const previous = panel.selected ? panel.selected.key : ""
            const scope = filter.currentText
            const profile = destination.currentText || session.profileName
            panel.snapshot = result
            filter.currentIndex = Math.max(0, filter.model.indexOf(scope))
            destination.currentIndex = Math.max(0, result.profiles.indexOf(profile))
            if (result.selected && !panel.rows.some(r => r.key === result.selected)) filter.currentIndex = 0
            const index = panel.rows.findIndex(r => r.key === (result.selected || previous))
            list.currentIndex = panel.rows.length ? Math.max(0, index) : -1
            if (list.currentIndex >= 0) list.positionViewAtIndex(list.currentIndex, ListView.Contain)
            panel.failed = false
            panel.notice = result.message || ""
        }
        function onFailed(op, error) {
            if (!panel.visible || !op.startsWith("saves.")) return
            if (history.visible) return
            panel.failed = true
            panel.notice = error
        }
    }

    component Choice: ComboBox {
        id: choice
        implicitHeight: 38
        implicitWidth: 174
        font.family: S.face
        font.pixelSize: 14
        contentItem: Type {
            text: choice.currentText
            leftPadding: 5
            rightPadding: 18
            color: choice.enabled ? Theme.ink : Theme.muted
        }
        background: Rectangle {
            radius: 8; color: choice.enabled ? Theme.surface : Theme.paper
            border.color: choice.activeFocus ? Theme.green : Theme.line
        }
    }
    component Line: RowLayout {
        property var entry
        spacing: 10
        Type { Layout.fillWidth: true; strong: !!parent.entry; text: parent.entry ? parent.entry.farm : "农场 · 玩家" }
        Type { Layout.preferredWidth: 108; text: parent.entry ? parent.entry.progress || "—" : "游戏进度"; size: 13 }
        Type { Layout.preferredWidth: 128; text: parent.entry ? parent.entry.label : "Steam 账号"; size: 13 }
        Type {
            Layout.preferredWidth: 112
            text: !parent.entry ? "关联配置" : parent.entry.readonly ? "只读" : parent.entry.linked || "未分配"
            color: parent.entry && parent.entry.linked === session.profileName ? Theme.green : Theme.ink
        }
        Type { Layout.preferredWidth: 122; text: parent.entry ? parent.entry.modified : "最后修改"; size: 13; color: Theme.muted }
        Type {
            Layout.preferredWidth: 90; size: 13
            text: !parent.entry ? "状态" : parent.entry.status || (parent.entry.linked === session.profileName ? "当前配置" : "游戏目录")
            color: parent.entry && parent.entry.status ? Theme.warm : Theme.muted
        }
    }
    contentItem: ColumnLayout {
        spacing: 11
        RowLayout {
            spacing: 10
            Type { text: "存档管理"; size: 22; strong: true }
            Type { Layout.fillWidth: true; text: session.profileName + "  ·  " + panel.rows.length + " 条记录"; color: Theme.muted }
            Choice {
                id: filter
                enabled: !bridge.busy
                model: ["全部账号", "仅游戏目录", "仅 Steam 缓存", "仅当前配置"].concat((panel.snapshot.accounts || []).map(a => a.label))
                onActivated: list.currentIndex = panel.rows.length ? 0 : -1
            }
            ActionButton {
                objectName: "backupHistoryButton"
                text: "备份历史"; glyph: "box"; tinted: true; enabled: !bridge.busy
                onClicked: history.show(panel.selected?.slot || "", destination.currentText || session.profileName)
            }
            ActionButton { text: "刷新"; glyph: "history"; enabled: !bridge.busy; onClicked: panel.request("list") }
            ActionButton { glyph: "x"; tip: "关闭"; flat: true; enabled: !bridge.busy; onClicked: panel.close() }
        }
        Type {
            Layout.fillWidth: true; color: Theme.muted; size: 13
            text: "游戏目录标记为 " + (panel.snapshot.current || "—") + "。Steam 缓存只读，仅反映本机进度。切换账号并完成同步后请刷新。"
        }
        Rectangle {
            Layout.fillWidth: true; Layout.fillHeight: true
            radius: 10; color: Theme.surface; border.color: Theme.line
            Rectangle {
                anchors { top: parent.top; left: parent.left; right: parent.right; margins: 1 }
                height: 39; color: Theme.paper; radius: 9
                Line { anchors { fill: parent; leftMargin: 13; rightMargin: 19 } }
            }
            ListView {
                id: list
                anchors { fill: parent; topMargin: 41; bottomMargin: 5; leftMargin: 1; rightMargin: 1 }
                clip: true
                enabled: !bridge.busy
                model: panel.rows
                ScrollBar.vertical: ScrollBar {}
                delegate: Rectangle {
                    id: record
                    required property var modelData
                    required property int index
                    width: list.width; height: 47
                    color: ListView.isCurrentItem ? Theme.pale : hover.hovered ? Theme.paper : Theme.surface
                    Line { anchors { fill: parent; leftMargin: 13; rightMargin: 19 } entry: record.modelData }
                    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: list.currentIndex = record.index }
                }
            }
            Type {
                anchors.centerIn: parent; color: Theme.muted; visible: !list.count
                text: bridge.busy ? "正在读取存档…" : panel.failed ? "读取失败，请刷新重试" : "当前筛选条件下没有存档"
            }
        }
        Type {
            Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 2; size: 13
            color: panel.warning || (panel.selected && panel.selected.hint) ? Theme.warm : Theme.muted
            text: !panel.selected ? "如有新存档，请在保存并退出游戏后刷新列表。"
                  : panel.selected.slot + "  ·  " + (panel.selected.hint || panel.warning || "请确认目标配置已安装旧档所需的地图与扩展。")
        }
        RowLayout {
            visible: !panel.recoveryCandidate
            spacing: 8
            Type { text: "目标配置"; color: Theme.muted }
            Choice { id: destination; model: panel.snapshot.profiles || []; enabled: panel.writable; Layout.fillWidth: true }
            ActionButton { text: "关联配置"; primary: true; enabled: panel.canAssign && panel.selected.linked !== destination.currentText; onClicked: panel.ask("bind") }
            ActionButton { text: "复制到配置"; glyph: "copy"; enabled: panel.canAssign; onClicked: panel.ask("clone") }
            ActionButton { text: "解除关联"; enabled: panel.writable && !!panel.selected.linked; onClicked: panel.ask("unbind") }
            ActionButton { text: "备份存档"; glyph: "box"; enabled: panel.writable; onClicked: panel.request("backup") }
        }
        RowLayout {
            visible: panel.recoveryCandidate
            spacing: 10
            Mark { glyph: "box"; ink: Theme.green }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; size: 14
                text: "自动备份原存档目录，校验通过后仅恢复本地主档。"
            }
            ActionButton {
                objectName: "restoreSaveButton"
                text: "从 Steam 缓存恢复"; glyph: "history"; primary: true
                enabled: panel.canRecover
                onClicked: {
                    recovery.record = Object.assign({}, panel.selected)
                    recovery.open()
                }
            }
        }
        RowLayout {
            Type {
                Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; maximumLineCount: panel.failed ? 4 : 2; size: 13
                text: bridge.busy ? bridge.status : panel.notice || (panel.recoveryCandidate
                    ? "请先退出游戏，等待 Steam 同步完成后再恢复。"
                    : "复制会创建独立副本，原存档与归属保持不变。")
                color: panel.failed ? Theme.red : panel.notice ? Theme.green : Theme.muted
                HoverHandler { id: noticeHover }
                ToolTip.visible: truncated && noticeHover.hovered
                ToolTip.text: text.replace(/</g, "＜")
            }
            ActionButton {
                glyph: "folder"; text: "备份目录"; flat: true
                tip: panel.snapshot.backup || ""
                enabled: !!panel.backupFolder
                onClicked: if (!bridge.openFolder(panel.backupFolder)) {
                    panel.failed = true
                    panel.notice = "无法打开备份目录，请刷新后重试。"
                }
            }
            ActionButton { text: "完成"; enabled: !bridge.busy; onClicked: panel.close() }
        }
    }
    Popup {
        id: recovery
        property var record: ({})
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true; focus: true
        closePolicy: Popup.CloseOnEscape
        width: 496; padding: 22
        background: Rectangle { radius: 14; color: Theme.surface }
        Overlay.modal: Rectangle { color: Theme.scrim }
        contentItem: ColumnLayout {
            spacing: 14
            Type { text: "从 Steam 缓存恢复"; size: 19; strong: true }
            Rectangle {
                Layout.fillWidth: true; implicitHeight: details.implicitHeight + 24
                radius: 9; color: Theme.paper
                ColumnLayout {
                    id: details
                    anchors { fill: parent; margins: 12 }
                    spacing: 6
                    RowLayout {
                        Type { Layout.fillWidth: true; strong: true; text: recovery.record.farm || "" }
                        Type { color: Theme.deep; size: 13; text: "本地摘要  " + (recovery.record.progress || "未知") }
                    }
                    Type { Layout.fillWidth: true; color: Theme.muted; size: 13; text: "Steam 账号  " + (recovery.record.label || "") }
                    Type { Layout.fillWidth: true; color: Theme.muted; size: 13; elide: Text.ElideMiddle; text: "存档目录  " + (recovery.record.slot || "") }
                }
            }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; elide: Text.ElideNone; lineHeight: 1.35
                text: "FarmMods 会先备份并校验原存档目录，再核对缓存的账号、存档编号和游戏进度。全部通过后，只恢复游戏目录中的主档，保留其他文件。"
            }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; elide: Text.ElideNone; lineHeight: 1.35; color: Theme.warm
                text: "请先退出游戏并等待 Steam 同步完成。本机缓存可能与云端进度不同，恢复时不会改写缓存。"
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { objectName: "cancelRestoreSave"; text: "取消"; onClicked: recovery.close() }
                ActionButton {
                    objectName: "confirmRestoreSave"
                    text: "备份并恢复"; primary: true; enabled: panel.canRecover
                    onClicked: {
                        recovery.close()
                        panel.request("restore", recovery.record)
                    }
                }
            }
        }
    }
    Popup {
        id: confirm
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true; focus: true
        width: 470; padding: 22
        background: Rectangle { radius: 14; color: Theme.surface }
        Overlay.modal: Rectangle { color: Theme.scrim }
        contentItem: ColumnLayout {
            spacing: 14
            Type { text: panel.action === "clone" ? "复制存档" : panel.action === "bind" ? "关联配置" : "解除关联"; size: 19; strong: true }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; elide: Text.ElideNone
                text: !panel.selected ? "" : "「" + panel.selected.slot + "」" +
                      (panel.action === "clone" ? "将复制到「" + destination.currentText + "」。副本使用新游戏 ID，随机事件可能变化，部分模组数据和联机进度可能依赖原 ID。"
                       : panel.action === "bind" ? "将关联到「" + destination.currentText + "」，原配置将不再显示此存档。"
                       : "将保留在原处，重新关联后才能在配置中看到。")
            }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; maximumLineCount: 6
                color: Theme.warm; visible: panel.action !== "unbind" && !!panel.warning; text: panel.warning
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { text: "取消"; onClicked: confirm.close() }
                ActionButton { text: "确认"; primary: true; onClicked: { confirm.close(); panel.request(panel.action) } }
            }
        }
    }
}
