#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""asset_import 离线回归：brief 校验 + 导入计划（不执行 --live）。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "asset", "asset_import.py")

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


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="asset-import-")
    obj = os.path.join(tmp, "cube.obj")
    with open(obj, "w", encoding="utf-8") as f:
        f.write("o cube\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n")
    brief = {
        "schema": "su.asset-brief.v1",
        "name": "测试立方体",
        "category": "prop",
        "style": "test",
        "quantity": 1,
        "dimensions_mm": [1000, 1000, 1000],
        "placement": {"anchor": "floor", "support": "floor",
                      "rotation_deg": 0, "position_mm": [0, 0, 0]},
        "license": {"type": "CC0-1.0", "commercial_ok": True,
                    "source_url": "https://example.com/cube", "author": "test"},
        "source_mode": "import",
        "source": {"url": "https://example.com/cube.obj", "format": "obj",
                   "sha256": sha(obj), "file": "cube.obj"},
        "poly_budget": 12,
        "notes": "测试用；无真实资产",
    }
    bp = os.path.join(tmp, "asset_brief.json")
    with open(bp, "w", encoding="utf-8") as f:
        json.dump(brief, f, ensure_ascii=False)

    p = subprocess.run([PY, SCRIPT, bp, "--json"], capture_output=True,
                       text=True, encoding="utf-8")
    try:
        data = json.loads(p.stdout)
    except Exception:
        data = {}
    print("[1] 导入计划")
    check("退出码 0", p.returncode == 0, p.stderr[-500:])
    check("status planned", data.get("status") == "planned", str(data.get("errors")))
    check("有 file", data.get("file") == obj)
    check("有 steps", bool(data.get("steps")))
    check("sha 一致", data.get("sha256") == sha(obj))

    print("[2] 源文件缺失")
    brief2 = json.loads(json.dumps(brief))
    brief2["source"]["file"] = "missing.obj"
    bp2 = os.path.join(tmp, "bad.json")
    with open(bp2, "w", encoding="utf-8") as f:
        json.dump(brief2, f, ensure_ascii=False)
    p2 = subprocess.run([PY, SCRIPT, bp2, "--json"], capture_output=True,
                        text=True, encoding="utf-8")
    try:
        d2 = json.loads(p2.stdout)
    except Exception:
        d2 = {}
    check("退出码 1", p2.returncode == 1, p2.stdout[-500:])
    check("status invalid", d2.get("status") == "invalid")
    check("有错误", bool(d2.get("errors")))

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
