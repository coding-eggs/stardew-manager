import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as Native
import "Style.js" as S

Popup {
    id:popup
    required property var ui
    readonly property string kind:ui.view
    readonly property var titles:({presets:"预设库",create:"新建配置",changes:"预览更改",settings:bridge.live?"设置":"界面设置",about:"关于 FarmMods",summary:"配置详情",launch:bridge.live?"启动游戏":"启动预览",rollback:"回滚配置",discard:"退出 FarmMods",relocate:"更改 Profile 位置",notice:"操作提醒"})
    readonly property var choice:ui.presetIndex>=0?session.presets[ui.presetIndex]:null
    readonly property bool canApply:session.dirty && !session.conflicts.length
    readonly property bool waiting: ui.activeTask
    readonly property bool writable: !waiting && !bridge.readOnly
    readonly property var review: ui.review
    property string warning
    property bool hardwareAcceleration: bridge.hardwareAcceleration()
    Native.FolderDialog {
        id:chooseHome
        title:"选择已有数据目录（含 repository.json 或 selection.json）"
        onAccepted:if(!bridge.openHome(selectedFolder))ui.problem="请选中原版数据目录。便携版通常是程序旁的 local 文件夹。"
    }
    Native.FolderDialog {
        id:moveProfiles
        title:"选择新的空目录"
        onAccepted:{ui.moveTo=bridge.localPath(selectedFolder);ui.openPanel("relocate")}
    }
    parent:Overlay.overlay
    anchors.centerIn:parent
    width:kind==="presets"?605:bridge.live?550:500
    height:Math.min(ui.height-60,panel.implicitHeight+padding*2)
    padding:24
    background:Rectangle {color:Theme.surface;radius:17}
    modal:true;focus:true
    closePolicy: waiting?Popup.NoAutoClose:Popup.CloseOnEscape|Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color:Theme.scrim }
    enter:Transition { NumberAnimation {property:"opacity";from:0;to:1;duration:130} }
    function prepare() {
        warning=""
        presets.expandedKey=""
        if(kind==="create") {
            var name=choice?choice.name:ui.presetIndex===-2?session.profileName+" 副本":""
            if(name&&session.profiles.indexOf(name)>=0) {
                const base=name;var i=2
                while(session.profiles.indexOf(name)>=0)name=base+" "+i++
            }
            field.text=name
            Qt.callLater(function(){field.forceActiveFocus();field.selectAll()})
        }
        scroller.contentY=0
    }
    onAboutToShow:prepare()
    onKindChanged:if(visible)prepare()
    function saveProfile(){
        if(bridge.live) {
            if(!writable)return
            if(!field.text.trim()){ warning="请输入配置名称。";return }
            if(ui.presetIndex===-2 && session.dirty){warning="请先应用或撤销当前更改，再复制配置。";return}
            ui.problem=""
            bridge.run("create",{target:field.text.trim(),clone:ui.presetIndex===-2,preset:choice?choice.key:""})
            return
        }
        warning=session.create(field.text,ui.presetIndex)
        if(warning)return
        ui.chooseProfile(session.current)
        popup.close()
        ui.notify("已创建演示配置「"+session.profileName+"」")
    }
    component Note:Type {
        width:parent.width;wrapMode:Text.Wrap;elide:Text.ElideNone;lineHeight:1.35;color:Theme.muted;size:14
    }
    component Section:Column {
        property var items:[]
        property string heading
        property color accent:Theme.ink
        width:parent.width;spacing:6;visible:items.length>0
        Type {text:parent.heading+"  "+parent.items.length;strong:true;color:parent.accent}
        Repeater {
            model:parent.items
            RowLayout {
                required property string modelData
                readonly property var entry:session.entry(modelData)
                width:parent.width; height:36; spacing:10
                Image { source:S.asset(S.picture(entry)); Layout.preferredHeight:26;Layout.preferredWidth:26;smooth:false }
                Type {text:entry.name||modelData; Layout.fillWidth:true }
                Type {text:ui.installed[modelData]||entry.version||"";latin:true;color:Theme.muted}
            }
        }
    }
    component Option:RowLayout {
        property string label
        property bool enabledOption
        property string buttonName
        signal flip()
        width:parent.width;height:44
        Type{text:parent.label; Layout.fillWidth:true}
        ActionButton {objectName:parent.buttonName;Accessible.name:parent.label;Accessible.role:Accessible.CheckBox;Accessible.checked:parent.enabledOption;text:parent.enabledOption?"已开启":"已关闭";tinted:parent.enabledOption; onClicked:parent.flip()}
    }
    contentItem:ColumnLayout {
        id:panel;spacing:14
        RowLayout {
            Layout.fillWidth:true
            Type {text:popup.titles[popup.kind]||"";size:21;strong:true;Layout.fillWidth:true}
            ActionButton {glyph:"x";enabled:!popup.waiting;flat:true;tip:"关闭";implicitHeight:30;onClicked:popup.close()}
        }
        Flickable {
            id:scroller
            Layout.fillWidth:true; Layout.fillHeight:true
            Layout.preferredHeight:main.implicitHeight
            Layout.minimumHeight:30
            contentHeight:main.height;contentWidth:width;clip:true;boundsBehavior:Flickable.StopAtBounds
            ScrollBar.vertical:ScrollBar {width:6}
            Column {
                id:main;width:parent.width-10;spacing:14
                Note { visible:!!session.profileName && ["summary","changes","launch","rollback"].indexOf(popup.kind)>=0
                    text:"当前配置   "+session.profileName+"    ·    已选 "+session.selected.length+" 项" }
                Column {
                    visible:popup.kind==="summary" && bridge.live
                    width:parent.width;spacing:9
                    Note {text:"已安装 "+Object.keys(ui.installed).length+" 个模组（含前置）  ·  "+(session.savedInfo.translations||0)+" 个汉化包"}
                    Note {text:session.savedInfo.path||"";size:13;wrapMode:Text.WrapAnywhere}
                    Row {
                        spacing:8
                        ActionButton{text:"打开目录";glyph:"folder";onClicked:if(!bridge.openFolder(session.savedInfo.path))ui.problem="无法访问当前目录。"}
                        ActionButton{text:"全部重装";enabled:popup.writable&&!session.dirty&&!!Object.keys(ui.installed).length;onClicked:ui.reinstallAll()}
                        ActionButton{objectName:"rollback";text:"回滚";glyph:"undo";enabled:!!session.savedInfo.previous&&!session.dirty;onClicked:ui.openPanel("rollback")}
                    }
                    Note {visible:session.dirty;text:"应用或撤销更改后可以重装、回滚及复制。";size:13;color:Theme.warm}
                }
                Column {
                    visible:popup.kind==="summary" && bridge.live
                    width:parent.width;spacing:5
                    Repeater {
                        model:session.selected.filter(k=>session.entry(k).hidden)
                        RowLayout {
                            required property string modelData
                            width:parent.width
                            Type {Layout.fillWidth:true; text:"手动前置  "+session.entry(modelData).name}
                            ActionButton {text:"取消手动选择";flat:true;onClicked:session.toggle(modelData)}
                        }
                    }
                }
                Section {visible:popup.kind==="summary"&&items.length>0;items:session.selected.filter(k=>!session.entry(k).hidden); heading:"已选择的模组"}
                Note {visible:popup.kind==="summary";text:session.chinese?"自动汉化已开启。":"自动汉化已关闭。"}
                Column {
                    width:parent.width;spacing:14;visible:popup.kind==="changes"
                    Section {heading:"新增";items:session.added;accent:Theme.green}
                    Section {heading:"移除";items:session.removed;accent:Theme.red}
                    Note {visible:session.chineseChanged;text:session.chinese?"开启自动汉化":"关闭自动汉化"}
                    Note {visible:!session.dirty;text:"尚无待应用的更改。用列表右侧的加号或勾选按钮调整模组后，再来核对变更。"}
                    Note {visible:session.conflicts.length>0;text:session.conflicts.join("。\n")+"。请先取消其中一项。";color:Theme.red}
                    Rectangle {
                        width:parent.width;height:help.height+22;color:Theme.help;radius:9
                        Note {id:help;anchors.centerIn:parent;width:parent.width-28; size:13;color:Theme.deep
                            text:!bridge.live?"更改仅在本次预览中生效。不会修改游戏文件和已有配置。":popup.review.ticket?("将安装 "+popup.review.packages+" 个模组（含前置）和 "+popup.review.translations+" 个汉化包。"+popup.review.unchanged+" 个包与当前版本一致，可优先复用。"+(popup.review.extra&&popup.review.extra.length?"\n自动加入  "+popup.review.extra.join("、"):"")):"确认后才会修改当前配置。其他配置和游戏默认 Mods 目录保持原样。"}
                    }
                }
                Column {
                    visible:popup.kind==="create";width:parent.width;spacing:12
                    Type {text:"配置名称";strong:true}
                    TextField {
                        id:field; objectName:"createName"; width:parent.width;height:44;leftPadding:12;rightPadding:12;maximumLength:48
                        font.family:S.face;font.pixelSize:15;selectByMouse:true;color:Theme.ink
                        placeholderText:"输入新配置名称";selectionColor:Theme.green;selectedTextColor:Theme.accentText;placeholderTextColor:Theme.muted
                        background:Rectangle{radius:8;color:Theme.surface;border.width:field.activeFocus?2:1;border.color:field.activeFocus?Theme.green:Theme.line}
                        onTextEdited:popup.warning=""
                        onAccepted:popup.saveProfile()
                    }
                    Note {text:popup.warning;color:Theme.red;visible:!!text}
                    Type {text:"初始模组";strong:true;topPadding:7}
                    Row {
                        spacing:8
                        ActionButton{text:"空白配置";tinted:ui.presetIndex===-1;onClicked:ui.presetIndex=-1}
                        ActionButton{enabled:!!session.profileName && (!bridge.live||!session.dirty); text:"复制当前";tinted:ui.presetIndex===-2;onClicked:ui.presetIndex=-2}
                        ActionButton{objectName:"choosePreset";text:popup.choice?popup.choice.name:"从预设选择";tail:"right";tinted:!!popup.choice;onClicked:ui.view="presets"}
                    }
                    Note {text:popup.choice?popup.choice.summary+(popup.choice.note?"\n"+popup.choice.note:""):ui.presetIndex===-2?"复制「"+session.profileName+"」当前选择和汉化设置。":"创建空白配置，随后从列表中选择模组。"}
                }
                Column {
                    id:presets
                    property string expandedKey
                    width:parent.width;visible:popup.kind==="presets";spacing:6
                    function reveal(card) {
                        // Wait for both the old and new cards to finish resizing.
                        presets.forceLayout()
                        main.forceLayout()
                        const top=card.mapToItem(main,0,0).y
                        const bottom=top+card.height
                        scroller.contentY=Math.max(0,Math.min(top,Math.max(scroller.contentY,bottom-scroller.height)))
                    }
                    Repeater {
                        model:session.presets
                        Rectangle {
                            id:preset
                            required property var modelData
                            required property int index
                            readonly property bool expanded: presets.expandedKey===modelData.key
                            width:parent.width; height:heading.height+(expanded?members.implicitHeight+18:0)
                            color:Theme.header;radius:10
                            AbstractButton {
                                id:heading
                                objectName:"preset-"+preset.modelData.key
                                width:parent.width; height:Math.max(74,info.implicitHeight+20);hoverEnabled:true
                                Accessible.name:preset.modelData.name+(preset.expanded?"，收起模组清单":"，展开模组清单")
                                background:Rectangle {
                                    color:preset.expanded||heading.hovered||heading.visualFocus?Theme.pale:Theme.header
                                    radius:10;border.width:heading.visualFocus?2:0;border.color:Theme.focus
                                }
                                HoverHandler {cursorShape:Qt.PointingHandCursor}
                                contentItem:RowLayout {
                                    spacing:12
                                    Image {source:S.asset(["berry","1063","flower","heart","3753","5787","tree","7286"][preset.index]);smooth:false;Layout.preferredWidth:35;Layout.preferredHeight:35;Layout.leftMargin:12}
                                    Column {
                                        id:info; Layout.fillWidth:true;spacing:3
                                        Type{text:preset.modelData.name+"   ·   "+preset.modelData.roots.length+" 项";strong:true}
                                        Note{text:preset.modelData.summary;size:13}
                                    }
                                    Mark {objectName:"presetArrow-"+preset.modelData.key;glyph:preset.expanded?"down":"right"; Layout.rightMargin:12}
                                }
                                onClicked:{
                                    presets.expandedKey=preset.expanded?"":preset.modelData.key
                                    if(preset.expanded)Qt.callLater(presets.reveal,preset)
                                }
                            }
                            Column {
                                id:members
                                visible:preset.expanded
                                y:heading.height+6;x:14;width:parent.width-28
                                Repeater {
                                    model:preset.expanded?preset.modelData.roots:[]
                                    RowLayout {
                                        required property string modelData
                                        readonly property var mod:session.presetEntry(modelData)
                                        width:members.width;height:ui.shortWindow?30:34;spacing:9
                                        Image {source:S.asset(S.picture(mod));smooth:false;Layout.preferredWidth:22;Layout.preferredHeight:22}
                                        Type {objectName:"presetName-"+modelData;text:mod.name||modelData;Layout.preferredWidth:132}
                                        Type {text:mod.original||"";visible:ui.showAliases;latin:true;size:13;color:Theme.muted;Layout.fillWidth:true
                                            ToolTip.visible:truncated&&aliasHover.hovered;ToolTip.text:text
                                            HoverHandler {id:aliasHover}
                                        }
                                        Item {visible:!ui.showAliases;Layout.fillWidth:true}
                                        Type {objectName:"presetMissing-"+modelData;visible:mod.available===false;text:bridge.info.online===false?"仓库离线":"未入库";size:12;color:Theme.warm}
                                        Type {objectName:"presetId-"+modelData;text:mod.id?"ID "+mod.id:"";latin:true;size:13;color:Theme.muted;horizontalAlignment:Text.AlignRight;Layout.preferredWidth:62}
                                    }
                                }
                                Item {width:parent.width;height:14;Rectangle {width:parent.width;height:1;y:6;color:Theme.line}}
                                RowLayout {
                                    width:parent.width;spacing:12
                                    Type {text:preset.modelData.note||"";Layout.fillWidth:true;wrapMode:Text.Wrap;size:13;color:Theme.muted}
                                    ActionButton {
                                        objectName:"usePreset-"+preset.modelData.key
                                        text:"使用此预设";primary:true;tail:"right"
                                        onClicked:ui.newProfile(preset.index)
                                    }
                                }
                            }
                        }
                    }
                }
                Column {
                    width:parent.width;spacing:9;visible:popup.kind==="settings"
                    Option{label:"深色模式";buttonName:"darkModeToggle";enabledOption:ui.darkMode;onFlip:ui.toggleTheme()}
                    Option{label:"紧凑行距";enabledOption:ui.dense;onFlip:{ui.dense=!ui.dense;bridge.setPreference("dense",ui.dense)}}
                    Option{label:"显示模组英文名";enabledOption:ui.showAliases;onFlip:{ui.showAliases=!ui.showAliases;bridge.setPreference("aliases",ui.showAliases)}}
                    Note {visible:!bridge.live;text:"设置仅在本次预览中生效。小窗口会自动缩短行距。";size:13}
                    Column {
                        visible:bridge.live;width:parent.width;spacing:10
                        Option {
                            label:"界面硬件加速"; buttonName:"hardwareToggle"; enabled:popup.writable
                            enabledOption:popup.hardwareAcceleration
                            onFlip:{
                                popup.hardwareAcceleration=!popup.hardwareAcceleration
                                bridge.setPreference("hardwareAcceleration",popup.hardwareAcceleration)
                            }
                        }
                        Note {
                            text:"若鼠标悬停时屏幕轻微闪烁，可关闭此选项并重启 FarmMods，或在 NVIDIA 控制面板中关闭 G-SYNC。"
                            size:13
                        }
                        Option{label:"登录 Windows 时启动 FarmMods 2";enabled:popup.writable;enabledOption:bridge.autoStart
                            onFlip:if(!bridge.setAutoStart(!bridge.autoStart))ui.problem="未修改启动项，请先检查同名启动项。"}
                        Type{text:"数据目录";strong:true}
                        Note{text:bridge.info.home||"";size:13}
                        Row {
                            spacing:8
                            ActionButton{text:"在新窗口打开其他数据";glyph:"folder";onClicked:chooseHome.open()}
                            ActionButton{text:"Nexus API Key";onClicked:ui.showAccount()}
                        }
                        Type{text:"Profile 位置";strong:true;topPadding:6}
                        Note{text:bridge.info.folder||"";size:13}
                        Row {
                            spacing:8
                            ActionButton{text:"打开目录";onClicked:if(!bridge.openFolder(bridge.info.folder))ui.problem="目录尚未创建。"}
                            ActionButton{text:"更改位置";enabled:popup.writable&&!!session.profileName;onClicked:moveProfiles.open()}
                        }
                        Type{text:"游戏目录";strong:true;topPadding:6}
                        Note{text:bridge.info.game||"尚未找到游戏，请检查安装目录或 SDV_GAME。";size:13}
                        Note{visible:!!bridge.info.warning;text:bridge.info.warning||"";color:Theme.warm}
                        ActionButton{text:"重新读取配置和仓库";glyph:"history";enabled:!bridge.busy;onClicked:{popup.close();bridge.run("snapshot",{})}}
                    }
                }
                Note {visible:popup.kind==="about"&&bridge.live;text:"FarmMods 2.0.1    ·    C++ / Qt 6\n\n桌面端和 sdv 共用原生 C++ 引擎，可直接使用 1.x 的配置和仓库。更新模组需要你确认。\n\nCtrl + F  搜索     Ctrl + N  新建配置\nCtrl + Enter  预览更改"}
                ActionButton {visible:popup.kind==="about"&&bridge.live;text:"打开内置参考清单";glyph:"book";onClicked:if(!bridge.openGuide())ui.problem="请检查程序旁的 index.html 是否完整。"}
                ActionButton {visible:popup.kind==="about"&&bridge.live;enabled:popup.writable;text:"检查管理器版本";glyph:"history";onClicked:{ui.appRelease="";bridge.run("app.check",{})}}
                Note {visible:popup.kind==="about"&&!!ui.appRelease; text:ui.appRelease}
                ActionButton {visible:popup.kind==="about"&&bridge.live;text:"查看 GitHub 发布记录";glyph:"link";onClicked:Qt.openUrlExternally("https://github.com/coding-eggs/stardew-manager/releases")}
                Note {visible:popup.kind==="relocate";text:"将所有 Profile 复制到下方目录，校验通过后切换。原目录会保留，当前数据目录下的 sdv 也会使用新位置。\n\n"+ui.moveTo}
                Note {visible:popup.kind==="discard";text:"还有配置包含未应用的选择，退出将丢弃这些选择。"}
                Note {visible:popup.kind==="rollback";text:"将从仓库补齐上一版的 "+(popup.review.packages||0)+" 个模组和 "+(popup.review.translations||0)+" 个汉化包。当前版本会成为下一次的回滚目标。存档进度保持不变。"}
                Column {
                    visible:popup.kind==="launch"&&bridge.live
                    width:parent.width;spacing:9
                    Repeater {
                        model:[["profile","当前配置"],["default","游戏默认 Mods"],["vanilla","原版游戏"]]
                        ActionButton {
                            required property var modelData
                            width:parent.width;enabled:(modelData[0]!=="profile"||!!session.profileName)&&!popup.waiting
                            text:modelData[1];tinted:ui.launchMode===modelData[0];glyph:tinted?"check":""
                            onClicked:{ui.launchMode=modelData[0];ui.problem=""}
                        }
                    }
                    Note {text:ui.launchMode==="profile"?(session.dirty?"还有未应用的更改，请先预览并应用，或返回列表撤销。":"使用 SMAPI 加载已应用的模组和绑定存档。"):"使用游戏原有存档。请勿在缺少必要模组时覆盖旧存档。"}
                }
                Note {visible:popup.kind==="about"&&!bridge.live;text:"FarmMods 2.0 界面预览版  ·  C++ / Qt 6\n\n这里展示内置清单的 66 个主模组和 15 个子模组。配置和更改仅保留到窗口关闭，不会连接仓库、读取存档或安装模组。插图为示意图。\n\nCtrl + F  搜索     Ctrl + N  新建配置\nCtrl + Enter  预览更改"}
                Note {visible:popup.kind==="launch"&&!bridge.live;text:"启动方式    SMAPI + 当前 Profile\n\n"+(session.dirty?"还有未应用的选择。可先预览更改。\n\n":"")+"这是独立界面预览版，未连接游戏目录，不会启动游戏或加载存档。"}
                Note {
                    visible:!!text && (popup.kind!=="launch"||ui.launchMode==="profile")
                    text:(popup.review.warnings||[]).join("\n")
                    color:Theme.warm;size:13
                }
            }
        }
        Type {
            Layout.fillWidth:true; Layout.maximumHeight:105
            visible:bridge.live && (popup.waiting || !!ui.problem)
            wrapMode:Text.Wrap;maximumLineCount:5
            text:popup.waiting?bridge.status:ui.problem;color:popup.waiting?Theme.green:Theme.red;size:13
        }
        RowLayout {
            Layout.fillWidth:true;spacing:10; enabled:!popup.waiting
            ActionButton {visible:popup.kind==="summary";enabled:!bridge.live||!session.dirty;objectName:"clone";text:"复制配置";glyph:"copy";onClicked:ui.newProfile(-2)}
            Item {Layout.fillWidth:true}
            ActionButton {text:popup.kind==="create"?"取消":"返回";onClicked:popup.close()}
            ActionButton {objectName:"applyDraft";visible:popup.kind==="changes"; primary:true; enabled:popup.canApply && (!bridge.live || (popup.writable&&!!popup.review.ticket)); text:bridge.live?"确认应用":"应用到演示配置"
                onClicked:{if(bridge.live){bridge.run("apply",{roots:session.selected,chinese:session.chinese,ticket:popup.review.ticket});return}session.apply();popup.close();ui.notify("已应用到演示配置「"+session.profileName+"」")}}
            ActionButton {objectName:"createConfirm";visible:popup.kind==="create";enabled:!bridge.live||popup.writable;primary:true;text:"创建配置";onClicked:popup.saveProfile()}
            ActionButton {visible:popup.kind==="launch"&&session.dirty&&ui.launchMode==="profile";primary:true;text:"预览更改";onClicked:ui.openPanel("changes")}
            ActionButton {visible:popup.kind==="launch"&&bridge.live&&(!session.dirty||ui.launchMode!=="profile")
                enabled:popup.writable&&(ui.launchMode!=="profile"||!!popup.review.ticket)
                primary:true;text:ui.launchMode==="profile"&&popup.review.warnings&&popup.review.warnings.length?"了解风险，继续启动":"立即启动"
                onClicked:bridge.run("launch",{mode:ui.launchMode,ticket:popup.review.ticket||""})}
            ActionButton {objectName:"rollbackConfirm";visible:popup.kind==="rollback";primary:true;text:"确认回滚";enabled:popup.writable&&!!popup.review.ticket;onClicked:bridge.run("rollback",{ticket:popup.review.ticket})}
            ActionButton {visible:popup.kind==="relocate";primary:true;text:"复制并切换";enabled:popup.writable;onClicked:bridge.run("relocate",{path:ui.moveTo})}
            ActionButton {visible:popup.kind==="discard";primary:true;text:"放弃更改并退出";onClicked:{ui.discard=true;ui.close()}}
        }
    }
}
