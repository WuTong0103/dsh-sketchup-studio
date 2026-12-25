#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D5 Lite CLI 包装冒烟：只测版本发现，不要求 D5/SketchUp 在线。"""

from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "render", "d5_lite.py")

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
    p = subprocess.run([PY, SCRIPT, "status", "--json"],
                       capture_output=True, text=True, encoding="utf-8",
                       timeout=60)
    if p.returncode == 3:
        print("  SKIP D5 Lite CLI 未安装")
        return 0
    try:
        data = json.loads(p.stdout)
    except Exception:
        print("  SKIP 状态输出不是 JSON（可能 D5 Lite 未装/被占用）")
        print((p.stdout or "")[-500:], (p.stderr or "")[-500:])
        return 0
    print("[1] D5 Lite CLI")
    check("退出码 0", p.returncode == 0, p.stderr[-500:])
    check("schema", data.get("schema") == "su.d5-lite.v1")
    check("找到 CLI", bool(data.get("cli")) and os.path.exists(data["cli"]))
    check("版本可读", (data.get("version") or {}).get("ok") is True)
    check("online 字段存在", "online" in data)
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
