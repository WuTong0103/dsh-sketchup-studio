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
| `.github/workflows/ci.yml` execution on GitHub Actions | **PASS** — [main run 51798597671](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798597671) success (push `bf83621`); [tag run 51798806647](https://github.com/WuTong0103/dsh-sketchup-studio/actions/runs/51798806647) success. Two earlier runs failed and were fixed: `51797799109` (invalid YAML quoting, fixed in `a61a7b3`), `51798423883` (Windows runner cp1252 output, fixed with `PYTHONUTF8`/`PYTHONIOENCODING` in `bf83621`). Runner has no SketchUp, so CI covers offline/static checks only |

### 2.5 DSH tools / skills

| Check | Result |
|---|---|
| Tool registry exposes 21 `su_*` tools | **PASS** (via DSH tool registry listing) |
| `sketchup-modeling` skill loads | **PASS** (loaded through DSH skill loader) |
| `sketchup-drawings` skill loads | **PASS** (loaded through DSH skill loader) |

### 2.6 Post-release maintenance audit — workspace path guard (second round)

**Scope**: host (`index.js`) and Ruby extension (`ops.rb` / `server.rb`) workspace checks; README/SECURITY/doc accuracy;
GitHub About/Topics. Version remains `1.53.0`; the published `v1.53.0` Tag/Release/assets were **not modified**.

| Check | Type | Result |
|---|---|---|
| Node suites `node tests/run.mjs` — unit / protocol / tools / schema / release-meta | offline, 5 suites | **PASS** (5/5) |
| Host guard: inside existing/new nested target, outside existing/new, prefix trap, invalid file ancestor, NUL path, missing workspace, host `allow_outside` ignored | offline Node (`tests/tools.mjs`) | **PASS** |
| Host guard: junction to outside for existing/new/nested targets, dangling junction after target removal | offline Node (junction created without admin) | **PASS** |
| Host guard: file/directory symlink fixture | offline Node | **SKIP** — `EPERM` (this Windows account lacks `SeCreateSymbolicLinkPrivilege`); junction coverage PASS |
| Ruby guard API: inside existing/new/nested, different drive letter/case, backslashes, sibling prefix, outside, junction existing/new, `nil`/empty/NUL, relative, UNC, strict `allow_outside` | live SketchUp 2026 Ruby 3.2.2 `su_eval` | **PASS** |
| Ruby bridge direct: `shot`/`save`/`export`/`import`/`open`/`run` outside or through junction rejected, no outside files/dirs created | live SketchUp, stop/restart, `tests/live-path-guard.mjs` | **PASS** |
| Ruby bridge `allow_outside: true` (boolean) outside `shot` + `export` succeed; `"true"` string rejected for `shot`/`export`; `1` rejected for `shot` | live SketchUp | **PASS** |
| DSH host tools: `su_capture`/`su_save`/`su_export`/`su_run` outside & junction rejected; extra `allow_outside:true` field on `su_save` still rejected; positive `su_capture`/`su_save`/`su_export`/`su_run` inside workspace succeed | live SketchUp + host tool layer | **PASS** |
| Ruby bridge / host `su_import` outside/junction | live SketchUp | **PASS** (rejected before import) |
| **Positive `su_import` of an in-workspace file** | live SketchUp | **PASS** — direct bridge + host `su_import` with a template-exported DAE and a synthetic minimal DAE; also imported into a copied real project model. Followed by preview/eval/audit without crash after the §2.7 fix |
| File / directory symlink fixture, real SketchUp bridge | live SketchUp | **SKIP** — symlink creation refused with `EPERM`; Windows junction & dangling junction PASS |
| Existing live tools: camera / texture / capture / preview / audit (`tests/live-tools.mjs`) | live SketchUp | **PASS** on a fresh template; triangles 2810, collisions 0 |
| `pwsh scripts/post-upgrade-check.ps1` | live + offline | **PASS** (after guard changes) |
| GitHub About/Topics update via authenticated API | real GitHub | **PASS** — description and 10 topics set; Homepage left empty |
| Python pipeline 23 scripts | offline | **PASS 17 / SKIP 6 / FAIL 0** (same classification as §2.2) |

**DAE-import crash: resolved in the post-release maintenance line (see §2.7).** The earlier unresolved note is superseded:
the crash was caused by preview calling `Sketchup.undo` for a no-op operation, which undid the preceding DAE import.
Preview now aborts its own operation; the DAE-import + preview / eval / audit / undo / redo / reopen matrix passes on
SketchUp 2026.2.243. Details, evidence and the exact fix are in §2.7.

### 2.7 DAE-import + undo/preview crash — root cause, fix, verification (2026-12-26)

**Observed symptom (pre-fix)**: On SketchUp 2026.2.243 / Ruby 3.2.2, after `su_import` of a DAE, the next
undoable `su_run` / `su_eval` (or `preview` / audit) ended with a SketchUp BUG SPLAT and a bridge reset. It
reproduced with the template model, an exported-template DAE and a hand-written minimal DAE.

**Root cause (plugin-side, proven by controlled probes)**:
`Ops::ACTIONS['eval']` committed its operation and then, whenever `preview` was requested, called
`Sketchup.undo` — **even when the operation changed nothing**. After a DAE import, a no-op preview therefore undid
the *previous* undo step (the import), not the no-op:

```
before import:       definitions = 1
after import:        definitions = 2
preview no-op:       changed = false
                     preview_undo = 已撤销（preview 干跑，回滚了 {"definitions"=>-1}）
after preview:       definitions = 1        ← the DAE import was undone!
next ordinary eval:  returned, then the bridge connection reset / SketchUp crashed (BUG SPLAT).
```

The DAE data itself was not the fault; `audit_mesh.rb` (undo:false) read the imported model fine, and wrapping
`m.import` in another `start_operation`/`commit_operation` did **not** fix the crash (wrapper reverted). Empty
groups added inside a committed operation are auto-removed by SketchUp (unrelated; tests use a real face).
The stop condition was the invalid preview/undo usage: a no-op preview must not undo an earlier operation.

**Fix (minimal, in `ops.rb` `ACTIONS['eval']`)**:
- preview operations are always wrapped in an operation (`use_op = preview || ...`);
- on success with `preview`, call `m.abort_operation` instead of `m.commit_operation` + `Sketchup.undo`;
  `abort_operation` was verified to roll back geometry (a real face addition inside a test operation returned
  `entities` from 2 → 1);
- on a Ruby error, `abort_operation` as before; normal (non-preview) paths still `commit_operation` unchanged;
- `Sketchup.undo` / `su_undo` / `su_redo` remain available and were not removed or bypassed; no `rescue`
  hides a native crash; `m.import` itself was not wrapped or changed;
- `preview` now records `operation.aborted`; `changed`/`delta`/`counts_after` keep the pre-rollback “would-be”
  semantics, `preview_undo` reports the in-place rollback (or that a no-op changed nothing).

**Verification — one-variable matrix (three fresh baselines via saved `.skp`, each case: reset → import one DAE → one operation)**:

| Configuration | save | ordinary `su_run` | `su_eval` | `preview` (no-op) | audit | undo→redo | save → reopen → preview/eval/audit/undo/redo |
|---|---|---|---|---|---|---|---|
| template + synthetic minimal DAE | PASS | PASS | PASS | PASS (defs 2→2) | PASS (2810 tris) | PASS (defs 2→1→2) | PASS |
| template + DAE exported from template | PASS | PASS | PASS | PASS (defs 3→3) | PASS (2810 tris) | PASS (defs 3→1→3) | PASS |
| copied real project model + minimal DAE | PASS | PASS | PASS | PASS (defs 126→126) | PASS (4188 tris, 252 collision pairs from the model itself) | PASS (defs 126→125→126) | PASS |

- 3 configurations × 7 cases = **21/21 PASS**; bridge ping OK after every case; no SketchUp crash in this matrix.
- The matrix baseline for the real project model was a ~221 KB `.skp` copy (`125` definitions before import); the
  original project file was never opened or modified.
- Additional sequential live regression `tests/live-dae-regression.mjs` (**PASS**): import synthetic minimal DAE →
  no-op preview preserves import → ordinary `su_run` → `su_eval` → preview of a **real face addition** is rolled back
  (counts equal before; definitions preserved) → audit → add face / undo (definitions unchanged) / redo → save →
  reopen → preview/eval/audit → two more minimal imports + one template-exported import → preview/audit → optional
  real-model copy scenario (same steps + save/reopen). Real-model result: definitions 125→126, audit 4188 triangles.
- `tests/live-path-guard.mjs` again includes positive direct-bridge and host `su_import`, followed by preview/eval;
  PASS; then `tests/live-tools.mjs` PASS.
- Full end-to-end `tests/live.mjs` (its own launch + quit): **PASS** — build box, measure, capture, history,
  undo/redo, preview of a real change, `su_run` with `su_kit`/`su_parts` wall, erase, Python `sk_client` shot,
  cmd-protocol capture. The test harness itself was fixed to read the shared bridge token (required since 1.48)
  before `waitForBridge`; previously it timed out waiting for a bridge that was already listening.
- `node tests/run.mjs` 5/5 offline suites PASS; `tests/release-meta.mjs` PASS; Ruby syntax 12/12; Python pipeline
  23 scripts (17 PASS / 6 SKIP / 0 FAIL); PowerShell parse 4/4; `check.ps1` PASS; `post-upgrade-check.ps1` PASS.

**Still NOT TESTED / limits**: SketchUp 2024/2025, Windows 10, manual UI menu/HtmlDialog/uninstall, pipeline
`--touching-model` live sections, new commit on GitHub Actions (not pushed), clean-machine install of the new local
build. File/directory symlink fixtures remain SKIP on this host (`EPERM`); real junctions pass.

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
| GitHub Actions workflow execution on GitHub | **PASS** — main run 51798597671 success, tag run 51798806647 success (details §2.4) |
| GitHub Release creation + public download hash verification | **PASS** — Release ID 497397765 published (not draft/prerelease); both assets downloaded from the public Release and SHA-256 matched (ZIP 521,929 B / 133 entries; RBZ 48,137 B / 7 entries) |
| Fresh-machine install from Release assets / uninstall-reinstall | **NOT TESTED** |
| GitHub repository creation, public visibility and first push | **PASS** — repo Public, admin verified before creation, first push normal (no force); main at release = bf8362145284b7d81a76f15f4ace1c7b31fcb7e8 (3 commits: root + 2 CI fixes) |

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
