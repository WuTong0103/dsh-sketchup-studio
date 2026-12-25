#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用 DXF 读入回归：分类 + 3DFACE 网格 + 块展开。

离线，不需要 SketchUp。外部大图不存在时自动 skip，不把别人的路径写死成硬依赖。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
CAD = os.path.join(PIPELINE, "tools", "cad")
sys.path.insert(0, CAD)

from dxf_core import parse, bounds, faces  # noqa: E402
from dxf_classify import classify  # noqa: E402
from dxf_mesh_import import build_mesh, write_mesh  # noqa: E402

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


def path_or_skip(p):
    if p and os.path.exists(p):
        return p
    return None


def test_synthetic_block():
    print("\n[1] 合成 INSERT 变换")
    dxf = """0
SECTION
2
HEADER
9
$INSUNITS
70
4
0
ENDSEC
0
SECTION
2
BLOCKS
0
BLOCK
2
B1
10
0
20
0
30
0
0
LINE
10
0
20
0
30
0
11
100
21
0
31
0
0
ENDBLK
0
ENDSEC
0
SECTION
2
ENTITIES
0
INSERT
2
B1
10
1000
20
0
30
0
41
2
42
2
43
1
50
90
0
ENDSEC
0
EOF
"""
    fd, p = tempfile.mkstemp(suffix=".dxf")
    os.close(fd)
    try:
        with open(p, "w", encoding="ascii") as f:
            f.write(dxf)
        doc = parse(p)
        check("单位 mm", doc.units_code == 4 and doc.scale_to_mm == 1.0,
              f"units={doc.units_code} scale={doc.scale_to_mm}")
        lines = [e for e in doc.entities if e["type"] == "LINE"]
        block_lines = [e for e in doc.blocks["B1"].entities if e["type"] == "LINE"]
        check("块内 LINE 已读", len(lines) == 0 and len(block_lines) >= 1,
              f"modelspace={len(lines)} block={len(block_lines)}")
        b = doc.bounds()
        # 块内线 (0,0)->(100,0)，scale=2、rot=90、at=(1000,0)
        # → (1000,0)->(1000,200)
        check("块展开范围正确", b is not None and
              abs(b[1][0] - 1000) < 1e-6 and abs(b[1][1] - 200) < 1e-6,
              str(b))
    finally:
        try:
            os.remove(p)
        except OSError:
            pass

    # Binary DXF 必须明确报错，而不是读出乱码
    fd, bp = tempfile.mkstemp(suffix=".dxf")
    os.close(fd)
    try:
        with open(bp, "wb") as f:
            f.write(b"AutoCAD Binary DXF\r\n\x1a\x00garbage")
        try:
            parse(bp)
            check("Binary DXF 明确报错", False, "没有抛错")
        except ValueError as e:
            check("Binary DXF 明确报错", "Binary DXF" in str(e), str(e))
    finally:
        try:
            os.remove(bp)
        except OSError:
            pass

    # POLYLINE polyface mesh：4 个顶点 + 1 个面记录
    fd, pp = tempfile.mkstemp(suffix=".dxf")
    os.close(fd)
    try:
        lines = []

        def pair(c, v):
            lines.extend([str(c), str(v)])

        pair(0, "SECTION"); pair(2, "HEADER")
        pair(9, "$INSUNITS"); pair(70, 4); pair(0, "ENDSEC")
        pair(0, "SECTION"); pair(2, "ENTITIES")
        pair(0, "POLYLINE"); pair(8, "PF"); pair(66, 1); pair(70, 64)
        pair(10, 0); pair(20, 0); pair(30, 0)
        for x, y in ((0, 0), (1000, 0), (1000, 1000), (0, 1000)):
            pair(0, "VERTEX"); pair(8, "PF")
            pair(10, x); pair(20, y); pair(30, 0)
        pair(0, "VERTEX"); pair(8, "PF")
        pair(10, 0); pair(20, 0); pair(30, 0)
        for c, v in ((71, 1), (72, 2), (73, 3), (74, 4)):
            pair(c, v)
        pair(0, "SEQEND")
        pair(0, "ENDSEC"); pair(0, "EOF")
        with open(pp, "w", encoding="ascii") as f:
            f.write("\n".join(lines) + "\n")
        doc = parse(pp)
        fs = faces(doc)
        check("POLYLINE polyface 解析出 1 个面", len(fs) == 1, str(fs))
        check("polyface 面有 4 个点", fs and len(fs[0][1]) == 4, str(fs))
    finally:
        try:
            os.remove(pp)
        except OSError:
            pass

    # ACIS 实体：明确报警，不假装能读
    fd, ap = tempfile.mkstemp(suffix=".dxf")
    os.close(fd)
    try:
        with open(ap, "w", encoding="ascii") as f:
            f.write("0\nSECTION\n2\nENTITIES\n0\n3DSOLID\n8\nACIS\n0\nENDSEC\n0\nEOF\n")
        d = classify(parse(ap))
        check("ACIS 有告警", any("ACIS" in w for w in d["warnings"]), str(d["warnings"]))
    finally:
        try:
            os.remove(ap)
        except OSError:
            pass


def test_real():
    print("\n[2] 实际图纸分类（可选样例由环境变量提供）")

    # Optional extra sample drawings (private fixtures are not shipped):
    # point these environment variables at your own DXF files to exercise more modes.
    external = {
        "semantic": os.environ.get("SU_TEST_DXF_SEMANTIC", ""),
        "ortho": os.environ.get("SU_TEST_DXF_ORTHO", ""),
        "mesh": os.environ.get("SU_TEST_DXF_MESH", ""),
        "ortho2": os.environ.get("SU_TEST_DXF_ORTHO2", ""),
    }
    p = path_or_skip(external["semantic"])
    if p:
        d = classify(parse(p))
        check("semantic 样例 → semantic", d["mode"] == "semantic", d["mode"])
        check("semantic 样例单位 mm", d["units"]["code"] == 4)
        check("semantic 样例有 light 角色", d["roles"].get("light", 0) > 0)

    p = path_or_skip(external["ortho"])
    if p:
        d = classify(parse(p))
        check("ortho 样例 → ortho", d["mode"] == "ortho", d["mode"])
        check("ortho 样例 views >= 3", len(set(d["views"])) >= 3, str(d["views"]))

    p = path_or_skip(external["ortho2"])
    if p:
        d = classify(parse(p))
        check("ortho 样例 2 → ortho", d["mode"] == "ortho", d["mode"])

    p = path_or_skip(external["mesh"])
    if p:
        doc = parse(p)
        d = classify(doc)
        check("mesh 样例 → mesh3d", d["mode"] == "mesh3d", d["mode"])
        check("mesh 样例 3DFACE 数量", d["counts"]["faces_3d"] == 52550,
              str(d["counts"]["faces_3d"]))
        mesh = build_mesh(doc)
        check("网格面数", mesh["counts"]["faces"] == 52550, str(mesh["counts"]))
        check("网格顶点焊接", 10000 < mesh["counts"]["vertices"] < 20000,
              str(mesh["counts"]["vertices"]))
        check("网格 bounds X ≈ 13124.6",
              abs(mesh["bounds"]["size"][0] - 13124.5789) < 1.0,
              str(mesh["bounds"]["size"]))
        fd, out = tempfile.mkstemp(suffix=".mesh.json")
        os.close(fd)
        try:
            write_mesh(mesh, out)
            with open(out, encoding="utf-8") as f:
                back = json.load(f)
            check("mesh JSON 可回读", back["counts"]["faces"] == 52550)
        finally:
            try:
                os.remove(out)
            except OSError:
                pass
    else:
        print("  SKIP 外部 3D 网格不存在")


def main() -> int:
    test_synthetic_block()
    test_real()
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
