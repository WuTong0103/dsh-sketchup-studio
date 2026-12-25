# Provenance

This file records the origin, licence and usage of code and assets in this
repository. It separates **first-party code** from **third-party components** and
from **items whose provenance is still unconfirmed (待核实)**. Nothing in this
file grants rights beyond the licence of each component.

Last reviewed: 2026-12-25 (release 1.53.0).

## 1. First-party code (MIT, see `LICENSE`)

All of the following are original code of this project and are released under the
repository's MIT licence:

| Path | What it is |
|---|---|
| `index.js`, `lib/` | DeepSeek Harness host plugin: 21 `su_*` tools, two skills, bridge client, extension deployment |
| `sketchup/dsh_su_studio.rb`, `sketchup/dsh_su_studio/` | SketchUp Ruby extension (loader, menu, local bridge server, command layer, `su_kit` / `su_parts` helpers) |
| `pipeline/` | Drawing-to-model Python/Ruby toolkit (DXF direct read, plan pipeline, audits, code-standards library) and its tests |
| `skills/` | DSH skills `sketchup-modeling`, `sketchup-drawings` |
| `tests/`, `scripts/`, `locale/`, `docs/` | Tests, build/maintenance scripts, plugin-card locales, release docs |
| `icon.svg`, `docs/preview.svg` | Original artwork drawn for this project |

The drawing pipeline and the SketchUp extension were carried over from earlier
private development iterations of the same project (internal versions 1.0–1.51).
No public upstream repository is referenced by this project.

## 2. DSH host dependencies (provided by DeepSeek Harness — not vendored)

| Package | Declared range | Role | Licence |
|---|---|---|---|
| `@deepseek-ai/dsh-tools` | `^0.1.0-rc.6 \|\| ^0.2.0-rc.2 \|\| ^0.2.1-alpha.1 \|\| ^0.3.0-rc.1` | `defineTool` and tool registration API | Part of DeepSeek Harness; not redistributed here — see the DSH distribution for its licence (待核实) |
| `@deepseek-ai/schemastery` | `^3.18.1 \|\| ^3.18.5-alpha.1` (3.20.0 observed in DSH 0.3.0-rc.1) | Plugin config schema | Part of DeepSeek Harness; not redistributed here |

Both are optional peer dependencies resolved from the running DSH installation.
The plugin bundle does not contain their code.

## 3. Optional runtime components (not vendored; installed by the user)

The pipeline uses the Python runtime that ships with DSH (which includes `numpy`
and `Pillow`) and optionally a local virtual environment (`scripts/make-venv.ps1`).
Versions below are those used in the maintainer test environment; they are not
pinned as a licence condition. Install with `pip install -r requirements.txt`.

| Component | Tested version | Licence | Where it is used | Source |
|---|---|---|---|---|
| `numpy` | 2.5.5 | BSD-3-Clause (metadata expression: `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0`) | Plan/DXF math, image helpers | https://numpy.org |
| `Pillow` | 13.0.0 | MIT-CMU | Image reading/writing in `tools/img/*` and render helpers | https://python-pillow.org |
| `trimesh` | 5.2.2 | MIT | Mesh checks (`tools/audit/mesh_check.py`) | https://trimesh.org |
| `python-fcl` | 0.7.0.11 | BSD (per installed package metadata: `BSD`; upstream is BSD-3-Clause) | Exact triangle-level collision (`tools/audit/mesh_collision.py`, `audit_exact.py`) | https://github.com/BerkeleyAutomation/python-fcl |
| `Cython` | 3.3.2 | Apache-2.0 | Build-time only in the maintainer's `.venv` (not imported by the plugin) | https://cython.org |

The Python standard library and Ruby standard libraries (`socket`, `json`,
`securerandom`, `fileutils`, `ripper`, `cgi`, `open3`, etc.) are covered by their
respective language licences and are not redistributed here.

## 4. External applications (not bundled)

| Application | Relationship | Notes |
|---|---|---|
| SketchUp 2026 (Trimble) | Required host, proprietary | The extension runs inside a licensed SketchUp install; no SketchUp files or binaries are included |
| ODA File Converter | Optional external CLI for DWG/DXF conversion (`pipeline/tools/cad/oda_convert.py`) | Not bundled. Download from ODA and verify its licence before redistribution or commercial use; place at `vendor\oda\app\ODAFileConverter.exe` |
| D5 Lite | Optional external render CLI (`pipeline/tools/render/d5_lite.py`) | Not bundled; only invoked when installed by the user |

## 5. Assets and sample data

| Asset | Origin | Licence status |
|---|---|---|
| `icon.svg`, `docs/preview.svg`, `docs/DETAIL.md`, `docs/DETAIL.zh.md`, `docs/REGRESSION.md` | Created for this project | MIT (project licence) |
| `pipeline/examples/facade_sample.json`, `pipeline/examples/textures/sample-led.png`, `pipeline/examples/drawings/sample_plan.dxf` | **Synthetic** fixtures generated on demand by `scripts/make-synthetic-examples.py` (no real project, customer or third-party data) | MIT (project licence) |
| `pipeline/examples/facade_panel.json`, `facade_section.json`, `asset_brief.example.json`, `project_brief.example.json`, `cad_map_example.json`, `pipeline/plan_pipeline.json` | Minimal field/format examples authored for this repository | MIT (project licence) |
| Legacy development samples (8 files: DXF drawings, PNG images and related stage-design JSON plans) | Author's earlier SketchUp development samples; ownership / right to redistribute **not confirmed (待核实)** | **Not published.** Removed from the repository and from ZIP/RBZ packages in 1.53.0; originals retained only in the maintainer's local archive outside the repository |
| `docs/*.png` legacy screenshots | Screenshots from the author's private SketchUp projects during development | **Not published.** Removed from the repository (maintainer archive only) |

No third-party JavaScript, CSS, web fonts or icon fonts are bundled. The UI
surfaces are: a DSH Markdown/locale card (JSON text only) and SketchUp's native
`UI.menu` / `UI::HtmlDialog` (inline HTML with system fonts). No web assets are
loaded from the network.

## 6. How to re-check this list

```powershell
# Python packages actually installed in the optional venv
.venv\Scripts\python.exe -m pip list

# Files shipped in the DSH plugin package (should not include .venv / vendor)
python scripts/build-artifacts.py
# then inspect dist\dsh-sketchup-studio-<version>.zip
```

If you believe a file in this repository is attributed incorrectly, please open
an issue (see `SECURITY.md` for sensitive reports).
