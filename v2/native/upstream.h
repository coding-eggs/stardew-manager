#pragma once
#include "core.h"

namespace farm::upstream {
inline constexpr qint64 MaxPackage = qint64(3) * 1024 * 1024 * 1024;
inline const Str NexusBase = "https://api.nexusmods.com/v1/games/stardewvalley/mods/";

Obj metadata(Context &c, const Str &url, bool nexus);
Str githubProject(const Obj &entry);
Str website(qint64 mod, qint64 file = 0);
void checkPackage(const Obj &entry);
void fetch(Context &c, const Obj &entry, const Str &dest,
           const Str &credential = {}, const Str &authorization = {});
QByteArray translation(Context &c, const Obj &entry, const Obj &verified);
Obj update(Context &c, const Str &op, const Obj &data);
}
