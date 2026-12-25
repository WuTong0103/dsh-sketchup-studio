#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mesh_check 冒烟：cube mesh JSON → trimesh 体检。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "audit", "mesh_check.py")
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


def main() -> int:
    if not os.path.exists(VENV):
        print("  SKIP .venv/trimesh 未安装")
        return 0
    verts = [[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0],
             [0, 0, 10], [10, 0, 10], [10, 10, 10], [0, 10, 10]]
    faces = [[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6],
             [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
             [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0]]
    mesh = {"vertices": verts, "groups": [{"layer": "cube", "material": "M",
                                            "faces": faces}],
            "counts": {"vertices": 8, "faces": 12, "layers": 1}}
    fd, p = tempfile.mkstemp(suffix=".mesh.json")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(mesh, f)
    try:
        r = subprocess.run([PY, SCRIPT, p, "--json"], capture_output=True,
                           text=True, encoding="utf-8")
        try:
            d = json.loads(r.stdout)
        except Exception:
            d = {}
        print("[1] cube mesh")
        check("退出码 0", r.returncode == 0, r.stderr[-800:])
        check("schema", d.get("schema") == "su.mesh-audit.v1")
        st = d.get("stats") or {}
        check("8 顶点", st.get("vertices") == 8, str(st))
        check("12 面", st.get("faces") == 12, str(st))
        check("watertight", st.get("watertight") is True, str(st))
        check("无退化面", st.get("degenerate_faces") == 0, str(st))
    finally:
        os.remove(p)
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
