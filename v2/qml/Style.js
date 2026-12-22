.pragma library
var face="Microsoft YaHei UI", latin="Segoe UI"
var categories=["全部分类","大型扩展","实用功能","外观美化","剧情人物"]
var glyph={
    moon:"M20.5 13.4A8.8 8.8 0 0 1 10.6 3.5a8.8 8.8 0 1 0 9.9 9.9Z",
    sun:"M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5 19 19 M5 19l1.5-1.5 M17.5 6.5 19 5",
    mods:"M12 2 3 7v10l9 5 9-5V7z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5",
    grid:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    file:"M6 3h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M14 3v5h5 M8 12h8 M8 16h6",
    compare:"M3 7h17l-4 4 M21 17H4l4-4 M16 3l4 4 M4 17l4 4",
    stack:"m12 2 10 5-10 5L2 7z M2 12l10 5 10-5 M2 17l10 5 10-5",
    folder:"M3 5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    copy:"M9 9h11v12H9z M15 5V3H3v12h2",
    settings:"M9.5 3l.7-1h3.6l.7 2 2 .9 2-.8 2.7 3-1 2 .8 1.7 1 .6v3.2l-2 .7-.8 1.8.8 2-2.7 2.2-2.1-.9-1.7.6-.6 1.5H10l-.7-1.8-1.8-.8-2 .7-2.2-2.4.9-2-.8-2-1.4-.6v-3l1.9-.8.7-1.9-.8-2 2.6-2.4 2.1.9z M12 8.5a3.5 3.5 0 1 0 .01 7 3.5 3.5 0 0 0-.01-7",
    plus:"M5 12h14 M12 5v14", minus:"M5 12h14", x:"M6 6l12 12M18 6 6 18",
    down:"M6 9l6 6 6-6", right:"M9 6l6 6-6 6", left:"M15 6l-6 6 6 6",
    check:"M4 12.5l5.5 5.4L20 6.8", play:"M6 4v16l14-8z",
    link:"M14 3h7v7 M21 3 10 14 M18 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h5",
    search:"M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M16 16l5 5",
    filter:"M3 6h6m4 0h8 M3 17h11m4 0h3 M13 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    undo:"M4 10h10a6 6 0 0 1 0 12h-3 M9 5l-5 5 5 5",
    info:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 11v5 M12 7.7v.1",
    book:"M12 6C9 4 5 4 2 5v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1v14",
    language:"M2 5h12 M8 2v3 M5 9c1 3 3 5 6 7 M12 5c-1 6-4 10-9 12 M12 21l5-12 5 12 M14 17h6",
    history:"M3 5v5h5 M3 10a9 9 0 1 1 1 7 M12 7v6l3 2",
    list:"M9 6h12 M9 12h12 M9 18h12 M3 6l1 1 2-2 M3 12l1 1 2-2 M3 18l1 1 2-2",
    box:"M3 4h18v5H3z M5 9v11h14V9 M10 13h4",
    pin:"M5 3h14v18l-7-4-7 4z"
}
var sprites=["3753","5787","7286","2736","169","239","541","1063","7098"]
function picture(entry) {
    var k=entry.key
    if(sprites.indexOf(k)>=0) return k
    if(k==="12369") return "sword"
    if(k==="20599") return "heart"
    if(entry.single) return "3753"
    if(entry.category==="外观美化") return "flower"
    if(entry.category==="大型扩展") return ["tree","chest","5787","flower","3753","berry"][Number(entry.id)%6] || "tree"
    if(entry.category==="剧情人物") return "heart"
    return ["chest","berry","7098","flower","tree","sword"][Number(entry.id)%6] || "chest"
}
function asset(name) { return "qrc:/assets/pixel/"+name+".png" }
function atlas(entry) {
    switch(entry.parentKey || entry.key) {
    case "3753":return 0
    case "5787":return 1
    case "7286":return 2
    default:return 3
    }
}
function matches(e,s) {
    return [e.name,e.original,e.id,e.aliases,e.key].join(" ").toLowerCase().indexOf(s)>=0
}
function canChoose(item, picked, savedRoots) {
    return !item.manual && (picked || item.available !== false || savedRoots.includes(item.key))
}
function groupTip(p, picked) {
    if (!picked) return "点击加入本体，子项可单独选择"
    const partial = p.missing.length > 0
    const status = partial ? "部分选中" : "已全选"
    const action = !partial ? "点击取消整组选择，移除本体和所有已选子项"
                 : p.defaults.length ? "点击全选，默认选择「" + p.defaults.join("」、「") + "」"
                 : p.grouped ? "点击全选其余子项，保留当前单选项" : "点击全选其余子项"
    return status + " · 子项 " + p.count + "/" + p.total
        + (p.grouped ? "（每个单选组计一项）" : "") + "\n" + action
}
function filtered(catalog,query,selected,only,category,expanded) {
    var result=[], q=query.trim().toLowerCase()
    for (var e of catalog) {
        var mainMatch=matches(e,q) && (!category || e.category===categories[category])
        var kids=e.children.filter(c=>(matches(c,q) && (!category||c.category===categories[category]))
                                   && (!only || selected.indexOf(c.key)>=0))
        if ((only && selected.indexOf(e.key)<0 && !kids.length) || (!mainMatch && !kids.length)) continue
        var open=expanded.indexOf(e.key)>=0 || ((!mainMatch || (only && selected.indexOf(e.key)<0)) && kids.length>0)
        result.push({item:e,open:open})
        if (open) {
            for(var child of (mainMatch?e.children:kids)) {
                if(!only||selected.indexOf(child.key)>=0) result.push({item:child,open:false})
            }
        }
    }
    return result
}
