#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资产导入：先校验 brief，再按目标尺寸/位置导入 SketchUp。

默认 **只出导入计划**，不碰模型；`--live --confirm` 才执行。
执行步骤：
  1. 校验 asset_brief（许可/尺寸/source/hash）；
  2. 通过桥 import 文件；
  3. 找出新增顶层组，按目标尺寸等比缩放；
  4. 移到 placement.position_mm（默认原点）；
  5. 写回名称，输出实际包围盒；
  6. 不自动保存，失败时尽量回滚。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

SCHEMA = "su.asset-import.v1"
NATIVE_FORMATS = {".skp", ".dae", ".dxf", ".dwg"}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve(base, p):
    if not p:
        return ""
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))


def validate(brief: dict, base):
    import sys
    asset_dir = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "asset"))
    if asset_dir not in sys.path:
        sys.path.insert(0, asset_dir)
    from asset_brief import validate_brief  # type: ignore
    return validate_brief(brief, base, "<asset-import>")


def plan(brief: dict, base):
    rep = validate(brief, base)
    errors = list(rep.get("errors") or [])
    warnings = list(rep.get("warnings") or [])
    ast = rep.get("asset") or {}
    src = ast.get("source") or {}
    path = _resolve(base, src.get("file") or "")
    if not path:
        errors.append("source.file 为空")
    elif not os.path.exists(path):
        errors.append(f"源文件不存在：{path}")
    else:
        if src.get("sha256"):
            got = sha256_file(path)
            if got.lower() != str(src["sha256"]).lower():
                errors.append(f"sha256 不一致：{got}")
        if ast.get("source_mode") != "import":
            errors.append("source_mode 必须是 import")
        ext = os.path.splitext(path)[1].lower()
        if ext not in NATIVE_FORMATS:
            warnings.append({
                "id": "source.format",
                "severity": "warning",
                "message": f"{ext} 在 SketchUp 2026 没有确认的原生导入器；"
                           "建议转成 .skp/.dae/.dxf，或先安装对应导入扩展",
            })
    dims = ast.get("dimensions_mm") or []
    placement = brief.get("placement") or ast.get("placement") or {}
    position = placement.get("position_mm") or [0, 0, 0]
    if not (isinstance(position, list) and len(position) == 3):
        errors.append("placement.position_mm 必须是 [x,y,z]")
        position = [0, 0, 0]
    return {
        "schema": SCHEMA,
        "status": "planned" if not errors else "invalid",
        "brief": os.path.abspath(os.path.join(base, "asset_brief.json")),
        "name": ast.get("name"),
        "file": path,
        "sha256": sha256_file(path) if path and os.path.exists(path) else None,
        "dimensions_mm": dims,
        "position_mm": position,
        "rotation_deg": placement.get("rotation_deg", 0),
        "commercial_ok": (ast.get("license") or {}).get("commercial_ok"),
        "errors": errors,
        "warnings": warnings,
        "steps": [
            "SC.import_file(file)",
            "识别新增顶层组",
            "按 dimensions_mm 等比缩放",
            f"移动到 {position}",
            "回读实际包围盒",
        ],    }


def live_import(plan_data, brief_path, confirm):
    if not confirm:
        return {"status": "not_confirmed", "message": "加 --confirm 才会导入"}
    ext = os.path.splitext(plan_data.get("file") or "")[1].lower()
    if ext not in NATIVE_FORMATS:
        return {"status": "unsupported",
                "message": f"{ext} 没有确认的原生导入器；先转成 .skp/.dae/.dxf"
                           "或安装导入扩展，再试 --live"}
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from sk_client import SC
    c = SC(timeout=300)
    before = c.info(scope="top", limit=5000, timeout=60)
    before_ids = {e.get("id") for e in before.get("entities") or []}
    imported = c.import_file(plan_data["file"], timeout=300)
    if not (isinstance(imported, dict) and imported.get("imported")):
        return {
            "status": "unsupported",
            "message": "SketchUp m.import 返回 false：该格式可能没有原生导入器"
                       "（例如 OBJ 在 SketchUp 2026 需要扩展），请改用 .skp/.dae/.dxf 或先安装导入器",
            "import": imported,
        }
    after = c.info(scope="top", limit=5000, timeout=60)
    new = [e for e in after.get("entities") or [] if e.get("id") not in before_ids]
    if not new:
        return {"status": "failed", "message": "导入后没有发现新顶层组",
                "import": imported}
    bbox = None
    xs = []
    ys = []
    zs = []
    for e in new:
        mn = e.get("min_mm") or [0, 0, 0]
        sz = e.get("size_mm") or [0, 0, 0]
        xs += [mn[0], mn[0] + sz[0]]
        ys += [mn[1], mn[1] + sz[1]]
        zs += [mn[2], mn[2] + sz[2]]
    bbox = [[min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]]
    actual = [bbox[1][i] - bbox[0][i] for i in range(3)]
    dims = plan_data.get("dimensions_mm") or []
    scales = []
    for i in range(3):
        scales.append(dims[i] / actual[i] if dims[i] and actual[i] else 1.0)
    scale = min(scales) if scales else 1.0
    pos = plan_data.get("position_mm") or [0, 0, 0]
    ids = [e.get("id") for e in new]
    name = plan_data.get("name") or "asset"
    ruby = f"""
ids = {ids!r}
name = {json.dumps(name, ensure_ascii=False)}
scale = {scale}
pos = {pos!r}
tr = Geom::Transformation.scaling(scale)
model = Sketchup.active_model
model.start_operation('Asset import', true)
begin
  ents = ids.map {{ |id| model.find_entity_by_id(id) }}.compact
  ents.each {{ |e| e.transformation = tr * e.transformation; e.name = name }}
  bb = Geom::BoundingBox.new
  ents.each {{ |e| bb.add(e.bounds) }}
  delta = Geom::Vector3d.new(pos[0].to_f/25.4 - bb.min.x,
                             pos[1].to_f/25.4 - bb.min.y,
                             pos[2].to_f/25.4 - bb.min.z)
  tr2 = Geom::Transformation.translation(delta)
  ents.each {{ |e| e.transformation = tr2 * e.transformation }}
  model.commit_operation
  {{ 'ok' => true, 'groups' => ents.length,
     'bbox_mm' => {{ 'min' => [bb.min.x*25.4, bb.min.y*25.4, bb.min.z*25.4],
                    'max' => [bb.max.x*25.4, bb.max.y*25.4, bb.max.z*25.4] }} }}
rescue => e
  model.abort_operation
  {{ 'ok' => false, 'error' => e.message }}
end
"""
    res = c.ruby(ruby, undo=True, op_name="Asset import", timeout=300)
    return {"status": "imported", "new_edges": len(new), "scale": scale,
            "bbox_before": bbox, "actual_before": actual,
            "result": res}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="资产 brief → SketchUp 导入计划/执行")
    ap.add_argument("brief", help="asset_brief.json")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    args = ap.parse_args(argv)
    p = os.path.abspath(args.brief)
    with open(p, encoding="utf-8") as f:
        brief = json.load(f)
    data = plan(brief, os.path.dirname(p))
    data["brief"] = p
    if args.live and not data["errors"]:
        try:
            data["live"] = live_import(data, p, args.confirm)
        except Exception as e:
            data["live"] = {"status": "failed", "error": f"{type(e).__name__}: {e}"}
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.json:
        print(text)
    else:
        print(f"{data['status']}  {data.get('name')}")
        print(f"file: {data.get('file')}")
        print(f"dims: {data.get('dimensions_mm')}  pos: {data.get('position_mm')}")
        for e in data.get("errors") or []:
            print("  ❌", e)
        for w in data.get("warnings") or []:
            print("  ⚠", w.get("message"))
        if "live" in data:
            print("live:", json.dumps(data["live"], ensure_ascii=False)[:1000])
    return 0 if data["status"] in ("planned", "imported") else 1


if __name__ == "__main__":
    raise SystemExit(main())
