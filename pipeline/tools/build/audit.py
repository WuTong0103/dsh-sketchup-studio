#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_audit v1：建模后的“盲区体检”。

对应四象限协议里的“盲区 → 开放区”：插件先说出用户没看出来的问题，
而不是等用户说“这里悬空/冲突/不对称”。

v1 只做**顶层组/组件**的 AABB 近似检查，明确标注近似边界：
  * 悬空：找上方/下方最近的水平重叠构件，报告垂直间隙；
  * 干涉：成对 AABB 相交，报告重叠体积/深度；
  * 对称：按中轴找镜像候选，报告位置/尺寸偏差。

不做：曲面精确碰撞、遮挡、灯光朝向、嵌套构件内部检查（后续版本）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys


SCHEMA = "su.audit.v1"


def _rows(info: dict) -> list[dict]:
    return [r for r in (info.get("entities") or []) if isinstance(r, dict)]


def _box(row: dict):
    mn = row.get("min_mm")
    sz = row.get("size_mm")
    if not (isinstance(mn, (list, tuple)) and len(mn) >= 3 and
            isinstance(sz, (list, tuple)) and len(sz) >= 3):
        return None
    return ([float(mn[i]) for i in range(3)],
            [float(mn[i]) + float(sz[i]) for i in range(3)])


def _name(row: dict) -> str:
    return str(row.get("name") or row.get("definition") or
               f"{row.get('type', '?')}#{row.get('id', '?')}")


def _overlap(a, b):
    mn = [max(a[0][i], b[0][i]) for i in range(3)]
    mx = [min(a[1][i], b[1][i]) for i in range(3)]
    if any(mx[i] <= mn[i] for i in range(3)):
        return None
    return mn, mx, [mx[i] - mn[i] for i in range(3)]


def _horizontal_overlap(a, b) -> bool:
    ox = min(a[1][0], b[1][0]) - max(a[0][0], b[0][0])
    oy = min(a[1][1], b[1][1]) - max(a[0][1], b[0][1])
    return ox > 0 and oy > 0


def _gaps(a, b):
    """两个 AABB 在 x/y/z 上的正间隔；相交/接触则为 0。"""
    return [max(0.0, max(a[0][i], b[0][i]) - min(a[1][i], b[1][i])) for i in range(3)]


def _prefix(name: str):
    if not name or name.startswith("组#"):
        return None
    return name.split("-", 1)[0].split("_", 1)[0]


def audit(info: dict, status: dict | None = None,
          support_tol=5.0, clash_min=1.0, sym_tol=5.0,
          max_findings=200, include_assembly=False):
    rows = []
    for r in _rows(info):
        b = _box(r)
        if b:
            rows.append((r, b))
    if not rows:
        return {
            "schema": SCHEMA, "objects": 0, "findings": [],
            "summary": {"floating": 0, "clashes": 0, "symmetry": 0},
            "warnings": ["没有可检查的顶层组/组件（需要 min_mm/size_mm）"],
        }

    zmin = min(b[0][2] for _, b in rows)
    zmax = max(b[1][2] for _, b in rows)
    mxmin = min(b[0][0] for _, b in rows)
    mxmax = max(b[1][0] for _, b in rows)
    mymin = min(b[0][1] for _, b in rows)
    mymax = max(b[1][1] for _, b in rows)
    mw, md, mh = mxmax - mxmin, mymax - mymin, zmax - zmin
    mvol = max(1.0, mw * md * mh)
    findings = []
    containers = set()
    for idx, (r, b) in enumerate(rows):
        w, d, h = b[1][0] - b[0][0], b[1][1] - b[0][1], b[1][2] - b[0][2]
        vol = max(0.0, w * d * h)
        if (w >= 0.8 * mw and (d >= 0.5 * md or h >= 0.5 * mh)) or vol >= 0.2 * mvol:
            containers.add(idx)

    # 悬空：先看是否与任何构件接触/嵌入（支持侧挂、吊挂、落地）；
    # 都不接触时，再报最近的上/下支撑候选。
    for idx, (r, b) in enumerate(rows):
        if idx in containers:
            continue
        touching = False
        for j, (r2, b2) in enumerate(rows):
            if j == idx:
                continue
            if all(g <= support_tol for g in _gaps(b, b2)):
                touching = True
                break
        grounded = b[0][2] <= zmin + support_tol
        if touching or grounded:
            continue
        best = None
        for j, (r2, b2) in enumerate(rows):
            if j == idx or not _horizontal_overlap(b, b2):
                continue
            if b2[1][2] <= b[0][2] + support_tol:
                gap = max(0.0, b[0][2] - b2[1][2])
                kind = "below"
            elif b2[0][2] >= b[1][2] - support_tol:
                gap = max(0.0, b2[0][2] - b[1][2])
                kind = "above"
            else:
                continue
            if best is None or gap < best[1]:
                best = (_name(r2), gap, kind, b2)
        if best is None:
            findings.append({
                "type": "floating",
                "severity": "warning",
                "confidence": "low",
                "object": _name(r),
                "support": None,
                "gap_mm": None,
                "message": f"{_name(r)} 没有水平重叠的上/下支撑，且不落地（AABB 候选）",
            })
        elif best[1] > support_tol:
            findings.append({
                "type": "floating",
                "severity": "warning",
                "confidence": "low",
                "object": _name(r),
                "support": best[0],
                "gap_mm": round(best[1], 2),
                "message": f"{_name(r)} 离最近支撑 {best[1]:.1f} mm（{best[0]}，{best[2]}；AABB 候选）",
            })

    # 干涉：只报非容器组之间的 AABB 重叠，且按较小物体体积比过滤
    assembly_skipped = 0
    for i in range(len(rows)):
        if i in containers:
            continue
        for j in range(i + 1, len(rows)):
            if j in containers:
                continue
            r1, b1 = rows[i]
            r2, b2 = rows[j]
            p1, p2 = _prefix(_name(r1)), _prefix(_name(r2))
            if not include_assembly and p1 and p1 == p2:
                assembly_skipped += 1
                continue
            ov = _overlap(b1, b2)
            if not ov:
                continue
            vol = ov[2][0] * ov[2][1] * ov[2][2]
            if vol < clash_min:
                continue
            v1 = max(1.0, (b1[1][0] - b1[0][0]) * (b1[1][1] - b1[0][1]) * (b1[1][2] - b1[0][2]))
            v2 = max(1.0, (b2[1][0] - b2[0][0]) * (b2[1][1] - b2[0][1]) * (b2[1][2] - b2[0][2]))
            ratio = vol / min(v1, v2)
            if ratio < 0.02:
                continue
            # 一个物体几乎完全包住另一个：更像容器/装配关系，不报硬冲突
            if ratio > 0.95 and max(v1, v2) / min(v1, v2) > 4:
                continue
            findings.append({
                "type": "clash",
                "severity": "warning",
                "confidence": "low",
                "objects": [_name(r1), _name(r2)],
                "overlap_mm": [round(v, 2) for v in ov[2]],
                "volume_mm3": round(vol, 1),
                "overlap_ratio": round(ratio, 3),
                "message": f"{_name(r1)} ↔ {_name(r2)} 重叠 {ov[2][0]:.0f}×{ov[2][1]:.0f}×{ov[2][2]:.0f} mm（AABB 候选）",
            })

    # 对称：以模型包围盒 X 中轴为镜面，找镜像候选
    cx = (min(b[0][0] for _, b in rows) + max(b[1][0] for _, b in rows)) / 2.0
    sym_rows = []
    for r, b in rows:
        c = ((b[0][0] + b[1][0]) / 2.0, (b[0][1] + b[1][1]) / 2.0, (b[0][2] + b[1][2]) / 2.0)
        sym_rows.append((r, b, c))
    used = set()
    for i, (r, b, c) in enumerate(sym_rows):
        if i in used:
            continue
        target = (2 * cx - c[0], c[1], c[2])
        best = None
        for j, (r2, b2, c2) in enumerate(sym_rows):
            if j == i or j in used:
                continue
            d = abs(c2[0] - target[0]) + abs(c2[1] - target[1]) + abs(c2[2] - target[2])
            if d < sym_tol * 3 and (best is None or d < best[0]):
                best = (d, j, r2, b2, c2)
        if not best:
            continue
        d, j, r2, b2, c2 = best
        used.add(i)
        used.add(j)
        dx = abs(b[1][0] - b[0][0] - (b2[1][0] - b2[0][0]))
        dz = abs(c[2] - c2[2])
        if dx > sym_tol or dz > sym_tol:
            findings.append({
                "type": "symmetry",
                "severity": "warning",
                "objects": [_name(r), _name(r2)],
                "size_dx_mm": round(dx, 2),
                "z_delta_mm": round(dz, 2),
                "message": f"{_name(r)} ↔ {_name(r2)} 镜像偏差：宽度 {dx:.1f} mm，高度 {dz:.1f} mm",
            })

    # 只保留最有用的前 N 条，按 severity + type 排序
    sev = {"error": 0, "warning": 1}
    findings.sort(key=lambda f: (sev.get(f.get("severity"), 9), f.get("type")))
    findings = findings[:max_findings]
    return {
        "schema": SCHEMA,
        "objects": len(rows),
        "model_z_range_mm": [round(zmin, 2), round(zmax, 2)],
        "tolerances": {"support_mm": support_tol, "clash_min_mm3": clash_min,
                       "symmetry_mm": sym_tol},
        "findings": findings,
        "summary": {
            "floating": sum(1 for f in findings if f["type"] == "floating"),
            "clashes": sum(1 for f in findings if f["type"] == "clash"),
            "symmetry": sum(1 for f in findings if f["type"] == "symmetry"),
            "containers_skipped": len(containers),
            "assembly_pairs_skipped": assembly_skipped,
        },
        "containers_skipped": [_name(rows[i][0]) for i in sorted(containers)],
        "warnings": [
            "v1 只检查顶层组/组件的 AABB；大包围盒装配组会跳过（containers_skipped）",
            "悬空/干涉均为 AABB 候选（confidence=low），需结合构件内部几何人工确认",
            "曲面精确碰撞、遮挡、灯光朝向未覆盖",
        ],
    }


def load_live():
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from sk_client import SC
    c = SC(timeout=60)
    return c.info(scope="top", limit=5000), c.status()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="建模后盲区体检（v1：顶层 AABB）")
    ap.add_argument("--model-json", help="离线模型快照（info/status）")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--support-tol", type=float, default=5.0)
    ap.add_argument("--clash-min", type=float, default=1.0)
    ap.add_argument("--sym-tol", type=float, default=5.0)
    ap.add_argument("--max-findings", type=int, default=200)
    ap.add_argument("--include-assembly", action="store_true",
                    help="也报同前缀装配组内部的 AABB 重叠（默认跳过）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if bool(args.model_json) == bool(args.live):
        print("--model-json 和 --live 必须二选一", file=sys.stderr)
        return 2
    if args.model_json:
        with open(args.model_json, encoding="utf-8") as f:
            data = json.load(f)
        info = data.get("info") or {}
        status = data.get("status") or {}
    else:
        info, status = load_live()
    r = audit(info, status, args.support_tol, args.clash_min, args.sym_tol,
              args.max_findings, args.include_assembly)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
    else:
        print(f"=== su_audit：{r['objects']} 个顶层对象 ===")
        print("summary:", r["summary"])
        for f in r["findings"]:
            mark = "❌" if f["severity"] == "error" else "⚠"
            print(f"  {mark} [{f['type']}] {f['message']}")
        for w in r.get("warnings", []):
            print("  ⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
