# GitHub 发布资料（维护者用）

本文件是给仓库维护者的发布清单与 GitHub 页面文案；对外介绍见 `RELEASE_NOTES.md`，
项目主页见 `README.md` / `README.en.md`。本文件不随 DSH 插件 zip 分发。

## 仓库信息

- **仓库**：`WuTong0103/dsh-sketchup-studio` — https://github.com/WuTong0103/dsh-sketchup-studio
- **About（中文）**：专为 DeepSeek Harness 打造的 SketchUp 2026 插件：21 个 su_* 工具 + 2 个技能，从 DSH 对话直接建模、修 UV、出图、保存 .skp，或把 DXF / 平面图变成可交付模型。本机令牌桥，不出本机。
- **About（English）**：SketchUp 2026 plugin built exclusively for DeepSeek Harness: 21 su_* tools and 2 skills to model, fix UVs, render viewports and save .skp from a DSH conversation — or turn DXF files and plan images into deliverable models. Local token-authenticated bridge; nothing leaves your machine.
- **Topics**：`deepseek-harness` `dsh` `dsh-plugin` `sketchup` `sketchup-plugin` `3d-modeling` `dxf` `ruby` `windows` `agent-tools`
- **License**：MIT
- **默认分支**：`main`

## Release

- **Tag**：`v1.53.0`
- **标题**：`v1.53.0 — SketchUp Studio for DeepSeek Harness`
- **正文**：`RELEASE_NOTES.md`
- **附件**（在 `dist/`，不进 git，只挂 Release）：
  - `dist/dsh-sketchup-studio-1.53.0.zip`
  - `dist/dsh-sketchup-studio-1.53.0.rbz`

| 资产 | 字节 | SHA-256 |
|---|---|---|
| `dsh-sketchup-studio-1.53.0.zip` | `521929` | `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650` |
| `dsh-sketchup-studio-1.53.0.rbz` | `48137` | `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4` |

> 重新打包后哈希会变：用 `Get-FileHash dist\*.zip, dist\*.rbz -Algorithm SHA256` 重新填这里和 `RELEASE_NOTES.md`。
> 这两份文档不随 zip 分发，所以不会出现"包内含自身哈希"的问题。

## 远程仓库状态（2026-12-25 审计时）

- `https://github.com/WuTong0103/dsh-sketchup-studio` 在未登录访问下返回 404，`git ls-remote` 返回
  `Repository not found`：目标仓库尚未公开存在（或为私有）。本仓库**尚未 push**。
- 推送前请由仓库所有者确认并创建公开仓库（例如 GitHub UI **New repository**，或 `gh repo create`）。
  本仓库**尚未 push**。

> **历史状态**：按仓库所有者授权，本仓库已在首次公开推送前重建为**单一初始提交**（`main` 只有一个根提交）。
> 旧的开发历史（含已下架的私有样例素材与本机路径）只保留在维护者本地归档的 Git 备份中，**不在本仓库对象库、
> ZIP 或 RBZ 内**。旧提交哈希与旧对象已不在新历史中；本轮没有执行任何 push / force push。

## 推送与建 Release 命令（仓库所有者执行；PowerShell）

```powershell
# 已配置 origin: https://github.com/WuTong0103/dsh-sketchup-studio.git
git push -u origin main
git tag -a v1.53.0 -m "dsh-sketchup-studio 1.53.0"
git push origin v1.53.0
```

有 GitHub CLI 时创建 Release：

```powershell
gh release create v1.53.0 `
  dist\dsh-sketchup-studio-1.53.0.zip `
  dist\dsh-sketchup-studio-1.53.0.rbz `
  --title "v1.53.0 — SketchUp Studio for DeepSeek Harness" `
  --notes-file RELEASE_NOTES.md
```

没有 `gh` 就在 GitHub 网页：**Releases → Draft a new release** → 选 tag `v1.53.0` →
标题复制上面的 → 正文粘贴 `RELEASE_NOTES.md` → 上传两个附件 → Publish。

## 发布前自检

- [ ] `node tests/run.mjs` 全绿（含 `release-meta`）；
- [ ] `pwsh scripts/check.ps1` 全绿（离线 + 管道离线套件）；
- [ ] 真机：`pwsh scripts/post-upgrade-check.ps1`、`tests/live-tools.mjs` 通过（结果见 `docs/REGRESSION.md`）；
- [ ] `package.json` 版本 = `VERSION` = `pipeline/version.json` = `CHANGELOG.md` 最新条 = `README*.md` = `RELEASE_NOTES.md` = 1.53.0；
- [ ] `dist\` 已用最终源码重新打包，哈希与上表一致；
- [ ] 历史样例素材不在当前树 / `dist` 中（`tests/release-meta.mjs` 会自动检查当前树）；
- [ ] 未提交本机配置：`.venv/`、`vendor/`、`dist/`、`.local-backup/`、`.live-tools-work/`、`LOCAL-REBUILD.md` 不在 git 中；
- [ ] GitHub 仓库 About 与 Topics 已填，License 识别为 MIT；
- [ ] 人工复核 `docs/REGRESSION.md` 第 3 节（菜单、UI、卸载/重装、其它 SketchUp 版本）并如实记录结果；
- [ ] 仓库所有者确认历史是否满足公开要求（见「历史提示」）。
