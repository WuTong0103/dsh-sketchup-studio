#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端三角面级 audit：

  1. 通过桥执行 audit_mesh.rb，拿每个顶层组装的世界坐标三角形；
  2. 写 snapshot JSON；
  3. 调 mesh_collision.py（trimesh + FCL）做精确相交；
  4. 汇总 AABB/精确两套结果。

只读，不修改 SketchUp 模型。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile


def _pipeline_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="三角面级精确碰撞（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default="", help="碰撞报告 JSON 输出路径")
    ap.add_argument("--snapshot-out", default="", help="三角形快照 JSON 输出路径")
    ap.add_argument("--min-triangles", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args(argv)

    root = _pipeline_root()
    sys.path.insert(0, root)
    try:
        from sk_client import SC
    except Exception as e:
        print(f"无法导入桥客户端：{e}", file=sys.stderr)
        return 2

    rb = os.path.join(root, "audit_mesh.rb")
    with open(rb, encoding="utf-8") as f:
        code = f.read()
    try:
        res = SC(timeout=args.timeout).ruby(code, undo=False, timeout=args.timeout)
    except Exception as e:
        print(f"桥执行失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    snap = res.get("result") if isinstance(res, dict) else None
    if not isinstance(snap, dict) or snap.get("error"):
        print(f"快照失败：{(snap or {}).get('error') or res}", file=sys.stderr)
        return 2

    snap_path = args.snapshot_out or os.path.join(
        tempfile.gettempdir(), "dsh_mesh_snapshot.json")
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)

    out = args.out or os.path.join(os.path.dirname(snap_path), "mesh_collision.json")
    mc = os.path.join(root, "tools", "audit", "mesh_collision.py")
    r = subprocess.run([sys.executable, mc, snap_path, "--json", "--out", out,
                        "--min-triangles", str(args.min_triangles)],
                       capture_output=True, text=True, encoding="utf-8")
    try:
        report = json.loads(r.stdout)
    except Exception:
        print(f"碰撞脚本失败 rc={r.returncode}\n{r.stderr[-3000:]}", file=sys.stderr)
        return 2

    summary = {
        "schema": "su.audit-exact.v1",
        "snapshot": snap_path,
        "report": out,
        "groups": report.get("groups"),
        "triangles": report.get("triangles"),
        "checked_pairs": report.get("checked_pairs"),
        "collision_count": report.get("collision_count"),
        "collisions": report.get("collisions"),
        "warnings": snap.get("warnings") or [],
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.json:
        print(text)
    else:
        print(f"groups={summary['groups']} triangles={summary['triangles']} "
              f"pairs={summary['checked_pairs']} collisions={summary['collision_count']}")
        for c in summary["collisions"] or []:
            print(f"  ⚠ {c.get('a')} ↔ {c.get('b')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
