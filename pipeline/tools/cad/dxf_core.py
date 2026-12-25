#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用 DXF 读入层（不依赖 ezdxf）。

目标不是"再写一个专用解析器"，而是把 DXF 里**常见的 2D/3D 实体**
统一读成一个可检查的文档对象，供 classify / mesh import / 语义建模使用。

设计原则
--------
1. **先读全，再解释**：几何、图层、块、文字、单位、布局都先读进来；
2. **不静默丢实体**：不认识的实体记类型/数量，报告里可见；
3. **不猜单位**：优先 $INSUNITS；缺失时只给"猜测"并标 warning；
4. **块要能展开**：INSERT/MINSERT 支持嵌套、缩放、旋转、阵列；
5. **3D 优先**：3DFACE 直接保留三角/四边面，不做 2D→3D 反推。

支持实体（第一版）
------------------
2D : LINE, LWPOLYLINE, POLYLINE, ARC, CIRCLE, ELLIPSE, SPLINE, SOLID,
     TRACE, HATCH（边界）, TEXT, MTEXT, DIMENSION, INSERT/MINSERT
3D : 3DFACE；POLYLINE 的 3D mesh/polyface 只记录，不建面
其他: 记录类型和数量，标记 unsupported
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:  # 作为脚本/被同目录脚本导入
    from dxf_probe import read_pairs, decode_cn  # type: ignore
except Exception:  # pragma: no cover - 兼容包导入
    from .dxf_probe import read_pairs, decode_cn  # type: ignore


# DXF $INSUNITS → 毫米
UNIT_TO_MM = {
    1: 25.4,      # inches
    2: 304.8,     # feet
    4: 1.0,       # millimeters
    5: 10.0,      # centimeters
    6: 1000.0,    # meters
    8: 0.0000254, # microinches
    9: 0.0254,    # mils
    10: 914.4,    # yards
    14: 100.0,    # decimeters
}

UNIT_NAME = {
    0: "unspecified", 1: "inch", 2: "foot", 3: "mile", 4: "mm",
    5: "cm", 6: "m", 7: "km", 8: "microinch", 9: "mil", 10: "yard",
    14: "dm",
}

SUPPORTED_2D = {
    "LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE",
    "SPLINE", "SOLID", "TRACE", "HATCH", "TEXT", "MTEXT", "DIMENSION",
    "INSERT", "POINT",
}
SUPPORTED_3D = {"3DFACE"}
SUPPORTED = SUPPORTED_2D | SUPPORTED_3D


class Layer:
    __slots__ = ("name", "color", "linetype", "flags")

    def __init__(self, name: str, color: int = 7, linetype: str = "CONTINUOUS",
                 flags: int = 0):
        self.name = name
        self.color = color
        self.linetype = linetype
        self.flags = flags

    def to_dict(self) -> dict:
        return {"name": self.name, "color": self.color,
                "linetype": self.linetype, "flags": self.flags}


class BlockDef:
    __slots__ = ("name", "base", "entities", "paper_space")

    def __init__(self, name: str, base=(0.0, 0.0, 0.0)):
        self.name = name
        self.base = tuple(float(v) for v in (list(base) + [0.0, 0.0, 0.0])[:3])
        self.entities: list[dict] = []
        self.paper_space = name.lower().startswith("*paper_space")

    def to_dict(self) -> dict:
        return {"name": self.name, "base": list(self.base),
                "entity_count": len(self.entities),
                "paper_space": self.paper_space}


class DXFDocument:
    def __init__(self, path: str):
        self.path = path
        self.pairs_count = 0
        self.sections: list[str] = []
        self.acad_version = ""
        self.units_code = 0
        self.units_name = "unspecified"
        self.scale_to_mm: float | None = None
        self.unit_source = "missing"
        self.layers: dict[str, Layer] = {}
        self.blocks: dict[str, BlockDef] = {}
        self.entities: list[dict] = []          # ModelSpace
        self.unsupported: collections.Counter = collections.Counter()
        self.texts: list[str] = []
        self.warnings: list[str] = []
        self.extmin = None
        self.extmax = None

    # ---------------------------------------------------------------- summary
    def counts(self) -> collections.Counter:
        c = collections.Counter(e["type"] for e in self.entities)
        return c

    def layer_counts(self) -> collections.Counter:
        return collections.Counter(e.get("layer", "0") for e in self.entities)

    def to_dict(self, include_layers: bool = True) -> dict:
        d = {
            "schema": "dxf-universal.document.v1",
            "path": os.path.abspath(self.path),
            "pairs": self.pairs_count,
            "sections": self.sections,
            "acad_version": self.acad_version,
            "units": {
                "code": self.units_code,
                "name": self.units_name,
                "scale_to_mm": self.scale_to_mm,
                "source": self.unit_source,
                "guess": self.scale_to_mm is not None and self.unit_source == "guess",
            },
            "entity_count": len(self.entities),
            "counts": dict(self.counts().most_common()),
            "unsupported": dict(self.unsupported.most_common()),
            "blocks": [b.to_dict() for b in self.blocks.values()],
            "texts": self.texts[:50],
            "warnings": self.warnings,
            "extents": {
                "header_min": self.extmin,
                "header_max": self.extmax,
            },
        }
        if include_layers:
            d["layers"] = [dict(l.to_dict(),
                                entity_count=self.layer_counts().get(l.name, 0))
                           for l in sorted(self.layers.values(), key=lambda x: x.name)]
        return d


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------

def _attrs(pairs, i: int):
    a = collections.defaultdict(list)
    j = i + 1
    while j < len(pairs) and pairs[j][0] != 0:
        a[pairs[j][0]].append(pairs[j][1])
        j += 1
    return a, j


def _f(a, code, idx=0, default=None):
    try:
        return float(a[code][idx])
    except (KeyError, ValueError, IndexError):
        return default


def _i(a, code, idx=0, default=None):
    try:
        return int(float(a[code][idx]))
    except (KeyError, ValueError, IndexError):
        return default


def _s(a, code, idx=0, default=""):
    try:
        return decode_cn(a[code][idx])
    except (KeyError, IndexError):
        return default


def _p(a, code, default=(0.0, 0.0, 0.0)):
    zcode = {10: 30, 11: 31, 12: 32, 13: 33}.get(code, 30)
    x, y, z = _f(a, code), _f(a, zcode), _f(a, zcode)
    # 上面的 z 写法故意复用：10→30、11→31...
    return (x if x is not None else default[0],
            y if y is not None else default[1],
            z if z is not None else default[2])


def _p_at(a, code, zcode=None, default=(0.0, 0.0, 0.0)):
    if zcode is None:
        zcode = {10: 30, 11: 31, 12: 32, 13: 33}.get(code, 30)
    x = _f(a, code)
    y = _f(a, code + 10) if code in (10, 11, 12, 13) else _f(a, 20)
    z = _f(a, zcode)
    return (x if x is not None else default[0],
            y if y is not None else default[1],
            z if z is not None else default[2])


def _pt(a, code, default=(0.0, 0.0, 0.0)):
    """读 (10,20,30)/(11,21,31)... 组码对。"""
    x = _f(a, code)
    y = _f(a, code + 10 if code in (10, 11, 12, 13) else 20)
    z = _f(a, code + 20 if code in (10, 11, 12, 13) else 30)
    return (x if x is not None else default[0],
            y if y is not None else default[1],
            z if z is not None else default[2])


def _header(pairs):
    """读 HEADER 变量：$INSUNITS / $EXTMIN / $EXTMAX / $ACADVER。"""
    units = 0
    extmin = extmax = None
    acad = ""
    i = 0
    while i < len(pairs):
        c, v = pairs[i]
        if c == 9:
            name = v.strip()
            j = i + 1
            vals = []
            while j < len(pairs) and pairs[j][0] != 9 and pairs[j][0] != 0:
                vals.append(pairs[j])
                j += 1
            if name == "$INSUNITS":
                for code, val in vals:
                    if code == 70:
                        try:
                            units = int(float(val))
                        except ValueError:
                            pass
                        break
            elif name == "$ACADVER":
                for code, val in vals:
                    if code == 1:
                        acad = decode_cn(val)
                        break
            elif name in ("$EXTMIN", "$EXTMAX"):
                p = [0.0, 0.0, 0.0]
                for code, val in vals:
                    if code in (10, 20, 30):
                        try:
                            p[{10: 0, 20: 1, 30: 2}[code]] = float(val)
                        except ValueError:
                            pass
                if name == "$EXTMIN":
                    extmin = p
                else:
                    extmax = p
            i = j
            continue
        i += 1
    return units, acad, extmin, extmax


def _parse_layers(pairs) -> dict[str, Layer]:
    layers: dict[str, Layer] = {}
    i = 0
    while i < len(pairs):
        if pairs[i][0] == 0 and pairs[i][1] == "LAYER":
            a, j = _attrs(pairs, i)
            name = _s(a, 2, default="0")
            if name:
                layers[name] = Layer(
                    name,
                    color=_i(a, 62, default=7) or 7,
                    linetype=_s(a, 6, default="CONTINUOUS"),
                    flags=_i(a, 70, default=0) or 0,
                )
            i = j
            continue
        i += 1
    return layers


def _parse_entity(etype: str, a, block: str | None) -> dict | None:
    """把一个实体 attrs 转成规范 dict；未知类型返回 None。"""
    if etype not in SUPPORTED:
        return None

    e = {
        "type": etype,
        "layer": _s(a, 8, default="0"),
        "color": _i(a, 62, default=None),
        "handle": _s(a, 5, default=""),
        "block": block,
    }

    if etype == "LINE":
        e["p1"] = _pt(a, 10)
        e["p2"] = _pt(a, 11)
    elif etype == "LWPOLYLINE":
        xs = a.get(10, [])
        ys = a.get(20, [])
        pts = []
        for x, y in zip(xs, ys):
            try:
                pts.append((float(x), float(y), _f(a, 38, default=0.0)))
            except ValueError:
                pass
        e["pts"] = pts
        e["closed"] = bool(_i(a, 70, default=0) or 0 & 1)
    elif etype == "POLYLINE":
        flags = _i(a, 70, default=0) or 0
        e["flags"] = flags
        e["pts"] = []
        e["faces"] = []
        e["mesh"] = bool(flags & (16 | 64))
    elif etype == "VERTEX":
        e["flags"] = _i(a, 70, default=0) or 0
        e["pt"] = _pt(a, 10)
        e["indices"] = [_i(a, c, default=0) or 0 for c in (71, 72, 73, 74)]
    elif etype == "ARC":
        e["c"] = _pt(a, 10)
        e["r"] = _f(a, 40, default=0.0) or 0.0
        e["a0"] = _f(a, 50, default=0.0) or 0.0
        e["a1"] = _f(a, 51, default=360.0) or 360.0
    elif etype == "CIRCLE":
        e["c"] = _pt(a, 10)
        e["r"] = _f(a, 40, default=0.0) or 0.0
    elif etype == "ELLIPSE":
        e["c"] = _pt(a, 10)
        e["major"] = _pt(a, 11)
        e["ratio"] = _f(a, 40, default=1.0) or 1.0
        e["a0"] = _f(a, 41, default=0.0) or 0.0
        e["a1"] = _f(a, 42, default=360.0) or 360.0
        e["pts"] = _sample_ellipse(e)
    elif etype == "SPLINE":
        e["degree"] = _i(a, 71, default=3) or 3
        e["closed"] = bool(_i(a, 70, default=0) or 0 & 1)
        cps = []
        for x, y in zip(a.get(10, []), a.get(20, [])):
            try:
                cps.append((float(x), float(y), 0.0))
            except ValueError:
                pass
        e["control_pts"] = cps
        e["pts"] = cps
        e["knots"] = [float(x) for x in a.get(40, []) if _is_float(x)]
    elif etype in ("SOLID", "TRACE"):
        e["pts"] = [_pt(a, c) for c in (10, 11, 12, 13)]
        e["pts"] = [p for p in e["pts"] if p[0] is not None]
    elif etype == "3DFACE":
        e["pts"] = [_pt(a, c) for c in (10, 11, 12, 13)]
        e["invisible"] = _i(a, 70, default=0) or 0
    elif etype in ("TEXT", "MTEXT"):
        e["text"] = "".join(a.get(1, [])) + "".join(a.get(3, []))
        e["text"] = decode_cn(e["text"])
        e["at"] = _pt(a, 10)
        e["height"] = _f(a, 40, default=0.0) or 0.0
    elif etype == "DIMENSION":
        e["measure"] = _f(a, 42, default=None)
        e["text"] = decode_cn((a.get(1) or [""])[0])
        e["at"] = _pt(a, 10)
        e["block_name"] = decode_cn((a.get(2) or [""])[0])
    elif etype == "INSERT":
        e["name"] = _s(a, 2, default="")
        e["at"] = _pt(a, 10)
        e["sx"] = _f(a, 41, default=1.0) or 1.0
        e["sy"] = _f(a, 42, default=1.0) or 1.0
        e["sz"] = _f(a, 43, default=1.0) or 1.0
        e["rot"] = _f(a, 50, default=0.0) or 0.0
        e["minsert"] = bool(_i(a, 70, default=0) or 0 & 1)
        e["cols"] = _i(a, 71, default=1) or 1
        e["rows"] = _i(a, 72, default=1) or 1
        e["col_sp"] = _f(a, 44, default=0.0) or 0.0
        e["row_sp"] = _f(a, 45, default=0.0) or 0.0
    elif etype == "HATCH":
        e["pts"] = _parse_hatch_boundary(a)
        e["closed"] = True
    elif etype == "POINT":
        e["pt"] = _pt(a, 10)
    return e


def _is_float(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def _sample_ellipse(e, n=64):
    cx, cy, cz = e["c"]
    mx, my, mz = e["major"]
    # major 是相对圆心的向量
    a = math.hypot(mx, my)
    if a <= 1e-9:
        return [(cx, cy, cz)]
    b = a * (e.get("ratio") or 1.0)
    ux, uy = mx / a, my / a
    vx, vy = -uy, ux
    a0 = math.radians(e.get("a0") or 0.0)
    a1 = math.radians(e.get("a1") or 360.0)
    if a1 <= a0:
        a1 += math.tau
    pts = []
    for k in range(n + 1):
        t = a0 + (a1 - a0) * k / n
        pts.append((cx + a * math.cos(t) * ux + b * math.sin(t) * vx,
                    cy + a * math.cos(t) * uy + b * math.sin(t) * vy,
                    cz + mz))
    return pts


def _parse_hatch_boundary(a) -> list[tuple[float, float, float]]:
    """粗略读 HATCH 的第一条边界轮廓（直线段/圆弧段端点）。

    HATCH 的边界语法很复杂；第一版只取能稳定读到的 10/20 顶点，
    读不全时返回 []，由 classify 标成"hatch-only"而不是猜。
    """
    pts = []
    r = a.get(10, [])
    s = a.get(20, [])
    for x, y in zip(r, s):
        try:
            pts.append((float(x), float(y), 0.0))
        except ValueError:
            pass
    if len(pts) < 2:
        return []
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return pts


def _parse_stream(pairs, start: int, end: int, block: str | None,
                  blocks: dict[str, BlockDef], unsupported: collections.Counter):
    """解析 [start, end) 内的实体流，返回实体列表和结束位置。"""
    out: list[dict] = []
    i = start
    while i < end:
        c, v = pairs[i]
        if c != 0:
            i += 1
            continue
        if v == "ENDSEC":
            return out, i
        if v == "ENDBLK":
            return out, i
        if v == "VERTEX":
            # 孤立 VERTEX：跳过，POLYLINE 会自己消费
            i += 1
            continue
        if v == "SEQEND":
            i += 1
            continue
        a, j = _attrs(pairs, i)
        if v == "POLYLINE":
            e = _parse_entity(v, a, block)
            if e is None:
                i = j
                continue
            # 收集 VERTEX 直到 SEQEND
            e["vertices"] = []
            e["face_indices"] = []
            k = j
            while k < end:
                if pairs[k][0] == 0 and pairs[k][1] == "VERTEX":
                    va, vj = _attrs(pairs, k)
                    pt = _pt(va, 10)
                    flags = _i(va, 70, default=0) or 0
                    idx = [_i(va, cc, default=0) or 0 for cc in (71, 72, 73, 74)]
                    if any(idx):
                        e["face_indices"].append(idx)
                    else:
                        e["vertices"].append(pt)
                        e["pts"].append(pt)
                    k = vj
                    continue
                if pairs[k][0] == 0 and pairs[k][1] in ("SEQEND", "ENDSEC", "ENDBLK"):
                    k += 1
                    break
                # 跳过 VERTEX 的其他组码
                k += 1
            if e.get("mesh") and e["face_indices"]:
                n = len(e["vertices"])
                for idx in e["face_indices"]:
                    fpts = []
                    for i in idx:
                        if i == 0:
                            continue
                        j = abs(i) - 1
                        if 0 <= j < n:
                            fpts.append(e["vertices"][j])
                    if len(fpts) >= 3:
                        e["faces"].append(fpts)
            out.append(e)
            i = k
            continue
        e = _parse_entity(v, a, block)
        if e is None:
            unsupported[v] += 1
        else:
            out.append(e)
        i = j
    return out, i


def parse(path: str) -> DXFDocument:
    doc = DXFDocument(path)
    try:
        with open(path, "rb") as _f:
            _head = _f.read(32)
        if _head.startswith(b"AutoCAD Binary DXF"):
            raise ValueError(
                "这是 Binary DXF；当前只读 ASCII DXF。"
                "请在 CAD 里另存为 ASCII DXF（不要选 Binary 那个）。")
    except OSError:
        pass
    pairs = read_pairs(path)
    doc.pairs_count = len(pairs)

    # 节名
    for i, (c, v) in enumerate(pairs):
        if c == 0 and v == "SECTION" and i + 1 < len(pairs):
            doc.sections.append(pairs[i + 1][1])

    units, acad, extmin, extmax = _header(pairs)
    doc.units_code = units
    doc.units_name = UNIT_NAME.get(units, f"code:{units}")
    doc.acad_version = acad
    doc.extmin, doc.extmax = extmin, extmax
    if units in UNIT_TO_MM:
        doc.scale_to_mm = UNIT_TO_MM[units]
        doc.unit_source = "header"
    else:
        doc.scale_to_mm = None
        doc.unit_source = "missing"
        doc.warnings.append("$INSUNITS 缺失或为 0：单位未声明，需人工确认，不能静默按 mm")

    doc.layers = _parse_layers(pairs)

    # BLOCKS + ENTITIES
    sect = None
    cur_block: BlockDef | None = None
    i = 0
    while i < len(pairs):
        c, v = pairs[i]
        if c == 0 and v == "SECTION":
            sect = pairs[i + 1][1] if i + 1 < len(pairs) else None
            i += 2
            continue
        if c == 0 and v == "ENDSEC":
            sect, cur_block = None, None
            i += 1
            continue
        if sect == "BLOCKS" and c == 0 and v == "BLOCK":
            a, j = _attrs(pairs, i)
            name = _s(a, 2, default="")
            base = _pt(a, 10)
            cur_block = BlockDef(name, base)
            doc.blocks[name] = cur_block
            i = j
            continue
        if sect == "BLOCKS" and c == 0 and v == "ENDBLK":
            cur_block = None
            i += 1
            continue
        if sect == "BLOCKS" and cur_block is not None and c == 0:
            ents, j = _parse_stream(pairs, i, len(pairs), cur_block.name, doc.blocks, doc.unsupported)
            cur_block.entities.extend(ents)
            i = max(j, i + 1)
            continue
        if sect == "ENTITIES" and c == 0:
            ents, j = _parse_stream(pairs, i, len(pairs), None, doc.blocks, doc.unsupported)
            doc.entities.extend(ents)
            i = max(j, i + 1)
            continue
        i += 1

    # 文字（标题栏/视图名/材料说明）
    for e in _iter_all_entities(doc, expand=False):
        if e["type"] in ("TEXT", "MTEXT") and e.get("text"):
            doc.texts.append(e["text"])
    doc.texts = _uniq(doc.texts)

    # 单位兜底：只在明显时猜，并标 warning
    if doc.scale_to_mm is None:
        b = doc.bounds()
        if b:
            span = max(b[1][0] - b[0][0], b[1][1] - b[0][1])
            if span >= 5000:
                doc.scale_to_mm = 1.0
                doc.unit_source = "guess"
                doc.warnings.append("按跨度猜测单位为 mm（跨度 %.1f）——使用前请人工确认" % span)
            elif span <= 100:
                doc.scale_to_mm = 1000.0
                doc.unit_source = "guess"
                doc.warnings.append("按跨度猜测单位为 m（跨度 %.1f）——使用前请人工确认" % span)
    return doc


def _uniq(seq):
    seen = set()
    out = []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---------------------------------------------------------------------------
# 块展开 / 几何
# ---------------------------------------------------------------------------

def _rot(x, y, deg):
    if abs(deg) < 1e-12:
        return x, y
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return x * c - y * s, x * s + y * c


def _apply(pt, base, scale, rot, at, grid):
    x, y, z = pt
    bx, by, bz = base
    sx, sy, sz = scale
    x, y, z = (x - bx) * sx, (y - by) * sy, (z - bz) * sz
    x, y = _rot(x, y, rot)
    gx, gy = grid
    return (x + at[0] + gx, y + at[1] + gy, z + at[2])


def _transform_entity(e: dict, base, scale, rot, at, grid) -> dict:
    t = dict(e)
    tp = lambda p: _apply(p, base, scale, rot, at, grid) if p else p
    if e["type"] == "LINE":
        t["p1"], t["p2"] = tp(e["p1"]), tp(e["p2"])
    elif e["type"] in ("LWPOLYLINE", "POLYLINE", "SPLINE", "HATCH"):
        t["pts"] = [tp(p) for p in e.get("pts", [])]
        if e.get("control_pts"):
            t["control_pts"] = [tp(p) for p in e["control_pts"]]
        if e["type"] == "POLYLINE":
            t["vertices"] = [tp(p) for p in e.get("vertices", [])]
            t["faces"] = [[tp(p) for p in f] for f in e.get("faces", []) if isinstance(f, list)]
    elif e["type"] in ("SOLID", "TRACE", "3DFACE"):
        t["pts"] = [tp(p) for p in e.get("pts", [])]
    elif e["type"] in ("CIRCLE", "ARC"):
        t["c"] = tp(e["c"])
        s = (abs(scale[0]) + abs(scale[1])) / 2.0
        t["r"] = (e.get("r") or 0.0) * s
    elif e["type"] == "ELLIPSE":
        t["c"] = tp(e["c"])
        mx = e["major"][0] * scale[0]
        my = e["major"][1] * scale[1]
        rx, ry = _rot(mx, my, rot)
        t["major"] = (rx, ry, e["major"][2] * scale[2])
    elif e["type"] in ("TEXT", "MTEXT", "DIMENSION", "POINT"):
        t["at" if "at" in e else "pt"] = tp(e.get("at") or e.get("pt"))
    elif e["type"] == "INSERT":
        t["at"] = tp(e.get("at") or (0.0, 0.0, 0.0))
        t["sx"] = (e.get("sx", 1.0) or 1.0) * abs(scale[0])
        t["sy"] = (e.get("sy", 1.0) or 1.0) * abs(scale[1])
        t["sz"] = (e.get("sz", 1.0) or 1.0) * abs(scale[2])
        t["rot"] = (e.get("rot", 0.0) or 0.0) + rot
    return t


def _iter_all_entities(doc: DXFDocument, expand: bool = True, max_depth: int = 6):
    """遍历 ModelSpace；expand=True 时把 INSERT 展开成世界坐标实体。"""
    for e in doc.entities:
        if e["type"] == "INSERT" and expand:
            yield from _expand_insert(doc, e, max_depth)
        elif e["type"] != "INSERT":
            yield e


def _expand_insert(doc: DXFDocument, ins: dict, depth: int):
    if depth <= 0:
        return
    block = doc.blocks.get(ins.get("name") or "")
    if block is None:
        doc.warnings.append("INSERT 引用了不存在的块：%s" % ins.get("name"))
        return
    at = ins.get("at") or (0.0, 0.0, 0.0)
    scale = (ins.get("sx", 1.0), ins.get("sy", 1.0), ins.get("sz", 1.0))
    rot = ins.get("rot", 0.0)
    cols = max(1, ins.get("cols", 1) or 1)
    rows = max(1, ins.get("rows", 1) or 1)
    cs = ins.get("col_sp", 0.0) or 0.0
    rs = ins.get("row_sp", 0.0) or 0.0
    for r in range(rows):
        for c in range(cols):
            gx, gy = _rot(c * cs, r * rs, rot)
            for be in block.entities:
                if be["type"] == "INSERT":
                    # 嵌套：先变换插入点，再用变换后的 insert 递归
                    nested = _transform_entity(be, block.base, scale, rot, at, (gx, gy))
                    yield from _expand_insert(doc, nested, depth - 1)
                else:
                    yield _transform_entity(be, block.base, scale, rot, at, (gx, gy))


def entity_points(e: dict):
    t = e["type"]
    if t == "LINE":
        return [e.get("p1"), e.get("p2")]
    if t in ("LWPOLYLINE", "POLYLINE", "SPLINE", "HATCH"):
        return e.get("pts") or []
    if t in ("SOLID", "TRACE", "3DFACE"):
        return e.get("pts") or []
    if t in ("CIRCLE", "ARC"):
        return [e.get("c")]
    if t == "ELLIPSE":
        return e.get("pts") or [e.get("c")]
    if t in ("TEXT", "MTEXT", "DIMENSION", "POINT", "INSERT"):
        return [e.get("at") or e.get("pt")]
    return []


def entity_bbox(e: dict):
    pts = [p for p in entity_points(e) if p and p[0] is not None and p[1] is not None]
    if not pts:
        return None
    if e["type"] in ("CIRCLE", "ARC"):
        c, r = e.get("c"), e.get("r") or 0.0
        if not c:
            return None
        return ((c[0] - r, c[1] - r, c[2]), (c[0] + r, c[1] + r, c[2]))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] if len(p) > 2 else 0.0 for p in pts]
    return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))


def bounds(doc: DXFDocument, include_inserts: bool = True):
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    found = False
    for e in _iter_all_entities(doc, expand=include_inserts):
        b = entity_bbox(e)
        if not b:
            continue
        found = True
        for k in range(3):
            lo[k] = min(lo[k], b[0][k])
            hi[k] = max(hi[k], b[1][k])
    if not found:
        return None
    return (tuple(lo), tuple(hi))


def faces(doc: DXFDocument, include_inserts: bool = True):
    """返回 [(layer, [p0,p1,p2,(p3)], color)]，世界坐标。"""
    out = []
    for e in _iter_all_entities(doc, expand=include_inserts):
        if e["type"] == "3DFACE":
            pts = e.get("pts") or []
            if len(pts) < 3:
                continue
            if len(pts) >= 4 and pts[3] and pts[3] != pts[2]:
                p = pts[:4]
            else:
                p = pts[:3]
            out.append((e.get("layer") or "0", p, e.get("color")))
        elif e["type"] == "POLYLINE" and e.get("mesh"):
            for f in e.get("faces") or []:
                if isinstance(f, list) and len(f) >= 3:
                    out.append((e.get("layer") or "0", f, e.get("color")))
    return out


def _doc_bounds_method(self, include_inserts: bool = True):
    return bounds(self, include_inserts)


DXFDocument.bounds = _doc_bounds_method  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="通用 DXF 读入/探查")
    ap.add_argument("dxf")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-expand", action="store_true")
    ap.add_argument("--layers", action="store_true")
    args = ap.parse_args(argv)

    doc = parse(args.dxf)
    b = doc.bounds(include_inserts=not args.no_expand)
    data = doc.to_dict(include_layers=args.layers or args.json)
    data["bounds"] = {"min": list(b[0]), "max": list(b[1]),
                      "size": [b[1][i] - b[0][i] for i in range(3)]} if b else None
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    print(f"=== {args.dxf} ===")
    print(f"实体 {len(doc.entities):,}  图层 {len(doc.layers)}  块 {len(doc.blocks)}  "
          f"单位 {doc.units_name} ({doc.units_code})  scale->mm={doc.scale_to_mm}")
    print("类型：", dict(doc.counts().most_common()))
    if doc.unsupported:
        print("未支持：", dict(doc.unsupported.most_common()))
    if b:
        print("范围：", [round(v, 1) for v in b[0]], "→",
              [round(v, 1) for v in b[1]])
    for w in doc.warnings:
        print("⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
