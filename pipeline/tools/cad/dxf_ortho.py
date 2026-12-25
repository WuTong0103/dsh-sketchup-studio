#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ortho 分视图 + 角色表（不建 3D）。

输入：多视图正交 DXF（视图信息常写在图层名里，如
FRONT_MAIN_TRUSS_OUTLINE / TOP_ROUND_PLATFORM_OUTLINE）。
输出：每个视图的 bbox、角色统计、构件候选，以及跨视图尺寸冲突。

这一版只做“可核对的图纸理解”，不做 3D 重建；低置信度只报告，不静默建错。
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dxf_core import parse, _iter_all_entities, entity_bbox  # type: ignore  # noqa: E402
from dxf_classify import _views_of, _role_of  # type: ignore  # noqa: E402

SCHEMA = "dxf-universal.ortho.v1"
IGNORE_ROLES = {"detail", "dimension", "text", "title"}


def _bbox_union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    boxes = [(b["min"], b["max"]) if isinstance(b, dict) else b for b in boxes]
    mn = [min(b[0][i] for b in boxes) for i in range(3)]
    mx = [max(b[1][i] for b in boxes) for i in range(3)]
    return {"min": [round(v, 2) for v in mn],
            "max": [round(v, 2) for v in mx],
            "size": [round(mx[i] - mn[i], 2) for i in range(3)]}


def extract(doc):
    views = collections.OrderedDict()
    unassigned = collections.Counter()
    comp_acc = {}
    conflicts = []
    warnings = list(doc.warnings)
    warned_layers = set()

    for e in _iter_all_entities(doc, expand=False):
        layer = e.get("layer") or "0"
        vs = _views_of(layer)
        role = _role_of(layer)
        b = entity_bbox(e)
        if len(vs) == 0:
            unassigned[layer] += 1
            continue
        if len(vs) > 1 and layer not in warned_layers:
            warnings.append(f"图层 {layer} 同时含多个视图标记 {vs}，取第一个")
            warned_layers.add(layer)
        view = vs[0]
        v = views.setdefault(view, {
            "view": view, "entities": 0, "roles": collections.Counter(),
            "layers": collections.Counter(), "boxes": [],
        })
        v["entities"] += 1
        v["layers"][layer] += 1
        if role:
            v["roles"][role] += 1
        elif b:
            v["roles"]["unknown"] += 1
        if b:
            v["boxes"].append(b)
        if role and role not in IGNORE_ROLES:
            key = (view, layer, role)
            c = comp_acc.setdefault(key, {
                "view": view, "layer": layer, "role": role,
                "boxes": [], "entities": 0,
                "confidence": 0.9 if role not in ("unknown",) else 0.4,
            })
            c["entities"] += 1
            if b:
                c["boxes"].append(b)

    out_views = {}
    for name, v in views.items():
        bb = _bbox_union(v["boxes"])
        # 视图置信度：有明确视图标记 + 足够实体；unassigned 不算视图
        conf = 0.9 if v["entities"] >= 20 else (0.75 if v["entities"] >= 5 else 0.55)
        out_views[name] = {
            "entities": v["entities"],
            "bbox": bb,
            "roles": dict(v["roles"].most_common()),
            "layers": dict(v["layers"].most_common()),
            "confidence": conf,
        }

    # 跨视图粗对尺寸：同角色的 front 宽 vs top 宽，front 高 vs side 高
    components = []
    for c in comp_acc.values():
        bbox = _bbox_union(c["boxes"])
        if not bbox:
            continue
        components.append({
            "view": c["view"], "layer": c["layer"], "role": c["role"],
            "bbox": bbox, "entities": c["entities"],
            "confidence": c["confidence"],
        })
    by_role = collections.defaultdict(dict)
    for c in components:
        by_role[c["role"]].setdefault(c["view"], []).append(c)
    for role, by_view in by_role.items():
        if role in IGNORE_ROLES:
            continue
        f = _bbox_union([c["bbox"] for c in by_view.get("front", []) if c["bbox"]])
        t = _bbox_union([c["bbox"] for c in by_view.get("top", []) if c["bbox"]])
        s = _bbox_union([c["bbox"] for c in by_view.get("side", []) if c["bbox"]])
        if f and t:
            dw = abs(f["size"][0] - t["size"][0])
            tol = max(50.0, 0.02 * max(f["size"][0], t["size"][0]))
            if dw > tol:
                conflicts.append({
                    "role": role, "between": ["front", "top"],
                    "field": "width", "delta_mm": round(dw, 1),
                    "tolerance_mm": round(tol, 1),
                    "message": f"{role} 正面宽 {f['size'][0]:.0f} vs 俯视宽 {t['size'][0]:.0f}，差 {dw:.0f} mm",
                })
        if f and s:
            dh = abs(f["size"][1] - s["size"][1])
            tol = max(50.0, 0.02 * max(f["size"][1], s["size"][1]))
            if dh > tol:
                conflicts.append({
                    "role": role, "between": ["front", "side"],
                    "field": "height", "delta_mm": round(dh, 1),
                    "tolerance_mm": round(tol, 1),
                    "message": f"{role} 正面高 {f['size'][1]:.0f} vs 侧视高 {s['size'][1]:.0f}，差 {dh:.0f} mm",
                })

    if not out_views:
        warnings.append("没有识别到视图标记；这张图可能不是 ortho，或图层名不含 FRONT/TOP/RIGHT")
    if unassigned:
        warnings.append("有图层没有视图标记，已放入 unassigned：" +
                        ", ".join(f"{k}({v})" for k, v in unassigned.most_common(8)))
    if len(out_views) == 1:
        warnings.append("只识别到一个视图；跨视图尺寸检查不完整")

    return {
        "schema": SCHEMA,
        "source": os.path.abspath(doc.path),
        "mode": "ortho",
        "units": {"code": doc.units_code, "name": doc.units_name,
                  "scale_to_mm": doc.scale_to_mm, "source": doc.unit_source},
        "views": out_views,
        "components": components[:2000],
        "unassigned": dict(unassigned.most_common()),
        "conflicts": conflicts,
        "warnings": warnings,
        "next": {
            "action": "ortho_rebuild",
            "note": "先核对视图/角色/跨视图尺寸，再进入 3D 重建；本脚本不建模型",
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ortho DXF 分视图 + 角色表")
    ap.add_argument("dxf")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    doc = parse(args.dxf)
    r = extract(doc)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
        return 0

    print(f"=== {r['source']} ===")
    print("views:", ", ".join(f"{k}({v['entities']} 实体)" for k, v in r["views"].items()) or "-")
    for name, v in r["views"].items():
        print(f"  {name}: bbox={v['bbox']}  roles={v['roles']}")
    print("components:", len(r["components"]))
    print("conflicts:", len(r["conflicts"]))
    for c in r["conflicts"]:
        print("  ⚠", c["message"])
    for w in r["warnings"]:
        print("  ⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
