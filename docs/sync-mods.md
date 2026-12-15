# FarmMods 个人会员同步工具

适合自己拥有 Nexus Premium 的玩家进行个人使用和小范围测试。下载指定版本的原包和汉化到当前 FarmMods 仓库，不安装模组、不修改 Profile 或存档，也不改变已有的默认版本。工具未签名，请从可信来源获取。

## Windows 快速开始

1. 打开 FarmMods，点顶部仓库按钮，核对本地目录或自己的私有 S3 桶。改过设置请先保存。
2. 点「会员同步…」，选择「全部内置清单」或一套预设，查看包数量和预计最大下载量。预设包含需要的前置和配套汉化。
3. 在 [Nexus Mods](https://www.nexusmods.com/) 账号设置的 API Access 获取个人 API Key，填入密钥框，点「开始同步」。手动输入只用于本次操作。留空可使用环境变量 `NEXUS_API_KEY`。只有需要下载 Nexus 文件时才核对会员权限。
4. 等待同步完成，返回主界面选择模组或使用「预设库」。停止后再次同步会跳过已校验的包。请另外安装游戏和 SMAPI。

## 自动补全中文翻译

带有增量规则的版本默认开启。点「开始同步」后，管理器先校验并补齐当前仓库的原包和上游汉化，再读取匹配版本的语言文件，按文本键合并增量译文。仅在生成包的大小与 SHA-256 均符合内置清单时才单独入库。其他 Profile 可直接复用，不改原文件、旧版本和存档。安装时仍需开启「自动安装安全汉化」。

全量清单含 166 个 Nexus 文件、2 个 GitHub 文件和 15 个可生成的汉化包。只选预设时按需补全。Windows 版内置 [7-Zip](https://www.7-zip.org/) 26.06，可直接解压水族馆的 RAR 汉化。组件采用 GNU LGPL，完整许可、其他适用条款与源码见随包的 `ThirdParty/7-Zip`。如因原包缺失、版本不符或解压失败出现错误，查看列表，解决后再次同步。只缺补全包且上游文件已齐全时，不需要会员密钥。

取消勾选只同步上游文件，仓库已有汉化会保留。如所选配置依赖缺失的补丁，可再次勾选并同步。未附增量规则的构建需另行导入汉化。私人构建还可选择「仅内嵌汉化（无需会员）」直接导入备份的完整汉化，不会下载模组本体。私人版请勿分发。

普通版从 `resources/zh-deltas.json` 读取增量规则，构建时无需完整资源包。维护者可用 `python scripts/build_translation_deltas.py <本人完整资源包路径>` 重新生成规则并逐包验证重建结果。第三方内容的授权独立于 FarmMods 源码的 MIT 许可。

## 可选的独立工具

1. 安装版先打开 FarmMods，确认「本地仓库」或自己的私有 S3 设置，退出管理器。在本机解压同步工具，单独双击 `FarmMods-Sync.exe` 即可。便携版请把同步工具的 EXE 放到正在使用的 `FarmMods.exe` 旁再运行。
2. 回车选全部，或按提示选一套预设。核对数据目录、目标仓库、文件数和大小。S3 模式将写入所示的桶，请只选择自己的私有仓库。
3. 登录 [Nexus Mods](https://www.nexusmods.com/)，在账号设置中打开 API Access，获取自己的 Personal API Key。在同步工具中确认整批下载并粘贴密钥，按回车。输入不会回显，脚本不把密钥写入磁盘。如果已配置环境变量 `NEXUS_API_KEY`，将直接使用它。请勿将密钥放入命令参数、脚本或聊天。
4. 同步完打开 FarmMods，或在仓库面板点「刷新清单」。进入「预设库」创建配置。游戏和 SMAPI 需要另外安装。同步 SMAPI 安装包不会替你运行它。

全量下载最多约 845 MiB。v1.3.5 的独立工具也已内置解压组件和增量规则，会按所选范围自动补全汉化。仓库里已有的汉化会保留。需要关闭补全时，请改用桌面端并取消勾选「自动补全中文翻译」。

工具按文件 ID 和 SHA-256 校验指定版本。遇到下架、权限不足或版本内容不匹配时，检查失败清单中的原下载页。达到限额后请稍后重试。已入库的包无需再下载，单个未完成的文件从头重试。仓库内损坏的文件不会被自动替换。

## 可选命令

在解压目录打开 PowerShell，按需运行一条命令。

```powershell
.\FarmMods-Sync.exe --list
.\FarmMods-Sync.exe --dry-run
.\FarmMods-Sync.exe --preset triple
.\FarmMods-Sync.exe --home "D:\Games\FarmMods\local" --jobs 2 --dry-run
```

`--home` 指向数据目录，它可以包含 `repository.json`。未指定时，优先使用 `SDV_HOME`，其次检测旁边的 FarmMods，最后使用安装版的 `%LOCALAPPDATA%\FarmMods`。默认并发 3，可选 1 到 4。确认目标后可用 `--yes` 跳过整批确认。`--dry-run` 不访问 Nexus 或 GitHub，不写入仓库。S3 模式需要读取仓库信息，旧对象缺少摘要时会临时读取内容校验。

源码版需要项目目录、Python 3.10 或更高版本及 `requirements.txt` 中的依赖。运行 `python scripts/sync_mods.py --dry-run` 可预览。Windows 构建还需 PyInstaller，执行 `scripts\build_sync.ps1` 可在 local 生成独立工具。

工具只访问用户选择的仓库和清单中的官方来源。请遵守[平台服务条款](https://help.nexusmods.com/article/18-terms-of-service)，仅限个人使用，不公开分享下载的模组。依据 [Nexus API 政策](https://help.nexusmods.com/article/114-api-acceptable-use-policy)，面向公众发布前须注册应用并改用获批的应用授权方式。
