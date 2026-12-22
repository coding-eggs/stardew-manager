pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as Native
import "Style.js" as S

Popup {
    id: root
    required property var ui
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(ui.width-48, 720)
    height: Math.min(ui.height-40, 572)
    padding: 24
    modal: true
    focus: true
    closePolicy: pending ? Popup.NoAutoClose : Popup.CloseOnEscape
    background: Rectangle { color: Theme.surface; radius: 17 }
    Overlay.modal: Rectangle { color: Theme.scrim }

    property int tab: 0
    property string pending
    property string message
    property bool failed: false
    property var settings: ({})
    property bool remote: false
    property bool forget: false
    property bool confirmClear: false
    property bool addToProfile: true
    property var choices: []
    property string archive
    property string packPath
    property string basePath
    property var pack: ({})
    property var details: []
    property string syncPlan
    readonly property var choice: choices[fileChoice.currentIndex] || ({})
    readonly property bool sameBucket: endpoint.text.trim().replace(/\/+$/, "").toLowerCase() ===
                                      (settings.endpoint || "").replace(/\/+$/, "").toLowerCase()
                                      && bucket.text.trim() === settings.bucket
    readonly property bool dirty: !!settings.revision &&
        (remote !== (settings.mode === "s3") || folder.text.trim() !== settings.folder ||
         (remote && (!sameBucket || forget || access.length > 0 || secret.length > 0)))
    readonly property var presets: settings.presets || []
    readonly property var presetNames: presets.map(p => "预设  ·  " + p.name)
    readonly property bool translationsOnly: syncChoice.currentIndex === presets.length + 1
    readonly property bool idle: !pending && !bridge.busy

    function previewPack(path) { tab = 3; packPath = path; open() }
    function openAdd() { tab = 1; addToProfile = true; open() }
    function openAddOnly() { tab = 1; addToProfile = false; open() }
    function openAccount() { tab = 4; open() }
    function clearKeys() { access.clear(); secret.clear(); account.clear(); temporary.clear() }
    function restore() {
        remote = settings.mode === "s3"
        folder.text = settings.folder || ""
        endpoint.text = settings.endpoint || ""
        bucket.text = settings.bucket || ""
        forget = false
        access.clear()
        secret.clear()
    }
    function load() {
        settings = {}
        queue.checked = addToProfile
        changes.currentIndex = 0
        syncChoice.currentIndex = 0
        scroller.contentY = 0
        run("show")
    }
    onAboutToShow: load()
    onClosed: {
        clearKeys()
        link.clear()
        newProfile.clear()
        confirmClear = false
        addToProfile = true
        choices = []
        pack = {}
        syncPlan = archive = packPath = basePath = ""
        details = []
        tab = 0
    }
    function run(name, params = {}) {
        if (!idle) return
        params.revision = settings.revision || ""
        failed = false
        message = ""
        pending = "repo." + name
        if (!bridge.run(pending, params) && pending) {
            pending = ""
            failed = true
            message = "操作未启动，请稍后重试。"
        }
    }
    function select(index) {
        tab = index
        scroller.contentY = 0
        message = ""
        confirmClear = false
        clearKeys()
        if (tab === 2 && !bridge.readOnly) plan()
    }
    function configure(name) {
        run(name, { mode: remote ? "s3" : "local", folder: folder.text,
                    endpoint: endpoint.text, bucket: bucket.text, forget: forget,
                    access: remote ? access.text : "", secret: remote ? secret.text : "" })
    }
    function syncArgs() {
        const scope = syncChoice.currentIndex
        return {scope: translationsOnly ? "translations" : scope > 0 ? presets[scope - 1].key : "",
                complete: complete.checked}
    }
    function plan() {
        details = []
        syncPlan = ""
        run("syncPlan", syncArgs())
    }
    function exportArgs() {
        const index = changes.currentIndex
        return {scope: index === 0 ? "all" : index === 1 ? "profile" : "preset",
                name: index === 0 ? "" : index === 1 ? session.profileName : presets[index-2].key}
    }
    function fileName(path) { return path.split(/[\\/]/).pop() }
    Connections {
        target: bridge
        function onFailed(op, error) {
            if (op !== root.pending) return
            root.pending = ""
            root.failed = true
            root.message = error
        }
        function onCompleted(op, result) {
            if (op === "snapshot" && root.visible && !root.settings.revision && root.idle) root.load()
            if (op !== root.pending) return
            root.pending = ""
            root.message = result.message || ""
            if (result.settings) {
                root.settings = result.settings
                root.restore()
                if (op === "repo.show") {
                    complete.checked = root.settings.rules
                    if (root.tab === 3 && root.packPath)
                        root.run("inspect", {path:root.packPath})
                }
            }
            if (op === "repo.page") Qt.openUrlExternally(result.url)
            if (op === "repo.resolve") {
                root.choices = result.choices
                fileChoice.currentIndex = 0
            }
            if (op === "repo.add") {
                link.clear()
                root.archive = ""
                root.choices = []
            }
            if (op === "repo.inspect") root.pack = result
            if (op === "repo.import") {
                root.pack = {}
                root.packPath = ""
                newProfile.clear()
            }
            if (op === "repo.syncPlan") {
                root.syncPlan = result.message
                root.message = ""
            }
            if (op === "repo.sync") {
                root.details = result.details
                root.failed = root.details.length > 0
            }
            if (op === "repo.saveAccount" || op === "repo.forgetAccount") {
                account.clear()
                root.confirmClear = false
            }
        }
    }

    Native.FolderDialog {
        id: pickFolder
        title: "选择独立的本地仓库目录"
        onAccepted: folder.text = bridge.localPath(selectedFolder)
    }
    Native.FileDialog {
        id: pick
        property string kind
        function choose(mode) { kind = mode; open() }
        title: kind === "mod" ? "选择已下载的 Nexus 原包" : kind === "base" ? "选择增量基包" : "选择资源包"
        nameFilters: kind === "mod" ? ["模组原包 (*.zip *.7z *.rar)"] : ["FarmMods 资源包 (*.fmpack)"]
        onAccepted: {
            const path = bridge.localPath(selectedFile)
            if (kind === "mod") root.archive = path
            else if (kind === "base") root.basePath = path
            else {
                root.pack = {}
                root.packPath = path
                newProfile.clear()
                root.run("inspect", {path: path})
            }
        }
    }
    Native.FileDialog {
        id: savePack
        fileMode: Native.FileDialog.SaveFile
        title: "导出到新的 .fmpack 文件"
        defaultSuffix: "fmpack"
        nameFilters: ["FarmMods 资源包 (*.fmpack)"]
        onAccepted: {
            const args = root.exportArgs()
            args.path = bridge.localPath(selectedFile)
            args.base = root.basePath
            root.run("export", args)
        }
    }
    component Field: TextField {
        id: field
        property bool masked: false
        Layout.fillWidth: true
        implicitHeight: 40
        leftPadding: 12
        rightPadding: 12
        color: Theme.ink
        placeholderTextColor: Theme.muted
        echoMode: masked ? TextInput.Password : TextInput.Normal
        passwordMaskDelay: 0
        selectByMouse: true
        font.family: S.face
        font.pixelSize: 14
        background: Rectangle {
            color: field.enabled ? Theme.surface : Theme.paper
            border.color: field.activeFocus ? Theme.green : Theme.outline
            radius: 8
        }
    }
    component Choice: ComboBox {
        id: box
        Layout.fillWidth: true
        implicitHeight: 40
        implicitContentWidthPolicy: ComboBox.ContentItemImplicitWidth
        leftPadding: 12
        rightPadding: 34
        font.family: S.face
        font.pixelSize: 14
        background: Rectangle { color: Theme.surface; border.color: box.activeFocus ? Theme.green : Theme.outline; radius: 8 }
        contentItem: Type { text: box.displayText }
        indicator: Mark {
            anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
            glyph: "down"
        }
    }
    component Note: Type {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        elide: Text.ElideNone
        color: Theme.muted
        size: 13
        lineHeight: 1.25
    }
    component Line: RowLayout { Layout.fillWidth: true; spacing: 10 }
    component Title: Type { strong: true; size: 16 }
    component Section: ColumnLayout { width: scroller.width - 12; spacing: 13 }
    component Divider: Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.line }

    contentItem: ColumnLayout {
        spacing: 14
        Line {
            Image { source: S.asset("chest"); smooth: false; Layout.preferredWidth: 35; Layout.preferredHeight: 35 }
            Type { text: "仓库管理"; strong: true; size: 22 }
            Type {
                Layout.fillWidth: true
                text: (bridge.info.storage || "") + "  ·  " + (bridge.info.count || 0) + " 个包"
                color: Theme.muted; size: 13
            }
            ActionButton { glyph: "x"; flat: true; tip: "关闭"; enabled: !root.pending; onClicked: root.close() }
        }
        Line {
            enabled: root.idle && !!root.settings.revision && !root.dirty
            spacing: 5
            Repeater {
                model: ["仓库设置", "新增模组", "会员同步", "资源包", "Nexus 账号"]
                ActionButton {
                    required property string modelData
                    required property int index
                    Layout.fillWidth: true
                    text: modelData
                    flat: true
                    tinted: root.tab === index
                    onClicked: root.select(index)
                }
            }
        }
        Divider {}
        Flickable {
            id: scroller
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            contentHeight: pages.implicitHeight
            ScrollBar.vertical: ScrollBar {}
            Column {
                id: pages
                width: parent.width
                enabled: root.idle && !!root.settings.revision && !bridge.readOnly
                Section {
                    visible: root.tab === 0
                    Line {
                        ActionButton { text: "本地仓库"; glyph: "folder"; tinted: !root.remote; onClicked: root.remote = false }
                        ActionButton { text: "S3 私有库"; glyph: "stack"; tinted: root.remote; onClicked: root.remote = true }
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "刷新清单"; enabled: !root.dirty; onClicked: root.run("refresh") }
                        ActionButton { text: "检查完整性"; enabled: !root.dirty; onClicked: root.run("audit")
                            tip: "逐个验证文件大小和 SHA-256，S3 需下载全部归档进行检查" }
                    }
                    Title { visible: !root.remote; text: "本地仓库目录" }
                    Line {
                        visible: !root.remote
                        Field { id: folder; placeholderText: "填写完整路径或浏览目录" }
                        ActionButton { text: "浏览"; glyph: "folder"; onClicked: pickFolder.open() }
                    }
                    Note { visible: !root.remote; text: "请选择与游戏、Profile 和存档分开的目录。切换仓库会保留原文件，需要迁移时可使用资源包。" }
                    GridLayout {
                        visible: root.remote
                        Layout.fillWidth: true
                        columns: 2; columnSpacing: 14; rowSpacing: 7
                        Type { text: "服务地址"; strong: true }
                        Type { text: "存储桶名称"; strong: true }
                        Field { id: endpoint; placeholderText: "https://s3.example.com"; Layout.preferredWidth: 340 }
                        Field { id: bucket; placeholderText: "例如 farmmods-private"; Layout.preferredWidth: 270 }
                        Type { text: "Access Key"; strong: true }
                        Type { text: "Secret Key"; strong: true }
                        Field { id: access; masked: true; enabled: !root.forget; placeholderText: "密钥 ID" }
                        Field { id: secret; masked: true; enabled: !root.forget; placeholderText: "密钥内容" }
                    }
                    Note {
                        visible: root.remote
                        text: root.forget ? "保存后移除已加密密钥，恢复读取本机环境变量或凭据文件。"
                            : root.settings.encrypted && root.sameBucket ? "密钥已由 Windows 加密保存。两项留空沿用原密钥，同时填写可以更换。"
                            : root.settings.encrypted ? "服务地址或桶名已变化，请重新填写两项密钥。"
                            : "同时填写两项可加密保存，留空则尝试读取本机环境变量或凭据文件。建议使用 HTTPS。"
                    }
                    Line {
                        ActionButton {
                            visible: root.remote && root.settings.encrypted && root.sameBucket
                            text: root.forget ? "撤销移除" : "移除已存密钥"
                            flat: true
                            onClicked: { root.forget = !root.forget; access.clear(); secret.clear() }
                        }
                        Item { Layout.fillWidth: true }
                        ActionButton { visible: root.dirty; text: "撤销编辑"; onClicked: root.restore() }
                        ActionButton { visible: root.remote && !root.forget; text: "测试连接"; onClicked: root.configure("probe") }
                        ActionButton { text: "保存设置"; primary: true; enabled: root.dirty; onClicked: root.configure("configure") }
                    }
                }
                Section {
                    visible: root.tab === 1
                    Title { text: "Nexus 模组地址或 ID" }
                    Line {
                        Field {
                            id: link
                            placeholderText: "例如 2736，也支持星露谷 Nexus 地址和 NXM 授权链接"
                            masked: text.toLowerCase().trim().startsWith("nxm:")
                            onTextEdited: { root.choices = []; root.archive = ""; root.message = "" }
                            onAccepted: if (text.trim()) root.run("resolve", {value: text})
                        }
                        ActionButton { text: "解析模组"; enabled: !!link.text.trim(); onClicked: root.run("resolve", {value: link.text}) }
                    }
                    Choice { id: fileChoice; visible: root.choices.length > 0; model: root.choices.map(row => row.label); onActivated: root.archive = "" }
                    Note { visible: root.choices.length > 0; text: root.choice.fileName || "" }
                    Note { text: "会员可直接解析后入库。普通用户可以在原站确认下载，再选择已下载的原包。手动导入无需 API Key，请仅安装可信文件。" }
                    Line {
                        ActionButton { text: "原站下载"; tail: "link"; enabled: !!link.text.trim()
                            onClicked: root.run("page", {value: link.text, fileId: root.choice.fileId || 0}) }
                        ActionButton { text: "选择已下载的文件"; glyph: "folder"; enabled: !!link.text.trim(); onClicked: pick.choose("mod") }
                        Type { Layout.fillWidth: true; size: 13; text: root.fileName(root.archive); color: Theme.muted }
                        ActionButton { visible: !!root.archive; glyph: "x"; tip: "取消选择原包"; flat: true; onClicked: root.archive = "" }
                    }
                    Line {
                        CheckBox { id: queue; text: "加入当前 Profile 的待应用列表"; visible: root.addToProfile && !!session.profileName }
                        Note { visible: !root.addToProfile; text: "入库后请到「游戏默认目录」中选择从仓库安装。" }
                        Item { Layout.fillWidth: true }
                        ActionButton {
                            text: "确认入库"; primary: true
                            enabled: !!link.text.trim() && (!!root.archive || !!root.choice.stamp)
                            onClicked: root.run("add", {value: link.text, path: root.archive, stamp: root.choice.stamp || "",
                                                        queue: queue.visible && queue.checked})
                        }
                    }
                }
                Section {
                    visible: root.tab === 2
                    Line {
                        Title { text: "同步范围" }
                        Choice { id: syncChoice; model: ["全部内置清单"].concat(root.presetNames, root.settings.translations ? ["仅内嵌汉化"] : []); onActivated: root.plan() }
                    }
                    Note { text: root.syncPlan; color: Theme.green; strong: true }
                    Note {
                        text: root.translationsOnly ? "只导入内嵌汉化，不需要会员。"
                            : "先检查已有文件，跳过已入库的包。从 Nexus 和作者的 GitHub 下载并校验，补充到当前仓库。不会修改 Profile 和存档。"
                    }
                    Field {
                        id: temporary
                        visible: !root.translationsOnly
                        masked: true
                        placeholderText: "临时 API Key  ·  " + (root.settings.accountSource ? "留空使用" + root.settings.accountSource + "的密钥" : "仅本次有效，也可在 Nexus 账号中保存")
                    }
                    Line {
                        CheckBox { id: complete; visible: !!root.settings.rules && !root.translationsOnly; text: "自动补全中文翻译并存入仓库"; onClicked: root.plan() }
                        Item { Layout.fillWidth: true }
                        ActionButton {
                            text: "开始同步"; primary: true; enabled: !!root.syncPlan
                            onClicked: {
                                const args = root.syncArgs()
                                args.key = root.translationsOnly ? "" : temporary.text
                                temporary.clear()
                                root.details = []
                                root.run("sync", args)
                            }
                        }
                    }
                    Note { visible: !root.settings.rules && !root.translationsOnly; text: "当前构建未随附汉化规则，缺失的本地汉化需自行导入。" }
                    Note { visible: root.details.length > 0; color: Theme.warm; text: root.details.join("\n") }
                }
                Section {
                    visible: root.tab === 3
                    Line {
                        Title { text: "导入资源包" }
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "选择 .fmpack"; glyph: "folder"; onClicked: pick.choose("pack") }
                    }
                    Note { text: root.pack.message || "导入前会校验文件。仅从可信来源导入，增量包需先导入对应基包。" }
                    Line {
                        visible: !!root.pack.stamp
                        Field { id: newProfile; visible: !!root.pack.recipe; placeholderText: "新建独立 Profile 名称，留空仅入库" }
                        Item { visible: !root.pack.recipe; Layout.fillWidth: true }
                        ActionButton { text: "确认导入"; primary: true; onClicked: root.run("import", {path: root.packPath, stamp: root.pack.stamp, create: newProfile.text}) }
                    }
                    Divider {}
                    Line {
                        Title { text: "导出资源包" }
                        Choice { id: changes; model: ["整个仓库", "当前 Profile  ·  " + session.profileName].concat(root.presetNames); onActivated: root.message = "" }
                        ActionButton { text: "估算大小"; onClicked: root.run("estimate", root.exportArgs()) }
                    }
                    Note { text: "仅分享已获得分发许可的内容。导出包含原始模组归档，不含存档或密钥。选择基包后只导出差异文件。" }
                    Line {
                        ActionButton { text: "选择增量基包"; glyph: "folder"; onClicked: pick.choose("base") }
                        Type { Layout.fillWidth: true; text: root.fileName(root.basePath); size: 13; color: Theme.muted }
                        ActionButton { visible: !!root.basePath; glyph: "x"; tip: "取消增量导出"; flat: true; onClicked: root.basePath = "" }
                        ActionButton { text: root.basePath ? "增量导出" : "导出资源包"; primary: true; enabled: bridge.info.count > 0; onClicked: savePack.open() }
                    }
                }
                Section {
                    visible: root.tab === 4
                    Title { text: "Nexus API Key" }
                    Note { text: "当前来源  ·  " + (root.settings.accountSource || "未配置"); strong: true; color: Theme.green }
                    Field { id: account; masked: true; placeholderText: "填写个人 API Key，留空验证当前密钥"; onTextEdited: root.confirmClear = false }
                    Note { text: "安装版、便携版和 sdv 共用当前 Windows 用户的密钥。仅向 Nexus 官方接口发送密钥，验证后可由 Windows 加密保存。" }
                    Line {
                        ActionButton {
                            visible: root.settings.accountSaved === true; flat: true
                            text: root.confirmClear ? "确认清除" : "清除已存密钥"
                            onClicked: {
                                if (!root.confirmClear) root.confirmClear = true
                                else root.run("forgetAccount", {confirm: true})
                            }
                        }
                        ActionButton { visible: root.confirmClear; text: "取消"; onClicked: root.confirmClear = false }
                        Item { Layout.fillWidth: true }
                        ActionButton { text: "验证账号"; enabled: !!account.text.trim() || !!root.settings.accountSource; onClicked: root.run("verifyAccount", {key: account.text}) }
                        ActionButton { text: "验证并保存"; primary: true
                            enabled: !!account.text.trim() || (!!root.settings.accountSource && !root.settings.accountSaved)
                            onClicked: root.run("saveAccount", {key: account.text}) }
                    }
                    Note { visible: root.confirmClear; color: Theme.warm; text: "清除后 sdv 也将改用环境变量或旧版密钥文件。官网授权不受影响。" }
                }
            }
        }
        Divider {}
        Line {
            Layout.preferredHeight: 42
            Note {
                color: root.failed ? Theme.red : root.message || root.pending ? Theme.green : Theme.muted
                maximumLineCount: 2; elide: Text.ElideRight
                text: root.pending ? bridge.status || "正在处理…" : root.message ||
                      (bridge.readOnly ? "当前为只读模式，仓库操作已停用。" : root.dirty ? "保存或撤销编辑后可切换页面。" : "所有 Profile 共用当前仓库。")
                ToolTip.visible: hover.hovered && truncated
                ToolTip.text: text
                ToolTip.delay: 350
                HoverHandler { id: hover }
            }
            ActionButton { visible: root.pending === "repo.sync"; text: "停止同步"; onClicked: bridge.cancel() }
            ActionButton { visible: root.pending !== "repo.sync"; text: "关闭"; enabled: !root.pending; onClicked: root.close() }
        }
    }
}
