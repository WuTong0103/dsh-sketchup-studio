#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mesh_collision 冒烟：两个相交立方体 + 一个分离立方体。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "audit", "mesh_collision.py")
VENV = os.path.join(os.path.dirname(PIPELINE), ".venv", "Scripts", "python.exe")

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK  {name}")
    else:
        FAIL += 1
        print(f" FAIL {name}  {detail}")


def cube(ox, oy, oz, s=10):
    v = [[ox, oy, oz], [ox + s, oy, oz], [ox + s, oy + s, oz], [ox, oy + s, oz],
         [ox, oy, oz + s], [ox + s, oy, oz + s], [ox + s, oy + s, oz + s], [ox, oy + s, oz + s]]
    f = [[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6],
         [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
         [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0]]
    return [[v[i] for i in tri] for tri in f]


def main() -> int:
    if not os.path.exists(VENV):
        print("  SKIP .venv/python-fcl 未安装")
        return 0
    snap = {"schema": "su.mesh-snapshot.v1", "groups": [
        {"name": "A", "triangles": cube(0, 0, 0)},
        {"name": "B", "triangles": cube(5, 5, 0)},       # 与 A 相交
        {"name": "C", "triangles": cube(100, 0, 0)},     # 与 A/B 分离
    ], "counts": {}}
    fd, p = tempfile.mkstemp(suffix=".snapshot.json")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(snap, f)
    try:
        r = subprocess.run([PY, SCRIPT, p, "--json"], capture_output=True,
                           text=True, encoding="utf-8")
        try:
            d = json.loads(r.stdout)
        except Exception:
            d = {}
        print("[1] 两个立方体")
        check("退出码 0", r.returncode == 0, r.stderr[-800:])
        check("schema", d.get("schema") == "su.mesh-collision.v1")
        check("3 组", d.get("groups") == 3, str(d.get("groups")))
        check("恰好 1 对碰撞", d.get("collision_count") == 1, str(d.get("collisions")))
        names = sorted({x for c in d.get("collisions", []) for x in (c.get("a", ""), c.get("b", ""))})
        check("碰撞是 A/B", names == ["A", "B"], str(names))
    finally:
        os.remove(p)
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
