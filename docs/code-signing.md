# Code signing policy

FarmMods 的代码签名接入仍在准备中。当前已发布的 v1.3.0 没有 Authenticode 签名。接入工作流不代表已经通过 SignPath Foundation 审核。签名服务获批并实际用于发布后，签名提供方的声明为 “Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/)”。

## 职责与审批

- 提交、审查和发布审批由项目维护者 [coding-eggs](https://github.com/coding-eggs) 负责。外部贡献需要维护者审查。所有参与签名和代码托管的成员须启用多因素认证。
- 正式签名只接受 [项目仓库](https://github.com/coding-eggs/stardew-manager) 中经审查的版本标签。审批人要核对提交、构建脚本、依赖、产物名称和版本，逐次批准。提交请求的自动化凭据不得具备审批权限。
- 签名范围为 FarmMods 自己编译的 `FarmMods.SaveLink.dll`、`FarmMods.exe`、`sdv.exe` 和 `FarmMods-Setup.exe`。第三方库、游戏、模组和用户导入的文件不在签名范围内。Inno Setup 产生的卸载器没有单独签名。
- 测试构建不对外发布为正式版本。签名流程失败时停止发布。发行包另附 SHA-256 文件，可用 PowerShell 的 `Get-FileHash` 检查下载内容。

## 隐私与联网

程序不包含广告或使用情况统计。Profile、配置、备份和存档关联存放在用户选择的本机目录。游戏存档仍保存在游戏存档目录中。用户主动导出的资源包可能包含第三方模组及其版本信息，分享前应检查授权和内容。

- 启动或定时检查模组更新时，程序可能向 [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)、[Nexus Mods](https://help.nexusmods.com/article/20-privacy-policy) 和已配置的 S3 服务请求项目、版本或文件信息。手动检查管理器更新会访问 GitHub 的最新正式版接口或发布页。网络服务会收到 IP 地址、请求的资源和客户端信息。
- 访问 Nexus API 时按需使用用户提供的 Nexus 密钥。连接 S3 时使用用户指定的服务地址、桶和相应访问凭据。新增模组、导入资源包或确认更新时，S3 模式会将相应归档及仓库元数据写入用户指定的存储。服务提供者的隐私政策适用。
- 构建与签名仅处理仓库源码、构建依赖和程序文件。不会向签名服务发送玩家的存档、仓库、密钥或模组原包。发现可疑版本时请通过 [项目问题页](https://github.com/coding-eggs/stardew-manager/issues) 报告版本及文件哈希，请勿附带密钥或存档。
