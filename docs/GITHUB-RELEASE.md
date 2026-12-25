# GitHub 发布资料与发布后状态（维护者用）

本文件记录 `WuTong0103/dsh-sketchup-studio` 的**实际发布状态**与后续维护约定；
对外介绍见 `RELEASE_NOTES.md`，项目主页见 `README.md` / `README.en.md`。本文件不随 DSH 插件 ZIP 分发。

## 仓库信息（已公开）

- **仓库**：https://github.com/WuTong0103/dsh-sketchup-studio （`WuTong0103/dsh-sketchup-studio`，Public）
- **默认分支**：`main`
- **License**：MIT
- **Description（GitHub About，已设置）**：
  `SketchUp 2026 plugin for DeepSeek Harness: 21 modeling tools, 2 skills, DXF-to-model pipeline and a local authenticated bridge.`
- **Topics（已设置）**：`deepseek-harness` `dsh` `dsh-plugin` `sketchup` `sketchup-plugin` `3d-modeling` `dxf` `ruby` `windows` `agent-tools`
- **Homepage**：留空（不设置未经确认的链接）

## v1.53.0 正式发布状态

- **Release**：`dsh-sketchup-studio v1.53.0`（已发布，非 draft / 非 prerelease）
  - 页面：https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0
  - Release ID：`497397765`
- **Tag**：`v1.53.0`（annotated tag，对象 `e3f6cf6bd78ec8f6f4638e415733e47fd861c3b8`）
  - 指向提交：`bf8362145284b7d81a76f15f4ace1c7b31fcb7e8`
- **首次推送与 CI 修复提交（公开历史共 3 个）**：
  - `ad8ffa0cee3bc0af54e43f2b174ca01b9a605bc4` — Initial public release: dsh-sketchup-studio 1.53.0（唯一根提交）
  - `a61a7b3fd3729072e05d581032ed57955ef7f02f` — ci: quote pip install command to fix workflow YAML parsing
  - `bf8362145284b7d81a76f15f4ace1c7b31fcb7e8` — ci: force UTF-8 stdio for Windows pipeline tests
- **CI（实际运行，均成功）**：
  - `main`：https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798597671 — **success**
  - `v1.53.0` tag：https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798806647 — **success**
  - 步骤：Node 离线套件、23 项 Python pipeline 脚本（真机部分自跳过）、Python 语法、Ruby `ruby -c`、PowerShell 语法、
    ZIP/RBZ 构建、artifacts 上传、release-meta
  - 运行环境没有 SketchUp，CI 不包含真机测试
  - 历史失败已修复并保留记录：`51797799109`（YAML 中 pip 参数未加引号，修复于 `a61a7b3`）、
    `51798423883`（Windows runner 默认字符集导致中文输出 `UnicodeEncodeError`，修复于 `bf83621`）
- **已发布附件**（上传后已通过公开下载重新计算核对）：

| 附件 | 字节 | SHA-256 | 条目 |
|---|---:|---|---:|
| `dsh-sketchup-studio-1.53.0.zip` | `521929` | `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650` | 133 |
| `dsh-sketchup-studio-1.53.0.rbz` | `48137` | `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4` | 7 |

- 下载地址：
  - https://github.com/WuTong0103/dsh-sketchup-studio/releases/download/v1.53.0/dsh-sketchup-studio-1.53.0.zip
  - https://github.com/WuTong0103/dsh-sketchup-studio/releases/download/v1.53.0/dsh-sketchup-studio-1.53.0.rbz
- Release 正文采用 `RELEASE_NOTES.md`，标题为 `dsh-sketchup-studio v1.53.0`
- **历史清理**：旧的私人开发历史只保留在维护者本地归档的 Git 备份中，不在公开仓库对象库、ZIP 或 RBZ 内；
  不推送旧历史或原始历史备份

## 发布后维护约定

- **`v1.53.0` 的 Tag、Release 与已发布附件已冻结**。后续 `main` 上的维护提交不会改写 Tag / Release，也不会替换已上传的附件。
- 需要发布新内容时，必须先获得仓库所有者对具体版本/推送/Release 的授权；在另行授权前，本地重新构建的 ZIP/RBZ
  只是**本地构建产物**，不得当作已发布附件上传或覆盖旧附件。
- 发布后维护记录（本地工作区路径安全加固、**preview 回滚修复 / DAE 导入后 undo/audit 崩溃修复**、README/SECURITY/REGRESSION 更新、新增真机路径与 DAE 回归测试等）
  以 `main` 上晚于 `v1.53.0` 的正常提交为准；这些提交不包含在已发布的 v1.53.0 附件里。
- 版本号仍为 `1.53.0` 时，任何新构建都只是本地候选，不能冒充已发布附件。

## 发布前 / 新版本检查清单（仅在另行授权时）

- [ ] `node tests/run.mjs` 全绿（离线五套，含 `release-meta`）；
- [ ] `pwsh scripts/check.ps1` 全绿；真机 `tests/live-tools.mjs`、`tests/live-path-guard.mjs`、
      `pwsh scripts/post-upgrade-check.ps1` 通过（结果记录到 `docs/REGRESSION.md`）；
- [ ] 版本号统一：`package.json`、`sketchup/dsh_su_studio/VERSION`、`pipeline/version.json`、
      `README*.md`、`RELEASE_NOTES.md`、`CHANGELOG.md`；
- [ ] `dist\` 由最终源码重新构建并核对 ZIP/RBZ 条目与 SHA-256；
- [ ] 已移除的样例素材、私密文件、`.venv/`、`vendor/`、`dist/`、缓存/日志/配置仍未进入 Git；
- [ ] GitHub About / Topics / License 已核对；不设置不确定的 Homepage；
- [ ] 人工复核 `docs/REGRESSION.md` 中仍为 NOT TESTED 的项（菜单/UI、卸载重装、SketchUp 2024/2025、Windows 10 等）。
