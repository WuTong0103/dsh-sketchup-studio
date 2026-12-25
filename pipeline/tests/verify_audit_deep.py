#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_audit v2 离线回归：构件簇悬空/干涉聚合。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "build", "audit_deep.py")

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


def cluster(assembly, cid, faces, mn, mx):
    return [assembly, cid, faces, mn[0], mn[1], mn[2], mx[0], mx[1], mx[2]]


def main() -> int:
    snap = {
        "schema": "su.audit-deep-snapshot.v2",
        "clusters": [
            cluster("地面", 0, 10, [-100, -100, 0], [100, 100, 10]),
            cluster("落地台", 0, 10, [-20, -20, 10], [20, 20, 30]),
            cluster("悬空件", 0, 20, [50, 50, 60], [60, 60, 70]),
            cluster("重叠A", 0, 10, [-90, 80, 10], [-70, 100, 30]),
            cluster("重叠B", 0, 10, [-85, 85, 10], [-65, 105, 30]),
        ],
        "occlusion": [["front", "悬空件", 0, "地面", 120.5]],
        "lights": [["测试灯", 0.0, 0.0, 1.0, 90.0, 0, 0, 0]],
        "model_bbox": [-100, -100, 0, 100, 105, 70],
    }
    fd, p = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    out = p + ".out.json"
    try:
        r = subprocess.run([PY, SCRIPT, "--snapshot", p, "--json", "--out", out],
                           capture_output=True, text=True, encoding="utf-8")
        data = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
        print("[1] 合成构件簇")
        check("退出码 0", r.returncode == 0, r.stderr)
        check("对象数", data.get("objects") == 5, str(data.get("objects")))
        check("悬空 1", data.get("summary", {}).get("floating") == 1,
              str(data.get("summary")))
        check("干涉对 1", data.get("summary", {}).get("clash_pairs") == 1,
              str(data.get("summary")))
        check("遮挡候选 1", data.get("summary", {}).get("occluded") == 1,
              str(data.get("summary")))
        check("灯轴 1 条", data.get("summary", {}).get("lights_checked") == 1,
              str(data.get("summary")))
        check("灯轴偏轴 1", data.get("summary", {}).get("lights_off_axis") == 1,
              str(data.get("summary")))
        occ = [f for f in data.get("findings", []) if f["type"] == "occluded"]
        check("遮挡记录机位", bool(occ) and occ[0].get("camera") == "front",
              str(occ[:1]))
        check("schema v2", data.get("schema") == "su.audit.v2")
    finally:
        for x in (p, out):
            try:
                os.remove(x)
            except OSError:
                pass
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
