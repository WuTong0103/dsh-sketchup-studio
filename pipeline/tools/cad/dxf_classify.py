#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DXF 图纸类型判断：先决定"这是什么图"，再决定怎么建。

不按文件名判断；只用图里的证据：
  * 实体构成（3DFACE / LINE / TEXT / DIM / INSERT ...）
  * 图层名里的视图标记（FRONT / TOP / RIGHT / 立面 / 平面 / 剖面）
  * 图层名里的角色标记（TRUSS / PLATFORM / SCREEN / LIGHT / WALL ...）
  * 标题栏/图名文字
  * 单位、块、布局、未支持实体

输出一份可解释报告：primary mode + confidence + reasons + warnings。
低置信度时调用方应要求确认，不能静默按某一种模式建。
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dxf_core import parse, bounds  # type: ignore  # noqa: E402


VIEW_PATTERNS = [
    ("front", re.compile(r"(^|[_\-\s])(FRONT|ELEVATION|立面|正立)([_\-\s]|$)", re.I)),
    ("top", re.compile(r"(^|[_\-\s])(TOP|PLAN|俯视|平面|顶视)([_\-\s]|$)", re.I)),
    ("right", re.compile(r"(^|[_\-\s])(RIGHT|右侧|右视)([_\-\s]|$)", re.I)),
    ("left", re.compile(r"(^|[_\-\s])(LEFT|左侧|左视)([_\-\s]|$)", re.I)),
    ("back", re.compile(r"(^|[_\-\s])(BACK|后视|背视)([_\-\s]|$)", re.I)),
    ("side", re.compile(r"(^|[_\-\s])(SIDE|侧视|侧立)([_\-\s]|$)", re.I)),
    ("section", re.compile(r"(^|[_\-\s])(SECTION|剖面|剖视)([_\-\s]|$)", re.I)),
]

ROLE_PATTERNS = [
    ("truss", re.compile(r"TRUSS|桁架|钢架", re.I)),
    ("platform", re.compile(r"PLATFORM|STAGE|台体|舞台|圆台|踏步|STEP", re.I)),
    ("screen", re.compile(r"SCREEN|LED|屏幕|大屏|侧屏", re.I)),
    ("light", re.compile(r"LIGHT|LAMP|LIGHTING|灯光|灯|灯具", re.I)),
    ("structure", re.compile(r"STRUCT|STRUCTURE|结构|柱|COLUMN|BEAM|梁", re.I)),
    ("wall", re.compile(r"WALL|墙|砖|石材|STONE", re.I)),
    ("decor", re.compile(r"DECOR|装饰|雕|花窗|格栅|LATTICE", re.I)),
    ("equipment", re.compile(r"EQUIP|设备|音响|SPEAKER", re.I)),
    ("detail", re.compile(r"DETAIL|详图|节点|大样", re.I)),
    ("dimension", re.compile(r"DIM|标注|尺寸", re.I)),
    ("text", re.compile(r"TEXT|文字|标注文字", re.I)),
    ("title", re.compile(r"TITLE|图名|标题|BORDER|图框", re.I)),
    ("roof", re.compile(r"ROOF|屋面|屋顶|檐", re.I)),
]

GEOMETRY_TYPES = {
    "LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE",
    "SPLINE", "SOLID", "TRACE", "HATCH", "3DFACE",
}
DETAIL_TYPES = {"TEXT", "MTEXT", "DIMENSION", "POINT", "INSERT"}


def _role_of(layer: str) -> str | None:
    for role, pat in ROLE_PATTERNS:
        if pat.search(layer):
            return role
    return None


def _views_of(layer: str) -> list[str]:
    out = []
    for view, pat in VIEW_PATTERNS:
        if pat.search(layer):
            out.append(view)
    return out


def classify(doc) -> dict:
    counts = doc.counts()
    total = max(1, len(doc.entities))
    faces = sum(counts.get(t, 0) for t in ("3DFACE",))
    poly_faces = sum(len(e.get("faces") or []) for e in doc.entities
                     if e.get("type") == "POLYLINE" and e.get("mesh"))
    faces += poly_faces
    lines = sum(counts.get(t, 0) for t in
                ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE",
                 "ELLIPSE", "SPLINE"))
    hatches = counts.get("HATCH", 0)
    texts = counts.get("TEXT", 0) + counts.get("MTEXT", 0)
    dims = counts.get("DIMENSION", 0)
    inserts = counts.get("INSERT", 0)
    solids = counts.get("SOLID", 0) + counts.get("TRACE", 0)

    # 图层证据
    layer_view = {}
    layer_role = {}
    views = collections.Counter()
    roles = collections.Counter()
    for layer, n in doc.layer_counts().items():
        vs = _views_of(layer)
        role = _role_of(layer)
        if vs:
            layer_view[layer] = vs
            for v in vs:
                views[v] += n
        if role:
            layer_role[layer] = role
            roles[role] += n

    view_names = [v for v, n in views.items() if n > 0]
    # 只有 DETAIL/TEXT/DIM 等不算"语义角色"
    semantic_roles = {r: n for r, n in roles.items()
                      if r not in ("detail", "dimension", "text", "title") and n > 0}
    geometry_roles = {r: n for r, n in semantic_roles.items()
                      if r in ("truss", "platform", "screen", "light",
                               "structure", "wall", "decor", "equipment", "roof")}

    candidates = []
    reasons = []
    warnings = list(doc.warnings)
    b = bounds(doc)
    span = None
    if b:
        span = max(b[1][0] - b[0][0], b[1][1] - b[0][1], b[1][2] - b[0][2])

    # ---- mesh3d
    face_ratio = faces / total
    if faces >= 100 and (face_ratio >= 0.15 or faces > lines * 2):
        conf = 0.98 if face_ratio >= 0.9 else (0.9 if face_ratio >= 0.5 else 0.75)
        candidates.append(("mesh3d", conf))
        reasons.append(f"3DFACE {faces:,} / 实体 {total:,}（{face_ratio:.0%}），可直接 1:1 导入")
    elif faces > 0 and faces >= lines:
        candidates.append(("mesh3d", 0.68))
        reasons.append(f"3DFACE {faces:,} 是主要几何，但比例不高")

    # ---- ortho
    if len(view_names) >= 2 and lines >= 50:
        conf = 0.92 if len(view_names) >= 3 else 0.82
        if faces > lines:
            conf -= 0.15
        candidates.append(("ortho", max(0.55, conf)))
        reasons.append("图层里有视图标记：" + ", ".join(sorted(view_names)))
    elif len(view_names) == 1 and lines >= 50:
        candidates.append(("ortho", 0.62))
        reasons.append("图层里只有单一视图标记：" + view_names[0])

    # ---- semantic
    if len(geometry_roles) >= 2 and lines >= 10:
        conf = 0.9 if len(geometry_roles) >= 3 else 0.78
        candidates.append(("semantic", conf))
        reasons.append("图层/实体有构件角色：" + ", ".join(
            f"{r}({n})" for r, n in sorted(geometry_roles.items())))
    elif len(geometry_roles) == 1 and lines >= 10:
        candidates.append(("semantic", 0.62))
        reasons.append("只识别到一个构件角色：" + next(iter(geometry_roles)))

    # ---- detail
    if lines < 10 and (texts + dims + hatches) >= 5:
        candidates.append(("detail", 0.7))
        reasons.append("几乎没有几何线，主要是文字/标注/填充：详图或说明图")
    if not candidates:
        candidates.append(("unknown", 0.2))
        reasons.append("没有足够证据判断图纸类型")

    # 选最高分；同分按 mesh > ortho > semantic > detail > unknown
    order = {"mesh3d": 5, "ortho": 4, "semantic": 3, "detail": 2, "unknown": 1}
    candidates.sort(key=lambda x: (x[1], order.get(x[0], 0)), reverse=True)
    mode, confidence = candidates[0]

    # 单位缺失/猜测扣置信度
    if doc.scale_to_mm is None:
        confidence = max(0.25, confidence - 0.15)
        warnings.append("单位未声明，建模前必须确认")
    elif doc.unit_source == "guess":
        confidence = max(0.3, confidence - 0.05)

    # 大图/大量未支持实体提示
    if doc.unsupported:
        warnings.append("存在未支持实体：" + ", ".join(
            f"{k}×{v}" for k, v in doc.unsupported.most_common(8)))
        acis = {k: v for k, v in doc.unsupported.items()
                if k in ("3DSOLID", "REGION", "BODY", "SURFACE")}
        if acis:
            warnings.append(
                "检测到 ACIS 类实体（3DSOLID/REGION/BODY/SURFACE）："
                "当前只能报告，不能读几何；需要 ODA/Teigha 或让 CAD 导出 3DFACE/网格。"
                + " " + ", ".join(f"{k}×{v}" for k, v in acis.items()))
    if inserts:
        warnings.append(f"含 {inserts} 个 INSERT；已支持展开，但复杂嵌套块需核对")
    if doc.blocks:
        paper = [b.name for b in doc.blocks.values() if b.paper_space and b.entities]
        if paper:
            warnings.append("含 PaperSpace 布局：" + ", ".join(paper[:8]))

    return {
        "schema": "dxf-universal.classify.v1",
        "source": os.path.abspath(doc.path),
        "mode": mode,
        "confidence": round(float(confidence), 3),
        "candidates": [{"mode": m, "confidence": round(float(c), 3)} for m, c in candidates],
        "reasons": reasons,
        "units": {
            "code": doc.units_code,
            "name": doc.units_name,
            "scale_to_mm": doc.scale_to_mm,
            "source": doc.unit_source,
        },
        "suggested_profile": {
            "mode": mode,
            "units": "mm" if doc.scale_to_mm == 1.0 else (
                "m" if doc.scale_to_mm == 1000.0 else None),
            "views": {l: vs[0] for l, vs in layer_view.items() if vs},
            "roles": dict(layer_role),
            "ignore": [l for l, r in layer_role.items()
                       if r in ("dimension", "text", "title")],
            "note": "候选映射；低置信度层请人工确认，不要直接批量建模",
        },
        "counts": {
            "entities": len(doc.entities),
            "faces_3d": faces,
            "lines": lines,
            "hatches": hatches,
            "texts": texts,
            "dimensions": dims,
            "inserts": inserts,
            "solids": solids,
            "layers": len(doc.layers),
            "blocks": len(doc.blocks),
        },
        "bounds": {
            "min": list(b[0]), "max": list(b[1]),
            "size": [b[1][i] - b[0][i] for i in range(3)],
        } if b else None,
        "span": span,
        "views": sorted(view_names),
        "roles": dict(sorted(roles.items())),
        "geometry_roles": dict(sorted(geometry_roles.items())),
        "layer_evidence": [
            {"layer": l, "entities": n,
             "view": layer_view.get(l),
             "role": layer_role.get(l)}
            for l, n in doc.layer_counts().most_common()
        ],
        "texts": doc.texts[:30],
        "unsupported": dict(doc.unsupported.most_common()),
        "warnings": warnings,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DXF 图纸类型判断")
    ap.add_argument("dxf")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    doc = parse(args.dxf)
    r = classify(doc)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
        return 0

    print(f"=== {r['source']} ===")
    print(f"模式：{r['mode']}  confidence={r['confidence']}")
    print("候选：", ", ".join(f"{c['mode']}={c['confidence']}" for c in r["candidates"]))
    print("原因：")
    for x in r["reasons"]:
        print("  -", x)
    print("计数：", r["counts"])
    print("视图：", r["views"] or "-")
    print("角色：", r["roles"] or "-")
    print("建议 profile：",
          json.dumps(r["suggested_profile"], ensure_ascii=False)[:300])
    print("单位：", r["units"])
    if r["bounds"]:
        print("范围：", [round(v, 1) for v in r["bounds"]["min"]], "→",
              [round(v, 1) for v in r["bounds"]["max"]])
    for w in r["warnings"]:
        print("⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
