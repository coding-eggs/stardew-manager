import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

ApplicationWindow {
    id: win
    visible: true
    title: "FarmMods  ·  星露谷物语模组管理器  ·  " + (!bridge.live ? "界面预览" : bridge.readOnly ? "只读模式" : "2.0.1")
    width: Math.max(minimumWidth, Math.min(1460, Screen.desktopAvailableWidth-62))
    height: Math.max(minimumHeight, Math.min(902, Screen.desktopAvailableHeight-75))
    minimumWidth: 920; minimumHeight: 580
    property bool darkMode: bridge.preference("dark", false)
    Binding { target: Theme; property: "dark"; value: win.darkMode }
    function toggleTheme() {
        darkMode = !darkMode
        bridge.setPreference("dark", darkMode)
    }
    Component.onCompleted: bridge.applyWindowTheme(win, darkMode)
    onDarkModeChanged: if (visible) bridge.applyWindowTheme(win, darkMode)
    color: Theme.paper
    palette {
        window: Theme.surface
        windowText: Theme.ink
        base: Theme.field
        alternateBase: Theme.header
        text: Theme.ink
        placeholderText: Theme.muted
        button: Theme.surface
        buttonText: Theme.ink
        highlight: Theme.green
        highlightedText: Theme.accentText
        toolTipBase: Theme.header
        toolTipText: Theme.ink
        link: Theme.green
        mid: Theme.outline
        dark: Theme.muted
        light: Theme.line
        shadow: Theme.scrim
        disabled.text: Theme.disabled
        disabled.buttonText: Theme.disabled
        disabled.windowText: Theme.disabled
    }
    font.family: S.face
    font.pixelSize: 14
    readonly property bool narrow: width < 1170
    readonly property bool shortWindow: height < 740
    readonly property int gutter: narrow?14:22
    property bool dense: bridge.preference("dense",false)
    readonly property bool ready: bridge.live && bridge.loaded && !bridge.readOnly && !!session.profileName
    readonly property bool activeTask: bridge.busy && !["mods.status","mods.check"].includes(bridge.operation)
    readonly property bool panelsClosed: !sheet.visible && !warehouse.visible && !updates.visible && !saves.visible && !game.visible
    readonly property var emptyMod: ({key:"",name:"",id:"",original:"",description:"",version:"",usage:"",size:"",translation:"",children:[],dependencies:[]})
    property var focused: session.catalog[0] || emptyMod
    readonly property var installed: session.savedInfo.versions || ({})
    readonly property var savedRoots: session.savedInfo.roots || []
    readonly property int updateCount: updates.total
    property string appRelease: ""
    property var review: ({})
    property string problem: ""
    property bool discard: false
    property string moveTo: ""
    property string packAtLaunch: startupPack
    property string launchMode: "profile"
    function isSelected(mod) {
        return session.selected.includes(mod.key) ||
            (mod.children||[]).some(c=>session.selected.includes(c.key))
    }
    function select(key) {
        if(!session.profileName) newProfile(-1)
        else session.toggle(key)
    }
    function viewVersion(key){ updates.showVersion(key) }
    function reinstall(key){ updates.reinstall(key) }
    function exportMod(key){ updates.showExport(key) }
    function addOnly(){ warehouse.openAddOnly() }
    function showRepo(){ warehouse.open() }
    function showAccount(){ sheet.close(); warehouse.openAccount() }
    function addMod(){ if(session.profileName) warehouse.openAdd(); else addOnly() }
    function reinstallAll(){ sheet.close(); updates.reinstallAll() }
    function preview(which){
        review={}
        problem=""
        if(!bridge.live) return
        if(which==="changes" && session.dirty && !session.conflicts.length)
            bridge.run("plan", {roots:session.selected,chinese:session.chinese})
        if(which==="rollback") bridge.run("rollbackPlan",{})
        if(which==="launch") {
            launchMode=session.profileName?"profile":"default"
            if(launchMode==="profile") bridge.run("launchPlan",{})
        }
    }
    onClosing:function(event){
        if(!bridge.live || discard) return
        if(activeTask) {event.accepted=false;notify("当前操作完成后即可退出。");return}
        if(session.pending) {event.accepted=false;openPanel("discard")}
    }
    property string view: ""
    property int presetIndex: -1
    property bool showAliases: bridge.preference("aliases",true)
    property string message: ""
    function notify(msg) { message=msg; dismiss.restart() }
    function openPanel(which) {
        if(which==="warehouse"){showRepo();return}
        if(which==="saves"){saves.open();return}
        if(which==="game"){game.open();return}
        if(which==="updates"){updates.showUpdates();return}
        view=which
        preview(which)
        sheet.open()
    }
    function newProfile(idx) {
        presetIndex=idx
        openPanel("create")
    }
    function chooseProfile(idx) {
        if(bridge.live && idx!==session.current) {
            if(bridge.readOnly){session.switchTo(idx);library.reset()}
            else bridge.run("use",{target:session.profiles[idx]})
        } else {session.switchTo(idx);library.reset()}
    }
    function previewScene(scene) {
        if (scene.startsWith("dark-")) {
            win.darkMode = true
            scene = scene.slice(5)
        }
        if(["warehouse","saves","game","updates","settings","summary","launch"].includes(scene)) openPanel(scene)
        if(scene==="history"&&session.catalog.length) viewVersion(session.catalog[0].key)
        if(scene==="add") addMod()
        if(scene==="detail" && session.catalog.length) { library.expand("3753"); focused=session.catalog[0] }
        if(scene==="profile"&&session.profiles.length>1) { chooseProfile(1); focused=session.catalog[1]||emptyMod }
        if(scene==="presets") openPanel("presets")
        if(scene==="create") newProfile(-1)
        if(scene==="filter") library.filter("地图")
        if(scene==="changes") {
            session.toggle("169");session.toggle("f136000");session.toggle("2736")
            openPanel("changes")
        }
    }
    Shortcut { sequence: StandardKey.Find; enabled:win.panelsClosed&&!win.activeTask; onActivated: library.focusSearch() }
    Shortcut { sequence: StandardKey.New; enabled:win.panelsClosed&&!win.activeTask; onActivated: win.newProfile(-1) }
    Shortcut { sequence: "Ctrl+Return"; enabled:win.panelsClosed&&!win.activeTask; onActivated: win.openPanel("changes") }

    Sidebar {
        id: rail; enabled:!win.activeTask
        ui: win
        anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
        width: win.narrow?78:win.width<1300?184:208
    }
    Item {
        id: work; enabled:!win.activeTask
        anchors { left: rail.right; top: parent.top; right: parent.right; bottom: parent.bottom; leftMargin: win.gutter; rightMargin: win.gutter }
        RowLayout {
            id: header
            width: parent.width
            height: win.shortWindow ? 66 : 86
            spacing: 12
            Type { text:"模组管理"; size:win.shortWindow?23:26; strong:true }
            Rectangle { Layout.preferredWidth:1; Layout.preferredHeight:21; color:Theme.line; Layout.leftMargin:4 }
            ActionButton {
                id: picker
                Layout.maximumWidth: Math.max(145, work.width-520)
                text:session.profileName||"选择配置"; enabled:!!session.profileName; flat:true; textSize:16; tail:"down"; insetX:7
                glyph: "folder"; tip:"切换 Profile"
                onClicked: profileMenu.open()
                Popup {
                    id:profileMenu
                    width:220; y:picker.height+4; padding:6
                    background:Rectangle { color:Theme.surface; radius:10; border.color:Theme.line }
                    contentItem:ListView {
                        implicitHeight:Math.min(contentHeight,295)
                        clip:true
                        model:session.profiles
                        delegate:ActionButton {
                            required property string modelData
                            required property int index
                            width:ListView.view.width
                            text:modelData; flat:true; tinted:session.current===index
                            onClicked:{win.chooseProfile(index);profileMenu.close()}
                        }
                        ScrollBar.vertical:ScrollBar {}
                    }
                }
            }
            Type {
                visible:win.width>1220 && session.dirty
                color:Theme.warm; text:"有未应用的更改"; size:13
            }
            Item { Layout.fillWidth:true }
            ActionButton {
                visible:bridge.live
                text:win.narrow?"":"新增模组"; tip:"新增模组"; glyph:"mods"; implicitHeight:40; onClicked:win.addMod()
            }
            ActionButton {
                objectName:"newProfile";text:"新建配置"; glyph:"plus"; implicitHeight:40; onClicked:win.newProfile(-1)
            }
            ActionButton {
                objectName:"launchButton"; primary:true; glyph:"play"; text:"启动游戏"; implicitHeight:40; insetX:19
                tip:"使用当前配置、游戏默认目录或原版启动"
                onClicked: win.openPanel("launch")
            }
        }
        RowLayout {
            anchors { top: header.bottom; left:parent.left; right:parent.right; bottom:parent.bottom; bottomMargin:win.gutter }
            spacing:win.narrow?12:18
            Library {
                id:library; ui:win
                Layout.fillWidth:true; Layout.fillHeight:true
            }
            Detail {
                id:detail; ui:win; visible:library.rows.length>0
                Layout.preferredWidth:Math.max(277,Math.min(365,work.width*0.292))
                Layout.fillHeight:true
            }
            Rectangle {
                Layout.preferredWidth:Math.max(277,Math.min(365,work.width*0.292))
                Layout.fillHeight:true; visible:!detail.visible
                radius:15; color:Theme.surface; border.color:Theme.line
                Column {
                    anchors.centerIn:parent;spacing:12
                    Image {source:S.asset("chest");smooth:false;width:48;height:48;anchors.horizontalCenter:parent.horizontalCenter}
                    Type {text:"选择模组查看详情";color:Theme.muted}
                }
            }
        }
    }
    PreviewSheet { id:sheet; ui:win }
    Warehouse { id:warehouse; ui:win }
    SaveManager { id:saves; ui:win }
    GameMods { id:game; ui:win }
    ModUpdates { id:updates; ui:win }
    Connections {
        target:bridge
        function onCompleted(op,result) {
            if(op==="snapshot"){
                if(win.packAtLaunch) {
                    warehouse.previewPack(win.packAtLaunch)
                    win.packAtLaunch=""
                }
                if(result.warning) win.notify(result.warning)
                const next = session.entry(win.focused.key)
                win.focused=next.key?next:(session.catalog[0]||win.emptyMod)
                return
            }
            if(op==="app.check"){win.appRelease=result.message;return}
            if(op==="use"){library.reset();return}
            if(["plan","launchPlan","rollbackPlan"].includes(op)){win.review=result;return}
            if(op.indexOf(".")!==-1) return
            sheet.close()
            if(result.message)win.notify(result.message)
            if(result.warnings && result.warnings.length) {
                win.openPanel("notice")
                win.problem=result.warnings.join("\n")
            }
        }
        function onFailed(op,error){
            if(op==="app.check"){win.appRelease=error;return}
            if(op.indexOf(".")!==-1 || op==="snapshot")return
            if(sheet.visible) win.problem=error
            else win.notify(error)
        }
    }
    Rectangle {
        anchors.fill:parent; color:Theme.paper
        visible:bridge.live && !bridge.loaded
        MouseArea {anchors.fill:parent}
        Column {
            anchors.centerIn:parent; spacing:20
            Image {width:55;height:55;anchors.horizontalCenter:parent.horizontalCenter;source:S.asset("chest");smooth:false}
            Type {width:480; strong:true; size:19; horizontalAlignment:Text.AlignHCenter; text:bridge.busy?"正在加载 FarmMods":"暂时无法读取数据"}
            Type {width:480; wrapMode:Text.Wrap; elide:Text.ElideNone; horizontalAlignment:Text.AlignHCenter; text:bridge.status; color:Theme.muted}
            ActionButton {anchors.horizontalCenter:parent.horizontalCenter; visible:!bridge.busy; text:"重试"; primary:true; onClicked:bridge.run("snapshot",{})}
        }
    }
    Rectangle {
        visible:win.activeTask && bridge.loaded && win.panelsClosed
        anchors.horizontalCenter:parent.horizontalCenter;y:5
        width:Math.min(parent.width-30,progress.implicitWidth+36); height:32;radius:10;color:Theme.toast
        Type{id:progress;anchors.centerIn:parent;width:parent.width-20;horizontalAlignment:Text.AlignHCenter;size:13;color:"white";text:bridge.status}
    }
    Timer { id:dismiss; interval:5600; onTriggered:win.message="" }
    Rectangle {
        anchors { horizontalCenter:parent.horizontalCenter; bottom:parent.bottom; bottomMargin:92 }
        width:Math.min(parent.width-60,notice.implicitWidth+42); height:notice.implicitHeight+26; radius:12; color:Theme.toast
        visible:win.message!==""
        Type { id:notice; width:parent.width-42; wrapMode:Text.Wrap; maximumLineCount:5; anchors.centerIn:parent; color:"white"; text:win.message }
    }
}
