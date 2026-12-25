# dsh-sketchup-studio · SketchUp 工作室

> 专为 **DeepSeek Harness (DSH)** 打造的 SketchUp 2026 插件（Windows）。
> 在 DSH 对话里直接建模、改材质、修 UV、出图、存 `.skp`，把 DXF 或平面图变成可交付模型。

![DSH 对话经本机桥驱动 SketchUp 舞台模型](docs/preview.svg)

**当前版本：1.53.0**（[v1.53.0 Release](https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0)） · MIT

- **平台**：Windows 11 + SketchUp 2026（26.2.243 / Ruby 3.2.2）已实测；SketchUp 2024/2025、Windows 10 **尚未验证**。
- **DSH 兼容范围**（与 `package.json` 的 `engines.dsh` / `peerDependencies` 一致）：
  `@deepseek-ai/dsh-tools` `^0.1.0-rc.6 || ^0.2.0-rc.2 || ^0.2.1-alpha.1 || ^0.3.0-rc.1`；
  `@deepseek-ai/schemastery` `^3.18.1 || ^3.18.5-alpha.1`；Node.js `>=22.12.0`。
  **真机实测版本：DSH 0.3.0-rc.1**（其余兼容范围未逐版本实测）。

## 它是什么

一个 DSH 插件 + 一个 SketchUp 扩展：

- **21 个 `su_*` 工具** —— DSH 里直接调用，不用开终端、不用让模型拼脚本命令；
- **2 个技能** —— `sketchup-modeling`（建模/检查/出图的办法）与 `sketchup-drawings`（图纸→模型全流程）；
- **32 条图纸脚本** —— DXF 直读、平面图提取、plan JSON、规范库、几何自检、三角面级审计；
- **本机桥** —— Node 宿主 ↔ SketchUp 扩展走 `127.0.0.1:47321` JSON-lines，每次请求带随机令牌；
- **本机处理、无遥测** —— 模型、图纸、贴图、交付物都只在你的电脑上；插件本身不收集遥测、不主动发起外部网络访问。你主动运行的 DSH、ODA File Converter、D5 Lite、`pip` 等外部工具各有自己的网络行为，见 [SECURITY.md](SECURITY.md)。

## 安装

### 1. 准备

- **DeepSeek Harness Desktop**：满足上面的兼容范围；真机只在 0.3.0-rc.1 上验证过
- **SketchUp 2026**（Windows 11 已实测；SketchUp 2024/2025、Windows 10 尚未验证）
- 从 GitHub Releases 页面下载 `dsh-sketchup-studio-1.53.0.zip`

### 2. 装进 DSH

解压 zip 后，任选一种：

- **界面**：DSH → **Plugins → Add plugin** → 选择解压出来的 `dsh-sketchup-studio-1.53.0` 文件夹；
- **工具**：`plugin_manager install_bundle`，`target` 填该文件夹的绝对路径。

装好后新开一个会话，应能看到 21 个 `su_*` 工具和 `sketchup-modeling` / `sketchup-drawings` 两个技能。

> 更想手动装 SketchUp 端？到 Releases 下载 `.rbz`，SketchUp → *Extensions → Extension Manager → Install Extension* 选择它即可；
> 正常情况不需要 —— DSH 侧第一次 `su_ensure` / `su_install_extension` 会自动把扩展装进去。

### 3. 首次连接

在 DSH 对话里：

```
su_status        # 桥在不在？扩展版本？pipeline 的 Python 找没找到？
su_install_extension   # 写入 SketchUp 扩展和共享配置（有变化时需重启 SketchUp）
su_ensure        # 没有可用的 SketchUp 就按模板启动并等桥就绪
```

`su_status` 返回 `available: true` 就可以开始了。

### SketchUp 端界面与卸载

- **菜单**：**Extensions → DSH SketchUp Studio**，含 *Status / 状态*（HtmlDialog：版本、端口、模型、日志路径）、
  *Open log folder / 打开日志*、*Restart server / 重启服务*、*Reload ops / 热重载命令层*。
  插件**不添加工具栏按钮或独立面板**——建模操作全部由 DSH 侧的 `su_*` 工具发起。
- **语言**：DSH 插件卡片跟随 DSH 界面语言读取 `locale/zh.json` / `locale/en.json`；SketchUp 菜单项固定为中英双语标签
  （SketchUp Ruby 扩展无法随 DSH 语言动态切换菜单）。
- **卸载**：在 DSH 的 Plugins 页面禁用或移除 `dsh-sketchup-studio`，删除
  `%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins\dsh_su_studio.rb` 与同目录的 `dsh_su_studio\` 文件夹，然后重启 SketchUp。
  用户数据（`%LOCALAPPDATA%\dsh-su-studio\` 下的 `config.json`、`logs\`、`backups\`、`cameras.json`）不会自动删除，可手动清理。

## 一分钟上手

```
su_status                                 # 体检
su_run    { script: "SU/产出/…/build.rb" } # 跑 Ruby 建模脚本（su_kit / su_parts，单位为毫米）
su_views  { views: ["front","top","iso"] } # 一次出三视图，自动恢复原相机
su_save   { path: "SU/产出/…/model.skp" }  # 存 .skp
```

长任务遵循：`su_status` → `su_run` → `su_views` + `read_image` 看效果 → `su_save`；
要回退就用 `su_undo` / `su_history`，写脚本前可以用 `su_run preview: true` 干跑。

## 发布状态

- 仓库已公开：https://github.com/WuTong0103/dsh-sketchup-studio
- v1.53.0 已正式发布：https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0
  （Tag `v1.53.0`；发布时 `main` = `bf8362145284b7d81a76f15f4ace1c7b31fcb7e8`）
- CI 已实际运行并通过：[main](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798597671)、
  [Tag v1.53.0](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798806647)（离线的 Node / Python / Ruby 语法 / PowerShell 语法 / ZIP·RBZ 构建）
- 已下载 Release 附件核对：ZIP `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650`（133 项，521,929 B）；
  RBZ `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4`（7 项，48,137 B）
- 发布后维护（`v1.53.0` 之后的 `main` 提交，**不包含在已发布附件中**）：工作区路径安全加固；
  **preview 回滚修复**（旧实现即使没有改动也调用 `Sketchup.undo`，会误撤销上一个操作——例如 DAE 导入——进而可能触发
  SketchUp 2026 原生崩溃；现在 preview 用 operation 的 `abort_operation` 原地回滚，不再触碰旧撤销记录）；文档与测试更新。
  这些提交**不会修改已发布的 Tag / Release，也不替换已发布附件**；真机未验证项见 [docs/REGRESSION.md](docs/REGRESSION.md)。

## 工具一览（21 个）

| 分组 | 工具 | 做什么 |
|---|---|---|
| 会话 | `su_status` `su_ensure` `su_install_extension` `su_stop` | 桥/模型/扩展/流水线体检；安装扩展、启动或退出 SketchUp |
| 执行 | `su_run` `su_eval` | 跑 Ruby 脚本 / 片段，一次 undo 组；`preview` 可干跑 |
| 文件 | `su_save` `su_import` `su_export` | 保存 `.skp`、导入模型/组件、导出 `.dae/.obj/.stl/.dxf` 等 |
| 看图 | `su_capture` `su_views` `su_focus` | 当前视口截图、front/top/side/iso 四视图、按实体对焦 |
| 检查 | `su_entities` `su_measure` `su_history` `su_undo` `su_redo` | 实体列表/选中/删除、毫米量距、撤销栈与回退 |
| 图纸 | `su_preflight` `su_pipeline` | 建模前体检；运行 32 条图纸→模型脚本 |
| 表现 | `su_camera` `su_texture` | 毫米相机（get/set/save/restore/front）；UV 重投影（含 `preview` 干跑） |

写脚本时的硬规则（也在技能里）：

- 相机只用 `su_camera`，UV 只用 `su_texture`——不要手写 `Sketchup::Camera` / `get_UVHelper` / `position_material`；
- `pushpull` / `union` / `erase` 之后旧 Group 引用会失效，按名字重新取组；
- `$dsh_result` 只放字符串、数字、数组、Hash；
- 审图用 `su_views` 一次出四张，别一张张循环截。

## 两个技能

| 技能 | 何时用 | 内容 |
|---|---|---|
| `sketchup-modeling` | 建模、改模型、量尺寸、渲染、继续已有 SU 项目 | 工具表、`su_kit` / `su_parts` 用法、毫米约定、硬规则、错误处理 |
| `sketchup-drawings` | 给了平面图、DXF/DWG、截图，要从图纸建模 | DXF 分类 → plan JSON → 建模 → 规范检查 → 几何自检 → 审查截图 |

## 配置

`cordis.patch.yml` 的 `config`（或在 DSH 设置里改）：

| 键 | 默认 | 说明 |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `47321` | 本机桥地址 |
| `sketchupExecutable` | 自动探测 | `SketchUp.exe` 路径 |
| `templatePath` | 自动探测 | 启动用的 `.skp` 模板 |
| `pluginsDirectory` | 自动探测 | SketchUp 的 Plugins 目录 |
| `timeoutMs` / `launchTimeoutMs` | 180000 / 240000 | 单次桥命令 / 启动等待上限（毫秒） |
| `pipelineTimeoutMs` | 600000 | 单个 pipeline 脚本超时 |
| `maxOutputChars` | 20000 | 工具输出截断上限 |
| `restrictToWorkspace` | `true` | 只允许读写 DSH 工作区内的文件（校验真实路径） |
| `autoInstallExtension` | `true` | 启动前自动装/更新扩展 |
| `displayUnit` | `2` | 连接后文档单位：2 = 毫米，4 = 米 |
| `backupKeep` / `backupMaxMb` | 40 / 1024 | `su_run` 模型备份的份数与容量上限 |
| `pythonExecutable` | 空（自动） | pipeline 的 Python；空 = 依次找 config → 环境变量 → DSH 运行时 → 插件 `.venv` → 系统 Python |

环境变量：`SU_ROOT`（分号分隔的额外 SketchUp 安装根目录）、`SU_EXE`、`SU_TEMPLATE` 可覆盖自动探测。

## 工作区约定

- SketchUp 任务产物放 `SU\产出\YYYYMMDD_主题\`；长期项目放 `SU\产出\<项目>\`；
- **`SU\` 根目录只放** `_模板\`、`产出\`、`README.md`，不要 `work\`、`deliverables\`、散脚本；
- 临时文件放 `临时\`；任务内的中间稿放该任务的 `06_Work\`。

## 安全与隐私

- 桥只绑定 `127.0.0.1`，要求 64 位十六进制令牌（`%LOCALAPPDATA%\dsh-su-studio\config.json`）；
- 单请求 ≤ 1 MiB、最多 16 个连接、30 秒空闲断开；
- **文件工具的路径围栏（纵深防护，不是代码沙箱）**：`su_save` / `su_capture` / `su_import` / `su_export` /
  `su_run` 的脚本路径被限制在 DSH 会话工作区内；Ruby Bridge 的 `save` / `capture(shot)` / `import` / `export` /
  `open` / `run` 也独立检查。已存在目标用真实路径解析，不存在目标解析最近已存在父目录；符号链接 / Windows 目录联接
  越出工作区、悬挂链接、解析异常一律拒绝。宿主 `su_*` 工具**不暴露** `allow_outside`；只有直接桥客户端显式传入
  布尔 `allow_outside: true` 才放行（字符串/数字不算）；
- **不是代码沙箱**：`su_run`、`su_eval`、`su_pipeline` 以及 pipeline 内的 Ruby/Python 脚本以你的用户权限运行，
  可以读写工作区外任意文件、访问网络或执行系统命令。路径围栏只防止文件工具参数误用，不能限制你运行的代码；
- `su_run` 默认先备份当前模型到 `%LOCALAPPDATA%\dsh-su-studio\backups\`（受 `backupKeep` / `backupMaxMb` 限制）；
- **无遥测 / 不主动联网**：插件自身不上传模型、文件或使用数据；本地桥只走回环 TCP。你主动调用的工具（ODA/D5/`pip` 等）
  与 DSH 本身不属于这一承诺范围。停用插件后工具与技能不再注册，SketchUp 不受影响。详见 [SECURITY.md](SECURITY.md)。

## 已知边界

- `pipeline/` 的脚本实现沿用早期基线，版本号随包（1.53.0）；32 个入口均可用，DXF 直读与三角面审计已实测；
- `su_texture` 的 `apply` 按面归一化到 0..1，没有单独的 `fit` 开关，也没有平铺（tile）参数；
- `su_views` 仅 front / top / side / iso 四个视角，空模型会报错；
- 目标平台为 **Windows + SketchUp 2026**（仅 Windows 11 + SketchUp 26.2.243 / Ruby 3.2.2 实测）；
  **SketchUp 2024、SketchUp 2025、Windows 10 尚未验证**；`.skp` 引用外部贴图时移动目录后可能需要重新链接；
- ODA File Converter 需自行下载并放到 `vendor\oda\app\`，`su_pipeline` 才能转换 DWG；它不随包分发，使用前请自行确认许可；
- `.venv` 与 `vendor` 不进仓库：pipeline 优先用 DSH 运行时的 Python（numpy / Pillow），可选依赖见 `requirements.txt`（trimesh / python-fcl 用于网格体检），可用 `scripts/make-venv.ps1` 自建 `.venv`。

## 参与贡献与治理

- 贡献流程与编码约定：[CONTRIBUTING.md](CONTRIBUTING.md)
- 安全策略与漏洞报告：[SECURITY.md](SECURITY.md)
- 第三方组件、素材来源与许可证：[PROVENANCE.md](PROVENANCE.md)
- 回归测试清单（真实/模拟/静态/人工的区分）：[docs/REGRESSION.md](docs/REGRESSION.md)

## 开发与验证

```powershell
node tests/run.mjs                                        # 离线五套：unit / protocol / tools / schema / release-meta
node --import ./tests/stubs/register.mjs tests/live-tools.mjs      # 真机：camera / texture / capture / preview / audit
node --import ./tests/stubs/register.mjs tests/live-path-guard.mjs # 真机：工作区路径围栏（Bridge 直连 + 宿主工具）
node --import ./tests/stubs/register.mjs tests/live-dae-regression.mjs # 真机：DAE 导入 + preview/undo/redo/save/重新打开/audit
# 上一条可加 SU_DAE_TEST_REAL_SKP=<本地 .skp 副本路径> 额外跑真实项目模型（测试只打开副本，不改原模型）
node tests/live.mjs                                     # 自起停真机全套：建模 / 预览 / 撤销重做 / 零件库 / 出图
pwsh scripts/post-upgrade-check.ps1                      # 版本 / token / 离线 / 真机
.venv\Scripts\python.exe scripts/build-artifacts.py      # 打包 dist\*.zip、dist\*.rbz
```

- 示例素材均为合成数据：`python scripts/make-synthetic-examples.py` 可重新生成 `pipeline/examples/facade_sample.json`、`sample_plan.dxf`、`sample-led.png`。

目录说明：

```
index.js                 DSH 宿主入口（21 个工具、技能注册）
lib/su-bridge.js         桥客户端（token、重试、命令）
lib/sketchup-extension.js 扩展部署与配置写入
sketchup/dsh_su_studio/  SketchUp Ruby 扩展（server / ops / su_kit / su_parts）
skills/                  两个 DSH 技能
pipeline/                32 条图纸→模型脚本
tests/                   离线五套 + 真机测试（live-tools / live-path-guard 等）
docs/                    插件详情图与截图
locale/                  DSH 插件卡片文案（zh / en）
```

## 版本与许可

- 版本号统一在 `package.json`、`sketchup/dsh_su_studio/VERSION`、`pipeline/version.json`、`CHANGELOG.md`，`su_status.provenance` 在运行时报告同一版本；
- 变更记录见 [CHANGELOG.md](CHANGELOG.md)；
- [MIT](LICENSE) © dsh-sketchup-studio contributors




