import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

Rectangle {
    id:panel
    required property var ui
    property var mod:ui.focused
    readonly property bool included:ui.isSelected(mod)
    property bool deps:false
    property bool kids:false
    readonly property int pad:width<300?16:21
    color:Theme.surface; border.color:Theme.line; radius:15
    onModChanged:{ deps=false;kids=false;scroll.contentY=0 }

    Flickable {
        id:scroll
        clip:true; boundsBehavior:Flickable.StopAtBounds
        anchors { left:parent.left;right:parent.right;top:parent.top;bottom:actions.top;margins:1 }
        contentWidth:width; contentHeight:body.height+12
        ScrollBar.vertical:ScrollBar {width:7}
        Column {
            id:body
            width:parent.width
            Item {
                width:parent.width; height:Math.min(width*0.555,panel.height*0.26); clip:true
                Image {
                    id:scene
                    opacity:Theme.dark?0.83:1
                    readonly property int tile:S.atlas(panel.mod)
                    anchors.fill:parent;source:"qrc:/assets/valley.png"
                    sourceClipRect:Qt.rect(4+(tile%2)*768,4+Math.floor(tile/2)*512,760,504)
                    fillMode:Image.PreserveAspectCrop
                    mipmap:true
                }
                // Mask just the two outside corners without a GPU-only effect.
                Repeater {
                    model:2
                    Canvas {
                        required property int index
                        width:15;height:15; x:index===0?0:parent.width-width; scale:1
                        transform: Scale {origin.x:7.5;xScale:index===1?-1:1}
                        readonly property color maskColor:Theme.paper
                        onMaskColorChanged:requestPaint()
                        onPaint:{
                            let c=getContext("2d");c.fillStyle=maskColor;c.beginPath()
                            c.moveTo(0,0);c.lineTo(15,0);c.arc(15,15,15,-Math.PI/2,-Math.PI,true);c.closePath();c.fill()
                        }
                    }
                }
            }
            Column {
                x:panel.pad; width:parent.width-2*x
                spacing:0
                Item {width:1;height:17}
                RowLayout {
                    width:parent.width
                    Type {Layout.fillWidth:true; text:panel.mod.name; size:20; strong:true; wrapMode:Text.Wrap; elide:Text.ElideNone }
                    ActionButton {
                        tip:"打开 Nexus 原页"; flat:true;glyph:"link";iconSize:17;implicitWidth:28;implicitHeight:30
                        visible:Number(panel.mod.id)>0
                        onClicked:Qt.openUrlExternally("https://www.nexusmods.com/stardewvalley/mods/"+panel.mod.id)
                    }
                }
                Type {width:parent.width; text:panel.mod.original; latin:true; size:14; color:Theme.muted;wrapMode:Text.Wrap;elide:Text.ElideNone}
                Item {width:1;height:14}
                Paragraph {text:panel.mod.description}
                Item {width:1;height:14}
                Rule {}
                Item {width:1;height:10}
                Meta {field:"分组";visible:!!panel.mod.parentKey;value:(panel.mod.groupTitle||"")+(panel.mod.single?" · 单选":" · 多选")}
                Meta {field:"模组 ID";value:panel.mod.id}
                Meta {field:bridge.live?"仓库版本":"版本";value:panel.mod.available===false?"未入库":panel.mod.version}
                Meta {field:"当前安装";value:ui.installed[panel.mod.key]||"未安装";visible:bridge.live}
                Meta {field:"文件大小";value:panel.mod.size}
                Meta {field:"汉化状态";value:panel.mod.translation}
                Flow {
                    width:parent.width;spacing:4;visible:bridge.live && !!session.profileName;topPadding:8
                    ActionButton {text:"历史版本";glyph:"history";insetX:7;textSize:13;flat:true;tinted:true;onClicked:ui.viewVersion(panel.mod.key)}
                    ActionButton {text:"重装";insetX:8;textSize:13;flat:true;visible:!!ui.installed[panel.mod.key];enabled:!session.dirty&&!bridge.readOnly;onClicked:ui.reinstall(panel.mod.key)}
                    ActionButton {text:"导出";insetX:8;textSize:13;flat:true;enabled:!bridge.readOnly;onClicked:ui.exportMod(panel.mod.key)}
                }
                Item {width:1;height:10}
                Rule {}
                Fold {
                    iconName:"stack";text:"子模组";amount:panel.mod.children.length
                    visible:amount>0; expanded:panel.kids;onClicked:panel.kids=!panel.kids
                }
                Column {
                    visible:panel.kids; width:parent.width
                    Repeater {
                        model:panel.mod.children
                        Column {
                            required property var modelData
                            required property int index
                            width:parent.width
                            Type {text:modelData.groupTitle+(modelData.single?" · 单选":" · 多选");size:12;color:Theme.muted;height:28
                                visible:index===0 || panel.mod.children[index-1].groupTitle!==modelData.groupTitle}
                            RowLayout {
                                width:parent.width; height:36
                                Type {text:modelData.name;Layout.fillWidth:true;size:13}
                                AbstractButton {
                                    id:pickChild
                                    implicitWidth:34;implicitHeight:32;hoverEnabled:true
                                    readonly property bool chosen:session.selected.includes(modelData.key)
                                    enabled:S.canChoose(modelData,chosen,ui.savedRoots)
                                    Accessible.role:modelData.single?Accessible.RadioButton:Accessible.CheckBox
                                    Accessible.name:modelData.name;Accessible.checked:chosen
                                    background:ChoiceMark {picked:pickChild.chosen;single:modelData.single;manual:modelData.manual;highlight:pickChild.hovered||pickChild.visualFocus}
                                    onClicked:ui.select(modelData.key)
                                }
                            }
                        }
                    }
                }
                Fold {iconName:"mods";text:"技术前置";amount:panel.mod.dependencies.length;expanded:panel.deps;onClicked:panel.deps=!panel.deps}
                Paragraph {visible:panel.deps;text:panel.mod.dependencies.join("、");size:13;bottomPadding:10}
                Rule {}
                Item {width:1;height:14}
                Row {
                    spacing:8
                    Mark {glyph:"book"; ink:Theme.green; anchors.verticalCenter:parent.verticalCenter}
                    Type {text:"使用说明";strong:true}
                }
                Item {width:1;height:7}
                Paragraph {text:panel.mod.usage;size:13}
            }
        }
    }
    component Paragraph:Type {
        width:parent.width;wrapMode:Text.Wrap;elide:Text.ElideNone;lineHeight:1.34;color:Theme.secondary;size:14
    }
    component Rule: Rectangle {width:parent.width;height:1;color:Theme.line}
    component Meta: Item {
        property string field
        property string value
        width:parent.width; height:ui.shortWindow?26:29
        Type {text:parent.field;color:Theme.muted;size:13;anchors.verticalCenter:parent.verticalCenter}
        Type {text:parent.value;size:14;latin:parent.field!=="汉化状态";anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter}
    }
    component Fold: AbstractButton {
        id:fold
        property int amount
        property string iconName
        property bool expanded
        width:parent.width; height:44; hoverEnabled:true
        HoverHandler{cursorShape:Qt.PointingHandCursor}
        contentItem:RowLayout {
            spacing:8
            Mark {glyph:fold.iconName;ink:Theme.green}
            Type {text:fold.text;strong:true;color:fold.hovered||fold.visualFocus?Theme.green:Theme.ink}
            Type {text:fold.amount;color:Theme.muted;latin:true}
            Item{Layout.fillWidth:true}
            Mark{glyph:fold.expanded?"down":"right";width:15}
        }
    }
    Item {
        id:actions
        height:ui.shortWindow?59:70
        anchors {left:parent.left;right:parent.right;bottom:parent.bottom}
        Rule {}
        ActionButton {
            objectName:"detailToggle"
            anchors.centerIn:parent; width:parent.width-2*panel.pad
            primary:!panel.included; enabled:S.canChoose(panel.mod,panel.included,ui.savedRoots)
            text:!session.profileName?"新建配置":panel.mod.manual?"需要手动安装":panel.included?"从配置中移除":panel.mod.single?"选择此项并替换同组选择":"加入当前配置"
            glyph:panel.included?"minus":"plus"
            onClicked:ui.select(panel.mod.key)
        }
    }
}
