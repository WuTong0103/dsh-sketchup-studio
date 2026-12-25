#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dxf_ortho 离线回归：视图分组 + 角色 + 跨视图冲突。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "cad", "dxf_ortho.py")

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


def run(path):
    fd, out = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    p = subprocess.run([PY, SCRIPT, path, "--json", "--out", out],
                       capture_output=True, text=True, encoding="utf-8")
    data = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
    try:
        os.remove(out)
    except OSError:
        pass
    return p, data


def main() -> int:
    semantic = os.environ.get("SU_TEST_DXF_SEMANTIC", "")
    if semantic and os.path.exists(semantic):
        print("[1] semantic DXF（视图应落在 unassigned）")
        p, d = run(semantic)
        check("退出码 0", p.returncode == 0, p.stderr)
        check("schema", d.get("schema") == "dxf-universal.ortho.v1")
        check("无视图但有 unassigned", not d.get("views") and bool(d.get("unassigned")))
    else:
        print("  SKIP semantic DXF（可选，设置 SU_TEST_DXF_SEMANTIC）")

    big = os.environ.get("SU_TEST_DXF_ORTHO", "")
    if big and os.path.exists(big):
        print("[2] 正交三视图 DXF（可选 SU_TEST_DXF_ORTHO；应识别 front/top/right）")
        p, d = run(big)
        check("退出码 0", p.returncode == 0, p.stderr[-1000:])
        views = d.get("views") or {}
        check("有 front/top/right", {"front", "top", "right"} <= set(views), str(list(views)))
        total = sum(v.get("entities", 0) for v in views.values())
        check("实体总数 > 20000", total > 20000, str(total))
        check("有组件表", len(d.get("components") or []) > 0)
        check("有 roles", any((v.get("roles") or {}) for v in views.values()))
        check("JSON 可回读", d.get("source", "").endswith(".dxf"))
    else:
        print("  SKIP 三视图 DXF 不存在")

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
