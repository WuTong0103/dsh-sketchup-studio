#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DXF 图纸通用入口：先分类，再决定走 3D 网格 / 语义 / 正交路线。

用法
----
    python dxf_universal.py 图纸.dxf                 # 人读报告
    python dxf_universal.py 图纸.dxf --json          # 机器可读
    python dxf_universal.py 图纸.dxf --report out.json
    python dxf_universal.py 三维网格.dxf --mesh out.mesh.json
    python dxf_universal.py 三维网格.dxf --mesh out.mesh.json --build

原则：**先报告，后建模**。分类置信度低时只给候选，不自动按某一种模式建。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dxf_core import parse, bounds  # type: ignore  # noqa: E402
from dxf_classify import classify  # type: ignore  # noqa: E402


def _report(doc, cls):
    b = bounds(doc)
    return {
        "schema": "dxf-universal.report.v1",
        "source": os.path.abspath(doc.path),
        "classify": cls,
        "document": doc.to_dict(include_layers=True),
        "bounds": {
            "min": list(b[0]), "max": list(b[1]),
            "size": [b[1][i] - b[0][i] for i in range(3)],
        } if b else None,
        "next": _next_action(cls, doc),
    }


def _next_action(cls, doc):
    mode = cls["mode"]
    if mode == "mesh3d":
        return {
            "action": "mesh_import",
            "command": "python tools/cad/dxf_mesh_import.py <dxf> --out <mesh.json>",
            "reason": "3DFACE 占主导，直接 1:1 导入最准",
        }
    if mode == "ortho":
        return {
            "action": "ortho_rebuild",
            "command": "需要正/俯/侧视图注册 + 角色规则（下一阶段）",
            "reason": "视图信息在图层/标题里；不要按空白间隙切",
        }
    if mode == "semantic":
        return {
            "action": "semantic_profile",
            "command": "需要 profile：图层 → 角色映射；低置信度图层保留为 generic",
            "reason": "语义图层可用，但需要确认角色映射",
        }
    if mode == "detail":
        return {
            "action": "underlay",
            "command": "作为详图/底图，不自动建 3D",
            "reason": "主要是文字/标注/填充",
        }
    return {
        "action": "manual_review",
        "command": "输出报告，要求用户确认视图/角色",
        "reason": "证据不足，禁止静默猜",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DXF 通用读图入口")
    ap.add_argument("dxf")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report", help="把完整报告写到 JSON")
    ap.add_argument("--mesh", help="3D 网格输出 JSON；仅 mesh3d 模式")
    ap.add_argument("--build", action="store_true", help="配合 --mesh 导入 SketchUp")
    ap.add_argument("--limit", type=int, default=None, help="mesh 调试：只取前 N 面")
    args = ap.parse_args(argv)

    doc = parse(args.dxf)
    cls = classify(doc)
    rep = _report(doc, cls)

    if args.mesh:
        if cls["mode"] != "mesh3d" and cls["counts"]["faces_3d"] == 0:
            print(f"❌ 分类为 {cls['mode']}，且没有 3DFACE；不能走网格导入", file=sys.stderr)
            return 2
        from dxf_mesh_import import build_mesh, write_mesh, write_ruby, build_in_sketchup  # noqa
        mesh = build_mesh(doc, limit=args.limit)
        out = args.mesh
        write_mesh(mesh, out)
        rep["mesh"] = {
            "path": os.path.abspath(out),
            "counts": mesh["counts"],
            "bounds": mesh["bounds"],
        }
        if args.build:
            ruby = os.path.splitext(out)[0] + ".import.rb"
            write_ruby(out, ruby)
            rep["mesh"]["build"] = build_in_sketchup(out, ruby)
            rep["mesh"]["ruby"] = ruby

    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0

    print(f"=== {rep['source']} ===")
    print(f"类型：{cls['mode']}  confidence={cls['confidence']}")
    print("候选：", ", ".join(f"{c['mode']}={c['confidence']}" for c in cls["candidates"]))
    print("计数：", cls["counts"])
    print("视图：", cls["views"] or "-")
    print("角色：", cls["roles"] or "-")
    print("单位：", cls["units"])
    if rep["bounds"]:
        print("范围：", [round(v, 1) for v in rep["bounds"]["min"]], "→",
              [round(v, 1) for v in rep["bounds"]["max"]])
    print("下一步：", rep["next"]["action"], "-", rep["next"]["reason"])
    for w in cls["warnings"]:
        print("⚠", w)
    if args.mesh:
        print("mesh：", rep["mesh"]["path"], rep["mesh"]["counts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
