#include "cli.h"

namespace farm {

Obj cliGame(Context &c, const Str &cmd, const Keys &keys, bool chinese, bool dry)
{
    if (cmd == "remove")
        fail("游戏默认目录不支持自动移除。请用 sdv path --default 查看目录，核对个人文件和存档后手动处理。");
    if (cmd == "launch" || cmd == "vanilla") {
        auto response = dispatch(c, "launch", {{"mode", cmd == "vanilla" ? "vanilla" : "default"}, {"dry", dry}});
        response.insert("message", text(response, "message")
                        + "\n使用游戏原有存档，不按 Profile 筛选。缺少必要模组时请勿覆盖旧存档。");
        return response;
    }
    if (c.game.isEmpty() || !QFileInfo(c.game).isDir()) fail("未找到游戏，请先核对游戏目录。");
    if (cmd == "path") return {{"message", QDir::toNativeSeparators(safeJoin(c.game, "Mods"))}};
    if (cmd == "list") {
        const auto list = dispatch(c, "game.list", {});
        const auto rows = list.value("rows").toArray();
        Keys lines{QDir::toNativeSeparators(text(list, "path")) + Str("  %1 个组件").arg(rows.size())};
        for (const auto &row : rows) {
            const auto item = row.toObject();
            lines << (text(item, "name") + "  " + text(item, "version") + "  " + text(item, "code"));
        }
        return {{"message", lines.join('\n')}};
    }
    if (cmd != "plan" && cmd != "install") fail("此命令不支持 --default。");
    Obj request{{"keys", array(keys)}, {"chinese", chinese}, {"cli", true}};
    const auto preview = dispatch(c, "game.preview", request);
    if (cmd == "plan" || dry) {
        Keys lines{Str("游戏默认目录 · 新增 %1 个包，汉化包 %2 个")
                   .arg(preview["additions"].toArray().size()).arg(preview["translations"].toInt())};
        for (const auto &row : preview["files"].toArray()) {
            const auto e = row.toObject();
            lines << (token(e) + "  " + text(e, "name") + "  " + text(e, "version"));
        }
        for (const auto &note : strings(preview["warnings"])) lines << ("提示  " + note);
        return {{"message", lines.join('\n')}};
    }
    request.insert("stamp", preview.value("stamp"));
    return dispatch(c, "game.install", request);
}
} // namespace farm
