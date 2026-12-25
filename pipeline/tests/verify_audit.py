#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_audit v1 离线回归：悬空/干涉/对称的合成几何。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "build", "audit.py")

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


def row(name, mn, size):
    return {"name": name, "type": "Group", "id": name,
            "min_mm": mn, "size_mm": size}


def main() -> int:
    info = {
        "entities": [
            row("地面", [-100, -100, 0], [200, 200, 10]),
            row("落地台", [-20, -20, 10], [40, 40, 10]),
            row("悬空箱", [50, 50, 40], [10, 10, 10]),
            row("左灯", [-30, 20, 10], [10, 10, 20]),
            row("右灯", [20, 20, 30], [10, 10, 20]),
            row("重叠A", [-90, 80, 10], [20, 20, 20]),
            row("重叠B", [-85, 85, 10], [20, 20, 20]),
        ]
    }
    fd, p = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"info": info, "status": {}}, f, ensure_ascii=False)
    try:
        out = p + ".out.json"
        r = subprocess.run([PY, SCRIPT, "--model-json", p, "--json", "--out", out],
                           capture_output=True, text=True, encoding="utf-8")
        data = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
        print("[1] 合成模型")
        check("退出码 0", r.returncode == 0, r.stderr)
        check("有悬空", data.get("summary", {}).get("floating", 0) >= 1, str(data.get("summary")))
        check("有干涉", data.get("summary", {}).get("clashes", 0) >= 1, str(data.get("summary")))
        check("有对称偏差", data.get("summary", {}).get("symmetry", 0) >= 1, str(data.get("summary")))
        types = {f["type"] for f in data.get("findings", [])}
        check("findings 类型正确", types >= {"floating", "clash"}, str(types))
        if os.path.exists(out):
            os.remove(out)
    finally:
        os.remove(p)
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
