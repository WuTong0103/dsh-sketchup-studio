---
name: sketchup-drawings
description: Turn architectural drawings into a SketchUp model with the bundled pipeline — DXF direct-read (exact) or plan-image extraction (approximate), plan JSON schema, code-standards checks, geometry self-check and review shots. Use when the user supplies a floor plan, DXF/DWG, screenshot of a plan, or asks to build a model "from the drawing".
---

# From drawing to model

Two routes, very different precision. Pick the route **before** modelling and tell
the user which one you are on.

| route | input | precision | entry scripts |
| --- | --- | --- | --- |
| CAD universal (classify first) | `.dxf` | **exact** geometry; mode/confidence reported | `tools/cad/dxf_universal.py` → `dxf_classify.py` / `dxf_mesh_import.py` |
| CAD direct read | `.dxf` | **exact** (entity coordinates are read, no calibration) | `tools/cad/dxf_probe.py` → `dxf_import.py` / `cad_to_plan.py` |
| Image extraction | photo/screenshot of a plan | typical **±40~50 mm**, can be worse | `tools/img/intake_check.py` → `plan_probe.py` → `extract_plan.py` |

For an unknown DXF, run `dxf_universal.py` first. It reports `mesh3d` /
`ortho` / `semantic` / `detail` with confidence. If `mesh3d` (3DFACE dominant),
use `dxf_mesh_import.py` for a 1:1 import; do **not** try to rebuild it from
2D linework. If `ortho`, the view is encoded in layer names (`FRONT_/TOP_/RIGHT_`),
not in spatial gaps.

All scripts run through the plugin (python + numpy/Pillow are resolved by `su_status`):

```
su_pipeline({ action: 'run', script: 'tools/cad/dxf_probe.py', args: ['drawing.dxf'] })
```

`args` are passed verbatim; paths are resolved from the session workspace.

## Before you touch the drawing: NOTICE items (veto)

Read `pipeline/NOTICE.md` before accepting a drawing. Two things are **veto
conditions** — refuse politely instead of guessing:

1. **Units** — no unit statement (mm vs m) and no known dimension to calibrate
   against.
2. **Dimensions** — no annotated sizes at all (image route only; DXF carries them).

Also out of scope, by design:

- **Elevations/sections are not read.** Storey heights, window heights, roof forms
  must come from the user or from explicit `elevations` data fields.
- **Perspective photos are rejected** (2 % perspective ≈ 132 mm error; all seven
  correction attempts failed in testing).
- Wall thickness from an image is 5–10 % off — it must be given or annotated.

Precision data lives in exactly one place: `pipeline/PRECISION.md`. Do not quote
numbers from anywhere else.

## Workflow

1. **Inspect** — `dxf_probe.py` (layers/entities/units/extents) or `intake_check.py`
   (is this image usable, what is missing). Render a preview with `dxf_render.py`
   and look at it with `read_image`.
2. **Extract to plan JSON** — `cad_to_plan.py` (DXF + a layer/colour map) or
   `extract_plan.py` (image + calibration). Output must validate against
   `pipeline/plan_schema.md`.
3. **Question list first** — `build_from_json.py <plan.json>` **without
   `--confirm`** only reviews: it prints the parsed data plus a question list
   (storey height, wall thickness, opening types, roof form). Show that to the
   user and get confirmation. Do not create geometry before that.
   `su_preflight` can run the project-brief gate (`project_brief.json`) before you
   build; it is read-only and fails loudly instead of guessing.
4. **Build** — `build_from_json.py <plan.json> --confirm`. This sends Ruby to the
   live bridge; call `su_ensure` first. Geometry is produced by
   `pipeline/build_from_plan.rb`, which uses `su_parts` for walls/slabs/stairs.
5. **Self-check** — `check_geometry.py <plan.json>` (world coordinates, corners,
   openings, below-ground check) and `diag_joints.py` for corner gaps. Review views
   with `view_mode.py` (plan / structure / by layer), then `su_capture` + `read_image`.
   For an exact interference check, run the next build step with `su_run` and
   `audit: true` (triangle-level `audit_exact.py`, needs the plugin `.venv`).
6. **Polish** — `code_standards.py` (GB 50096 / GB 50352 / GB-T 3326) suggests
   doors/windows/stairs/clearances/furniture. Only the "规范" confidence level may
   hard-block; everything else is a *proposal* — ask the user, never decide silently.
7. **Deliver** — `su_save`, then report: route used, precision expectation, counts,
   bbox, and the open questions that remain.

## Rules that keep this honest

- **Never invent a number that the drawing does not contain.** Unreadable wall
  thickness, opening type or storey height goes on the question list.
- The plan review step (`--confirm` absent) is not optional — it is the user's
  chance to correct the extraction before geometry exists.
- Rebuilding is cheap, guessing is expensive: keep the plan JSON as the source of
  truth and regenerate rather than patching geometry by hand.
- `build_from_json.py` refuses to clear a document that has unsaved changes unless
  `--discard` is passed. Do not pass it without explicit permission.
- Geometry checks report **ranges and异常项**, not just pass/fail; quote the actual
  numbers in your answer.
- Test scripts must never leave a broken model behind: build positive cases first,
  run negative tests last, and reset with `su_ensure({fresh:true})` only with the
  user's consent.

### DXF 路线的两个硬边界

- **块不做插入变换**：图纸里的门/窗如果是 BLOCK 里的实体，坐标是块局部坐标，
  `dxf_import.py` 不会套用插入点/缩放，洞口会落偏或挂不上墙。先炸开块，或在
  CAD 里把洞口画到模型空间。
- `cad_to_plan.py` 是**配置驱动**（语义表里的坐标要人来给），不是自动识别；
  自动识别走 `dxf_import.py --map`，成对平行线配墙，洞口语义靠颜色/图层映射。

## 立面 / 门头（不走平面读图）

立面图、门头效果图**不属于** `extract_plan` 路线（那条只吃平面图）。用 facade JSON：

1. 读图上的**标注尺寸**（不要量像素；透视/光影会让测量失真），写
   `pipeline/examples/facade_sample.json` 那种数据（契约见 `pipeline/facade_schema.md`）。
2. `su_pipeline` 跑 `tools/build/build_facade.py <facade.json>` —— 默认只审查：
   打印标高、体块、构件、疑问清单，不碰模型。
3. 确认后加 `--confirm` 建模，加 `--shot` 截图；再 `su_measure` 回量总宽/总高/LED/台面。
4. 缺的、猜的尺寸必须进 `questions` / `assumptions`，不要静默补数。

v1 只支持轴对齐体块（台面、立柱、横梁、台阶、LED、桁架、灯排、灯带）；
卷草/曲线/斜撑要么简化成体块，要么在 `su_run` 里补。
## Where things are

```
pipeline/
  sk_client.py          桥客户端（协议已适配本插件，端口读 config.json）
  tools/cad/            DXF 直读路线
  tools/img/            图片读图路线
  tools/build/          建模 / 自检 / 审查视图 / 规范库
  build_from_plan.rb    几何生成器（require 'su_parts'）
  view_modes.rb         审查视图的 Ruby 侧
  plan_schema.md        建筑描述 JSON 的字段定义
  NOTICE.md PRECISION.md 图纸须知 / 精度实测（唯一来源）
  规范速查.md           带 GB 条文号的常用尺寸
```

