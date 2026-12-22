import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import "Style.js" as S

Rectangle {
    id:lib
    required property var ui
    color:Theme.surface; border.color:Theme.line; radius:15
    property bool only:false
    property int category:0
    property var expanded:[]
    readonly property bool slim: width<675
    readonly property bool compact: ui.dense || ui.shortWindow
    readonly property var rows:S.filtered(session.catalog, search.text, only?session.selected:[],only,category,expanded)
    readonly property bool spacious: width >= 790
    readonly property int checkW: slim ? 50 : spacious ? 72 : 60
    readonly property int zhW: slim ? 92 : spacious ? 110 : 96
    readonly property int versionW: slim ? 68 : spacious ? 88 : 74
    readonly property int idW: slim ? 64 : spacious ? 78 : 68
    readonly property int typeW: slim ? 0 : Math.min(114, Math.round(width * 0.133))
    readonly property int nameW: width - checkW - zhW - versionW - idW - typeW - 2
    function expand(k) { expanded=expanded.indexOf(k)<0 ? expanded.concat([k]) : expanded.filter(x=>x!==k) }
    function focusSearch(){ search.forceActiveFocus();search.selectAll() }
    function filter(query){search.text=query}
    function reset(){only=false;category=0;expanded=[];search.clear();list.positionViewAtBeginning();ui.focused=session.catalog[0]||ui.emptyMod}
    onRowsChanged: {
        if(rows.length && (!ui.focused || !rows.some(r=>r.item.key===ui.focused.key))) ui.focused=rows[0].item
    }
    component Tab: AbstractButton {
        id:tab
        property bool chosen
        property int amount
        hoverEnabled:true; implicitWidth:labelRow.implicitWidth+2; Layout.fillHeight:true
        HoverHandler { cursorShape:Qt.PointingHandCursor }
        contentItem:Row {
            id:labelRow;spacing:6
            Type { text:tab.text; font.pixelSize:slim?14:15; color:tab.chosen||tab.hovered?Theme.green:Theme.muted; strong:tab.chosen; anchors.verticalCenter:parent.verticalCenter }
            Rectangle { visible:lib.width>515; width:num.implicitWidth+12; height:20; radius:7; color:tab.chosen?Theme.tabCount:Theme.neutralCount;anchors.verticalCenter:parent.verticalCenter
                Type { id:num; anchors.centerIn:parent; text:tab.amount; latin:true; strong:true; size:12; color:tab.chosen?Theme.deep:Theme.muted }
            }
        }
        background:Rectangle {color:tab.visualFocus?Theme.pale:"transparent"
            Rectangle { visible:tab.chosen; width:parent.width; height:3; radius:1; color:Theme.green; anchors.bottom:parent.bottom }
        }
    }
    RowLayout {
        id:toolbar; height:ui.shortWindow?58:68
        anchors { left:parent.left;right:parent.right;leftMargin:slim?12:20;rightMargin:slim?10:16; top:parent.top }
        spacing:slim?10:17
        Tab { text:"全部模组"; amount:session.catalog.length; chosen:!lib.only; onClicked:lib.only=false }
        Tab { text:"已选择"; amount:session.selected.length; chosen:lib.only; onClicked:lib.only=true }
        Item {Layout.fillWidth:true; Layout.preferredWidth:lib.width>700?26:0}
        TextField {
            id:search; objectName:"search"
            Layout.fillWidth:true; Layout.maximumWidth:275; Layout.preferredWidth:245; Layout.minimumWidth:100; Layout.preferredHeight:36
            leftPadding:34; rightPadding:search.text?32:5; verticalAlignment:TextInput.AlignVCenter
            selectByMouse:true; font.pixelSize:13; font.family:S.face
            color:Theme.ink; placeholderText:width<185?"搜索模组":"搜索中英文名或 ID"
            placeholderTextColor:Theme.muted; selectionColor:Theme.green; selectedTextColor:Theme.accentText
            background: Rectangle {radius:8;color:search.activeFocus?Theme.surface:Theme.field;border.color:search.activeFocus?Theme.green:Theme.line}
            Mark {x:10; anchors.verticalCenter:parent.verticalCenter; glyph:"search"; width:17}
            ActionButton { visible:search.text!==""; width:27; height:27; anchors.right:parent.right; anchors.rightMargin:4;anchors.verticalCenter:parent.verticalCenter;flat:true;glyph:"x";tip:"清除";onClicked:search.clear() }
            Keys.onEscapePressed: search.clear()
            onTextChanged: list.positionViewAtBeginning()
        }
        ActionButton {
            id:filters
            text:lib.width>585?S.categories[lib.category]:""; glyph:"filter"; tip:S.categories[lib.category]
            tinted:lib.category!==0; implicitHeight:36; insetX:10; textSize:13
            onClicked:filterMenu.open()
            Popup {
                id:filterMenu; width:144; x:filters.width-width; y:filters.height+4; padding:5
                background:Rectangle{color:Theme.surface;radius:10;border.color:Theme.line}
                contentItem:Column {
                    Repeater {
                        model:S.categories
                        ActionButton {
                            required property int index
                            required property string modelData
                            text:modelData; width:134; flat:true; tinted:lib.category===index
                            onClicked:{lib.category=index;filterMenu.close();list.positionViewAtBeginning()}
                        }
                    }
                }
            }
        }
    }
    component Heading: Type {color:Theme.muted; size:13; height:head.height; horizontalAlignment:Text.AlignHCenter}
    Rectangle {
        id:head
        anchors {top:toolbar.bottom;left:parent.left;right:parent.right;leftMargin:1;rightMargin:1}
        height:ui.shortWindow?33:39;color:Theme.header
        Row {
            Heading {width:lib.nameW; horizontalAlignment:Text.AlignLeft; leftPadding:20; text:"模组名称"}
            Heading {width:lib.typeW; visible:!lib.slim; text:"分类"}
            Heading {width:lib.idW; text:"模组 ID"}
            Heading {width:lib.versionW; text:"版本"}
            Heading {width:lib.zhW; text:"汉化状态"}
            Heading {width:lib.checkW; text:"选择"}
        }
    }
    ListView {
        id:list
        anchors { left:parent.left; right:parent.right;top:head.bottom; bottom:foot.top; leftMargin:1;rightMargin:1 }
        clip:true; boundsBehavior:Flickable.StopAtBounds; model:lib.rows
        reuseItems:true; keyNavigationEnabled:false
        Component.onCompleted: Qt.callLater(function(){ list.positionViewAtBeginning() })
        ScrollBar.vertical:ScrollBar{width:8}
        delegate: Item {
            id:row
            required property var modelData
            readonly property var mod:modelData.item
            readonly property bool sub:mod.parentKey!==""
            readonly property bool active:mod.key===ui.focused.key
            readonly property bool picked:ui.isSelected(mod)
            readonly property bool hasChildren:mod.children.length>0
            readonly property var progress:hasChildren ? session.childProgress(mod.children,session.selected,ui.savedRoots) : null
            readonly property bool partial:picked && !!progress && progress.missing.length > 0
            readonly property string childLabel: {
                if (!progress) return ""
                if (!picked || !progress.total) return mod.children.length + " 个子项"
                if (!progress.any) return "仅本体"
                return partial ? "子项 " + progress.count + "/" + progress.total : "子项已全选"
            }
            width:ListView.view.width
            readonly property int ideal:lib.compact?55:lib.width>810?70:65
            height:list.height<200?ideal:Math.floor(list.height / Math.round(list.height/ideal))
            AbstractButton {
                id:hit; objectName:"row-"+row.mod.key; anchors.fill:parent; hoverEnabled:true
                Accessible.name:row.mod.name+"，模组 ID "+row.mod.id
                background:Rectangle {
                    color:row.active?Theme.selectedRow:hit.hovered||hit.visualFocus?Theme.rowHover:row.sub?Theme.childRow:Theme.surface
                    border.width:hit.visualFocus?1:0; border.color:Theme.green
                }
                HoverHandler {cursorShape:Qt.PointingHandCursor}
                onClicked:ui.focused=row.mod
            }
            Row {
                anchors.fill:parent
                Item {
                    width:lib.nameW; height:parent.height
                    ActionButton {
                        id:expandBtn; objectName:"expand-"+row.mod.key
                        visible:row.hasChildren; width:25;height:30; x:lib.slim?0:4;anchors.verticalCenter:parent.verticalCenter
                        flat:true; iconSize:15; glyph:row.modelData.open?"down":"right";tip:row.modelData.open?"收起子模组":"展开子模组"
                        onClicked:{ui.focused=row.mod;lib.expand(row.mod.key)}
                    }
                    Rectangle {
                        id:tile
                        x:(lib.slim?24:31)+(row.sub?14:0)
                        anchors.verticalCenter:parent.verticalCenter
                        width:lib.compact||lib.slim?35:43; height:width;radius:10
                        color:Theme.spriteFill[(S.sprites.indexOf(row.mod.key)+9)%9]
                        Image { anchors.centerIn:parent; width:parent.width-5; height:width; smooth:false; source:S.asset(S.picture(row.mod)) }
                    }
                    Column {
                        anchors {left:tile.right; leftMargin:lib.slim?8:12; right:parent.right; rightMargin:5; verticalCenter:parent.verticalCenter}
                        spacing:2
                        Row {
                            width:parent.width; spacing:6
                            Type { text:row.mod.name; size:lib.compact||lib.slim?14:16; strong:row.active; color:row.active?Theme.deep:Theme.ink
                                width:Math.min(implicitWidth,parent.width-(childCount.visible?childCount.width+6:0))
                                ToolTip.visible:truncated&&hit.hovered; ToolTip.text:text+"  "+row.mod.original
                            }
                            Type {
                                id:childCount; visible:row.hasChildren&&!lib.slim; size:12
                                color:row.picked && row.progress?.total ? Theme.green : Theme.muted
                                text:row.childLabel; anchors.verticalCenter:parent.verticalCenter
                            }
                        }
                        Type { text:row.mod.original; visible:ui.showAliases && !(row.sub&&lib.slim); width:parent.width; size:lib.slim?13:14; latin:true; color:Theme.muted }
                        Type {visible:row.sub&&lib.slim; width:parent.width;size:12;color:Theme.green;text:row.mod.groupTitle+(row.mod.single?" · 单选":" · 多选")}
                    }
                }
                Item {
                    visible:!lib.slim; height:parent.height; width:lib.typeW
                    Column {
                        anchors.centerIn:parent;spacing:3
                        Type {anchors.horizontalCenter:parent.horizontalCenter;text:row.sub?row.mod.groupTitle:row.mod.category;size:row.sub?13:14;color:Theme.secondary}
                        Type {anchors.horizontalCenter:parent.horizontalCenter;visible:row.sub;text:row.mod.single?"单选":"多选";size:12;color:row.mod.single?Theme.warm:Theme.green;strong:true}
                    }
                }
                Type {
                    objectName: "modId-" + row.mod.key
                    width: lib.idW; height: parent.height
                    text: row.mod.id
                    latin: true; size: lib.slim ? 13 : 14
                    color: Theme.secondary
                    horizontalAlignment: Text.AlignHCenter
                    fontSizeMode: Text.HorizontalFit; minimumPixelSize: 11
                    HoverHandler { id: idHover }
                    ToolTip.visible: idHover.hovered && row.mod.key.startsWith("f")
                    ToolTip.delay: 450
                    ToolTip.text: "文件 ID  " + row.mod.key.slice(1)
                }
                Type { height:parent.height;width:lib.versionW;text:ui.installed[row.mod.key]||row.mod.version; size:lib.slim?14:15; latin:true; horizontalAlignment:Text.AlignHCenter; color:Theme.secondary
                    ToolTip.visible:truncated&&hit.hovered; ToolTip.text:text
                }
                Item {
                    width:lib.zhW; height:parent.height
                    Rectangle {
                        readonly property string zh:row.mod.translation
                        readonly property int kind:zh==="内置中文"?0:zh==="独立汉化"?1:zh==="内置＋独立"?2:zh==="手动汉化"?3:4
                        anchors.centerIn:parent; radius:6; width:badge.implicitWidth+15; height:23
                        color:Theme.badgeFill[kind]
                        Type {id:badge; text:parent.zh; size:lib.slim?12:13; anchors.centerIn:parent;color:Theme.badgeText[parent.kind]}
                    }
                }
                Item {
                    width:lib.checkW; height:parent.height
                    AbstractButton {
                        id:toggle; objectName:"pick-"+row.mod.key
                        width:38; height:38; anchors.centerIn:parent; hoverEnabled:true
                        enabled:S.canChoose(row.mod,row.picked,ui.savedRoots)
                        Accessible.name:(row.mod.single?"单选 ":row.sub?"多选 ":"")+row.mod.name
                        Accessible.role:row.mod.single?Accessible.RadioButton:Accessible.CheckBox
                        Accessible.checkable:true
                        Accessible.checked:row.picked && !row.partial
                        Accessible.checkStateMixed:row.partial
                        Accessible.description:ToolTip.text
                        ToolTip.visible:hovered;ToolTip.delay:420
                        ToolTip.text:{
                            const p = row.progress
                            if (p && p.total) return S.groupTip(p,row.picked)
                            return row.picked?"取消选择":row.mod.single?"选择此项并替换同组选项":row.sub?"可以与同组其他项一起选择":"加入当前配置"
                        }
                        HoverHandler { cursorShape:Qt.PointingHandCursor }
                        background:ChoiceMark {
                            objectName:"mode-"+row.mod.key
                            modKey:row.mod.key
                            partial:row.partial
                            single:!!row.mod.single;sub:row.sub;picked:row.picked;manual:row.mod.manual
                            highlight:toggle.hovered||toggle.visualFocus
                        }
                        onClicked:{
                            ui.focused=row.mod
                            if (row.partial) session.selectChildren(row.mod.key)
                            else ui.select(row.mod.key)
                        }
                    }
                }
            }
            Rectangle {height:1;color:row.active?Theme.selectedLine:Theme.separator;width:parent.width-24;anchors.bottom:parent.bottom;anchors.horizontalCenter:parent.horizontalCenter}
        }
    }
    Column {
        visible:list.count===0; spacing:14
        anchors.centerIn:list
        Mark {glyph:"search";width:28;anchors.horizontalCenter:parent.horizontalCenter}
        Type {text:!session.catalog.length?"仓库中还没有可用模组":lib.only&&session.selected.length===0?"当前配置还没有选择模组":"没有找到符合条件的模组";strong:true;anchors.horizontalCenter:parent.horizontalCenter}
        ActionButton {text:!session.catalog.length?"打开仓库管理":"显示全部模组";anchors.horizontalCenter:parent.horizontalCenter;onClicked:!session.catalog.length?ui.showRepo():lib.reset()}
    }
    Item {
        id:foot
        anchors { left:parent.left; right:parent.right; bottom:parent.bottom }
        height:ui.shortWindow?59:70
        Rectangle { width:parent.width; height:1; color:Theme.line }
        RowLayout {
            anchors.fill:parent; anchors.leftMargin:lib.slim?10:18;anchors.rightMargin:lib.slim?10:16
            spacing:lib.slim?6:12
            AbstractButton {
                id:zhToggle; objectName:"zhToggle"; enabled:!!session.profileName
                implicitWidth:switchLine.implicitWidth; implicitHeight:40; hoverEnabled:true
                Accessible.name:"自动汉化"; onClicked:session.chinese=!session.chinese
                HoverHandler {cursorShape:Qt.PointingHandCursor}
                contentItem: Row {
                    id:switchLine;spacing:8
                    Rectangle {
                        width:35;height:20;radius:10;color:session.chinese?Theme.green:Theme.toggleOff; anchors.verticalCenter:parent.verticalCenter
                        Rectangle {width:14;height:14;radius:7;color:session.chinese?Theme.accentText:"white";y:3;x:session.chinese?18:3;Behavior on x{NumberAnimation{duration:110;easing.type:Easing.OutQuad}}}
                    }
                    Type {text:"自动汉化";size:13;color:zhToggle.visualFocus?Theme.green:Theme.ink;anchors.verticalCenter:parent.verticalCenter}
                }
            }
            Item {Layout.fillWidth:true}
            Type { visible:!lib.slim; size:13; color:session.dirty?Theme.warm:Theme.muted; text:session.dirty?"新增 "+session.added.length+"   移除 "+session.removed.length:"已选 "+session.selected.length+" 个模组" }
            ActionButton {text:"撤销"; glyph:"undo";flat:true;enabled:session.dirty;insetX:9;onClicked:session.revert()}
            ActionButton {objectName:"review";text:session.profileName?"预览更改":"新建配置";primary:true;tail:"right";onClicked:session.profileName?ui.openPanel("changes"):ui.newProfile(-1)}
        }
    }
}
