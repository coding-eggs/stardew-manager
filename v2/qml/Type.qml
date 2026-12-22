import QtQuick
import "Style.js" as S
Text {
    property int size: 14
    property bool strong: false
    property bool latin: false
    font.family: latin ? S.latin : S.face
    font.pixelSize: size
    font.weight: strong ? (latin?Font.DemiBold:Font.Bold) : Font.Normal
    color: Theme.ink
    textFormat: Text.PlainText
    verticalAlignment: Text.AlignVCenter
    elide: Text.ElideRight
}
