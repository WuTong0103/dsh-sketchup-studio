#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ODA 转换包装回归（需要 vendor/oda 或 Program Files）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "cad", "oda_convert.py")
ROOT = os.path.dirname(PIPELINE)
EXE = os.path.join(ROOT, "vendor", "oda", "app", "ODAFileConverter.exe")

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
    if not os.path.exists(EXE):
        print("  SKIP ODA 未安装")
        return 0
    tmp = tempfile.mkdtemp(prefix="oda-test-", dir=os.path.dirname(PIPELINE))
    src = os.path.join(tmp, "in.dxf")
    with open(src, "w", encoding="ascii") as f:
        f.write("0\nSECTION\n2\nENTITIES\n0\nLWPOLYLINE\n8\n0\n90\n2\n70\n1\n"
                "10\n0\n20\n0\n10\n1000\n20\n1000\n0\nENDSEC\n0\nEOF\n")
    out = os.path.join(tmp, "out")
    p = subprocess.run([PY, SCRIPT, src, "--out-dir", out, "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    try:
        d = json.loads(p.stdout)
    except Exception:
        d = {}
    print("[1] DXF 版本转换")
    check("退出码 0", p.returncode == 0, p.stderr[-800:])
    check("schema", d.get("schema") == "su.oda-convert.v1")
    check("有输出", bool(d.get("outputs")), str(d.get("outputs")))
    check("输出存在", any(os.path.exists(x.get("path", "")) for x in d.get("outputs") or []))
    check("有 ACIS 边界提示", "ACIS" in (d.get("warning") or ""))
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
