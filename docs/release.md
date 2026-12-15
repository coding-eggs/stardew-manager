# Windows 构建与发布

[Windows packages](https://github.com/coding-eggs/stardew-manager/actions/workflows/windows.yml) 在 main 分支推送时生成无签名测试包，也可手动运行。下载名称含 `unsigned-test` 的 Actions 构建产物即可测试。该运行不会调用签名服务、创建标签或发布 Release。

GitHub 托管的 Windows 构建机从源码编译 SaveLink、桌面端和 CLI，离线生成 HTML 模组清单。编译期接口位于 `src/SaveLink/Contracts`，只用于生成引用元数据，不进入安装包。应在更新游戏、SMAPI 或接口时，在装有真实游戏及 SMAPI 的机器上运行 `python -X utf8 scripts/check_savelink.py`，确认两种引用产生相同的插件。程序运行仍需游戏和 SMAPI。

## 启用签名前

1. 阅读 [SignPath Foundation 条款](https://signpath.org/terms)，核实项目授权、角色、MFA、隐私政策和可验证的项目声誉。由维护者[申请](https://signpath.org/apply)，如实填写应用信息、维护历史和下载量。取得审核结果前，保留测试模式。
2. 按[官方 GitHub 接入说明](https://docs.signpath.io/trusted-build-systems/github) 授权本仓库，要求 GitHub 托管构建机，将签名策略限定到本仓库的 Windows 工作流及经过核验的版本标签。保护版本标签，限制可创建标签的账户。生产策略须人工审批。
3. 在 SignPath 中分别创建 `farmmods-plugin`、`farmmods-programs`、`farmmods-installer` 三个产物配置，导入 [XML 文件](../.github/signpath/)。使用版本参数校验产品名称和版本。使用仅能提交签名请求的凭据。
4. 在 GitHub Actions 的 Variables 中添加 `SIGNPATH_ORGANIZATION_ID`、`SIGNPATH_PROJECT_SLUG`、`SIGNPATH_SIGNING_POLICY_SLUG`。将提交令牌保存为 Actions Secret `SIGNPATH_API_TOKEN`。不要放入代码、命令行、日志或聊天。批准后核对 [Code signing policy](code-signing.md) 的签名状态和签名主体，及时更新发布日期与说明。

## 正式构建

先提交 `src/app_version.py` 的新版本，确认 main 测试构建通过。在对应提交上创建新的 `vX.Y.Z` 标签。确保标签尚无 Release。在 GitHub Actions 的 Windows packages 页面选择此标签并勾选 `signed_release`，或指定同一标签运行：

```powershell
gh workflow run windows.yml --ref vX.Y.Z -f signed_release=true
```

签名请求依次为 SaveLink、两个应用程序和安装器。每批请求最多等待人工审批 60 分钟。每批取回后验证 Windows 信任链、时间戳、发布者和产品版本，再用于下一步。已签插件嵌入两个程序，已签程序装入便携包和安装器。最后重新计算校验值，仅独立的发布作业具有写入 GitHub Release 的权限。正式标签、凭据、签名或校验不满足条件时不会降级成未签名发布。

签名能验证发布者和文件完整性。[微软说明](https://learn.microsoft.com/zh-cn/windows/apps/package-and-deploy/smartscreen-reputation)指出新版本仍可能出现 SmartScreen 信誉提示。

## 内置 7-Zip

Windows x64 构建使用 [7-Zip 26.06 官方发布文件](https://github.com/ip7z/7zip/releases/tag/26.06)。从 `7z2606-x64.exe`（SHA-256 为 `9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec`）提取原版 `7z.exe`、`7z.dll` 和 `License.txt`。另保存同版本的 `7z2606-src.tar.xz` 及其中的 `DOC/copying.txt`，后者存为 `Copying.txt`。这五个文件位于 `resources/7zip`，保留原始字节。

更新时同步核对 `src/archive_runtime.py` 的校验值、构建脚本中的源码包文件名与用户文档。构建前执行 `python src/archive_runtime.py` 校验。打包后运行 `sdv doctor` 核实 RAR、RAR5 和 7z 支持，并检查成品的 `ThirdParty/7-Zip` 目录。
