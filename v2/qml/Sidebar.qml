import QtQuick
import QtQuick.Controls.Basic
import "Style.js" as S

Rectangle {
    id:side
    required property var ui
    color:Theme.sidebar
    Rectangle { anchors.right:parent.right; height:parent.height; width:1; color:Theme.line }
    Row {
        id: brand
        height:ui.shortWindow?66:86
        anchors.horizontalCenter:parent.horizontalCenter
        spacing:9
        Image { width:40; height:40; anchors.verticalCenter:parent.verticalCenter; source:"qrc:/FarmMods.ico"; currentFrame:Math.max(0,frameCount-1); smooth:false }
        Type { text:"FarmMods"; visible:!ui.narrow; font.pixelSize:23; latin:true; font.weight:Font.Bold; font.letterSpacing:-0.6; color:Theme.brand; anchors.verticalCenter:parent.verticalCenter }
    }
    component Entry: AbstractButton {
        id:entry
        property string glyph
        property string art
        property bool active:false
        property bool profile:false
        property bool pending:false
        width:side.width-26; height:ui.shortWindow?38:44
        anchors.horizontalCenter:parent.horizontalCenter
        hoverEnabled:true
        ToolTip.text:entry.text; ToolTip.visible:hovered&&(ui.narrow||name.truncated)
        ToolTip.delay:350
        HoverHandler {cursorShape:Qt.PointingHandCursor}
        background: Rectangle {
            color:entry.active&&!entry.profile?Theme.navSelected:entry.hovered||entry.visualFocus?Theme.navHover:"transparent"
            radius:9
            border.width:entry.visualFocus?2:0
            border.color:Theme.green
        }
        contentItem: Item {
            Item {
                id:icon
                width:entry.art?24:20; height:width
                x:ui.narrow?(parent.width-width)/2:13
                anchors.verticalCenter:parent.verticalCenter
                Image { visible:!!entry.art; source:entry.art?S.asset(entry.art):""; anchors.fill:parent; smooth:false }
                Mark { visible:!!entry.glyph; glyph:entry.glyph; width:20; ink:entry.active?Theme.green:Theme.navIcon; anchors.centerIn:parent }
            }
            Type {
                id:name
                visible:!ui.narrow
                anchors.left:icon.right; anchors.leftMargin:12
                anchors.right:parent.right; anchors.rightMargin:entry.profile?24:9
                anchors.verticalCenter:parent.verticalCenter
                text:entry.text; size:entry.profile?14:15; strong:entry.active
                color:entry.active?Theme.deep:Theme.navText
            }
            Rectangle {
                visible:entry.profile&&entry.active||entry.pending
                width:7;height:7;radius:4;color:entry.pending?Theme.pending:Theme.green
                anchors {right:parent.right;rightMargin:ui.narrow?3:12;verticalCenter:parent.verticalCenter}
            }
        }
    }
    Column {
        id:nav
        anchors.top:brand.bottom; width:parent.width; spacing:4
        Entry { text:"模组管理"; glyph:"mods"; active:true; onClicked:ui.chooseProfile(session.current) }
        Entry { visible:bridge.live; text:(side.width<200&&bridge.info.storage==="S3 私有库"?"S3 仓库":bridge.info.storage||"仓库管理")+(bridge.loaded?" · "+(bridge.info.online?bridge.info.count:"离线"):""); glyph:"box";onClicked:ui.openPanel("warehouse") }
        Entry { visible:bridge.live; text:"模组更新"+(ui.updateCount?"  ·  "+ui.updateCount:""); glyph:"history";enabled:!!session.profileName; onClicked:ui.openPanel("updates") }
        Entry { visible:bridge.live; text:"存档管理"; glyph:"file"; onClicked:ui.openPanel("saves") }
        Entry { visible:bridge.live; text:"游戏目录"; glyph:"folder"; onClicked:ui.openPanel("game") }
        Entry { objectName:"presets"; text:"预设库"; glyph:"grid"; onClicked:ui.openPanel("presets") }
        Entry { objectName:"summary"; text:"配置详情";enabled:!!session.profileName; glyph:"list"; onClicked:ui.openPanel("summary") }
        Entry { visible:!bridge.live; text:"变更预览"; glyph:"compare"; pending:session.dirty; onClicked:ui.openPanel("changes") }
        Item { width:parent.width; height:ui.shortWindow?16:31
            Rectangle { width:parent.width-40; height:1; anchors.centerIn:parent; color:Theme.line }
        }
        Item {
            width:parent.width;height:30
            Type { visible:!ui.narrow; x:26; text:"我的配置"; size:13; color:Theme.muted; anchors.verticalCenter:parent.verticalCenter }
            ActionButton { x:ui.narrow?(parent.width-width)/2:side.width-width-17; width:30; height:28; glyph:"plus"; flat:true; tip:"新建配置"; onClicked:ui.newProfile(-1) }
        }
    }
    ListView {
        id:profiles
        anchors {top:nav.bottom; topMargin:4; bottom:settings.top; bottomMargin:6}
        width:parent.width; clip:true; boundsBehavior:Flickable.StopAtBounds
        model:session.profiles
        currentIndex:session.current
        onCountChanged: Qt.callLater(function(){profiles.positionViewAtIndex(session.current,ListView.Contain)})
        delegate:Entry {
            required property int index
            required property string modelData
            objectName:"profile-"+index; text:modelData; active:session.current===index; profile:true
            art:["chicken","tree","berry","flower","chest"][index%5]
            onClicked:ui.chooseProfile(index)
        }
        ScrollBar.vertical: ScrollBar { width:7 }
    }
    Item {
        id:settings
        anchors.bottom:about.top
        width:parent.width; height:ui.shortWindow?38:44
        Entry {
            objectName:"settingsButton"
            anchors.horizontalCenterOffset:ui.narrow?0:-21
            width:side.width-26-(ui.narrow?0:42)
            text:bridge.live?"设置":"界面设置"; glyph:"settings"
            onClicked:ui.openPanel("settings")
        }
        ActionButton {
            objectName:"themeShortcut"
            anchors {right:parent.right;rightMargin:14;verticalCenter:parent.verticalCenter}
            visible:!ui.narrow; width:36;height:36;iconSize:19;flat:true
            foreground:hovered||visualFocus?Theme.green:Theme.navIcon
            glyph:ui.darkMode?"sun":"moon"
            tip:ui.darkMode?"切换到浅色模式":"切换到深色模式"
            onClicked:ui.toggleTheme()
        }
    }
    Entry { id:about; anchors.bottom:meadow.top; text:bridge.live?(bridge.readOnly?"只读模式":"FarmMods  2.0.1"):(ui.narrow?"预览说明":"v2.0  界面预览"); glyph:"info"; onClicked:ui.openPanel("about") }
    Image {
        id:meadow
        anchors.bottom:parent.bottom; width:parent.width-1
        height:!ui.narrow&&side.height>=710?Math.min(width*0.72,side.height-(bridge.live?700:560)):10
        source:height>20?"qrc:/assets/meadow.png":""
        mipmap:true; fillMode:Image.PreserveAspectCrop; verticalAlignment:Image.AlignBottom
        Rectangle {
            anchors.fill:parent
            gradient: Gradient {
                GradientStop {position:0; color:side.color}
                GradientStop {position:0.52; color:Qt.alpha(side.color,Theme.dark?0.59:0)}
                GradientStop {position:1; color:Qt.alpha(side.color,Theme.dark?0.20:0)}
            }
        }
    }
}
