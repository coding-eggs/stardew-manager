import QtQuick
import QtQuick.Shapes
import "Style.js" as S

Item {
    id: mark
    property string modKey
    property bool single: false
    property bool sub: true
    property bool picked: false
    property bool partial: false
    property bool manual: false
    property bool highlight: false
    implicitWidth: 24; implicitHeight: 24
    Rectangle {
        anchors.centerIn: parent
        width: mark.sub ? 21 : 24; height: width
        radius: mark.single ? width / 2 : mark.sub ? 5 : 7
        color: mark.picked && !mark.single ? Theme.green : mark.highlight ? Theme.pale : Theme.surface
        border.width: mark.picked && !mark.single ? 0 : mark.single && mark.picked ? 2 : 1
        border.color: mark.highlight || mark.picked ? Theme.green : mark.sub ? Theme.choiceOutline : Theme.outline
        Rectangle {
            anchors.centerIn:parent; width:11; height:width; radius:width/2
            visible:mark.single && mark.picked; color:Theme.green
        }
        // Draw the mark on the same frame as the box, including on reused rows.
        Shape {
            id: icon
            objectName:mark.modKey ? "tick-"+mark.modKey : ""
            anchors.centerIn:parent; width:24; height:24; scale:mark.partial ? 0.75 : 2/3
            visible:mark.manual || (!mark.single && (mark.picked || !mark.sub))
            readonly property string glyph:mark.manual ? "info" : !mark.picked ? "plus" : mark.partial ? "minus" : "check"
            readonly property color ink:mark.manual ? Theme.muted : mark.picked ? Theme.accentText : Theme.green
            Component.onCompleted: if ("preferredRendererType" in icon) preferredRendererType = Shape.CurveRenderer
            ShapePath {
                fillColor:"transparent"; strokeColor:icon.ink; strokeWidth:mark.partial ? 3.4 : 2.3
                capStyle:ShapePath.RoundCap; joinStyle:ShapePath.RoundJoin
                PathSvg { path:S.glyph[icon.glyph] }
            }
        }
    }
}
