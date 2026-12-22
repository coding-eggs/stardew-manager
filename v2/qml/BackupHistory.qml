pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as Native
import "Style.js" as S

Popup {
    id: panel
    objectName: "backupHistory"
    required property var ui
    required property var profiles
    required property string account
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(ui.width - 38, 1000)
    height: Math.min(ui.height - 38, 634)
    padding: 22
    modal: true
    focus: true
    closePolicy: bridge.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    background: Rectangle { color: Theme.surface; radius: 16 }
    Overlay.modal: Rectangle { color: Theme.scrim }

    property string slot
    property var records: []
    property var details: ({})
    property string notice
    property bool failed: false
    property bool showMods: false
    readonly property var rows: records.filter(r => (!scope.currentIndex || r.slot === slot) &&
        (!source.currentIndex || r.smapi === (source.currentIndex === 2)))
    readonly property var selected: rows[list.currentIndex] || null
    readonly property bool writable: !bridge.busy && !bridge.readOnly && !!selected?.hash
    readonly property bool valid: !!details.ticket
    function show(key, profile) {
        slot = key
        scope.currentIndex = key ? 1 : 0
        source.currentIndex = 0
        destination.currentIndex = profiles.indexOf(profile)
        if (destination.currentIndex < 0 && profiles.length) destination.currentIndex = 0
        open()
        reload()
    }
    function args() {
        return {archive:selected.archive, hash:selected.hash, slot:selected.slot, target:destination.currentText}
    }
    function run(op, data) {
        notice = ""
        failed = false
        if (!bridge.run("saves." + op, data)) {
            failed = true
            notice = "无法连接本地引擎，请刷新重试。"
        }
    }
    function reload() {
        details = {}
        records = []
        run("history", {})
    }
    function selectRow(index) {
        list.currentIndex = rows.length ? Math.max(0,Math.min(index,rows.length-1)) : -1
        if (list.currentIndex >= 0) list.positionViewAtIndex(list.currentIndex,ListView.Contain)
        details = {}
        showMods = false
        info.contentY = 0
        notice = ""
        failed = false
        if (selected && !selected.problem) run("inspectBackup",args())
    }
    function ask(kind) {
        confirm.kind = kind
        confirm.request = Object.assign(args(), {ticket:details.ticket || "", asCopy:kind === "copy",
            confirmFile:selected.file})
        confirm.open()
    }
    Connections {
        target: bridge
        function onCompleted(op, result) {
            if (!panel.visible) return
            if (op === "saves.history") {
                panel.records = result.rows
                panel.selectRow(0)
            } else if (op === "saves.inspectBackup") {
                panel.details = result
            } else if (op === "saves.deleteBackup") {
                const index = list.currentIndex
                panel.records = panel.records.filter(r => r.archive !== result.archive)
                panel.selectRow(index)
                panel.notice = result.message
            } else if (op === "saves.exportBackup") panel.notice = result.message
        }
        function onFailed(op, error) {
            if (!panel.visible || !op.startsWith("saves.")) return
            panel.failed = true
            panel.notice = error
            if (op === "saves.restoreBackup") panel.details = {}
        }
    }
    Native.FileDialog {
        id: saveFile
        property var request
        title: "导出整份备份 ZIP"
        fileMode: Native.FileDialog.SaveFile
        defaultSuffix: "zip"
        nameFilters: ["ZIP 备份 (*.zip)"]
        onAccepted: panel.run("exportBackup", Object.assign({},request,{path:bridge.localPath(selectedFile)}))
    }
    component Choice: ComboBox {
        id: box
        implicitHeight: 36
        implicitWidth: 138
        font.family: S.face
        font.pixelSize: 14
        enabled: !bridge.busy
        contentItem: Type { text: box.currentText; leftPadding: 6; rightPadding: 19 }
        background: Rectangle { radius: 8; color: Theme.field; border.color: box.activeFocus ? Theme.green : Theme.line }
    }
    component Note: Type {
        width: parent.width
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        color: Theme.muted
        size: 13
        lineHeight: 1.2
        visible: !!text
    }
    contentItem: ColumnLayout {
        spacing: 12
        RowLayout {
            spacing: 9
            Type { text: "备份历史"; strong: true; size: 22 }
            Type { text: panel.rows.length+" 条记录"; color: Theme.muted; Layout.fillWidth: true }
            Choice {
                id: scope
                model: panel.slot ? ["全部存档","所选存档"] : ["全部存档"]
                onActivated: panel.selectRow(0)
            }
            Choice {
                id: source
                model: ["所有来源","FarmMods","SMAPI"]
                onActivated: panel.selectRow(0)
            }
            ActionButton { text: "刷新"; glyph: "history"; enabled: !bridge.busy; onClicked: panel.reload() }
            ActionButton { glyph: "x"; flat: true; tip: "关闭"; enabled: !bridge.busy; onClicked: panel.close() }
        }
        RowLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 16
            Rectangle {
                Layout.preferredWidth: panel.availableWidth * 0.41
                Layout.fillHeight: true
                color: Theme.paper; radius: 11
                ListView {
                    id: list
                    anchors.fill: parent; anchors.margins: 6
                    clip: true; spacing: 4
                    model: panel.rows
                    enabled: !bridge.busy
                    ScrollBar.vertical: ScrollBar { width: 6 }
                    delegate: AbstractButton {
                        id: row
                        required property var modelData
                        required property int index
                        width: list.width - 8; height: 76; padding: 12
                        hoverEnabled: true
                        Accessible.name: modelData.farm+" "+modelData.date+" "+(modelData.progress||modelData.problem)
                        background: Rectangle {
                            radius: 9
                            color: row.ListView.isCurrentItem ? Theme.pale : row.hovered ? Theme.hover : Theme.surface
                            border.width: row.visualFocus ? 2 : 0; border.color: Theme.green
                        }
                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                        contentItem: ColumnLayout {
                            spacing: 3
                            RowLayout {
                                Type { text: row.modelData.farm; strong: true; Layout.fillWidth: true }
                                Type { text: row.modelData.problem || row.modelData.progress; color: row.modelData.problem ? Theme.warm : Theme.deep; size: 13 }
                            }
                            RowLayout {
                                Type { text: row.modelData.date; size: 13; color: Theme.muted; Layout.fillWidth: true }
                                Type { text: row.modelData.source; size: 13; color: Theme.muted }
                            }
                        }
                        onClicked: panel.selectRow(index)
                    }
                }
                Type {
                    anchors.centerIn: parent; visible: !list.count
                    color: Theme.muted; text: bridge.busy ? "正在读取备份…" : "暂无匹配的备份"
                }
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.fillHeight: true; spacing: 10
                visible: !!panel.selected
                RowLayout {
                    Type { text: panel.selected?.farm || ""; strong: true; size: 18; Layout.fillWidth: true }
                    Type { text: panel.selected?.progress || ""; color: Theme.deep; strong: true }
                }
                Type {
                    Layout.fillWidth: true; size: 13; color: Theme.muted
                    text: (panel.selected?.slot || "")+"   ·   "+(panel.selected?.source || "")+"   ·   "+(panel.selected?.date || "")
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: Theme.line }
                Flickable {
                    id: info
                    Layout.fillHeight: true; Layout.fillWidth: true; clip: true
                    contentWidth: width; contentHeight: body.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { width: 6 }
                    Column {
                        id: body
                        width: parent.width-10; spacing: 9
                        Note { text: panel.selected?.file || ""; wrapMode: Text.WrapAnywhere }
                        Note { text: panel.selected?.problem ? (panel.selected.error || panel.selected.problem+"，此备份仅供查看或导出。") : ""; color: Theme.warm }
                        Note { text: panel.valid ? "主档与摘要校验通过   ·   备份账号  "+panel.details.account : ""; color: Theme.deep }
                        Note { text: panel.valid ? "原配置  "+(panel.details.profile||"未记录")+"     当前关联  "+(panel.details.linked||"未分配") : "" }
                        Note { text: panel.details.block || ""; color: Theme.warm }
                        Note {
                            text: !panel.valid ? "" : panel.details.linked ?
                                  (panel.details.warning || "与当前关联配置对比，未发现已知差异。") :
                                  (panel.details.copyWarning || "与副本配置对比，未发现已知差异。")
                            color: (panel.details.linked ? panel.details.warning : panel.details.copyWarning) ? Theme.warm : Theme.muted
                        }
                        ActionButton {
                            objectName: "backupMods"
                            visible: !!panel.details.mods?.length
                            text: "备份中的模组  ·  "+(panel.details.mods?.length||0)
                            tail: panel.showMods ? "down" : "right"; tinted: true
                            onClicked: panel.showMods = !panel.showMods
                        }
                        Note { text: panel.showMods ? (panel.details.mods || []).join("\n") : ""; color: Theme.ink }
                    }
                }
                RowLayout {
                    Type { text: "副本配置"; color: Theme.muted; size: 13 }
                    Choice {
                        id: destination
                        Layout.fillWidth: true; model: panel.profiles
                        onActivated: panel.selectRow(list.currentIndex)
                    }
                    ActionButton {
                        objectName: "copyFromBackup"; text: "恢复为副本"; glyph: "copy"; primary: true
                        enabled: panel.writable && panel.valid && !!panel.details.canCopy
                        onClicked: panel.ask("copy")
                    }
                }
                RowLayout {
                    Type {
                        Layout.fillWidth: true; color: Theme.muted; size: 13
                        text: panel.valid ? (panel.details.exists ? "当前进度  "+(panel.details.current || "未知") : "当前目录未找到原档") : ""
                    }
                    ActionButton {
                        objectName: "replaceFromBackup"; text: "还原到原目录"; glyph: "undo"
                        enabled: panel.writable && panel.valid && !!panel.details.canReplace
                        onClicked: panel.ask("replace")
                    }
                }
            }
            Type {
                visible: !panel.selected; Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                text: "选择一份备份，查看进度和模组信息"; color: Theme.muted
            }
        }
        RowLayout {
            Type {
                Layout.fillWidth: true; size: 13; maximumLineCount: 3; wrapMode: Text.WrapAnywhere
                color: panel.failed ? Theme.red : Theme.muted
                text: bridge.busy ? bridge.status : panel.notice || (panel.selected?.count > 1 ?
                    "此 ZIP 包含 "+panel.selected.count+" 个农场。恢复仅处理所选农场。" : "恢复前请退出游戏，等待 Steam 同步完成。")
                HoverHandler { id: hover }
                ToolTip.visible: truncated && hover.hovered
                ToolTip.text: text.replace(/</g,"＜")
            }
            ActionButton { text: "所在目录"; flat: true; glyph: "folder"; enabled: !!panel.selected; onClicked: bridge.openFolder(panel.selected.folder) }
            ActionButton { objectName: "exportBackup"; text: "导出整包"; enabled: panel.writable; onClicked: panel.ask("export") }
            ActionButton { objectName: "deleteBackup"; text: "删除整包"; foreground: enabled ? Theme.red : Theme.muted; enabled: panel.writable && !!panel.selected.count; onClicked: panel.ask("delete") }
            ActionButton { text: "返回"; enabled: !bridge.busy; onClicked: panel.close() }
        }
    }
    Popup {
        id: confirm
        property string kind
        property var request: ({})
        readonly property bool restore: kind === "copy" || kind === "replace"
        readonly property string risk: kind === "copy" ? panel.details.copyWarning || "" : panel.details.warning || ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: 540; padding: 22; modal: true; focus: true
        closePolicy: Popup.CloseOnEscape
        background: Rectangle { radius: 14; color: Theme.surface }
        Overlay.modal: Rectangle { color: Theme.scrim }
        contentItem: ColumnLayout {
            spacing: 14
            Type {
                size: 19; strong: true
                text: ({copy:"恢复为独立副本",replace:"还原到原目录",export:"导出整份备份",delete:"删除整份备份"})[confirm.kind] || ""
            }
            Type {
                Layout.fillWidth: true; wrapMode: Text.WrapAnywhere; elide: Text.ElideNone
                text: confirm.restore ? (panel.selected?.farm||"")+"  ·  "+(panel.selected?.progress||"")+"\n"+(panel.selected?.slot||"")+"  ·  当前账号  "+panel.account : confirm.request.confirmFile || ""
            }
            Type {
                Layout.fillWidth: true; wrapMode: Text.Wrap; elide: Text.ElideNone; lineHeight: 1.25
                text: confirm.kind === "copy" ? "副本将关联到「"+confirm.request.target+"」，使用新的世界编号。随机事件和部分模组、联机数据可能变化。原档保持不变。"
                    : confirm.kind === "replace" ? (panel.details.exists ? "将先备份并校验当前目录，再用这份备份替换当前进度（"+(panel.details.current||"未知")+"）。其他农场和配置关联保持不变。" : "将重新创建存档目录。还原后请关联配置。")
                    : "这个 ZIP "+(panel.selected?.count ? "包含 "+panel.selected.count+" 个农场。" : "的内容无法核实。")+(confirm.kind === "delete" ? "确认将整份 ZIP 移入回收站？所有农场的这份备份都会被移走。" : "将导出整包，可能含其他玩家的存档和配置，请妥善保管。")
            }
            Flickable {
                visible: confirm.restore
                Layout.fillWidth: true; Layout.preferredHeight: Math.min(160,warning.implicitHeight)
                clip: true; contentHeight: warning.implicitHeight; contentWidth: width
                ScrollBar.vertical: ScrollBar {}
                Note {
                    id: warning; width: parent.width-10; color: Theme.warm
                    text: (confirm.risk ? confirm.risk+"\n" : "")+"恢复不会自动安装模组。请确保游戏已退出，Steam 已同步。"
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { objectName: "cancelBackupAction"; text: "取消"; onClicked: confirm.close() }
                ActionButton {
                    objectName: "confirmBackupAction"
                    text: confirm.kind === "copy" ? "创建副本" : confirm.kind === "replace" ? (panel.details.exists?"备份并还原":"确认还原") : confirm.kind === "delete" ? "移入回收站" : "选择文件"
                    primary: confirm.kind !== "delete"
                    foreground: confirm.kind === "delete" ? Theme.red : Theme.accentText
                    enabled: panel.writable
                    onClicked: {
                        confirm.close()
                        if (confirm.kind === "export") {
                            saveFile.request = confirm.request
                            saveFile.open()
                        } else panel.run(confirm.restore ? "restoreBackup" : "deleteBackup",confirm.request)
                    }
                }
            }
        }
    }
}
