# FarmMods · 星露谷物语模组管理器

在同一台电脑上玩多座农场，每座农场都可以有自己的模组、版本和存档。**模组下载一次，多个配置共享原包**，切换玩法时无需手动搬动 `Mods` 文件夹。

[**下载安装版**](https://github.com/coding-eggs/stardew-manager/releases/download/v2.0.1/FarmMods-Setup.exe)　·　[下载便携版](https://github.com/coding-eggs/stardew-manager/releases/download/v2.0.1/FarmMods-Portable.zip)　·　[版本说明与 SHA-256](https://github.com/coding-eggs/stardew-manager/releases/tag/v2.0.1)　·　[使用手册](v2/README.md)

**Windows 10 / 11 x64**　·　**v2.0.1**　·　C++20 / Qt 6　·　中文界面与命令行　·　[MIT](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/dark-detail.png">
  <img src="docs/screenshots/detail.png" alt="展开星露谷物语扩展，查看农场单选、附加内容多选、汉化状态与模组详情">
</picture>

> 截图使用演示仓库和测试存档。安装包包含管理器、模组目录和汉化规则。游戏、SMAPI 和第三方模组原包需自行获取。首次打开时，空仓库会显示 0。

## 从一个模组开始

1. **准备游戏。** 安装《星露谷物语》和 [SMAPI](https://smapi.io/)。使用配套的存档筛选插件需要 SMAPI 4.5.0 或更高版本。修改已有农场前请先备份。
2. **打开 FarmMods。** 推荐运行安装版。也可以把便携版完整解压到可写目录，双击 `FarmMods.exe`。发布包内含 Qt 和 7-Zip 组件，无需另装 Python。
3. **新建配置。** 点击「新建配置」，例如取名「日常农场」。如需在线解析或会员下载，在「设置 → Nexus API Key」填入自己的密钥，桌面端和命令行共用。手动导入原包无需密钥。
4. **添加模组。** 点击「新增模组」，输入 `2736` 或 [Movement Speed 的 Nexus 网址](https://www.nexusmods.com/stardewvalley/mods/2736)。免费账号点「原站下载」，在浏览器确认后点「选择已下载的文件」。有直下权限的账号可点「解析模组」并核对文件。勾选「加入当前 Profile 的待应用列表」，点「确认入库」。
5. **检查并启动。** 点击「预览更改」，核对前置、汉化和存档提醒。按提示补齐缺少的资源，点「确认应用」，再点「启动游戏」选择当前配置。

<details>
<summary>本地仓库显示 0，怎样批量添加模组？</summary>

![新建配置后，空仓库中的打开仓库管理入口](docs/screenshots/first-run.png)

点中间的「打开仓库管理」或左侧的仓库名称。已有自己的 `.fmpack` 可在「资源包」导入。Nexus Premium 用户可通过「会员同步」批量获取有权限下载的文件。已有私有 S3 仓库的用户可以在「仓库设置」中连接。普通使用只需本地目录。

</details>

## 一份仓库，多种玩法

| 想做什么 | 在 FarmMods 中怎么做 |
| --- | --- |
| 给不同农场搭配模组 | 新建或复制 Profile，分别管理模组和版本。切换配置时保留未应用的草稿。启动时可选当前配置、游戏默认 Mods 或原版。 |
| 挑选大型扩展 | 在「预设库」展开查看清单。8 套预设中，「三村大合集」包含 SVE、东斯卡普、里奇赛德村和 4 个实用模组。预设需要仓库中有相应资源。 |
| 搭配子模组和汉化 | 按中英文名或 Nexus ID 搜索。圆形选项用于互斥方案，方框可多选。自动计算已知前置，按汉化规则匹配可用补丁。 |
| 少下载，按需更新 | 应用时复用未变化的模组。可定期检查新版，查看兼容性提示，确认更新后同步到当前仓库。详情页可选仓库保留的历史版本。 |
| 找回之前的进度 | 在「存档管理」关联配置，查看 FarmMods 和 SMAPI 备份。可以恢复为副本，也可在校验及备份后还原到原目录。 |

| 展开预设，先看包含哪些模组 | 深色模式下核对增删内容 |
| --- | --- |
| [![三村大合集的七个模组与 Nexus ID](docs/screenshots/presets.png)](docs/screenshots/presets.png) | [![应用前的模组差异预览](docs/screenshots/dark-changes.png)](docs/screenshots/dark-changes.png) |

### 恢复旧农场前，先检查模组

在「存档管理 → 备份历史」查看农场、日期、来源和校验结果。已删除的农场可以从「全部存档」中找回。拿不准时优先选「恢复为副本」，保留原档。

![备份历史展示测试农场的游戏日期、校验结果、可能缺少的扩展和恢复方式](docs/screenshots/history.png)

**配置回滚和存档恢复分别操作。** 回滚配置需要仓库中的历史原包，存档进度保持不变。恢复存档也不会自动装回模组。SMAPI 备份可能缺少配置记录，请核对账号，补齐原有扩展后再保存。还原前请退出游戏，等待 Steam 同步完成。[查看备份与 Steam 缓存恢复说明](v2/README.md#备份历史)

## 用命令行管理

安装时勾选 PATH 和 PowerShell 补全，打开新终端即可使用 `sdv`。便携版请在解压目录用 `.\sdv.exe` 替代 `sdv`。下面的示例会新建一个配置，安装移动加速并预览启动参数。

```powershell
sdv doctor
sdv create "春日农场"
sdv use "春日农场"
sdv install 2736
sdv list --installed
sdv launch --dry-run
```

`sdv profiles` 列出配置，`sdv list` 查看仓库及当前配置的安装情况。首次从 Nexus 获取文件时，免费账号按提示在浏览器确认下载，命令行可等待下载目录里的原包。用 `sdv --help` 查看全部命令。

## 鼠标悬停时屏幕轻微闪烁怎么办？

v2.0.1 新增「设置 → 界面硬件加速」，默认开启。遇到闪烁时，可以先关闭这个选项并重启 FarmMods。这样只改变管理器的渲染方式，游戏仍可使用显卡加速。若想保留管理器的硬件加速，也可以在 NVIDIA 控制面板中关闭 G-SYNC。FarmMods 不会修改显卡驱动设置。

## 从 1.x 升级

- **安装版**　先退出游戏和旧版管理器，备份重要存档，再运行新安装包。默认继续使用 `%LOCALAPPDATA%\FarmMods` 中的设置、配置和仓库。
- **便携版**　手动下载并解压到新目录，保留旧版的 `local` 文件夹。通过「设置 → 在新窗口打开其他数据」选择旧 `local`，或在新程序首次运行前把它完整复制到新程序旁。改用安装版时可以在安装向导中导入旧便携版根目录。
- **换电脑或 Windows 账号**　请重新配置 Nexus 和 S3 密钥。切勿上传自己的数据目录、存档或密钥。

管理器可在「关于」检查版本，2.0.1 需从发布页手动下载升级。当前 Windows 构建未做代码签名，可能出现 SmartScreen 提示。可用 `Get-FileHash .\FarmMods-Setup.exe -Algorithm SHA256` 与发布页的同名 `.sha256` 文件核对。

## 项目与许可

[2.x 源码、构建和测试](v2/README.md#构建与测试)　·　[第三方组件说明](v2/THIRD_PARTY.md)　·　[1.x 使用文档](https://github.com/coding-eggs/stardew-manager/blob/v1.3.14/README.md)　·　[反馈问题](https://github.com/coding-eggs/stardew-manager/issues)

FarmMods 是独立社区项目。原创代码采用 MIT 许可，游戏、模组、汉化及第三方组件的权利归各自权利人所有。请遵守原站和作者的下载及分发要求。
