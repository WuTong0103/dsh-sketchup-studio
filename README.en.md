# dsh-sketchup-studio · SketchUp Studio

> A **DeepSeek Harness (DSH)** plugin for SketchUp 2026 on Windows.
> Model, fix materials and UVs, render viewports and save `.skp` files straight from a DSH conversation —
> or turn DXF files and plan images into a deliverable model.

![A DSH conversation driving a SketchUp stage model over a local bridge](docs/preview.svg)

**Version 1.53.0** ([v1.53.0 Release](https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0)) · MIT

- **Platform**: tested on Windows 11 + SketchUp 2026 (26.2.243 / Ruby 3.2.2); **SketchUp 2024/2025 and Windows 10 are NOT yet verified**.
- **DSH compatibility** (identical to `package.json` `engines.dsh` / `peerDependencies`):
  `@deepseek-ai/dsh-tools` `^0.1.0-rc.6 || ^0.2.0-rc.2 || ^0.2.1-alpha.1 || ^0.3.0-rc.1`;
  `@deepseek-ai/schemastery` `^3.18.1 || ^3.18.5-alpha.1`; Node.js `>=22.12.0`.
  **The DSH version verified on real hardware is 0.3.0-rc.1** (other versions in the range were not tested individually).

## What it is

One DSH plugin plus one SketchUp extension:

- **21 `su_*` tools** that DSH calls natively — no terminal commands for the model to assemble;
- **2 skills** — `sketchup-modeling` (how to model, inspect and capture) and `sketchup-drawings` (drawing → model workflow);
- **32 drawing-pipeline scripts** — DXF direct read, plan-image extraction, plan JSON, code standards, geometry self-check, triangle-level audits;
- **A local bridge** — the Node host talks JSON-lines to the Ruby extension on `127.0.0.1:47321`, with a random token on every request;
- **Local processing, no telemetry** — models, drawings, textures and deliverables stay on your machine; the plugin itself collects no telemetry and makes no outbound network requests. External tools you choose to run (DSH, ODA File Converter, D5 Lite, `pip`, …) have their own network behaviour; see [SECURITY.md](SECURITY.md).

## Install

### 1. Requirements

- **DeepSeek Harness Desktop**: satisfies the compatibility range above; real-hardware testing was done on 0.3.0-rc.1 only
- **SketchUp 2026** on Windows (Windows 11 tested; SketchUp 2024/2025 and Windows 10 are NOT yet verified)
- Download `dsh-sketchup-studio-1.53.0.zip` from the GitHub Releases page

### 2. Add to DSH

Unzip, then either:

- **UI**: DSH → **Plugins → Add plugin** → pick the unpacked `dsh-sketchup-studio-1.53.0` folder;
- **Tool**: `plugin_manager install_bundle` with the absolute folder path as `target`.

Open a fresh session afterwards: all 21 `su_*` tools and both skills should be listed.

> You can also install `dsh-sketchup-studio-1.53.0.rbz` through SketchUp's
> *Extensions → Extension Manager* if you prefer managing the SketchUp side by hand.
> Normally you do not need to: the first `su_ensure` / `su_install_extension` on the DSH side installs it for you.

### 3. Connect

From a DSH conversation:

```
su_status              # bridge reachable? extension version? pipeline Python resolved?
su_install_extension   # write the SketchUp extension + shared config (restart SketchUp after changes)
su_ensure              # reuse a running bridge, or launch SketchUp with the template and wait for it
```

Once `su_status` returns `available: true`, you are ready to go.

### SketchUp-side UI and uninstall

- **Menu**: **Extensions → DSH SketchUp Studio** with *Status / 状态* (an HtmlDialog showing version, port, model and log path),
  *Open log folder / 打开日志*, *Restart server / 重启服务*, and *Reload ops / 热重载命令层*.
  The plugin adds **no toolbar buttons and no separate panel** — modelling is driven entirely by the DSH `su_*` tools.
- **Language**: the DSH plugin card follows the DSH UI language through `locale/zh.json` / `locale/en.json`; SketchUp menu
  labels are fixed bilingual strings (a SketchUp Ruby extension cannot switch them with the DSH locale).
- **Uninstall**: disable or remove `dsh-sketchup-studio` on the DSH Plugins page, delete
  `%APPDATA%\SketchUp\SketchUp 2026\SketchUp\Plugins\dsh_su_studio.rb` and the `dsh_su_studio\` folder beside it, then restart SketchUp.
  User data (`config.json`, `logs\`, `backups\`, `cameras.json` under `%LOCALAPPDATA%\dsh-su-studio\`) is not removed automatically.

## Quick start

```
su_status                                    # health check
su_run    { script: "SU/产出/…/build.rb" }   # run a Ruby modelling script (su_kit / su_parts, millimetres)
su_views  { views: ["front","top","iso"] }   # three views in one call, camera restored
su_save   { path: "SU/产出/…/model.skp" }    # save the .skp
```

Working rhythm: `su_status` → `su_run` → `su_views` + `read_image` → `su_save`.
Use `su_undo` / `su_history` to roll back, and `su_run preview: true` to dry-run a script first.

## Release status

- Public repository: https://github.com/WuTong0103/dsh-sketchup-studio
- v1.53.0 is published: https://github.com/WuTong0103/dsh-sketchup-studio/releases/tag/v1.53.0
  (Tag `v1.53.0`; `main` at release time = `bf8362145284b7d81a76f15f4ace1c7b31fcb7e8`)
- CI actually ran and passed: [main](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798597671),
  [Tag v1.53.0](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798806647) (offline Node / Python / Ruby syntax / PowerShell syntax / ZIP·RBZ build)
- Release assets were downloaded and verified: ZIP `0AC0C8D8484D46502083DF14F7ABFA648FBF43BCD70AB4F190632A9D560C8650` (133 entries, 521,929 B);
  RBZ `B4BB06C42C562455F30FD520B6419384224883FA8EDBB9A966B754BE20CE02C4` (7 entries, 48,137 B)
- Post-release maintenance (`main` commits **after** `v1.53.0`, **not included in the published assets**): workspace path-guard hardening;
  **preview rollback fix** (the old preview called `Sketchup.undo` even when nothing changed, so it undid the *previous* operation — e.g. a DAE import —
  which could trigger a native SketchUp 2026 crash; preview now rolls back in place with `abort_operation` and leaves the undo stack alone);
  documentation and test updates. These commits do **not** modify the published Tag / Release or replace its assets; unverified real-hardware items are listed in [docs/REGRESSION.md](docs/REGRESSION.md).

## Tools (21)

| Group | Tools | Purpose |
|---|---|---|
| Session | `su_status` `su_ensure` `su_install_extension` `su_stop` | bridge / model / extension / pipeline health; install, launch, stop |
| Execute | `su_run` `su_eval` | run Ruby scripts or snippets inside SketchUp (one undo group; `preview` available) |
| Files | `su_save` `su_import` `su_export` | save `.skp`; import models/components; export `.dae/.obj/.stl/.dxf` … |
| Views | `su_capture` `su_views` `su_focus` | viewport PNG, four standard views, focus on entities |
| Inspect | `su_entities` `su_measure` `su_history` `su_undo` `su_redo` | list / select / erase entities, measure in mm, undo stack and rollback |
| Drawings | `su_preflight` `su_pipeline` | pre-modelling gate; run the 32 drawing scripts |
| Materials & camera | `su_camera` `su_texture` | mm camera (get/set/save/restore/front); UV re-projection (with `preview`) |

Hard rules when writing Ruby (also in the skill):

- cameras go through `su_camera`; UVs go through `su_texture` — do not hand-write `Sketchup::Camera`, `get_UVHelper` or `position_material`;
- after `pushpull` / `union` / `erase`, old Group references go stale — look the group up again by name;
- `$dsh_result` takes strings, numbers, arrays and hashes only;
- review with `su_views` (four views in one call) instead of one screenshot at a time.

## Skills

| Skill | When | Contents |
|---|---|---|
| `sketchup-modeling` | modelling, editing, measuring, rendering, continuing a SU project | tool table, `su_kit` / `su_parts` usage, millimetre conventions, red lines, error handling |
| `sketchup-drawings` | floor plan, DXF/DWG or screenshot supplied; build from a drawing | DXF classification → plan JSON → build → code standards → geometry self-check → review shots |

## Configuration

`config` in `cordis.patch.yml` (or the DSH settings page):

| Key | Default | Meaning |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `47321` | local bridge address |
| `sketchupExecutable` | auto | path to `SketchUp.exe` |
| `templatePath` | auto | `.skp` template used for launch |
| `pluginsDirectory` | auto | SketchUp Plugins directory |
| `timeoutMs` / `launchTimeoutMs` | 180000 / 240000 | bridge command / launch wait limit (ms) |
| `pipelineTimeoutMs` | 600000 | per pipeline-script timeout |
| `maxOutputChars` | 20000 | tool output truncation |
| `restrictToWorkspace` | `true` | only read/write inside the DSH workspace (real-path checked) |
| `autoInstallExtension` | `true` | install/update the extension before launching |
| `displayUnit` | `2` | document unit after connect: 2 = mm, 4 = m |
| `backupKeep` / `backupMaxMb` | 40 / 1024 | model-backup count / size cap for `su_run` |
| `pythonExecutable` | empty (auto) | pipeline Python; empty = config → env → DSH runtime → plugin `.venv` → system Python |

Environment overrides: `SU_ROOT` (semicolon-separated extra SketchUp install roots), `SU_EXE`, `SU_TEMPLATE`.

## Workspace conventions

- SketchUp task output goes to `SU\产出\YYYYMMDD_主题\`; long-running projects live in `SU\产出\<project>\`;
- the `SU\` root holds only `_模板\`, `产出\` and `README.md` — no `work\`, `deliverables\` or loose scripts;
- temporary files go to `临时\`; in-progress files of a task stay in its `06_Work\`.

## Security and privacy

- the bridge binds to `127.0.0.1` only and requires a 64-hex token in `%LOCALAPPDATA%\dsh-su-studio\config.json`;
- request cap 1 MiB, at most 16 clients, 30 s idle timeout;
- **path guard on file-tool arguments (defence in depth, NOT a code sandbox)**: `su_save` / `su_capture` / `su_import` /
  `su_export` and the script path of `su_run` are confined to the DSH session workspace; the Ruby bridge independently
  checks `save` / `capture(shot)` / `import` / `export` / `open` / `run`. Existing targets use real-path resolution;
  new targets resolve the nearest existing ancestor. Symlinks / Windows directory junctions escaping the workspace,
  dangling links and resolution errors are denied. Host `su_*` tools do **not** expose `allow_outside`; only a direct
  bridge client passing a real boolean `allow_outside: true` opts out (strings/numbers do not);
- **not a code sandbox**: `su_run`, `su_eval`, `su_pipeline` and the bundled Ruby/Python pipeline scripts run with your
  user rights and can read/write anywhere, use the network or run system commands. The path guard only prevents
  file-tool argument mistakes; it cannot confine the code you choose to run;
- `su_run` backs up the current model to `%LOCALAPPDATA%\dsh-su-studio\backups\` by default (`backupKeep` / `backupMaxMb`);
- **no telemetry / no plugin-initiated network access**: the plugin uploads no models, files or usage data and the local
  bridge is loopback TCP only. External tools you invoke (ODA/D5/`pip`, …) and DSH itself are outside that promise.
  Disabling the plugin unregisters its tools and skills and leaves SketchUp untouched. See [SECURITY.md](SECURITY.md).

## Known limits

- `pipeline/` scripts follow an earlier baseline and ship under the package version (1.53.0); all 32 entries work, DXF direct-read and triangle audits are tested;
- `su_texture apply` normalises each face to 0..1; there is no separate `fit` switch and no tiling parameter;
- `su_views` covers front / top / side / iso only, and fails on an empty model;
- target platform is **Windows + SketchUp 2026** (only Windows 11 + SketchUp 26.2.243 / Ruby 3.2.2 tested);
  **SketchUp 2024, SketchUp 2025 and Windows 10 are NOT yet verified**; `.skp` files with external textures may need relinking after a move;
- ODA File Converter is not bundled — drop `ODAFileConverter.exe` into `vendor\oda\app\` to convert DWG (confirm its licence yourself);
- `.venv` and `vendor` are not in the repository: the pipeline prefers DSH's runtime Python (numpy / Pillow); optional dependencies are listed in `requirements.txt` (trimesh / python-fcl for mesh audits) and `scripts/make-venv.ps1` can create a local `.venv`.

## Contributing and governance

- Contribution workflow and coding rules: [CONTRIBUTING.md](CONTRIBUTING.md)
- Security policy and vulnerability reporting: [SECURITY.md](SECURITY.md)
- Third-party components, asset provenance and licences: [PROVENANCE.md](PROVENANCE.md)
- Regression checklist (real / simulated / static / manual tests): [docs/REGRESSION.md](docs/REGRESSION.md)

## Development

```powershell
node tests/run.mjs                                        # five offline suites: unit / protocol / tools / schema / release-meta
node --import ./tests/stubs/register.mjs tests/live-tools.mjs      # live: camera / texture / capture / preview / audit
node --import ./tests/stubs/register.mjs tests/live-path-guard.mjs # live: workspace guard (raw bridge + host tools)
node --import ./tests/stubs/register.mjs tests/live-dae-regression.mjs # live: DAE import + preview/undo/redo/save/reopen/audit
# optionally add SU_DAE_TEST_REAL_SKP=<path-to-a-copy.skp> to also exercise a real project model (only the copy is opened)
node tests/live.mjs                                     # self-contained live workflow: build / preview / undo-redo / parts / capture
pwsh scripts/post-upgrade-check.ps1                      # versions / token / offline / live
.venv\Scripts\python.exe scripts/build-artifacts.py      # build dist\*.zip and dist\*.rbz
```

- Sample fixtures are synthetic: `python scripts/make-synthetic-examples.py` regenerates `pipeline/examples/facade_sample.json`, `sample_plan.dxf` and `sample-led.png`.

Layout:

```
index.js                 DSH host entry (21 tools, skill registration)
lib/su-bridge.js         bridge client (token, retry, commands)
lib/sketchup-extension.js extension deployment and config
sketchup/dsh_su_studio/  SketchUp Ruby extension (server / ops / su_kit / su_parts)
skills/                  two DSH skills
pipeline/                32 drawing → model scripts
tests/                   five offline suites + live tests (live-tools / live-path-guard, …)
docs/                    detail illustration and screenshots
locale/                  DSH plugin-card copy (zh / en)
```

## Versioning and licence

- the version lives in `package.json`, `sketchup/dsh_su_studio/VERSION`, `pipeline/version.json` and `CHANGELOG.md`; `su_status.provenance` reports the same at runtime;
- see [CHANGELOG.md](CHANGELOG.md) for history;
- [MIT](LICENSE) © dsh-sketchup-studio contributors




