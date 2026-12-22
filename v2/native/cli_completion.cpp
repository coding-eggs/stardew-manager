#include "cli.h"

#include <iostream>
#include <optional>
#ifdef Q_OS_WIN
#include <qt_windows.h>
#include <io.h>
#endif

namespace farm {
const QHash<Str, Str> &cliAliases();

namespace {
Obj commands()
{
    const Str profile = "-p --profile";
    const Str mods = profile + " --offline --zh --no-zh";
    const Str direct = mods + " --default";
    const QMap<Str, Str> flags{
        {"completion", "--install --uninstall"}, {"check-update", {}}, {"nexus", {}},
        {"migrate-portable", {}}, {"add", "--file-id --archive"}, {"pack", profile + " --preset --base"},
        {"import-pack", "--create"}, {"repository", {}}, {"create", "--clone --preset --offline --no-zh"},
        {"presets", "--no-zh"}, {"export", "--offline"}, {"use", {}}, {"profiles", {}},
        {"reinstall", profile + " --all"}, {"updates", profile + " --s3-only --prepare --apply"},
        {"saves", profile + " --all-steam"}, {"bind", profile}, {"unbind", {}},
        {"clone-save", profile}, {"backup", {}}, {"search", {}}, {"doctor", "--s3"},
        {"list", profile + " --default --all --installed --missing"}, {"plan", direct},
        {"install", direct + " --file-id --archive --downloads --timeout"},
        {"remove", mods}, {"launch", profile + " --default --vanilla --dry-run --allow-missing"},
        {"rollback", profile}, {"path", profile + " --default"}, {"fetch", mods}
    };
    Obj result;
    for (auto it = flags.begin(); it != flags.end(); ++it)
        result[it.key()] = array((Str("-h --help ") + it.value()).split(' ', Qt::SkipEmptyParts));
    return result;
}

// No user-controlled value is emitted as PowerShell source. ASCII also works
// when Windows PowerShell decodes the native pipeline using an OEM codepage.
QByteArray powershell(const Context &c)
{
    Arr mods, presets;
    for (const auto &key : c.order) {
        const auto entry = c.entries.value(key).toObject();
        auto aliases = cliAliases().keys(key);
        std::sort(aliases.begin(), aliases.end());
        mods.append(Obj{{"key", key}, {"label", label(c, key) + " · " + text(entry, "name")},
                        {"aliases", array(aliases)}});
    }
    for (const auto &preset : c.presets) {
        presets.append(preset.toObject().value("key"));
        presets.append(preset.toObject().value("name"));
    }
    const Obj data{{"options", commands()}, {"profiles", QDir::toNativeSeparators(c.folder)},
                   {"mods", mods}, {"presets", presets}};
    QByteArray source = R"ps1(Register-ArgumentCompleter -Native -CommandName sdv,sdv.exe,sdv.cmd -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $data = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('PAYLOAD')) | ConvertFrom-Json
    $before = @($commandAst.CommandElements | Where-Object {
        $_.Extent.EndOffset -le ($cursorPosition - $wordToComplete.Length)
    } | ForEach-Object { $_.Extent.Text })
    $prefix = $wordToComplete.Trim("'", '"')
    $cmd = if ($before.Count -ge 2) { $before[1] }
    $last = $before[-1]
    function Write-SdvCandidate([string]$value, [string]$label = $value) {
        if (!$value) { return }
        if ($value -match '[\x00-\x1f\u2018\u2019\u201a\u201b]') { return }
        $insert = if ($value -match '^[\w.-]+$') { $value } else { "'" + $value.Replace("'", "''") + "'" }
        [System.Management.Automation.CompletionResult]::new($insert,$label,'ParameterValue',$label)
    }
    if ($before.Count -lt 2) {
        $choices = @($data.options.PSObject.Properties.Name) + @('--help','--version')
    } elseif ($last -in @('-p','--profile','--clone') -or ($cmd -eq 'use' -and $before.Count -eq 2)) {
        $choices = @(Get-ChildItem -LiteralPath $data.profiles -Directory -ErrorAction SilentlyContinue |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'state.json') } |
            ForEach-Object { $_.Name })
    } elseif ($last -eq '--preset' -or ($cmd -eq 'presets' -and !$prefix.StartsWith('-'))) {
        $choices = $data.presets
    } elseif ($last -in @('--archive','--downloads','--timeout','--file-id','--base','--create','--documents')) {
        return
    } elseif ($cmd -eq 'repository' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('show','refresh','verify')
    } elseif ($cmd -eq 'nexus' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('status','verify','set','clear')
    } elseif ($cmd -eq 'completion' -and $before.Count -eq 2 -and !$prefix.StartsWith('-')) {
        $choices = @('powershell')
    } else {
        if (!$prefix.StartsWith('-') -and $cmd -in @('install','reinstall','plan','remove','fetch','export','search','add')) {
            foreach ($mod in $data.mods) {
                if ($before -contains $mod.key) { continue }
                foreach ($aliasName in $mod.aliases) {
                    if ($prefix -and $cmd -ne 'add' -and $aliasName.StartsWith($prefix,'OrdinalIgnoreCase')) {
                        Write-SdvCandidate $aliasName "$aliasName  $($mod.label)"
                    }
                }
                if ($cmd -eq 'add' -and $mod.key.StartsWith('f')) { continue }
                if ($mod.key.StartsWith($prefix,'OrdinalIgnoreCase') -or $mod.label.IndexOf($prefix,[StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    Write-SdvCandidate $mod.key "$($mod.key)  $($mod.label)"
                }
            }
            if ($prefix) { return }
        }
        $choices = @($data.options.$cmd | Where-Object { $_ })
        foreach ($set in @(@('-p','--profile','--default','--vanilla'),@('--zh','--no-zh'),@('--all','--installed','--missing'),@('--install','--uninstall'),@('--clone','--preset'))) {
            if ($before | Where-Object { $_ -in $set }) {
                $choices = @($choices | Where-Object { $_ -notin $set })
            }
        }
        if ($cmd -eq 'pack' -and ($before -contains '-p' -or $before -contains '--profile')) {
            $choices = @($choices | Where-Object { $_ -ne '--preset' })
        }
        if ($cmd -eq 'pack' -and $before -contains '--preset') {
            $choices = @($choices | Where-Object { $_ -notin @('-p','--profile') })
        }
        if ($before -contains '--default' -or $before -contains '--vanilla') {
            $choices = @($choices | Where-Object { $_ -notin @('--allow-missing','--all','--missing') })
        }
        if ($before | Where-Object { $_ -in @('--allow-missing','--all','--missing') }) {
            $choices = @($choices | Where-Object { $_ -notin @('--default','--vanilla') })
        }
    }
    foreach ($item in $choices) {
        if ($item.StartsWith($prefix,'OrdinalIgnoreCase') -and $item -notin $before) {
            Write-SdvCandidate $item
        }
    }
})ps1";
    source.replace("PAYLOAD", QJsonDocument(data).toJson(QJsonDocument::Compact).toBase64());
    return source;
}

using FileData = std::optional<QByteArray>;
struct Edit {
    Str path;
    FileData before;
    FileData after;
};

FileData loadFile(const Str &path)
{
    const QFileInfo info(path);
    safeJoin(info.absolutePath(), info.fileName());
    if (!info.exists()) return std::nullopt;
    if (!info.isFile() || info.isSymbolicLink() || info.size() > 16 * 1024 * 1024)
        fail("启动脚本不是普通文件或文件过大。" + path);
    QFile file(path);
    if (!file.open(QFile::ReadOnly)) fail("无法读取 PowerShell 脚本 " + path);
#ifdef Q_OS_WIN
    BY_HANDLE_FILE_INFORMATION stat{};
    const auto handle = reinterpret_cast<HANDLE>(_get_osfhandle(file.handle()));
    if (!GetFileInformationByHandle(handle, &stat) || stat.nNumberOfLinks != 1
        || (stat.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))
        fail("无法安全修改链接或特殊文件 " + path);
#endif
    const auto result = file.readAll();
    if (file.error() != QFile::NoError) fail("读取 PowerShell 脚本失败 " + path);
    return result;
}

void replaceFile(const Str &path, const FileData &before, const FileData &after)
{
    if (before == after) return;
    auto unchanged = [&] {
        if (loadFile(path) != before) fail("启动脚本已被其他程序修改，请重试。" + path);
    };
    unchanged();
    if (!after) {
        if (!QFile::remove(path)) fail("无法移除补全脚本 " + path);
        return;
    }
    if (!QDir().mkpath(QFileInfo(path).absolutePath())) fail("无法创建 PowerShell 配置目录。");
    QSaveFile file(path);
    if (!file.open(QFile::WriteOnly) || file.write(*after) != after->size())
        fail("无法写入补全脚本 " + path);
    unchanged();
    if (!file.commit()) fail("无法保存补全脚本 " + path);
}

QByteArray literal(const Str &path)
{
    QByteArray result("('");
    for (const auto &ch : path) {
        const auto n = ch.unicode();
        if (n == '\'') result += "''";
        else if (n >= 32 && n < 127) result += char(n);
        else result += "' + [char]" + QByteArray::number(n) + " + '";
    }
    return result + "')";
}

// Preserve the v1 marker exactly, including case-folded Windows path and
// new/append flags. Only the bytes we own may be removed on uninstall.
FileData profileData(const FileData &before, const Str &script, bool enable)
{
    const auto raw = before.value_or(QByteArray{});
    int width = 1, byte = 0;
    if (raw.startsWith(QByteArray::fromHex("fffe0000"))) width = 4;
    else if (raw.startsWith(QByteArray::fromHex("0000feff"))) { width = 4; byte = 3; }
    else if (raw.startsWith(QByteArray::fromHex("fffe"))) width = 2;
    else if (raw.startsWith(QByteArray::fromHex("feff"))) { width = 2; byte = 1; }
    auto encode = [&](const QByteArray &ascii) {
        if (width == 1) return ascii;
        QByteArray out(ascii.size() * width, '\0');
        for (qsizetype i = 0; i < ascii.size(); ++i) out[i * width + byte] = ascii[i];
        return out;
    };
    const auto path = QDir::toNativeSeparators(script);
    const auto id = sha(path.toCaseFolded().toUtf8()).left(16).toLatin1();
    const auto marker = "# >>> FarmMods sdv " + id;
    const auto value = literal(path);
    auto hook = [&](bool created) {
        return encode((created ? "" : "\r\n") + marker + (created ? " new\r\n" : " append\r\n")
                      + "if (Test-Path -LiteralPath " + value + " -PathType Leaf) { . " + value + " }\r\n"
                      + "# <<< FarmMods sdv " + id + "\r\n");
    };
    const bool present = raw.contains(encode(marker));
    if (!enable && !present) return before;
    if (raw.contains(encode("# SIG # Begin signature block")) || (width == 1 && raw.contains('\0'))
        || raw.size() % width != 0)
        fail("PowerShell 启动脚本已签名或编码不受支持，已保留原文件。");
    if (!present) return raw + hook(!before.has_value());
    for (const bool created : {false, true}) {
        const auto owned = hook(created);
        const auto offset = raw.indexOf(owned);
        if (offset < 0) continue;
        if (enable) return before;
        auto rest = raw;
        rest.remove(offset, owned.size());
        if (created && rest.isEmpty()) return std::nullopt;
        return rest;
    }
    fail("FarmMods 补全段已被手动修改，已保留原文件。");
}

void configure(const Str &app, const Str &docs, const FileData &source)
{
    const auto script = safeJoin(app, "resources/sdv-completion.ps1");
    const auto previous = loadFile(script);
    const QByteArray header("# FarmMods managed sdv completion\r\n");
    if (previous && !previous->startsWith(header)) fail("补全脚本路径已被其他文件占用。");

    QList<Edit> edits;
    for (const Str shell : {"WindowsPowerShell", "PowerShell"}) {
        const auto path = safeJoin(docs, shell + "/profile.ps1");
        const auto before = loadFile(path);
        edits.append({path, before, profileData(before, script, source.has_value())});
    }
    if (source) edits.prepend({script, previous, header + *source + "\r\n"});
    else edits.append({script, previous, std::nullopt});

    qsizetype done = 0;
    try {
        for (const auto &edit : std::as_const(edits)) {
            replaceFile(edit.path, edit.before, edit.after);
            ++done;
        }
    } catch (const Str &reason) {
        Keys failures;
        while (done > 0) {
            const auto &edit = edits.at(--done);
            try { replaceFile(edit.path, edit.after, edit.before); }
            catch (const Str &error) { failures << error; }
        }
        if (!failures.isEmpty()) fail(reason + "\n以下文件未能还原，请检查。\n" + failures.join('\n'));
        throw;
    }
}
} // namespace

int completion(Context &c, Keys args)
{
    bool shell = false, install = false, uninstall = false;
    Str docs;
    while (!args.isEmpty()) {
        const auto arg = args.takeFirst();
        if (arg == "powershell" && !shell) shell = true;
        else if (arg == "--install") install = true;
        else if (arg == "--uninstall") uninstall = true;
        else if (arg == "--documents" && !args.isEmpty() && docs.isEmpty()) {
            docs = QDir::fromNativeSeparators(args.takeFirst());
            if (!QDir::isAbsolutePath(docs)) fail("文档目录需要绝对路径。");
            docs = QDir::cleanPath(docs);
        } else if (arg == "-h" || arg == "--help") {
            std::cout << "sdv completion powershell [--install | --uninstall]" << std::endl;
            return 0;
        } else fail("未知补全选项 " + arg);
    }
    if (install && uninstall) fail("不能同时指定 --install 和 --uninstall。");
    if (!install && !uninstall) {
        std::cout << powershell(c).constData() << std::endl;
        return 0;
    }
    if (c.readonly) fail("只读模式不能修改 PowerShell 启动脚本。");
    QDir app(QCoreApplication::applicationDirPath());
    if (app.dirName().compare("bin", Qt::CaseInsensitive) == 0
        && QFileInfo(app.filePath("../farmmods.install")).isFile())
        app.cdUp();
    if (!QFileInfo(app.filePath("farmmods.install")).isFile())
        fail("自动注册仅适用于安装版。便携版请使用 sdv completion powershell。");
    if (docs.isEmpty()) docs = QStandardPaths::writableLocation(QStandardPaths::DocumentsLocation);
    if (docs.isEmpty() || !QDir::isAbsolutePath(docs)) fail("找不到当前用户的文档目录。");
    FileData source;
    if (install) source = powershell(c);
    configure(app.absolutePath(), docs, source);
    std::cout << (install ? "已注册 PowerShell 补全，请重新打开终端。"
                          : "已移除 PowerShell 补全，请重新打开终端。") << std::endl;
    return 0;
}
} // namespace farm
