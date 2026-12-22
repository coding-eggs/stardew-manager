import QtQuick
import QtQuick.Layouts
import "Style.js" as S

Image {
    property string glyph
    property color ink: Theme.muted
    property real weight: 1.8
    width: 18; height: width
    Layout.preferredWidth: 18
    Layout.preferredHeight: 18
    sourceSize: Qt.size(width*2,height*2)
    source: !glyph ? "" : "data:image/svg+xml;utf8,"+encodeURIComponent(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24"><path fill="'
        +(glyph==="play"?ink:"none")+'" stroke="'+ink+'" stroke-width="'+weight+
        '" stroke-linecap="round" stroke-linejoin="round" d="'+S.glyph[glyph]+'"/></svg>')
    mipmap: true
}
