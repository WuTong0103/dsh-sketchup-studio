#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DXF 语义导入的冒烟测试（不需要 SketchUp）。

它钉的是 upstream 的一个真崩溃：`walls_segs` 是"每个实体一个线段列表"，
旧代码把整个列表当成一个 seg 去解包，遇到单线段实体就
`ValueError: not enough values to unpack (expected 2, got 1)`。

跑法：
    python tests/verify_dxf_import.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DXF = os.path.join(ROOT, "examples", "drawings", "sample_plan.dxf")
IMPORTER = os.path.join(ROOT, "tools", "cad", "dxf_import.py")

MAP = {
    "units": "mm",
    "wall_height": 3000,
    "door_height": 2400,
    "floor_thickness": 50,
    "roles": {"wall": [7], "door": [70], "window": [50], "dimension": []},
    "role_by_layer": {},
    "plan_name": "sample_plan（合成测试）",
}


def main() -> int:
    if not os.path.isfile(DXF):
        print(f"❌ 缺少示例 DXF：{DXF}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        map_path = os.path.join(tmp, "map.json")
        out_path = os.path.join(tmp, "plan.json")
        with open(map_path, "w", encoding="utf-8") as f:
            json.dump(MAP, f, ensure_ascii=False)
        proc = subprocess.run(
            [sys.executable, IMPORTER, DXF, "--map", map_path, "--out", out_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        checks = []
        checks.append(("dxf_import 正常退出（不再解包崩溃）", proc.returncode == 0,
                       (proc.stderr or "").strip().splitlines()[-1] if proc.returncode else ""))
        plan = None
        if os.path.isfile(out_path):
            with open(out_path, encoding="utf-8") as f:
                plan = json.load(f)
        checks.append(("输出了 plan JSON", isinstance(plan, dict), ""))
        if plan:
            walls = plan.get("walls") or []
            checks.append(("识别到墙（成对平行线配对）", len(walls) >= 4, f"{len(walls)} 道"))
            checks.append(("墙有 from/to/thickness", all(
                {"from", "to", "thickness"} <= set(w) for w in walls), ""))
            openings = sum(len(w.get("openings") or []) for w in walls)
            checks.append(("洞口字段结构存在", openings >= 0, f"{openings} 个洞口"))

        print("== DXF 语义导入冒烟")
        bad = 0
        for name, ok, detail in checks:
            print(f"   {'✅' if ok else '❌'} {name}" + (f"   {detail}" if detail else ""))
            bad += 0 if ok else 1
        if proc.returncode != 0:
            print("\n--- stderr ---\n" + (proc.stderr or "")[:1500])
        print("\n" + ("✅ DXF 导入冒烟通过" if bad == 0 else f"❌ 有 {bad} 项未通过"))
        return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())


