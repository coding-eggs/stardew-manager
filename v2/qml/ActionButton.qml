import QtQuick
import QtQuick.Controls.Basic
import "Style.js" as S

AbstractButton {
    id: control
    property string glyph
    property string tail
    property bool primary: false
    property bool flat: false
    property bool tinted: false
    property color foreground: !enabled ? Theme.disabled : primary ? Theme.accentText : tinted||hovered ? Theme.deep : Theme.ink
    property int textSize: 14
    property int iconSize: 17
    property int insetX: text ? 14 : 8
    property string tip
    readonly property real decoration: 2*insetX+(glyph?iconSize+(text?7:0):0)+(tail?21:0)
    implicitWidth: title.implicitWidth+decoration
    implicitHeight: 38
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    ToolTip.visible: tip && hovered
    ToolTip.delay: 550
    ToolTip.text: tip
    Accessible.name: text || tip
    HoverHandler { cursorShape: control.enabled?Qt.PointingHandCursor:Qt.ArrowCursor }
    background: Rectangle {
        radius: 8
        color: !control.enabled ? (control.flat?"transparent":Theme.disabledFill)
             : control.primary ? (control.down?Theme.greenDown:control.hovered?Theme.greenHover:Theme.green)
             : control.down?Theme.down:control.hovered?Theme.hover:control.tinted?Theme.pale:control.flat?"transparent":Theme.surface
        border.color: control.visualFocus ? Theme.focus : Theme.line
        border.width: control.visualFocus?2:control.primary||control.flat||control.tinted?0:1
        Behavior on color { ColorAnimation { duration: 95 } }
    }
    contentItem: Item {
        Row {
            id: line
            anchors.centerIn: parent
            spacing: 7
            Mark { visible: !!control.glyph; glyph: control.glyph; ink: control.foreground; width: control.iconSize; anchors.verticalCenter: parent.verticalCenter }
            Type { id:title; width:Math.max(0,Math.min(implicitWidth,control.width-control.decoration)); visible: !!control.text; text: control.text; color: control.foreground; size: control.textSize; strong: control.primary; anchors.verticalCenter: parent.verticalCenter }
            Mark { visible: !!control.tail; glyph: control.tail; ink: control.foreground; width: 14; anchors.verticalCenter: parent.verticalCenter }
        }
    }
}
