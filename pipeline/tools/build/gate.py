#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""建模前的可选闸门：调用 preflight.py，失败就拒绝进入建模。

用法（在 build_from_json.py / build_facade.py 里）：
    from gate import require_preflight
    require_preflight(args.brief)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PREFLIGHT = os.path.join(HERE, "preflight.py")


def run_preflight(brief_path: str, live: bool = True, timeout: float = 90.0):
    if not brief_path:
        return None
    cmd = [sys.executable, PREFLIGHT, "--brief", brief_path, "--json"]
    cmd.append("--live" if live else "--no-live")
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       timeout=timeout)
    try:
        report = json.loads(p.stdout)
    except Exception:
        print("[preflight] 无法解析报告；stdout/stderr 如下：", file=sys.stderr)
        print(p.stdout[-2000:], file=sys.stderr)
        print(p.stderr[-2000:], file=sys.stderr)
        raise SystemExit(3)
    return report


def require_preflight(brief_path: str, live: bool = True):
    """brief 为空 → 跳过（保持旧调用兼容）；失败 → SystemExit(2)。"""
    if not brief_path:
        return None
    report = run_preflight(brief_path, live=live)
    overall = report.get("overall")
    print(f"[preflight] {brief_path}: {overall} "
          f"(checks={report.get('summary', {}).get('checks')}, "
          f"failed={report.get('summary', {}).get('failed')})")
    for c in report.get("checks", []):
        if c.get("status") == "fail":
            print(f"  ❌ {c.get('id')}: {c.get('message')}", file=sys.stderr)
    for w in report.get("warnings", []):
        print(f"  ⚠ {w.get('id')}: {w.get('message')}", file=sys.stderr)
    if overall == "fail":
        print("[preflight] 闸门拒绝建模：先修 brief/模型，或显式移除 --brief", file=sys.stderr)
        raise SystemExit(2)
    return report
