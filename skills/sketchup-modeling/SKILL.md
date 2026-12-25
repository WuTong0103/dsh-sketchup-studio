---
name: sketchup-modeling
description: Drive a live SketchUp session from DSH through the dsh-sketchup-studio bridge — inspect the model, run Ruby task scripts with su_kit and su_parts (all lengths in millimetres), undo/preview safely, measure, save .skp files, and capture viewport PNGs for visual QA. Use whenever the user asks to model, edit, measure, or render in SketchUp, or to continue an existing SU project.
---

# SketchUp modelling through dsh-sketchup-studio

This plugin is a DeepSeek Harness (DSH) dedicated plugin for SketchUp 2026: DSH's
`su_*` tools drive the SketchUp extension over a local, token-authenticated bridge,
with a bundled drawing-to-model pipeline. SketchUp stays open as a warm process;
every task is one bridge round-trip. Never restart SketchUp per task and never edit
`.skp` files by hand.

## 工作区约定

- 一切 SketchUp 任务产物只进 **`<workspace>\SU\产出\YYYYMMDD_主题\`**；长期项目进
  `SU\产出\<项目>\`。
- **不要在 `SU\` 根目录新建**目录或散脚本（`work\`、`deliverables\`、临时 zip/png 等）。
- 临时文件、渲染中间图、缓存放 `<workspace>\临时\` 或任务内 `06_Work\`，任务结束清理。
- 交付/汇总前自查：`Get-ChildItem <workspace>\SU` 应当只有 `_模板`、`产出`、`README.md`。

## Start every task here

1. `su_status` — is the bridge alive? Which model is open? Is the extension current?
   Does `pipeline.python` resolve?
2. `su_ensure` — installs/updates the bundled extension, writes the shared
   `config.json` (port + workspace), reuses a running bridge or launches SketchUp
   with the configured template, waits for the port, and sets the document display
   unit from `displayUnit` (2 = mm, the default; 4 = metres).
   - `fresh: true` resets the document — only with explicit user intent.
   - If SketchUp is already open *without* the bridge, restart it so the extension
     loads (or let `su_ensure` start a second instance).
3. Work with `su_run` (multi-step Ruby script) or `su_eval` (quick inspection).
4. Prove it visually with `su_capture` + `read_image`.
5. Save with `su_save`; read back (counts / bbox / reopen) before claiming success.

## Tools

| tool | purpose |
| --- | --- |
| `su_status` | bridge / model / extension / pipeline / paths |
| `su_install_extension` | copy the bundled extension into Plugins + write config |
| `su_ensure` | install + launch/reuse + wait + set units |
| `su_run` | run a `.rb` task script inside SketchUp; returns `$dsh_result` + `changed`. `preview` = run then undo, `backup` = copy the model first (default on), `audit` = exact triangle check afterwards (needs `.venv`) |
| `su_eval` | Ruby snippet; `preview: true` = execute then undo (dry run) |
| `su_save` / `su_capture` | save `.skp` / write viewport PNG (workspace-restricted) |
| `su_history` | list undo capabilities, undo N, redo N (reports real deltas) |
| `su_undo` / `su_redo` | shorthand for `su_history action="undo"/"redo"` (use these names, not invented ones) |
| `su_measure` | distance between two world points, **millimetres** |
| `su_focus` | aim the camera at entityIDs or the whole model |
| `su_camera` | get / set / front / save / restore the camera in millimetres (named cameras survive restarts) |
| `su_texture` | list textured faces, or re-project their UVs (u/v axes, rotation, mirror) without touching geometry; `preview: true` computes then undoes |
| `su_views` | render front / top / side / iso of the whole model in one call (one PNG each, camera restored) |
| `su_entities` | list / select / erase top-level entities by entityID |
| `su_import` / `su_export` | import .skp/.dae/.obj/.dxf, export .dae/.obj/.stl/... |
| `su_stop` | quit the bridge-owning SketchUp session |
| `su_preflight` | project-brief gate before building (read-only) |
| `su_pipeline` | run the bundled drawing pipeline (see `sketchup-drawings`) |

## Camera and textures

- **Camera**: `su_camera` works in millimetres. `action:'get'` reads `eye_mm` /
  `target_mm` / `up` / `fov`; `action:'set'` takes the same three points;
  `action:'front'` frames the model from -Y; `save` / `restore` keep named views in
  `%LOCALAPPDATA%\dsh-su-studio\cameras.json` (they no longer write into the `.skp`).
  Prefer it over hand-written `Sketchup::Camera` code — it repairs up-vector
  conflicts instead of raising "Up vector cannot be parallel".
- **Textures**: `su_texture action:'list'` shows textured faces with
  `face_id` / `path` / `material` / `texture` / `area_mm2`. `action:'apply'` re-projects
  UVs for the faces you select (`group` or `ids`) with `u_axis` / `v_axis` /
  `rotation_deg` / `flip_u` / `flip_v` — structure, materials and camera are untouched.
  `Texture#width=` is read-only; do not try to resize a texture by code.
- `ortho_height_mm` is only meaningful for orthographic cameras (null otherwise).

## Units — read this twice

- **Everything is millimetres** (`k.box([0,0,0], 2000, 2000, 1200)`); explicit metre helpers exist as `box_m` / `camera_m` / `bbox_m`.
- **The bridge command face works in millimetres** (`su_measure`, `content.info`,
  `su_parts`). `su_parts` takes mm: `Parts.wall(ents, name, :x, at, th, span, z0, h)`.
- Never mix the two inside one call. If you get a model 1000× too big or too small,
  this is why.

## Ruby available inside SketchUp

The extension directory is on `$LOAD_PATH`, so scripts can:

```ruby
require 'su_kit'    # modelling kit (millimetres)
require 'su_parts'  # component library (millimetres): walls with openings,
                    # slabs with holes, spiral stairs, profile extrusion, union
```

`su_kit` API: `reset units tag use_tag box cylinder polygon_extrude polyline arc_2d
group erase_all smooth_curves material paint camera zoom_extents dolly_out capture
bbox_mm counts summary save export` plus `Chrono box_f seg_box_f cyl_f sphere_f
glass_f edge_hide! text3d white_studio! shadow_setup! frame_view! sanity_bounds!
deep_counts`.

`su_parts` (`DSH::SuStudio::Parts`, alias `DshParts` for old scripts):
`wall slab_with_holes spiral_stair fuse_solids union_solids extrude_profile
build_walls build_slabs ceiling floor_slab roof_slab eave mat paint
group_name wall_envelope rect_area`. Group contract: one group per category
(`FL/MZ/WO/WI/WP/CE/RF/EV/GL/ST/RA/FU`), cross-elevation categories split by z.

## Safety / evidence rules

- **相机只走 `su_camera`**：不要手写 `Sketchup::Camera.new` / `camera.eye=` / `perspective=`。
  手写会撞 "Up vector cannot be parallel" 和参数校验，`su_camera` 已处理这些边界。
- **UV 只走 `su_texture`**：不要写 `get_UVHelper`、`position_material`、`Texture#uw/width=`。
  `apply` 支持 `group`/`ids`/`material`/`u_axis`/`v_axis`/`rotation_deg`/`flip_u`/`flip_v`/`preview`。
- **实体失效要重新取**：`pushpull` / `union` / `erase` 之后旧 Group 引用会变成
  "reference to deleted Group"；按名字重新查找，别复用旧变量。
- **审图用 `su_views` 一次出四视图**，不要"截一张 → read_image → 改 → 再截"地循环。
- `$dsh_result` 保持简单（字符串/数字/数组/Hash）；返回 SketchUp 对象会让整次调用失败。

- **`unauthorized` 错误** = DSH 宿主与 SketchUp 扩展的桥接 token 不一致（通常只升级了一边）。
  处理顺序：`su_status` 看 `auth.probe` 与三处版本 → 统一到同一版本 → `su_install_extension`
  （会写 token）→ **重启 SketchUp**。不要手改 `config.json` 里的 token，除非是在轮换
  （`su_install_extension { rotate_token: true }`，之后同样要重启 SketchUp）。
- 绕过插件直接连 47321 的外部脚本必须从 `%LOCALAPPDATA%\dsh-su-studio\config.json` 读
  `token` 并放进请求 JSON；插件自己的工具和 pipeline 已自动携带。

- `su_eval` with `preview: true` runs the operation and **undoes it immediately** —
  use it for anything destructive before committing.
- Every `su_run` / `su_eval` is wrapped in one named operation (`op_name`), so the
  user sees "DSH …" in the undo menu and can revert in one step.
- `su_entities({action:'erase', all:true, confirm:true})` is the only way to wipe a
  model; anything less must be an explicit user request.
- Trust `changed` / `delta` / `counts_after`, never the return value of
  `Sketchup.undo` (it returns `nil` on success).

## Hard-won rules (SketchUp 2026 / Ruby 3.2)

- SketchUp 2026 bundles **Ruby 3.2.2**; endless methods and other 3.x syntax are available.
- Wrap bulk geometry in `model.start_operation('task', true)` … `commit_operation`
  (the bridge does this for you; raw eval inside a bigger script still needs it).
- Avoid intersecting primitives (posts through glass, bands through fascia):
  overlap forces face splitting. Keep parts non-intersecting.
- Split large builds into per-floor / per-part subgroups; one huge group degrades to O(n²).
- `entities.clear!` (with `!`), not `clear`.
- `model.modified=` does not exist; `su_stop` auto-saves to the bridge data folder
  to avoid modal prompts.
- `add_arc(center, xaxis, NORMAL, radius, a0, a1, segs)` — third argument is the
  plane normal (pass `Z_AXIS` for XY).
- `add_3d_text` sizes are in **inches**; `A * B` transformation means apply B first.
- `Geom::Vector3d` has no `vector * scalar`; compute components.
- `Array#sum { }` may return nil (plugins override it) — use `inject(0)`.
- `pushpull` pushes along the **face normal**, and it invalidates the old face
  reference: group the *new* entity, never reuse the pre-pushpull face.
- `v.zoom(bb)` for "focus on this", `v.zoom_extents` for the whole model.
- `Sketchup.undo` / `Sketchup.redo` live on the **Sketchup module**, not the Model.
- Dense tiny geometry + black edges reads as a black blob at distance — hide edges
  on glass/louvres: `k.edge_hide!(group, material_names: ['MAT-Glass-Clear'])`.
- One bridge per machine: only one SketchUp instance can own the port (default
  47321). `su_ensure` reuses it; otherwise it may launch a second instance.

## Deliverable conventions

- One clear `.skp` deliverable inside the workspace; keep helper scripts under a
  project folder (e.g. `SU/产出/<project>/05_工作副本/<scheme>/tasks/`).
- Before delivery: read-back validation (`su_run` a validation script), `su_capture`
  + `read_image`, and report dimensions / counts / bbox in the final answer.
- Parameterise task scripts with `$ARGS` (`su_run` `args`) so a model can be
  regenerated or varied without rewriting code.
- For anything that starts from a drawing (DXF / plan image / plan JSON), switch to
  the `sketchup-drawings` skill — it has the pipeline, precision limits and the
  question-list workflow.





