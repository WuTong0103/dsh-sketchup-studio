# v1.53.0 — SketchUp Studio for DeepSeek Harness

**首个公开开源版本。** 一个专为 DeepSeek Harness（DSH）打造的 SketchUp 2026 插件：
21 个 `su_*` 工具 + 2 个技能，从 DSH 对话直接建模、检查、修 UV、出图、保存 `.skp`，
或把 DXF / 平面图交给 32 条图纸脚本变成可交付模型。

## 本版（1.53.0）做了什么

这是一个**发布质量**版本，运行时行为与 1.52.0 一致，除了下列可移植性修复：

- **开源发布审计与整理**：清除本机专用路径与私有脚本，新增
  `PROVENANCE.md`、`SECURITY.md`、`CONTRIBUTING.md`、`docs/REGRESSION.md`、
  `requirements.txt` 与 GitHub Actions（离线 Node + pipeline 测试、语法检查、打包）；
- **安装路径探测可移植**：移除源码里写死的个人 SketchUp 目录；用 `SU_ROOT`
  环境变量或插件配置 `sketchupExecutable` / `templatePath` 指定即可；
- **测试目录改为 `tests/`**，新增 `tests/release-meta.mjs`（版本/语言/详情图/包清单/禁本机路径检查）；
- **示例素材清理**：所有权/再分发权无法确认的历史样例（私有舞台 DXF、贴图、测试图纸、相关 JSON 与截图）
  已从公开源码和 ZIP/RBZ 中移除，原始文件完整保留在维护者本地归档。新样例
  `facade_sample.json`、`sample_plan.dxf`、`sample-led.png` 由 `scripts/make-synthetic-examples.py`
  合成生成（不含真实项目/客户/个人信息），测试与文档已同步适配；
- **桥路径围栏补全**：Ruby 扩展的 `shot`（截图）与 `import` 动作也增加工作区检查（与 `save`/`export` 一致），
  宿主侧原有的真实路径校验保持有效；
- **清理**：生成缓存、旧开发截图、旧手工 profile 安装脚本移出仓库（留存在维护者本地归档）；`CHANGELOG.md` 重写为公开版本；
- **管道测试去私有路径**：可选样例图由 `SU_TEST_DXF_*` 环境变量提供；无样例时相关子项显式 SKIP。

## 插件能力速览

- **21 个工具**：会话（`su_status` `su_ensure` `su_install_extension` `su_stop`）、
  执行（`su_run` `su_eval`）、文件（`su_save` `su_import` `su_export`）、
  看图（`su_capture` `su_views` `su_focus`）、检查（`su_entities` `su_measure`
  `su_history` `su_undo` `su_redo`）、图纸（`su_preflight` `su_pipeline`）、
  表现（`su_camera` `su_texture`）；
- **2 个技能**：`sketchup-modeling`、`sketchup-drawings`；
- **本机桥** `127.0.0.1:47321`（随机令牌鉴权、1 MiB 请求上限、工作区真实路径围栏）；
  插件自身无遥测、不主动联网。`su_run`/`su_eval` 可执行任意 Ruby，路径围栏**不是**代码沙箱（见 `SECURITY.md`）
- **DSH 0.3 适配** + 输出 JSON 净化、端口诊断、四视图、撤销别名、贴图 `preview` 等（见 `CHANGELOG.md`）。

## 兼容性

| 组件 | 要求 |
|---|---|
| DeepSeek Harness | `@deepseek-ai/dsh-tools` `^0.1.0-rc.6 \|\| ^0.2.0-rc.2 \|\| ^0.2.1-alpha.1 \|\| ^0.3.0-rc.1`；`@deepseek-ai/schemastery` `^3.18.1 \|\| ^3.18.5-alpha.1`；`engines.dsh` 与 Node.js `>=22.12.0` 同 `package.json`。**真机实测仅 DSH 0.3.0-rc.1** |
| SketchUp | Windows 11 + 2026（26.2.243 / Ruby 3.2.2 实测）；Windows 10、SketchUp 2024/2025 未验证 |
| Python（可选，图纸管道/网格体检） | 3.12（DSH 运行时或 `requirements.txt` 自建 `.venv`） |

其他 SketchUp 版本未在本版验证（见 `docs/REGRESSION.md` 的测试矩阵）。

## 安装

1. 下载 `dsh-sketchup-studio-1.53.0.zip` 并解压；
2. DSH → **Plugins → Add plugin** → 选择解压出的 `dsh-sketchup-studio-1.53.0` 文件夹
   （或 `plugin_manager install_bundle` 指向该目录）；
3. 新开一个会话 → `su_status` → `su_install_extension` → `su_ensure`。

SketchUp 端也可以直接用 `dsh-sketchup-studio-1.53.0.rbz` 通过 Extension Manager 安装，但通常不需要。

## 下载资产

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `dsh-sketchup-studio-1.53.0.zip`（DSH 插件包） | `521929` B | `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650` |
| `dsh-sketchup-studio-1.53.0.rbz`（SketchUp 扩展） | `48137` B | `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4` |

## 验证方式（真实执行范围）

- 离线 Node 套件（fake bridge / DSH stubs）：`unit`、`protocol`、`tools`、`schema`、`release-meta`；
- 离线 Python 管道套件（23 项脚本，不触碰实时模型；需要 SketchUp 或可选私有样例的子项显式跳过）；
- 真机（Windows 11 + SketchUp 26.2.243 + DSH 0.3.0-rc.1）：扩展安装、`su_stop` → `su_ensure` 重启、桥 ping、`tests/live-tools.mjs`
  （camera / texture / capture / preview / audit）以及 `scripts/post-upgrade-check.ps1`；
- 未在 GitHub Actions 上执行真机测试（托管运行器没有 SketchUp）；CI 只跑离线与静态检查。
- 完整清单、跳过项与未验证项见 `docs/REGRESSION.md`。

## 已知边界

- 仅 Windows + SketchUp 2026；
- `pipeline/` 脚本实现沿用早期基线（版本随包 1.53.0）；32 个入口可用，DXF 直读与三角面审计已实测；
- `su_texture` 的 `apply` 按面归一化到 0..1，没有单独的 `fit` 开关或 tile 参数；
- `su_views` 仅 front / top / side / iso，空模型会报错；
- ODA File Converter 不随包分发（转 DWG 需自行放到 `vendor\oda\app\`）；D5 Lite 为可选外部 CLI；
- `.venv` / `vendor` 不在仓库中；可选 Python 依赖见 `requirements.txt`。

## 发布后记录（Post-release record，2026-12-25）

本节为本地文件在发布后追加的记录；GitHub 上已发布的 Release 正文对应 `v1.53.0` Tag 当时的版本。

- 仓库已公开：https://github.com/WuTong0103/dsh-sketchup-studio
- v1.53.0 已正式发布：https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0
  - Tag `v1.53.0` → `bf8362145284b7d81a76f15f4ace1c7b31fcb7e8`
  - 发布时 `main` 也是 `bf8362145284b7d81a76f15f4ace1c7b31fcb7e8`（公开历史共 3 个提交：根提交 + 2 个 CI 修复）
- GitHub Actions 实际运行并通过：
  - main：https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798597671
  - Tag v1.53.0：https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798806647
- 两个附件已从公开 Release 下载并核对：
  - `dsh-sketchup-studio-1.53.0.zip`：133 项，521,929 字节，
    SHA-256 `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650`
  - `dsh-sketchup-studio-1.53.0.rbz`：7 项，48,137 字节，
    SHA-256 `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4`
- 本发布说明的“验证方式”反映 v1.53.0 发布时的本地真机范围；CI 仍不运行 SketchUp 真机测试。
  发布后维护（`v1.53.0` 之后的 `main` 提交）：工作区路径安全加固、**preview 回滚修复**——旧 preview 在无改动时仍调用
  `Sketchup.undo`，会误撤销上一个操作（例如 DAE 导入），进而可能触发 SketchUp 2026 原生崩溃；现在 preview 用
  `abort_operation` 原地回滚，不再触碰旧撤销记录——以及 README/SECURITY/REGRESSION 更新。这些提交
  **不修改已发布的 Tag / Release，也不替换已发布附件**。仍未完成的真机项见 `docs/REGRESSION.md`。

资源来源与许可：见 `PROVENANCE.md`（历史私有样例已下架，仅保留在维护者本地归档）。安全问题：见 `SECURITY.md`。
贡献指南：`CONTRIBUTING.md`。许可：MIT © dsh-sketchup-studio contributors。




