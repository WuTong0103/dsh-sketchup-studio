#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""舞台三视图 DXF → stage JSON（三视图平铺在同一模型空间的图纸）。

它做的事：
  1. 读 DXF 的 LWPOLYLINE 矩形（舞台图的构件基本都是矩形）；
  2. 按 x/y 的大间隙把模型空间切成 view 区域，识别 正立面 / 俯视 / 侧立面；
  3. 按图层（SCREEN / STRUCTURE / STAIR / LIGHTING）提取关键尺寸；
  4. 输出可被 build_facade.py 直接建的 stage JSON（单层台 + 台阶 + 景片 + 侧屏 + 桁架 + 灯）。

限定：
  · 只处理"三视图平铺在同一模型空间"的概念图；
  · 圆/弧会解析（灯位、弧形带）；INSERT 块展开支持基点/嵌套/缩放/旋转/MINSERT 阵列；
  · 三视图尺寸不自治时，以正立面优先，台阶进深取俯视。

用法：
    python tools/cad/stage_dxf.py 图纸.dxf --out stage.json
    python tools/cad/stage_dxf.py 图纸.dxf --report        # 只打印提取结果
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dxf_import import parse_dxf  # noqa: E402

LAYER_ORDER = ("SCREEN", "STRUCTURE", "STAIR", "LIGHTING", "OUTLINE")


def rect_of(e):
    if e.get("type") != "LWPOLYLINE":
        return None
    pts = e.get("pts") or []
    if len(pts) < 3:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if x1 - x0 < 100 or y1 - y0 < 100:
        return None
    return {
        "layer": e.get("layer", "0").upper(),
        "x0": round(x0, 3), "x1": round(x1, 3),
        "y0": round(y0, 3), "y1": round(y1, 3),
        "w": round(x1 - x0, 3), "h": round(y1 - y0, 3),
        "area": round((x1 - x0) * (y1 - y0), 3),
    }


def bands(values, gap=2500.0):
    """把区间 [lo,hi] 按 >gap 的空隙切成若干带。"""
    if not values:
        return []
    values = sorted(values)
    out = [list(values[0])]
    for lo, hi in values[1:]:
        if lo <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


def find_views(rects):
    xb = bands([(r["x0"], r["x1"]) for r in rects])
    yb = bands([(r["y0"], r["y1"]) for r in rects])
    regions = []
    for x0, x1 in xb:
        for y0, y1 in yb:
            mine = [r for r in rects
                    if x0 - 1 <= (r["x0"] + r["x1"]) / 2 <= x1 + 1
                    and y0 - 1 <= (r["y0"] + r["y1"]) / 2 <= y1 + 1]
            if not mine:
                continue
            regions.append({
                "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                "rects": mine,
                "big": max(mine, key=lambda r: r["area"]),
            })
    return regions


def pick_plan(regions):
    best = max(regions, key=lambda g: g["big"]["area"])
    if best["big"]["area"] < 10_000_000:  # <10 m² 肯定不是台面
        return None
    return best


def pick_front(regions, plan, plan_w):
    cands = []
    for g in regions:
        if g is plan:
            continue
        stairs = [r for r in g["rects"] if r["layer"] == "STAIR"]
        if not stairs:
            continue
        near = abs(g["big"]["w"] - plan_w) / plan_w < 0.15
        cands.append((len(stairs), near, g))
    if not cands:
        return None
    cands.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return cands[0][2]


def pick_side(regions, plan, front, plan_d):
    for g in regions:
        if g in (plan, front):
            continue
        if abs(g["big"]["w"] - plan_d) / plan_d < 0.2:
            return g
    rest = [g for g in regions if g not in (plan, front)]
    return max(rest, key=lambda g: g["big"]["area"]) if rest else None


def in_view(r, view):
    cx = (r["x0"] + r["x1"]) / 2
    cy = (r["y0"] + r["y1"]) / 2
    return view["x0"] - 1 <= cx <= view["x1"] + 1 and view["y0"] - 1 <= cy <= view["y1"] + 1


def rects_in(view, layer=None):
    return [r for r in view["rects"] if layer is None or r["layer"] == layer]



def _xf(pt, at, sx, sy, rot):
    x, y = pt
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return (at[0] + sx * x * c - sy * y * s,
            at[1] + sx * x * s + sy * y * c)


def _xf_entity(e, at, sx, sy, rot, layer, base=(0.0, 0.0)):
    """把块内实体从块坐标变到世界坐标；base 是块基点。"""
    import copy
    c = copy.deepcopy(e)
    if (c.get("layer") or "0").upper() in ("0", "DEFPOINTS"):
        c["layer"] = layer or c.get("layer")
    c["block"] = None

    def tp(p):
        return _xf((p[0] - base[0], p[1] - base[1]), at, sx, sy, rot)

    t = c["type"]
    if t == "LINE":
        c["p1"] = tp(c["p1"])
        c["p2"] = tp(c["p2"])
    elif t in ("LWPOLYLINE", "SOLID"):
        c["pts"] = [tp(p) for p in (c.get("pts") or [])]
    elif t == "CIRCLE":
        c["c"] = tp(c["c"])
        c["r"] = (c.get("r") or 0) * (abs(sx) + abs(sy)) / 2.0
    elif t == "ARC":
        c["c"] = tp(c["c"])
        c["r"] = (c.get("r") or 0) * (abs(sx) + abs(sy)) / 2.0
        c["a0"] = (c.get("a0") or 0) + rot
        c["a1"] = (c.get("a1") or 0) + rot
    elif t in ("TEXT", "MTEXT", "POINT", "DIMENSION"):
        if c.get("at"):
            c["at"] = tp(c["at"])
    return c



def fit_circle(points):
    """Kasa 代数拟合圆：返回 (cx, cy, r) 或 None。"""
    n = len(points)
    if n < 3:
        return None
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    sxx = sum(p[0] * p[0] for p in points)
    syy = sum(p[1] * p[1] for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    sz = sum(p[0] * p[0] + p[1] * p[1] for p in points)
    sxz = sum(p[0] * (p[0] * p[0] + p[1] * p[1]) for p in points)
    syz = sum(p[1] * (p[0] * p[0] + p[1] * p[1]) for p in points)

    # 解 [sxx sxy sx; sxy syy sy; sx sy n] [D,E,F]^T = [-sxz,-syz,-sz]
    a = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, float(n)]]
    b = [-sxz, -syz, -sz]
    # Cramer
    def det(m):
        return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
                - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    d = det(a)
    if abs(d) < 1e-9:
        return None
    out = []
    for col in range(3):
        m = [row[:] for row in a]
        for row in range(3):
            m[row][col] = b[row]
        out.append(det(m) / d)
    dd, ee, ff = out
    cx, cy = -dd / 2.0, -ee / 2.0
    rr2 = cx * cx + cy * cy - ff
    if rr2 <= 0:
        return None
    return cx, cy, math.sqrt(rr2)

def expand_blocks(ents, blocks):
    """展开 INSERT（含块基点、嵌套、缩放、旋转、MINSERT 阵列）。"""
    out = []

    def walk(items, at, sx, sy, rot, layer, base, depth):
        for e in items:
            if e.get("type") == "INSERT" and depth < 5:
                blk = blocks.get(e.get("name"))
                if blk is None:
                    continue
                copies = [(0, 0)]
                if e.get("minsert"):
                    copies = [(c, r) for r in range(max(1, e.get("rows") or 1))
                              for c in range(max(1, e.get("cols") or 1))]
                for ci, ri in copies:
                    # 阵列间距沿块局部轴，旋转后叠加
                    ox, oy = ci * (e.get("col_sp") or 0.0), ri * (e.get("row_sp") or 0.0)
                    ca, sa = math.cos(math.radians(rot)), math.sin(math.radians(rot))
                    copy_at = (at[0] + ox * ca - oy * sa, at[1] + ox * sa + oy * ca)
                    child_at = _xf(((e.get("at") or (0.0, 0.0))[0] - base[0],
                                    (e.get("at") or (0.0, 0.0))[1] - base[1]),
                                   copy_at, sx, sy, rot)
                    walk(list(blk), child_at,
                         (e.get("sx") or 1.0) * sx, (e.get("sy") or 1.0) * sy,
                         (e.get("rot") or 0.0) + rot,
                         layer or e.get("layer"), getattr(blk, "base", (0.0, 0.0)), depth + 1)
            else:
                out.append(_xf_entity(e, at, sx, sy, rot, layer, base))

    for e in ents:
        if e.get("type") == "INSERT":
            blk = blocks.get(e.get("name"))
            if blk is None:
                continue
            copies = [(0, 0)]
            if e.get("minsert"):
                copies = [(c, r) for r in range(max(1, e.get("rows") or 1))
                          for c in range(max(1, e.get("cols") or 1))]
            for ci, ri in copies:
                ox, oy = ci * (e.get("col_sp") or 0.0), ri * (e.get("row_sp") or 0.0)
                ca, sa = math.cos(math.radians(e.get("rot") or 0.0)), math.sin(math.radians(e.get("rot") or 0.0))
                copy_at = ((e.get("at") or (0.0, 0.0))[0] + ox * ca - oy * sa,
                           (e.get("at") or (0.0, 0.0))[1] + ox * sa + oy * ca)
                walk(list(blk), copy_at,
                     e.get("sx") or 1.0, e.get("sy") or 1.0,
                     e.get("rot") or 0.0, e.get("layer"), getattr(blk, "base", (0.0, 0.0)), 0)
        else:
            out.append(e)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="舞台三视图 DXF → stage JSON")
    ap.add_argument("dxf")
    ap.add_argument("--out", default="", help="输出 stage JSON；空=只报告")
    ap.add_argument("--report", action="store_true", help="只打印提取结果")
    args = ap.parse_args()

    ents, blocks, _layers = parse_dxf(args.dxf)
    ents = expand_blocks(ents, blocks)
    # 只保留舞台图层、且在图面 0 以上的矩形：标题栏/会签栏在 y<0，
    # 会把 x 带拉成 0..42000，导致正立面和侧立面被合并成一个区域。
    rects = [r for r in (rect_of(e) for e in ents)
             if r and r["layer"] in LAYER_ORDER and r["y1"] > 500]
    circles = [e for e in ents if e.get("type") == "CIRCLE" and e.get("c") and e.get("r")]
    lines = [e for e in ents if e.get("type") == "LINE" and e.get("p1") and e.get("p2")]
    if not rects:
        print("❌ 没有可用的矩形（LWPOLYLINE）")
        return 1

    regions = find_views(rects)
    plan = pick_plan(regions)
    if plan is None:
        print("❌ 找不到台面轮廓（最大的 STRUCTURE 矩形）")
        return 1
    plan_r = plan["big"]
    W, D = plan_r["w"], plan_r["h"]
    front = pick_front(regions, plan, W)
    if front is None:
        print("❌ 找不到正立面（含 STAIR 的区域）")
        return 1
    side = pick_side(regions, plan, front, D)

    print(f"== {os.path.basename(args.dxf)}")
    print(f"   台面：{W:.0f} × {D:.0f} mm")
    print(f"   正立面：{front['big']['w']:.0f} × {front['big']['h']:.0f}"
          f"  (x {front['x0']:.0f}..{front['x1']:.0f}, y {front['y0']:.0f}..{front['y1']:.0f})")
    if side:
        print(f"   侧立面：{side['big']['w']:.0f} × {side['big']['h']:.0f}")
    print("   图层矩形数：" + ", ".join(
        f"{L}={sum(1 for r in rects if r['layer'] == L)}" for L in LAYER_ORDER))

    # ── 正立面提取
    base = next((r for r in sorted(rects_in(front, "STRUCTURE"), key=lambda r: r["y0"])
                 if abs(r["w"] - W) / W < 0.1 and 300 <= r["h"] <= 2500), None)
    deck_h = base["h"] if base else 1000.0
    stairs = sorted(rects_in(front, "STAIR"), key=lambda r: r["y0"])
    screen_f = [r for r in rects_in(front, "SCREEN") if 0.15 * W < r["x0"] < 0.85 * W]
    led = max(screen_f, key=lambda r: r["area"]) if screen_f else None
    side_screens = [r for r in rects_in(front, "SCREEN") if r is not led]
    frame = next((r for r in rects_in(front, "STRUCTURE")
                  if 0.6 * W < r["w"] < 0.95 * W and r["h"] > 2500), None)
    truss = next((r for r in rects_in(front, "STRUCTURE")
                  if r["w"] > 0.8 * W and r["y0"] > (frame["y1"] if frame else 0)), None)
    light_bar = next((r for r in rects_in(front, "LIGHTING")
                      if r["w"] > 0.8 * W and r["h"] < 800), None)

    # ── 俯视提取
    plan_screens = sorted(rects_in(plan, "SCREEN"), key=lambda r: -r["w"])
    # 后屏是"横贯台宽"的那块；侧屏是沿进深的长条，不能按面积最大来挑。
    rear_screen = next((r for r in plan_screens if r["w"] > 0.5 * W), None)
    side_plan = [r for r in plan_screens if r is not rear_screen]
    st = [r for r in rects_in(plan, "STAIR") if r["w"] > 0.8 * W]
    stair_depth = max(r["h"] for r in st) if st else 3500.0
    plan_frame = next((r for r in rects_in(plan, "STRUCTURE")
                       if r["w"] > 0.6 * W and r["y0"] > 0.8 * D - 3000), None)

    # ── 侧立面提取
    side_base = side_rear = side_rear_screen = None
    if side:
        side_base = next((r for r in sorted(rects_in(side, "STRUCTURE"), key=lambda r: r["y0"])
                          if abs(r["w"] - D) / D < 0.1 and 300 <= r["h"] <= 2500), None)
        side_rear = next((r for r in rects_in(side, "STRUCTURE")
                          if 2000 < r["w"] < 6000 and r["h"] > 4000), None)
        side_rear_screen = next((r for r in rects_in(side, "SCREEN")
                                 if 2000 < r["w"] < 4000), None)

    # ── 输出 stage JSON（单层台 + 台阶 + 景片 + 侧屏 + 桁架 + 灯）
    n = max(len(stairs), 1)
    stair_w = [r["w"] for r in stairs] or [0.625 * W]
    step_depth = stair_depth / n
    masses = [
        {"kind": "platform", "name": "ST-舞台台仓", "x0": 0, "x1": W,
         "y0": stair_depth, "y1": D, "z0": 0, "z1": deck_h,
         "material": {"name": "ST-台面灰", "rgb": "B8B8B8"}},
    ]
    if frame:
        fy0 = (rear_screen["y0"] - plan_r["y0"]) if rear_screen else 0.9 * D
        masses.append({"kind": "frame", "name": "ST-后景片框",
                       "x0": frame["x0"] - plan_r["x0"], "x1": frame["x1"] - plan_r["x0"],
                       "y0": fy0, "y1": fy0 + 800,
                       "z0": frame["y0"], "z1": frame["y1"],
                       "material": {"name": "ST-景片米白", "rgb": "E8E2D6"}})
    for i in range(n):
        w = stair_w[min(i, len(stair_w) - 1)]
        masses.append({"kind": "step", "name": f"ST-台阶-{i + 1}",
                       "x0": W / 2 - w / 2, "x1": W / 2 + w / 2,
                       "y0": step_depth * i, "y1": stair_depth,
                       "z0": 0, "z1": deck_h * (i + 1) / n,
                       "material": {"name": "ST-台面灰", "rgb": "B8B8B8"}})
    # 护栏
    for nm, x0, x1 in (("ST-左护栏", 0, 50), ("ST-右护栏", W - 50, W)):
        masses.append({"kind": "rail", "name": nm, "x0": x0, "x1": x1,
                       "y0": stair_depth, "y1": D, "z0": deck_h, "z1": deck_h + 1050,
                       "material": {"name": "ST-栏杆深灰", "rgb": "3A3A3A"}})
    masses.append({"kind": "rail", "name": "ST-后护栏", "x0": 0, "x1": W,
                   "y0": D - 50, "y1": D, "z0": deck_h, "z1": deck_h + 1050,
                   "material": {"name": "ST-栏杆深灰", "rgb": "3A3A3A"}})

    fixtures = []
    if led and rear_screen:
        ry = rear_screen["y0"] - plan_r["y0"]
        fixtures.append({"kind": "led", "name": "ST-主LED屏",
                         "x0": led["x0"] - plan_r["x0"], "x1": led["x1"] - plan_r["x0"],
                         "y0": ry - 100, "y1": ry,
                         "z0": led["y0"], "z1": led["y1"],
                         "material": {"name": "ST-LED图", "rgb": "7A8A96",
                                       "texture": "textures/sample-led.png",
                                       "texture_size": [led["w"], led["h"]]}})
    for i, r in enumerate(side_screens):
        fixtures.append({"kind": "screen", "name": f"ST-侧屏-{i + 1}",
                         "x0": r["x0"] - plan_r["x0"], "x1": r["x1"] - plan_r["x0"], "y0": 100, "y1": 200,
                         "z0": r["y0"], "z1": r["y1"],
                         "material": {"name": "ST-侧屏深灰", "rgb": "2E2E2E"}})
    if truss and light_bar:
        fixtures.append({"kind": "truss_frame", "name": "ST-顶部桁架",
                         "x0": truss["x0"] - plan_r["x0"], "x1": truss["x1"] - plan_r["x0"], "y0": 500, "y1": 900,
                         "z0": truss["y0"], "z1": truss["y0"] + max(truss["h"], 700),
                         "bays": 14, "chord": 150,
                         "material": {"name": "ST-桁架深灰", "rgb": "2E2E2E"}})
        fixtures.append({"kind": "band", "name": "ST-灯排横梁",
                         "x0": light_bar["x0"] - plan_r["x0"], "x1": light_bar["x1"] - plan_r["x0"],
                         "y0": 300, "y1": 800,
                         "z0": light_bar["y0"], "z1": light_bar["y1"],
                         "material": {"name": "ST-桁架深灰", "rgb": "2E2E2E"}})
        front_spots = [c for c in circles
                       if c["layer"].upper() == "LIGHTING"
                       and in_view({"x0": front["x0"], "x1": front["x1"],
                                    "y0": front["y0"], "y1": front["y1"]},
                                   {"x0": c["c"][0], "x1": c["c"][0],
                                    "y0": c["c"][1], "y1": c["c"][1]})
                       and 20 <= c["r"] <= 150]
        spot_x = sorted(c["c"][0] for c in front_spots)
        count = len(spot_x) if len(spot_x) >= 3 else 15
        sx0 = spot_x[0] if len(spot_x) >= 3 else light_bar["x0"] + 500
        sx1 = spot_x[-1] if len(spot_x) >= 3 else light_bar["x1"] - 500
        fixtures.append({"kind": "light_row", "name": "ST-桁架灯",
                         "x0": sx0, "x1": sx1,
                         "count": count, "y": 120, "z": light_bar["y0"] - 300,
                         "light_w": 240, "light_d": 240, "light_h": 300,
                         "material": {"name": "ST-灯黑", "rgb": "333333"}})

    # 俯视圆灯阵：LIGHTING 线在俯视区形成一个圆形装置，用其包围盒近似。
    plan_pts = []
    for e in lines:
        if e.get("layer", "").upper() != "LIGHTING":
            continue
        for pt in (e["p1"], e["p2"]):
            if (plan["x0"] - 1 <= pt[0] <= plan["x1"] + 1
                    and plan["y0"] - 1 <= pt[1] <= plan["y1"] + 1):
                plan_pts.append(pt)
    if len(plan_pts) >= 8:
        # 用外圈点做最小二乘圆拟合；拿不到合理结果再退回包围盒。
        cx0 = sum(p[0] for p in plan_pts) / len(plan_pts)
        cy0 = sum(p[1] for p in plan_pts) / len(plan_pts)
        ds = [math.hypot(p[0] - cx0, p[1] - cy0) for p in plan_pts]
        dmax = max(ds) if ds else 0
        outer = [p for p, d in zip(plan_pts, ds) if d >= 0.6 * dmax]
        fit = fit_circle(outer) if len(outer) >= 6 else None
        if fit and 1000 <= fit[2] <= 0.45 * max(W, D):
            cx, cy, rr = fit[0] - plan_r["x0"], fit[1] - plan_r["y0"], fit[2]
        else:
            px = [p[0] - plan_r["x0"] for p in plan_pts]
            py = [p[1] - plan_r["y0"] for p in plan_pts]
            cx = (min(px) + max(px)) / 2.0
            cy = (min(py) + max(py)) / 2.0
            rr = min(max(px) - min(px), max(py) - min(py)) / 2.0 * 0.9
        rz = deck_h + 7200
        for i in range(12):
            a = 2 * math.pi * i / 12
            x = cx + rr * math.cos(a)
            y = cy + rr * math.sin(a)
            fixtures.append({"kind": "light", "name": f"ST-圆灯-{i + 1:02d}",
                             "x0": x - 150, "x1": x + 150,
                             "y0": y - 150, "y1": y + 150,
                             "z0": rz, "z1": rz + 300,
                             "material": {"name": "ST-灯黑", "rgb": "333333"}})
        fixtures.append({"kind": "ring_truss", "name": "ST-环梁",
                         "cx": cx, "cy": cy, "z": rz + 100, "r": rr,
                         "w": 300, "tube_r": 60, "segments": 48, "connectors": 12, "web": "zigzag",
                         "material": {"name": "ST-桁架深灰", "rgb": "2E2E2E"}})

    # 正立面弧线 → 弧形带（弧形桁架/灯架）；超出总高的弧下移，不越 9 m。
    for i, a in enumerate([x for x in ents if x.get("type") == "ARC"
                           and x.get("c") and 200 <= (x.get("r") or 0) <= 3000
                           and x.get("layer", "").upper() in ("LIGHTING", "STRUCTURE")]):
        ax, az = a["c"]
        if not (front["x0"] - 1 <= ax <= front["x1"] + 1
                and front["y0"] - 1 <= az <= front["y1"] + 1):
            continue
        w = 300.0
        tr = 50.0
        cap = deck_h + 8000
        cz = az
        if cz + a["r"] + w / 2 + tr > cap:
            cz = cap - a["r"] - w / 2 - tr
        fixtures.append({"kind": "arc_truss", "name": f"ST-弧形-{i + 1}",
                         "cx": ax - plan_r["x0"], "cz": cz,
                         "r": a["r"], "w": w, "tube_r": tr, "y": 600,
                         "a0": a.get("a0") if a.get("a0") is not None else 0,
                         "a1": a.get("a1") if a.get("a1") is not None else 180,
                         "segments": 32, "connectors": 12, "web": "zigzag",
                         "material": {"name": "ST-桁架深灰", "rgb": "2E2E2E"}})

    data = {
        "meta": {
            "name": f"{os.path.splitext(os.path.basename(args.dxf))[0]}（自动提取）",
            "units": "mm",
            "source": os.path.abspath(args.dxf),
            "note": "stage_dxf.py 自动提取；三视图不自治时正立面优先，台阶进深取俯视。",
        },
        "levels": {"floor": 0, "deck": deck_h, "top": deck_h + 7800},
        "views": {
            "front": {"eye": [W / 2, -1.6 * D, deck_h + 3500],
                      "target": [W / 2, D / 2, deck_h + 3500],
                      "up": [0, 0, 1], "perspective": True, "fov": 35},
            "side": {"eye": [2.4 * W, D / 2, deck_h + 3500],
                     "target": [W / 2, D / 2, deck_h + 3500],
                     "up": [0, 0, 1], "perspective": True, "fov": 35},
            "top": {"eye": [W / 2, D / 2, 2.4 * D],
                    "target": [W / 2, D / 2, 0], "up": [0, -1, 0],
                    "perspective": True, "fov": 35},
        },
        "masses": masses,
        "fixtures": fixtures,
        "questions": [
            f"台仓高度取正立面底座的 {deck_h:.0f} mm；台阶 {n} 级、进深 {stair_depth:.0f} mm。",
            "LED 尺寸取正立面，厚度/位置取俯视后屏。",
            "桁架高度按正立面 700 mm 兜底；圆灯阵按 LIGHTING 线包围盒近似；弧线按 ARC 生成弧形带（超高时下移）。",
        ],
        "assumptions": [
            "只处理三视图平铺的概念图；圆、弧、块引用不参与。",
            "三视图尺寸不自治时，正立面优先，台阶进深取俯视。",
        ],
    }

    print("\n提取结果：")
    print(f"   台仓 {W:.0f}×{D:.0f}×{deck_h:.0f}；台阶 {n} 级 / 进深 {stair_depth:.0f}")
    if led:
        print(f"   LED {led['w']:.0f}×{led['h']:.0f} @ z {led['y0']:.0f}")
    if rear_screen:
        print(f"   后屏 {rear_screen['w']:.0f}×{rear_screen['h']:.0f} @ y {rear_screen['y0']:.0f}")
    if truss:
        print(f"   桁架 {truss['w']:.0f}×{truss['h']:.0f} @ z {truss['y0']:.0f}")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"\n已写出 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
