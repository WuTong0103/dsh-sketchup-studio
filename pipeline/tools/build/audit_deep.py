#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_audit v2：按“面连通分量”做深度体检。

v1 用顶层组 AABB，遇到“一个组里 8 盏灯/一排柱子”就会误报。
v2 先由 audit_deep.rb 把每个顶层组按面连通分量拆成构件簇，再做：
  * 悬空：按 assembly 检查是否有任何构件簇接触外部构件/地面；
  * 干涉：不同 assembly 的构件簇两两 AABB 相交；
  * 输出候选 + 证据，不直接改模型。

注意：
  * v2 仍是 AABB（构件簇级别），不是三角面精确碰撞；
  * 遮挡/灯轴检查尚未包含（需要 camera/raytest，后续版本）；
  * 同 assembly 内部的接触默认不报干涉，避免把正常装配当穿模。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SCHEMA = "su.audit.v2"


def _box(c):
    # [assembly, cid, faces, minx,miny,minz,maxx,maxy,maxz]
    return (c[3:6], c[6:9])


def _gaps(a, b):
    return [max(0.0, max(a[0][i], b[0][i]) - min(a[1][i], b[1][i])) for i in range(3)]


def _overlap(a, b):
    mn = [max(a[0][i], b[0][i]) for i in range(3)]
    mx = [min(a[1][i], b[1][i]) for i in range(3)]
    if any(mx[i] <= mn[i] for i in range(3)):
        return None
    return mn, mx, [mx[i] - mn[i] for i in range(3)]


def _union_box(boxes):
    mn = [min(b[0][i] for b in boxes) for i in range(3)]
    mx = [max(b[1][i] for b in boxes) for i in range(3)]
    return mn, mx


def _prefix(name: str):
    if not name or name.startswith("组#"):
        return None
    return name.split("-", 1)[0].split("_", 1)[0]


def _aggregate_occlusion(rows, snap):
    """把逐簇遮挡压成 assembly 级候选，过滤同装配/同前缀/贴面。"""
    totals = {}
    for r in rows:
        totals[r["assembly"]] = totals.get(r["assembly"], 0) + 1
    groups = {}
    raw = 0
    for o in snap.get("occlusion") or []:
        if len(o) >= 5:
            camera, assembly, cid, occluder, gap = o[0], o[1], o[2], o[3], o[4]
        elif len(o) >= 4:
            camera, assembly, cid, occluder, gap = None, o[0], o[1], o[2], o[3]
        else:
            continue
        raw += 1
        if assembly == occluder:
            continue
        p1, p2 = _prefix(assembly), _prefix(occluder)
        if p1 and p2 and p1 == p2:
            continue
        # 背景幕/后区墙/侧幕是天然遮挡，不当缺陷
        if p2 in ("BK",):
            continue
        if isinstance(gap, (int, float)) and gap < 50:
            continue
        key = (camera, assembly, occluder)
        item = groups.setdefault(key, {"count": 0, "max_gap": 0.0})
        item["count"] += 1
        item["max_gap"] = max(item["max_gap"], float(gap or 0))
    findings = []
    for (camera, assembly, occluder), item in groups.items():
        total = max(1, totals.get(assembly, 0))
        ratio = item["count"] / total
        if item["count"] < 1 or ratio < 0.5:
            continue
        findings.append({
            "type": "occluded",
            "severity": "warning",
            "confidence": "low",
            "camera": camera,
            "assembly": assembly,
            "object": assembly,
            "occluder": occluder,
            "cluster_count": item["count"],
            "cluster_total": total,
            "ratio": round(ratio, 3),
            "gap_mm": round(item["max_gap"], 1),
            "message": f"{assembly} 在 {camera or '当前'} 机位有 "
                       f"{item['count']}/{total} 个构件簇被 {occluder} 遮挡"
                       f"（{ratio:.0%}，最大提前 {item['max_gap']:.1f} mm）",
        })
    findings.sort(key=lambda x: (-x["ratio"], -x["gap_mm"]))
    return findings, raw


def audit_snapshot(snap: dict, support_tol=5.0, clash_min=1.0,
                   max_findings=200, include_assembly=False,
                   occlusion_enabled=True):
    raw = snap.get("clusters") or []
    rows = []
    for c in raw:
        if len(c) < 9:
            continue
        b = _box(c)
        rows.append({"assembly": str(c[0]), "cid": int(c[1]), "faces": int(c[2]),
                     "box": b, "name": f"{c[0]}#{c[1] + 1}"})
    if not rows:
        return {"schema": SCHEMA, "objects": 0, "findings": [],
                "summary": {"floating": 0, "clashes": 0},
                "warnings": ["没有构件簇；检查 audit_deep.rb 输出"]}

    zmin = min(r["box"][0][2] for r in rows)
    assemblies = {}
    for r in rows:
        assemblies.setdefault(r["assembly"], []).append(r)
    for a, rs in assemblies.items():
        for r in rs:
            r["assembly_box"] = _union_box([x["box"] for x in rs])

    findings = []
    floating = 0
    for a, rs in assemblies.items():
        abox = rs[0]["assembly_box"]
        grounded = abox[0][2] <= zmin + support_tol
        if grounded:
            continue
        touched = False
        for r in rs:
            for other in rows:
                if other["assembly"] == a:
                    continue
                if all(g <= support_tol for g in _gaps(r["box"], other["box"])):
                    touched = True
                    break
            if touched:
                break
        if touched:
            continue
        # 找不到外部接触：报 assembly 级悬空
        floating += 1
        findings.append({
            "type": "floating",
            "severity": "warning",
            "confidence": "low",
            "assembly": a,
            "object": a,
            "bbox_mm": [round(v, 1) for v in (abox[0] + abox[1])],
            "clusters": len(rs),
            "message": f"{a} 的 {len(rs)} 个构件簇都没有接触外部构件或地面（AABB 候选）",
        })

    # 干涉：不同 assembly 的簇两两比较；同一 assembly 默认跳过
    candidates = []
    assembly_skipped = 0
    prefix_skipped = 0
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a, b = rows[i], rows[j]
            if a["assembly"] == b["assembly"] and not include_assembly:
                assembly_skipped += 1
                continue
            p1, p2 = _prefix(a["assembly"]), _prefix(b["assembly"])
            if not include_assembly and p1 and p1 == p2:
                prefix_skipped += 1
                continue
            ov = _overlap(a["box"], b["box"])
            if not ov:
                continue
            vol = ov[2][0] * ov[2][1] * ov[2][2]
            if vol < clash_min:
                continue
            v1 = max(1.0, (a["box"][1][0] - a["box"][0][0]) *
                     (a["box"][1][1] - a["box"][0][1]) *
                     (a["box"][1][2] - a["box"][0][2]))
            v2 = max(1.0, (b["box"][1][0] - b["box"][0][0]) *
                     (b["box"][1][1] - b["box"][0][1]) *
                     (b["box"][1][2] - b["box"][0][2]))
            ratio = vol / min(v1, v2)
            if ratio < 0.02:
                continue
            candidates.append({
                "type": "clash",
                "severity": "warning",
                "confidence": "low",
                "objects": [a["name"], b["name"]],
                "assemblies": [a["assembly"], b["assembly"]],
                "overlap_mm": [round(v, 2) for v in ov[2]],
                "volume_mm3": round(vol, 1),
                "overlap_ratio": round(ratio, 3),
                "face_counts": [a["faces"], b["faces"]],
                "message": f"{a['name']} ↔ {b['name']} 重叠 "
                           f"{ov[2][0]:.0f}×{ov[2][1]:.0f}×{ov[2][2]:.0f} mm（构件簇 AABB 候选）",
            })

    # 同一对 assembly 聚合成一条，避免 100+ 条刷屏；细节放 samples
    by_pair = {}
    for c in candidates:
        key = tuple(sorted(c["assemblies"]))
        by_pair.setdefault(key, []).append(c)
    clash_findings = []
    for pair, arr in by_pair.items():
        arr.sort(key=lambda x: x["volume_mm3"], reverse=True)
        top = arr[0]
        clash_findings.append({
            "type": "clash",
            "severity": "warning",
            "confidence": "low",
            "assemblies": list(pair),
            "cluster_pairs": len(arr),
            "max_overlap_mm": top["overlap_mm"],
            "max_volume_mm3": top["volume_mm3"],
            "samples": [
                {"objects": x["objects"], "overlap_mm": x["overlap_mm"],
                 "volume_mm3": x["volume_mm3"]}
                for x in arr[:3]
            ],
            "message": f"{pair[0]} ↔ {pair[1]}：{len(arr)} 对构件簇 AABB 重叠，"
                       f"最大 {top['overlap_mm'][0]:.0f}×{top['overlap_mm'][1]:.0f}×"
                       f"{top['overlap_mm'][2]:.0f} mm（候选，需人工确认）",
        })
    findings.extend(clash_findings)

    occluded = 0
    occlusion_events = 0
    if occlusion_enabled:
        occ_findings, occlusion_events = _aggregate_occlusion(rows, snap)
        findings.extend(occ_findings)
        occluded = len(occ_findings)

    lights = []
    for l in snap.get("lights") or []:
        if len(l) < 8:
            continue
        lights.append({
            "assembly": l[0],
            "axis_world": l[1:4],
            "angle_to_stage_center_deg": l[4],
            "center_mm": l[5:8],
            "note": "由组 transformation.zaxis 推断；不是灯具光学轴",
        })
    lights_off_axis = sum(1 for l in lights
                          if isinstance(l.get("angle_to_stage_center_deg"), (int, float))
                          and l["angle_to_stage_center_deg"] > 60)

    findings.sort(key=lambda f: (0 if f["severity"] == "error" else 1,
                                 -f.get("max_volume_mm3", 0)))
    findings = findings[:max_findings]
    return {
        "schema": SCHEMA,
        "method": "face-connected clusters + AABB + camera raycast",
        "objects": len(rows),
        "assemblies": len(assemblies),
        "model_z_range_mm": [round(zmin, 2),
                             round(max(r["box"][1][2] for r in rows), 2)],
        "tolerances": {"support_mm": support_tol, "clash_min_mm3": clash_min},
        "findings": findings,
        "lights": lights[:200],
        "summary": {
            "floating": floating,
            "clash_pairs": len(clash_findings),
            "clash_cluster_pairs": len(candidates),
            "occluded": occluded,
            "occlusion_events": occlusion_events,
            "lights_checked": len(lights),
            "lights_off_axis": lights_off_axis,
            "assembly_pairs_skipped": assembly_skipped,
            "prefix_pairs_skipped": prefix_skipped,
        },
        "warnings": [
            "v2 用面连通分量拆簇，仍是 AABB，不是三角面精确碰撞",
            "同 assembly / 同前缀装配内部接触默认跳过；--include-assembly 可打开",
            "干涉按 assembly 对聚合（cluster_pairs 是原始簇对数），需人工确认",
            "遮挡用当前相机 + Model#raytest；灯轴由 transformation.zaxis 推断，需人工核对",
        ],
    }


def _camera_ruby(name, eye, target, fov=35.0):
    return f"""
v = Sketchup.active_model.active_view
cam = v.camera
cam.set([{eye[0]}.mm, {eye[1]}.mm, {eye[2]}.mm],
        [{target[0]}.mm, {target[1]}.mm, {target[2]}.mm], [0, 0, 1])
cam.fov = {fov}
v.invalidate
"""


def _snapshot(c, code, prefix, occlusion):
    r = c.ruby(prefix + code, undo=False, op_name="audit deep read", timeout=180)
    res = r.get("result") if isinstance(r, dict) else None
    if not isinstance(res, dict):
        raise RuntimeError(f"桥没有返回快照：{r}")
    if res.get("error"):
        raise RuntimeError(f"{res['error']}\n{res.get('backtrace')}")
    return res


def load_live(occlusion: bool = True, cameras=None):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from sk_client import SC
    ruby_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "audit_deep.rb")
    code = open(ruby_path, encoding="utf-8").read()
    prefix = f"$audit_occlusion = {'true' if occlusion else 'false'}\n"
    c = SC(timeout=180)

    original = None
    try:
        info = c.info(scope="top", limit=1, timeout=30)
        original = info.get("camera") if isinstance(info, dict) else None
    except Exception:
        pass

    # 多机位默认：观众正面 + 当前机位（通常是 3/4 hero）；
    # back/side 会把后墙、侧幕当遮挡，噪声大，不作为默认。
    if cameras is None and occlusion:
        cameras = [("front", (0, -18000, 4500), (0, 0, 4500))]
        if original and original.get("eye_mm") and original.get("target_mm"):
            cameras.append(("hero", tuple(original["eye_mm"]),
                            tuple(original["target_mm"])))
    try:
        if not cameras:
            return _snapshot(c, code, prefix, occlusion)
        first = None
        merged = []
        for item in cameras:
            name, eye, target = item
            c.ruby(_camera_ruby(name, eye, target), undo=False, timeout=30)
            snap = _snapshot(c, code, prefix, occlusion)
            if first is None:
                first = snap
            for o in snap.get("occlusion") or []:
                merged.append([name] + list(o))
        if first is None:
            raise RuntimeError("多机位快照全部失败")
        first["occlusion"] = merged
        first["cameras"] = [x[0] for x in cameras]
        return first
    finally:
        if original:
            try:
                eye = original.get("eye_mm") or [0, -18000, 4500]
                target = original.get("target_mm") or [0, 0, 4500]
                c.ruby(_camera_ruby("restore", eye, target,
                                   original.get("fov") or 35.0),
                       undo=False, timeout=30)
            except Exception:
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="su_audit v2：构件簇深度体检")
    ap.add_argument("--snapshot", help="离线快照 JSON（audit_deep.rb 的 result）")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--support-tol", type=float, default=5.0)
    ap.add_argument("--clash-min", type=float, default=1.0)
    ap.add_argument("--max-findings", type=int, default=200)
    ap.add_argument("--include-assembly", action="store_true")
    ap.add_argument("--no-occlusion", action="store_true",
                    help="跳过相机遮挡 raycast（快照/性能调试）")
    ap.add_argument("--single-camera", action="store_true",
                    help="只测当前机位（默认 front/side/back 三机位）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if bool(args.snapshot) == bool(args.live):
        print("--snapshot 和 --live 必须二选一", file=sys.stderr)
        return 2
    if args.snapshot:
        with open(args.snapshot, encoding="utf-8") as f:
            data = json.load(f)
        # 兼容完整 result 或只含 clusters 的对象
        snap = data.get("result", data) if isinstance(data, dict) else {}
    else:
        try:
            snap = load_live(occlusion=not args.no_occlusion,
                             cameras=[] if args.single_camera else None)
        except Exception as e:
            print(f"无法读取深度快照：{type(e).__name__}: {e}", file=sys.stderr)
            print("先打开 SketchUp / 确认桥在线", file=sys.stderr)
            return 3
    r = audit_snapshot(snap, args.support_tol, args.clash_min,
                       args.max_findings, args.include_assembly,
                       occlusion_enabled=not args.no_occlusion)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
    else:
        print(f"=== su_audit v2：{r['objects']} 个簇 / {r['assemblies']} 个 assembly ===")
        print("summary:", r["summary"])
        for f in r["findings"]:
            print(f"  ⚠ [{f['type']}] {f['message']}")
        for w in r["warnings"]:
            print("  ⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
