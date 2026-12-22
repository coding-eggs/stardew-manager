pragma Singleton
import QtQuick

QtObject {
    property bool dark: false

    // Neutral layers keep the pixel artwork and the green selection distinct.
    readonly property color paper: dark ? "#0f1113" : "#f4f7f5"
    readonly property color sidebar: dark ? "#141719" : "#fcfdfa"
    readonly property color surface: dark ? "#1a1d20" : "#ffffff"
    readonly property color header: dark ? "#222629" : "#f6f8f6"
    readonly property color field: dark ? "#121517" : "#f7f9f8"
    readonly property color line: dark ? "#33393b" : "#e0e8e3"
    readonly property color separator: dark ? "#2a3032" : "#edf1ed"
    readonly property color outline: dark ? "#475053" : "#c9d6cf"
    readonly property color choiceOutline: dark ? "#798b85" : "#94b1a2"
    readonly property color scrim: dark ? "#97000000" : "#58203930"
    readonly property color toast: dark ? "#244e3d" : "#183f31"
    readonly property color pending: dark ? "#efb564" : "#d38c39"

    readonly property color ink: dark ? "#f0f4f2" : "#20342e"
    readonly property color secondary: dark ? "#c6d2cd" : "#465e54"
    readonly property color muted: dark ? "#a3b3ad" : "#63756f"
    readonly property color green: dark ? "#70dcaa" : "#207855"
    readonly property color deep: dark ? "#9aebc5" : "#146443"
    readonly property color warm: dark ? "#ffc278" : "#996119"
    readonly property color red: dark ? "#ff998e" : "#af4937"
    readonly property color accentText: dark ? "#09291d" : "#ffffff"
    readonly property color focus: dark ? "#88eac0" : "#42a77a"
    readonly property color greenHover: dark ? "#8ae4b9" : "#196b48"
    readonly property color greenDown: dark ? "#56bf91" : "#125337"
    readonly property color pale: dark ? "#203c31" : "#e5f4eb"
    readonly property color hover: dark ? "#2b3434" : "#e9f2ed"
    readonly property color down: dark ? "#345548" : "#d3e9da"
    readonly property color disabled: dark ? "#85918c" : "#8b9b94"
    readonly property color disabledFill: dark ? "#2a3031" : "#eaf0ec"
    readonly property color toggleOff: dark ? "#576460" : "#becbc5"

    readonly property color brand: dark ? "#c5f3dc" : "#184a37"
    readonly property color navSelected: dark ? "#1e3d31" : "#def1e5"
    readonly property color navHover: dark ? "#252e2e" : "#eef5ef"
    readonly property color navText: dark ? "#d3dcd8" : "#374d46"
    readonly property color navIcon: dark ? "#b6c3be" : "#546962"
    readonly property color tabCount: dark ? "#2b503f" : "#e0f2e6"
    readonly property color neutralCount: dark ? "#2c3134" : "#f1f4f2"
    readonly property color selectedRow: dark ? "#1e3b30" : "#e6f5ed"
    readonly property color rowHover: dark ? "#273330" : "#f1f7f3"
    readonly property color childRow: dark ? "#171a1d" : "#f8faf9"
    readonly property color selectedLine: dark ? "#30493f" : "#d6ede0"
    readonly property color help: dark ? "#1e322c" : "#eff7f1"

    readonly property var badgeFill: dark
        ? ["#203e30","#213752","#382f51","#46341f","#303638"]
        : ["#e2f4e8","#eaf1fc","#f0ebfc","#fff1d9","#eef1ef"]
    readonly property var badgeText: dark
        ? ["#87e2a9","#a5ccff","#d5baff","#ffd28c","#c3cfca"]
        : ["#267449","#365f9a","#6948a4","#915b0b","#61716c"]
    readonly property var spriteFill: dark
        ? ["#3e3426","#203842","#2a3240","#423126","#3b3422","#253b2b","#253942","#323044","#413326"]
        : ["#f9eed6","#dfeff7","#e8eef8","#faeddc","#fff2d4","#e0f2e4","#e4eff5","#edeafa","#f9eedb"]
}
