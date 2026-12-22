pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

Popup {
    id: panel
    objectName: "gamePanel"
    required property var ui
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true; focus: true
    closePolicy: bridge.busy ? Popup.NoAutoClose : Popup.CloseOnEscape
    width: Math.min(ui.width - 40, 1020)
    height: Math.min(ui.height - 40, 650)
    padding: 22
    background: Rectangle { color: Theme.surface; radius: 17 }
    Overlay.modal: Rectangle { color: Theme.scrim }

    property bool adding: false
    property var snapshot: ({})
    property var selected: []
    property var plan: ({})
    property string notice
    property bool failed: false
    property bool awaitingLoad: false
    readonly property var childrenByParent: {
        const groups = {}
        if (adding) {
            for (const item of snapshot.rows || []) {
                if (!item.parentKey) continue
                if (!groups[item.parentKey]) groups[item.parentKey] = []
                groups[item.parentKey].push(item)
            }
        }
        return groups
    }
    readonly property var rows: {
        const words = search.text.trim().toLowerCase().split(/\s+/)
        return (snapshot.rows || []).filter(r => {
            const full = [r.name, r.code, r.source, r.version, r.words].join(" ").toLowerCase()
            return words.every(word => full.indexOf(word) >= 0)
        })
    }
    function load(fromRepository) {
        if (bridge.busy) return
        failed = false
        notice = ""
        snapshot = ({})
        selected = []
        adding = fromRepository
        search.clear()
        if (!bridge.run(adding ? "game.available" : "game.list", {})) {
            failed = true
            notice = "无法连接本地引擎，请重新加载仓库。"
        }
    }
    function toggle(key) {
        const item=snapshot.rows.find(r=>r.key===key)
        if (!item) return
        const children = childrenByParent[key]
        if (children) {
            const p = session.childProgress(children, selected, [])
            const explicit = selected.includes(key)
            if (!explicit && !p.any) selected = selected.concat(key)
            else if (p.missing.length) selected = selected.concat(explicit ? [] : [key], Array.from(p.missing))
            else selected = selected.filter(k => k !== key && !children.some(child => child.key === k))
            return
        }
        if(selected.includes(key)) { selected=selected.filter(k=>k!==key);return }
        if(item.single){
            const siblings=snapshot.rows.filter(r=>r.parentKey===item.parentKey&&r.groupTitle===item.groupTitle)
            selected=selected.filter(k=>!siblings.some(r=>r.key===k))
        }
        selected=selected.concat(key)
    }
    function install(confirm) {
        failed = false
        notice = ""
        if (!bridge.run(confirm ? "game.install" : "game.preview",
                        {keys:selected, chinese:chinese.checked, stamp:confirm ? plan.stamp : ""})) {
            failed = true
            notice = "无法连接本地引擎，请重新加载仓库。"
        }
    }
    onOpened: {
        awaitingLoad = bridge.busy
        if (!awaitingLoad) load(false)
    }
    Connections {
        target: bridge
        function onStateChanged() {
            if (panel.visible && panel.awaitingLoad && !bridge.busy) {
                panel.awaitingLoad = false
                panel.load(false)
            }
        }
        function onCompleted(op, result) {
            if (!panel.visible) return
            if (op === "game.preview") {
                panel.plan = result
                approval.open()
            } else if (["game.list", "game.available", "game.install"].includes(op)) {
                if (op === "game.install") {
                    panel.adding = false
                    panel.selected = []
                    search.clear()
                }
                panel.snapshot = result
                panel.notice = result.message || ""
            }
        }
        function onFailed(op, error) {
            if (!panel.visible || !op.startsWith("game.")) return
            panel.failed = true
            panel.notice = error
        }
    }

    component Cells: RowLayout {
        id: cells
        property var item
        readonly property var options: item && panel.childrenByParent[item.key]
        readonly property var progress: options ? session.childProgress(options, panel.selected, []) : null
        readonly property bool picked: !!item && (panel.selected.includes(item.key) || !!progress?.any)
        spacing: 10
        Type {
            Layout.preferredWidth: 210; strong: !!cells.item
            text: cells.item ? cells.item.name : panel.adding ? "中文名称" : "组件名称"
        }
        Type { Layout.preferredWidth: 92; text: cells.item ? cells.item.version : panel.adding ? "仓库版本" : "版本" }
        Type {
            Layout.preferredWidth: panel.adding ? 100 : 220
            text: cells.item ? cells.item.code : panel.adding ? "编号" : "UniqueID"
            color: Theme.muted
        }
        Type {
            Layout.fillWidth: true
            text: cells.item ? cells.item.source : panel.adding ? "Mod 原名" : "所在目录"
            color: Theme.muted; elide: panel.adding ? Text.ElideRight : Text.ElideMiddle
        }
        Item {
            Layout.preferredWidth: 104; visible: panel.adding
            Type {
                anchors.centerIn:parent;size:12;color:Theme.muted
                text: !cells.item ? "分组" : cells.progress?.total ? "子项 " + cells.progress.count + "/" + cells.progress.total
                      : cells.item.parentKey ? cells.item.groupTitle + (cells.item.single ? " · 单选" : " · 多选") : ""
            }
        }
        Item {
            Layout.preferredWidth: 38; Layout.preferredHeight: 26; visible: panel.adding
            Type { anchors.centerIn: parent; visible: !cells.item; text: "选择"; size: 13 }
            ChoiceMark {
                anchors.centerIn:parent;visible:!!cells.item
                sub:!!cells.item?.parentKey;single:!!cells.item?.single
                picked:cells.picked
                partial:picked && !!cells.progress && cells.progress.missing.length > 0
            }
        }
    }
    contentItem: ColumnLayout {
        spacing: 12
        RowLayout {
            Type { text: "游戏默认目录"; size: 22; strong: true }
            Type { text: "与 Profile 分开管理，安装只新增文件。"; color: Theme.muted; Layout.fillWidth: true }
            ActionButton {
                text: "打开目录"; flat: true; glyph: "folder"; enabled: !!panel.snapshot.folder
                onClicked: if (!bridge.openFolder(panel.snapshot.folder)) {
                    panel.failed = true
                    panel.notice = "无法打开游戏目录，请刷新后重试。"
                }
            }
            ActionButton { glyph: "x"; tip: "关闭"; flat: true; enabled: !bridge.busy; onClicked: panel.close() }
        }
        Type {
            Layout.fillWidth: true; size: 13; color: Theme.muted; elide: Text.ElideMiddle
            text: panel.snapshot.path || (bridge.busy ? "正在读取目录…" : "请检查游戏目录与仓库设置")
        }
        RowLayout {
            spacing: 8
            enabled: !bridge.busy
            ActionButton { text: "已安装组件"; tinted: !panel.adding; flat: true; onClicked: panel.load(false) }
            ActionButton { text: "从仓库安装"; enabled: !bridge.readOnly; tinted: panel.adding; flat: true; onClicked: panel.load(true) }
            TextField {
                id: search
                Layout.fillWidth: true; Layout.preferredHeight: 38
                leftPadding: 12; color: Theme.ink; font.family: S.face; font.pixelSize: 14
                placeholderText: panel.adding ? "搜索名称、编号或别名" : "搜索组件、UniqueID 或目录"
                background: Rectangle { radius: 8; color: Theme.surface; border.color: search.activeFocus ? Theme.green : Theme.line }
            }
            ActionButton { text: "刷新"; glyph: "history"; onClicked: panel.load(panel.adding) }
            ActionButton {
                text: "新增模组"; glyph: "plus"
                enabled: !bridge.readOnly
                tip: "将新模组添加到仓库，入库后可从这里选择安装。"
                onClicked: { panel.close(); panel.ui.addOnly() }
            }
        }
        Rectangle {
            Layout.fillWidth: true; Layout.fillHeight: true
            radius: 10; color: Theme.surface; border.color: Theme.line
            Rectangle {
                anchors { top: parent.top; left: parent.left; right: parent.right; margins: 1 }
                height: 39; color: Theme.paper; radius: 9
                Cells { anchors { fill: parent; leftMargin: 13; rightMargin: 19 } }
            }
            ListView {
                id: list
                anchors { fill: parent; topMargin: 41; bottomMargin: 5; leftMargin: 1; rightMargin: 1 }
                clip: true; enabled: !bridge.busy
                model: panel.rows
                ScrollBar.vertical: ScrollBar {}
                delegate: Rectangle {
                    id: record
                    required property var modelData
                    required property int index
                    width: list.width; height: 44
                    color: recordCells.picked ? Theme.pale : hover.hovered || index % 2 ? Theme.paper : Theme.surface
                    Cells {
                        id: recordCells
                        anchors { fill: parent; leftMargin: 13; rightMargin: 19 }
                        item: record.modelData
                    }
                    HoverHandler { id: hover; cursorShape: panel.adding ? Qt.PointingHandCursor : Qt.ArrowCursor }
                    TapHandler { enabled: panel.adding; onTapped: panel.toggle(record.modelData.key) }
                    ToolTip.visible: hover.hovered
                    ToolTip.delay: 550
                    ToolTip.text: recordCells.progress?.total ? S.groupTip(recordCells.progress, recordCells.picked)
                                  : (modelData.name + "  ·  " + modelData.code + "\n" + modelData.source).replace(/</g, "＜")
                }
            }
            Type {
                anchors.centerIn: parent; visible: !list.count; color: Theme.muted
                text: bridge.busy ? "正在读取…" : panel.failed ? "读取失败，请刷新重试" : search.text.trim() ? "未找到匹配项"
                      : panel.adding ? "仓库暂无可新增的模组" : "此目录还没有已启用组件"
            }
        }
        Type {
            Layout.fillWidth: true; size: 13; wrapMode: Text.WrapAnywhere; maximumLineCount: 3
            text: bridge.busy ? bridge.status : panel.notice || (panel.adding
                  ? "自动检查前置与兼容性，沿用已有组件。可在预览中确认实际新增的内容。"
                  : "共 " + panel.rows.length + " 个组件。游戏默认目录启动时可见全部原有存档，请先确认所需扩展。")
            color: panel.failed ? Theme.red : panel.notice ? Theme.green : Theme.muted
        }
        RowLayout {
            visible: panel.adding; enabled: !bridge.busy
            CheckBox { id: chinese; text: "自动安装安全汉化"; checked: true; font.family: S.face; font.pixelSize: 14 }
            Item { Layout.fillWidth: true }
            Type { text: "已选 " + panel.selected.length + " 个模组"; color: Theme.muted }
            ActionButton { text: "清空选择"; flat: true; enabled: !!panel.selected.length; onClicked: panel.selected = [] }
            ActionButton { text: "预览安装"; primary: true; enabled: !!panel.selected.length; onClicked: panel.install(false) }
        }
    }
    Popup {
        id: approval
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true; focus: true
        width: 512; padding: 22
        height: Math.min(490, panel.height - 30, summary.implicitHeight + 200)
        background: Rectangle { radius: 14; color: Theme.surface }
        Overlay.modal: Rectangle { color: Theme.scrim }
        contentItem: ColumnLayout {
            spacing: 12
            Type { text: "安装到游戏默认目录"; size: 19; strong: true }
            Type { text: panel.snapshot.path || ""; color: Theme.muted; Layout.fillWidth: true; elide: Text.ElideMiddle }
            Type { text: "新增 " + (panel.plan.additions || []).length + " 个模组及前置，附带 " + (panel.plan.translations || 0) + " 个汉化包。" }
            Flickable {
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                contentHeight: summary.implicitHeight
                ScrollBar.vertical: ScrollBar {}
                Type {
                    id: summary
                    width: parent.width - 12; elide: Text.ElideNone; wrapMode: Text.Wrap; lineHeight: 1.4
                    text: (panel.plan.additions || []).concat(panel.plan.warnings || []).join("\n")
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { text: "取消"; onClicked: approval.close() }
                ActionButton { text: "确认安装"; primary: true; onClicked: { approval.close(); panel.install(true) } }
            }
        }
    }
}
