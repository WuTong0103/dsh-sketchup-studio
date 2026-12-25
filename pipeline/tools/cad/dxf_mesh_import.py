#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3DFACE 网格 DXF → 可导入网格 JSON / SketchUp 组。

为什么单独做 3DFACE
-------------------
舞台项目里常见两种 DXF：
  * 2D 三视图：LINE/LWPOLYLINE，需要"反推"三维；
  * 3D 网格：3DFACE，本身就是三维面，**直接 1:1 导入最准**。

本脚本只做后者：读 3DFACE、按图层分组、焊接顶点、按图层名里的
`_M_材质` 建材质，输出 mesh JSON；加 `--build` 时通过桥导入 SketchUp。

用法
----
    python dxf_mesh_import.py 三维网格.dxf --out mesh.json
    python dxf_mesh_import.py 三维网格.dxf --out mesh.json --build
    python dxf_mesh_import.py 三维网格.dxf --out mesh.json --build --preview
    python dxf_mesh_import.py 三维网格.dxf --out mesh.json --limit 5000
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dxf_core import parse, faces  # type: ignore  # noqa: E402


# ACI 常用色 → RGB（只用于材质近似；真实颜色以 DXF 图层为准）
ACI_RGB = {
    1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0), 4: (0, 255, 255),
    5: (0, 0, 255), 6: (255, 0, 255), 7: (255, 255, 255), 8: (128, 128, 128),
    9: (192, 192, 192), 30: (255, 128, 0), 50: (255, 255, 0),
    70: (255, 0, 0), 250: (64, 64, 64), 251: (128, 128, 128),
    252: (160, 160, 160), 253: (192, 192, 192), 254: (224, 224, 224),
    255: (255, 255, 255),
}


def _material_of(layer: str) -> str | None:
    m = re.search(r"_M_([A-Za-z0-9_\-]+)$", layer)
    if m:
        return m.group(1)
    m = re.search(r"(?:MAT|MATERIAL)[_\-]([A-Za-z0-9_\-]+)$", layer, re.I)
    return m.group(1) if m else None


def _color_of(doc, layer: str) -> list[int]:
    lay = doc.layers.get(layer)
    aci = lay.color if lay else 7
    return list(ACI_RGB.get(aci, (180, 180, 180)))


def _triangle(points):
    """四边形按 0-1-2 / 0-2-3 三角化；三角形原样返回。"""
    if len(points) == 3:
        return [points]
    if len(points) >= 4:
        return [
            [points[0], points[1], points[2]],
            [points[0], points[2], points[3]],
        ]
    return []


def build_mesh(doc, limit: int | None = None):
    scale = doc.scale_to_mm
    if scale is None:
        raise SystemExit("单位未声明（$INSUNITS 缺失）；请先人工确认，或在 DXF 里补单位")
    fs = faces(doc, include_inserts=True)
    if limit:
        fs = fs[:limit]
    if not fs:
        raise SystemExit("这张 DXF 里没有 3DFACE；它不是三维网格，请走 classify/语义路线")

    verts: list[list[float]] = []
    index: dict[tuple[int, int, int], int] = {}
    groups = collections.OrderedDict()

    def vid(p):
        # 0.001 mm 精度焊接；避免浮点尾差把同一顶点拆开
        key = (round(p[0] * 1000), round(p[1] * 1000), round(p[2] * 1000))
        if key in index:
            return index[key]
        i = len(verts)
        index[key] = i
        verts.append([round(p[0] * scale, 4), round(p[1] * scale, 4), round(p[2] * scale, 4)])
        return i

    for layer, pts, _color in fs:
        if len(pts) < 3:
            continue
        g = groups.setdefault(layer, {
            "layer": layer,
            "material": _material_of(layer),
            "color": _color_of(doc, layer),
            "faces": [],
        })
        for tri in _triangle(pts):
            ids = [vid(p) for p in tri]
            if len(set(ids)) < 3:
                continue
            g["faces"].append(ids)

    groups = [g for g in groups.values() if g["faces"]]
    lo = [min(v[i] for v in verts) for i in range(3)] if verts else [0, 0, 0]
    hi = [max(v[i] for v in verts) for i in range(3)] if verts else [0, 0, 0]
    return {
        "schema": "dxf-universal.mesh.v1",
        "source": os.path.abspath(doc.path),
        "units": {"source": doc.unit_source, "scale_to_mm": scale},
        "vertices": verts,
        "groups": groups,
        "counts": {
            "vertices": len(verts),
            "faces": sum(len(g["faces"]) for g in groups),
            "layers": len(groups),
            "source_faces": len(fs),
        },
        "bounds": {
            "min": lo,
            "max": hi,
            "size": [hi[i] - lo[i] for i in range(3)],
        },
    }


def write_mesh(mesh, out_path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(mesh, f, ensure_ascii=False, separators=(",", ":"))
    return os.path.abspath(out_path)


def write_ruby(mesh_path: str, ruby_path: str) -> str:
    code = f"""# DXF 3DFACE mesh → SketchUp（自动生成，import 时执行）
require 'json'
path = {json.dumps(os.path.abspath(mesh_path).replace(chr(92), '/'))}
data = JSON.parse(File.read(path))
model = Sketchup.active_model
model.start_operation('DXF mesh import', true)
begin
  data['groups'].each do |g|
    mat = nil
    if g['material'] && !g['material'].to_s.empty?
      mat = model.materials[g['material']] || model.materials.add(g['material'])
      c = g['color'] || [180, 180, 180]
      mat.color = Sketchup::Color.new(c[0].to_i, c[1].to_i, c[2].to_i)
    end
    mesh = Geom::PolygonMesh.new
    g['faces'].each do |idx|
      pts = idx.map do |i|
        v = data['vertices'][i]
        Geom::Point3d.new(v[0].to_f / 25.4, v[1].to_f / 25.4, v[2].to_f / 25.4)
      end
      mesh.add_polygon(pts) if pts.length >= 3
    end
    grp = model.entities.add_group
    grp.name = g['layer'].to_s
    grp.entities.add_faces_from_mesh(mesh, 0, mat)
  end
  model.commit_operation
  puts 'DXF mesh imported: ' + data['counts']['faces'].to_s + ' faces'
rescue => e
  model.abort_operation
  raise e
end
"""
    with open(ruby_path, "w", encoding="utf-8") as f:
        f.write(code)
    return os.path.abspath(ruby_path)


def build_in_sketchup(mesh_path: str, ruby_path: str, timeout: float = 300.0,
                      preview: bool = False) -> dict:
    from sk_client import SC  # 延迟导入，离线模式不依赖桥
    c = SC(timeout=timeout)
    pong = c.ping(timeout=5)
    if not pong.get("ok", True):
        raise SystemExit("SketchUp 桥不在线；先 su_ensure")
    code = open(ruby_path, encoding="utf-8").read()
    return c.ruby(code, op_name="DXF mesh import", timeout=timeout,
                  preview=preview)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="3DFACE 网格 DXF → mesh JSON / SketchUp")
    ap.add_argument("dxf")
    ap.add_argument("--out", default=None, help="mesh JSON 输出路径")
    ap.add_argument("--limit", type=int, default=None, help="只导前 N 个面（调试）")
    ap.add_argument("--build", action="store_true", help="通过桥导入当前 SketchUp")
    ap.add_argument("--preview", action="store_true",
                    help="与 --build 一起：导入后立即撤销（真机冒烟）")
    ap.add_argument("--json", action="store_true", help="打印摘要 JSON")
    args = ap.parse_args(argv)

    doc = parse(args.dxf)
    mesh = build_mesh(doc, limit=args.limit)
    out = args.out or (os.path.splitext(args.dxf)[0] + ".mesh.json")
    out = write_mesh(mesh, out)

    summary = {
        "schema": "dxf-universal.mesh-import.v1",
        "source": os.path.abspath(args.dxf),
        "mesh": out,
        "counts": mesh["counts"],
        "bounds": mesh["bounds"],
        "groups": [{"layer": g["layer"], "material": g["material"],
                    "faces": len(g["faces"])} for g in mesh["groups"]],
    }
    if args.build:
        ruby = os.path.splitext(out)[0] + ".import.rb"
        write_ruby(out, ruby)
        summary["build"] = build_in_sketchup(out, ruby, preview=args.preview)
        summary["ruby"] = ruby
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"mesh: {out}")
        print("counts:", mesh["counts"])
        print("bounds:", mesh["bounds"])
        print("groups:", len(mesh["groups"]))
        for g in summary["groups"]:
            print(f"  {g['layer']:<42} {g['faces']:>6} faces  material={g['material']}")
        if args.build:
            print("build:", summary["build"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
