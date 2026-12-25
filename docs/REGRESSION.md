# Regression checklist — dsh-sketchup-studio 1.53.0

This checklist records **what was actually executed** during the 2026-12-25 pre-release audit and
what was skipped / not tested. Statuses:

- **PASS** — executed and assertions/inspections passed.
- **SKIP** — condition missing (no SketchUp session, no optional sample/dependency); not counted as passing coverage.
- **NOT TESTED** — not executed in this audit.
- **FAIL** — executed and failed (none in this audit).

Test classes:

- **real** — runs against real code/data (offline tools, real SketchUp bridge);
- **simulated** — fake bridge / DSH test stubs (does not start SketchUp or DSH);
- **static** — syntax, schema, file/path/metadata checks (no functional execution);
- **manual** — must be done by a human in SketchUp / DSH UI.

## 1. Environment matrix

| Environment | Version | Status |
|---|---|---|
| Windows 11 专业工作站版 | build 10.0.26300 | verified |
| SketchUp 2026 | 26.2.243, Ruby 3.2.2 | verified on this machine |
| DeepSeek Harness Desktop | 0.3.0-rc.1 | verified (plugin loaded, 21 tools, 2 skills) |
| Node.js | 24.21.0 | verified (offline suites) |
| Python | 3.12 (DSH runtime) + plugin `.venv` | verified (pipeline suites, live tools) |
| SketchUp 2024 / 2025 | — | **NOT TESTED** (code targets SketchUp 2026 APIs) |
| Windows 10 | — | **NOT TESTED** |
| Linux / macOS | — | not supported (Windows host detection / PowerShell scripts) |

## 2. Automated tests

### 2.1 Offline Node suites — `node tests/run.mjs`

Result: **5/5 suites PASS**, exit 0.

| Suite | Covers | Class | Result |
|---|---|---|---|
| `unit` | module shape, 21 tools registered, 2 skills registered, path guard, config/token persistence, extension state, output sanitising | simulated + static | PASS |
| `protocol` | token header, error codes, `cmd` envelope, legacy `action` rejection, timeout classification | simulated (local socket) | PASS |
| `tools` | save/export/capture path guards, entity ops, camera/texture args, pipeline call with synthetic `sample_plan.dxf` | simulated fake bridge | PASS |
| `schema` | parameter/output schema compatibility with DSH value-schema DSL (21 tools) | simulated | PASS |
| `release-meta` | version consistency, locale parity, DETAIL single-image docs, package file list, removed-sample absence, no machine-specific paths | static | PASS |

### 2.2 Python pipeline suites — `pipeline/tests/verify_*.py` (23 scripts)

All 23 scripts were executed with the plugin `.venv` Python (no `--touching-model`, so no live model is modified).
All exited 0. Because several scripts contain **internal** live/sample sub-sections that self-skip, the table
separates real offline assertions from skipped sections.

| Script | What it checks | Executed in this audit | Result |
|---|---|---|---|
| `verify_dxf_import.py` | DXF semantic import with synthetic `sample_plan.dxf` | real (offline) | PASS |
| `verify_facade.py` | facade JSON validation with synthetic `facade_sample.json` | real (offline); live modelling SKIP | PASS (offline) |
| `verify_facade_sample.py` | synthetic facade bbox/validation | real (offline); live modelling SKIP | PASS (offline) |
| `verify_texture_section.py` | texture + section validation with synthetic `facade_sample.json` / `sample-led.png` | real (offline); live modelling SKIP | PASS (offline) |
| `verify_views.py` | review view specs from synthetic facade sample | real (offline); live modelling SKIP | PASS (offline) |
| `verify_openings.py` | opening checks | real (offline); live modelling SKIP | PASS (offline) |
| `verify_dxf_universal.py` | DXF classifier (inline synthetic DXF cases) | real (offline); external samples SKIP (PASS=7) | PASS |
| `verify_dxf_ortho.py` | ortho view grouping | optional DXF samples absent | **SKIP** (PASS=0, all sections skipped) |
| `verify_ortho_builder.py` | ortho → facade candidate | optional DXF sample absent | **SKIP** (PASS=0) |
| `verify_stage_dxf.py` | block expansion (always) + optional three-view extraction | block expansion real; extraction SKIP (no `SU_TEST_DXF_STAGE`) | PASS (block); extraction SKIP |
| `verify_preflight.py` | project-brief gate | real (offline) | PASS (PASS=15) |
| `verify_mesh_check.py` | mesh checks | real (offline, trimesh) | PASS (PASS=6) |
| `verify_mesh_collision.py` | triangle collision | real (offline, python-fcl) | PASS (PASS=5) |
| `verify_audit.py` | audit v1 schema | real (offline) | PASS (PASS=5) |
| `verify_audit_deep.py` | audit v2 schema | real (offline) | PASS (PASS=9) |
| `verify_bridge_auth.py` | Python client sends shared token | real (local socket) | PASS |
| `verify_asset_brief.py` | asset brief validation | real (offline) | PASS (PASS=40) |
| `verify_asset_import.py` | asset import planning | real (offline) | PASS (PASS=8) |
| `verify_oda_convert.py` | ODA wrapper degradation | real (offline) | PASS (PASS=5) |
| `verify_d5_lite.py` | D5 Lite wrapper | D5 Lite CLI not installed | **SKIP** |
| `verify_parts.py` | `su_parts` component library | requires live model; script skips without model workflow | **SKIP** |
| `verify_grouping.py` | grouping/union rules | requires live model; script skips | **SKIP** |
| `verify_su_kit.py` | `su_kit` helpers | requires live model; script skips | **SKIP** |

Summary: **17 scripts ran real offline assertions (PASS)**, **6 scripts were SKIP** (their prerequisites were absent:
live-only tests, D5 Lite, optional private DXF samples). No FAIL. The live/`--touching-model` sections of the
facade/opening/texture/view/mesh/audit scripts and the real SketchUp builders were **not** run by this audit.

### 2.3 Ruby syntax + extension load

| Check | How | Result |
|---|---|---|
| Ruby syntax | `RubyVM::InstructionSequence.compile_file` inside SketchUp for all 12 repository `.rb` files | **PASS** — 0 errors |
| Loader + extension registration | `Sketchup.extensions` includes `DSH SketchUp Studio`; `DSH::SuStudio::VERSION == 1.53.0`; bridge timer active | **PASS** |
| Bridge ping / version | `su_status` / 23 actions advertised; package/extension 1.53.0 | **PASS** |
| Live tools | `tests/live-tools.mjs`: camera restore, texture list, capture PNG, preview, exact audit | **PASS** |
| Workspace guard (new) | Python `SC.call("shot"/"import", …)` with paths outside the session workspace → `[outside_workspace]`; inside path capture OK (16,470 B) | **PASS** |
| Start / stop / restart | `su_stop` then `su_ensure` → new SketchUp pid, bridge ping true, extension 1.53.0 | **PASS** |
| Post-upgrade self-check | `pwsh scripts/post-upgrade-check.ps1` | **PASS** (version / token / offline / live) |
| Packaging | `python scripts/build-artifacts.py` + ZIP/RBZ content inspection | **PASS** |

### 2.4 PowerShell / workflow static checks

| Check | Result |
|---|---|
| Parser check of `scripts/*.ps1` (PowerShell parser, no execution) | **PASS** |
| `scripts/check.ps1` syntax + execution (`-Python .venv`) | **PASS** (Node + 10 pipeline scripts) |
| `.github/workflows/ci.yml` static structure review | **NOT TESTED on GitHub Actions** (no repo/push yet) |

### 2.5 DSH tools / skills

| Check | Result |
|---|---|
| Tool registry exposes 21 `su_*` tools | **PASS** (via DSH tool registry listing) |
| `sketchup-modeling` skill loads | **PASS** (loaded through DSH skill loader) |
| `sketchup-drawings` skill loads | **PASS** (loaded through DSH skill loader) |

## 3. Manual checklist (not automated; status in this audit)

| Item | Status |
|---|---|
| SketchUp main menu **Extensions → DSH SketchUp Studio** appears and each item works (Status / Open log / Restart server / Reload ops) | **NOT TESTED** manually (code path inspected; extension registered) |
| HtmlDialog “Status / 状态” renders and log button opens folder | **NOT TESTED** manually |
| DSH plugin-card / detail page rendered in UI (zh + en) | **NOT TESTED** visually (locale JSON/SVG validated; plugin loaded) |
| Uninstall from DSH Plugins + delete extension files + reinstall | **NOT TESTED** in this audit (install/upgrade path tested; docs describe steps) |
| `su_ensure` with `fresh` on a scratch model, `su_entities erase all` confirmation | **NOT TESTED** in this audit (destructive flows) |
| `scripts/check.ps1 -Live` / `tests/live.mjs` (starts/stops SketchUp via script) | **NOT TESTED** in this audit |
| Pipeline live sections `--touching-model` (clear current model, build facade/stage) | **NOT TESTED** in this audit |
| SketchUp 2024 / 2025, Windows 10 | **NOT TESTED** |
| GitHub Actions workflow execution on GitHub | **NOT TESTED** (repo not created/pushed) |
| GitHub Release creation / install from release assets on a clean machine | **NOT TESTED** |

## 4. Sample asset provenance handling (this audit)

| Original asset | Action | Where it went |
|---|---|---|
| Legacy DXF sample drawings (2 files) | excluded — ownership unconfirmed; one DXF header carried local author metadata | local archive only |
| Legacy texture and test-plan PNG images (2 files) | excluded — ownership unconfirmed | local archive only |
| Legacy stage-design JSON plans (4 files) | excluded — private stage design, derived from the legacy drawings | local archive only |
| New: `pipeline/examples/facade_sample.json`, `drawings/sample_plan.dxf`, `textures/sample-led.png` | generated synthetic replacements (`scripts/make-synthetic-examples.py`), no real project data | shipped in repo & package |

The originals remain intact in the maintainer's local archive (`待核实素材/` and `旧截图/`, outside the repository);
they are not in the repository, ZIP or RBZ.

## 5. Quick command reference

```powershell
node tests/run.mjs
pwsh scripts/check.ps1 -Python .\.venv\Scripts\python.exe
node --import ./tests/stubs/register.mjs tests/live-tools.mjs   # needs SketchUp + extension
pwsh scripts/post-upgrade-check.ps1
python scripts/make-synthetic-examples.py
python scripts/build-artifacts.py
```
