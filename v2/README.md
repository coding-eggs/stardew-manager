# FarmMods 2.0.1

Windows x64 原生版。桌面端用 C++20、Qt 6 和 QML 构建，业务引擎与命令行由同一个 C++ 程序 `sdv.exe` 提供。构建、测试和运行 2.x 都不需要 Python。

## 使用原来的数据

发行版运行 `FarmMods.exe`，本地开发构建运行 `local\FarmModsNative\FarmMods2.exe`。请保留全部程序文件和插件。启动后先看左上角的配置名称和左侧仓库数量。详情中的“当前安装”是该配置已用的版本，“仓库版本”是新安装时的默认版本。

- 安装版和开发构建默认使用 `%LOCALAPPDATA%\FarmMods`。带 `farmmods.portable` 标记的便携版默认使用程序旁的 `local` 目录。可通过 `SDV_HOME` 或参数 `--home` 指定其他数据目录。命令行参数优先。
- 如果原来使用便携版，点「设置 → 在新窗口打开其他数据」，选择旧版程序旁的 `local` 文件夹。这个操作只打开另一份数据，不会复制或合并仓库。
- 如果只是想把所有配置挪到另一块磁盘，用「设置 → Profile 位置 → 更改位置」。会复制整个目录并校验，成功后切换，原目录保留。同一数据目录下的旧版和 sdv 也会读到这个变化。
- 直接读取旧版的仓库设置、Profile、当前选择、历史版本、存档关联和更新偏好。沿用当前 Windows 用户的加密密钥。换电脑或 Windows 用户时，需要在「仓库管理」和「设置 → Nexus API Key」重新配置相应密钥。
- 没有可用仓库时，仍可查看已安装的模组并尝试启动。空仓库通过「新增模组」、会员同步或导入 .fmpack 补充。仓库数字包含依赖、汉化和其他资源，不等于主模组数量。库存按对象路径和大小统计，实际安装时再校验 SHA-256。
- 从旧安装版升级会沿用真实数据。新建、切换、应用、回滚、绑定存档与仓库操作会实际生效。建议只在一个窗口内修改同一配置。其他窗口修改后可用「设置 → 重新读取配置和仓库」刷新。

## 界面渲染与深色模式

Windows 默认开启「设置 → 界面硬件加速」。如果鼠标悬停时屏幕轻微闪烁，可以关闭该选项并重启 FarmMods，或在 NVIDIA 控制面板中关闭 G-SYNC。FarmMods 的开关只影响管理器窗口，按数据目录保存，以前手动关闭的设置会保留。显式设置的 Qt 渲染环境变量 `QT_QUICK_BACKEND` 或 `QSG_RHI_BACKEND` 优先。

点侧栏「设置」旁的月亮切换到深色模式，点太阳恢复浅色。窄窗口可在「设置 → 深色模式」切换。切换后立即生效，保留当前选择和未应用的草稿。

首次启动默认浅色。主题随数据目录保存在 `qt-ui.ini`，同一目录下的各个 Profile 共用。演示和只读窗口可以预览主题，关闭窗口后不会保存更改。

## 常用操作

1. 在「模组管理」点击模组查看详情，右侧加号切换选择。展开主模组后，圆形单选用于互斥方案，如 SVE 的三种农场。选择新方案会替换同组原选项，再点已选项可以取消。方框多选可同时启用多个项目，如附加内容和居民。列表、详情与游戏默认目录使用相同规则。切换配置保留未应用的草稿，退出时会提醒。前置会自动计算。手动固定的前置可以在配置详情取消。
2. 点「预览更改」核对新增、移除、汉化、前置和存档提醒。确认后按清单增量安装。回滚依赖仓库保留的旧包，不能恢复过去修改过的所有个人设置。存档进度不会跟着回滚。
3. 从模组详情进入「历史版本」「重装」「导出」。从「配置详情」可打开目录、复制当前已应用的配置、全部重装和回滚。存档另在「存档管理」分配、备份或复制。
4. 「启动游戏」可以选当前 Profile、游戏默认 Mods、原版游戏。只有第一个按配置筛选存档。「游戏目录」支持查看并新增默认 Mods 下的组件。可用 `SDV_GAME` 显式指定游戏安装目录。
5. 左侧点仓库可管理本地目录和 S3、导入导出完整或增量资源包、执行会员同步和补全翻译。普通用户可在原站确认下载后选择原包。确认入库可同时加入当前配置草稿。浏览器下载目录监控仍由 `sdv install` 提供。
6. 模组更新遵循原来的启动、定期、来源及准备设置。确认应用会同步到当前仓库并保留旧包。关于窗口可查管理器的 GitHub 正式版。2.0.1 的管理器升级需要从发布页下载安装包或便携包。
7. Ctrl+F 搜索，Ctrl+N 新建，Ctrl+Enter 预览更改。直接给程序传入一个 .fmpack 文件路径会打开导入预览，需再次确认才入库。

## 备份历史

在「存档管理」中选中农场，点「备份历史」。切换到「全部存档」也能找到已经不在存档目录中的农场。列表会汇总 FarmMods 数据目录的 `backups` 和游戏目录的 `save-backups`，可以按来源筛选。选中一条记录后，程序会校验 ZIP、主档、世界编号、玩家、农场和日期。缺少主档的记录不能恢复。

- **恢复为副本**会生成新世界编号，关联到所选配置，保留原档。部分联机数据、随机事件和模组可能依赖原编号。
- **还原到原目录**只处理选中的农场。如果原档还在，会先备份整个目录并解压校验，再替换存档，保留现有关联。操作前请退出游戏并等待 Steam 同步完成。
- **导出整包**和**删除整包**会处理整个 ZIP，包括里面的其他农场。删除需确认并移入回收站。导出时请选择新的文件名。

有配置清单的记录可展开查看模组和版本。SMAPI 备份通常没有配置或账号记录，程序只能根据地图标记推断部分扩展。请核对账号和农场，确认模组齐全后再保存游戏。账号明确不符时禁止恢复。没有账号记录且无法匹配当前农场时，只能恢复为副本。恢复不会安装模组或改动 Steam 缓存。

## 从 Steam 缓存恢复主档

如果「存档管理」显示「主档在缓存」，先退出游戏，等待 Steam 同步结束，点击「刷新」。核对账号、农场、玩家和日期，选中该行，点「从 Steam 缓存恢复」，确认后点「备份并恢复」。

只允许修复当前存档目录标记账号下缺失的主档，或主档位置被同名空文件夹占用的情况。需要可读取的本地 `SaveGameInfo`。仅显示「Steam 缓存」的记录仍然只读。这里的缓存来自本机，不代表云端最新进度。

FarmMods 先把原存档目录完整备份成 ZIP，解压核对文件内容和目录结构，再对照存档编号、玩家、农场及游戏日期。校验通过后只补回主档，保留摘要、旧档、模组数据和原有 Profile 关联。存档或账号发生变化时，请重新刷新并核对。成功后可点「备份目录」查看原文件，备份位于数据目录的 `backups` 下。

## 命令行

下列命令从项目根目录运行。安装版已有的 sdv 可以继续使用。用下面的完整路径运行 2.x 的原生命令行。这个测试目录不修改 PATH、补全、文件关联或旧版安装。

```powershell
.\local\FarmModsNative\FarmMods2.exe --read-only
.\local\FarmModsNative\FarmMods2.exe --home "D:\FarmMods\local"
.\local\FarmModsNative\FarmMods2.exe --demo
.\local\FarmModsNative\sdv.exe --version
.\local\FarmModsNative\sdv.exe profiles
.\local\FarmModsNative\sdv.exe list
.\local\FarmModsNative\sdv.exe plan 2736
.\local\FarmModsNative\sdv.exe launch --dry-run
.\local\FarmModsNative\sdv.exe list --installed
```

`--read-only` 读取真实数据，禁止安装、写入、启动游戏与自动检查。`--demo` 仅使用第一阶段的内存示例。若要让 CLI 使用指定的便携版目录，在同一个终端把 `$env:SDV_HOME` 设为对应目录。

## 构建与测试

用 Visual Studio 2026 的 C++ 桌面工作负载、v145、Windows SDK、CMake 4.2+ 和 Qt 6.8.3 MSVC x64 构建。Qt 默认位于 `local\Qt\6.8.3\msvc2022_64`，可传入 `-QtRoot` 覆盖。运行环境需有 VC++ x64 运行库。解压使用仓库内的 7-Zip。用于游戏内筛选存档的 SaveLink 是 SMAPI 的 .NET 插件。若项目中没有预编译的 `src\SaveLink\FarmMods.SaveLink.dll`，脚本会使用 .NET SDK 和仓库中的接口定义构建该插件，需要 .NET 6 目标包。

```powershell
.\v2\build.ps1
.\v2\preview.ps1 -Run
```

已有窗口正在运行时，可用 `.\v2\build.ps1 -OutputName FarmModsNative-Dark` 输出到 `local\FarmModsNative-Dark`，保留正在使用的程序。

完整构建会部署桌面端、原生命令行、内置清单和 Qt 运行库，检查输出中有无旧版引擎或 Python 文件，并执行 CTest。只构建命令行可用 `-EngineOnly`。打开生成的 `local\vs2026-native\FarmMods2.slnx`，选 Release / x64，按 F5 调试。

### 制作 Windows 发行包

准备 Inno Setup 6.7.4 及简体中文语言文件、Visual C++ x64 CRT 和 [Qt 6.8.3 源码归档](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/)。将 qtbase、qtdeclarative、qtsvg 的 `*-everywhere-src-6.8.3.tar.xz` 放在 `local\qt-6.8.3-redistribution`。脚本会验证归档并提取许可文件。默认的 `local\inno-6.7.4` 下需要有 `tools\{app}\ISCC.exe` 和 `ChineseSimplified.isl`，可用 `-Inno` 和 `-Crt` 指定实际路径。

在项目根目录用 PowerShell 7 执行以下命令。选用全新的构建目录，避免混入个人数据。

```powershell
.\v2\build.ps1 -OutputName FarmModsNative-Release201
.\v2\package.ps1 -OutputName FarmModsNative-Release201 -TestInstaller
```

安装测试使用独立的测试安装包、临时目录和注册表项。只发布脚本最后打印的 `release` 目录中的文件。

## 代码与验证

- `v2/src` 和 `v2/qml` 负责窗口、草稿和交互。演示与实际仓库共用 `v2/assets/presets.json`。
- `v2/native` 提供静态库 `farm_engine` 和命令行。窗口通过匿名管道与同目录的 `sdv.exe --worker` 交换 JSON。密钥由原生引擎加载，快照不含密钥。仓库和配置修改前会重新核对当前版本。
- `v2/tests` 包括仓库、安装及回滚、汉化、更新、存档与 Steam 账号隔离、CLI 和 Qt 交互测试。默认测试使用临时目录和合成数据。单独运行 `ProfileTests.exe <程序目录> --private-s3` 会用当前 Windows 用户的 S3 设置在临时目录验证移动加速、时间流速和汉化。该模式禁止向 S3 写入。
- 根目录的 1.x 构建和发布流程独立保留。2.x 的本地构建不会修改已安装版本、关联文件或 PATH。
