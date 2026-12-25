#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ortho.json → facade JSON 回归。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
ORTHO = os.path.join(PIPELINE, "tools", "cad", "dxf_ortho.py")
BUILD = os.path.join(PIPELINE, "tools", "cad", "ortho_to_facade.py")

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


def run(dxf):
    fd, o = tempfile.mkstemp(suffix=".ortho.json")
    os.close(fd)
    fd, f = tempfile.mkstemp(suffix=".facade.json")
    os.close(fd)
    p1 = subprocess.run([PY, ORTHO, dxf, "--json", "--out", o],
                        capture_output=True, text=True, encoding="utf-8")
    p2 = subprocess.run([PY, BUILD, o, "--out", f],
                        capture_output=True, text=True, encoding="utf-8")
    data = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
    for x in (o, f):
        try:
            os.remove(x)
        except OSError:
            pass
    return p1, p2, data


def main() -> int:
    big = os.environ.get("SU_TEST_DXF_ORTHO", "")
    if big and os.path.exists(big):
        print("[1] 实际三视图 → facade 候选")
        p1, p2, d = run(big)
        check("ortho 退出码 0", p1.returncode == 0, p1.stderr[-800:])
        check("facade 退出码 0", p2.returncode == 0, p2.stderr[-800:])
        check("schema", d.get("schema") == "su.ortho-facade.v1")
        check("有 masses", len(d.get("masses") or []) >= 1, str(d.get("masses")))
        check("有 fixtures", len(d.get("fixtures") or []) >= 1, str(d.get("fixtures")))
        check("有 assumptions/questions",
              bool(d.get("assumptions")) and bool(d.get("questions")))
        check("每个 mass 有 x/y/z",
              all(all(k in m for k in ("x0", "x1", "y0", "y1", "z0", "z1"))
                  for m in d.get("masses", [])))
    else:
        print("  SKIP 实际三视图不存在")

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
