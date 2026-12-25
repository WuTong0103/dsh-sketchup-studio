#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网格/三角面体检（trimesh）。

两种输入：
  * dxf_mesh_import.py 生成的 mesh JSON；
  * .obj/.stl/.ply/.dae 等 trimesh 能读的网格。

检查：
  * 退化三角形、重复面、边界边、非流形边；
  * 顶点/面数、包围盒、面积、体积、watertight；
  * 按 group/layer 分组统计（mesh JSON）。

如果当前解释器没有 trimesh，会自动切到插件里的 `.venv` 重新执行。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys


SCHEMA = "su.mesh-audit.v1"


def _venv_python():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, "..", "..", ".."))
    p = os.path.join(root, ".venv", "Scripts", "python.exe")
    return p if os.path.exists(p) else None


def _ensure_trimesh():
    try:
        import trimesh  # noqa: F401
        import numpy  # noqa: F401
        return True
    except Exception:
        vp = _venv_python()
        if vp and os.path.normcase(vp) != os.path.normcase(sys.executable):
            os.execv(vp, [vp, os.path.abspath(__file__)] + sys.argv[1:])
        return False


def _load_mesh_json(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    verts = data.get("vertices") or []
    groups = data.get("groups") or []
    faces = []
    by_group = []
    for g in groups:
        gf = g.get("faces") or []
        start = len(faces)
        faces.extend(gf)
        by_group.append({"layer": g.get("layer"), "material": g.get("material"),
                         "faces": len(gf), "start": start})
    return data, verts, faces, by_group


def _edge_stats(mesh):
    import numpy as np
    if len(mesh.faces) == 0:
        return {"boundary_edges": 0, "nonmanifold_edges": 0}
    edges = mesh.edges_sorted
    if len(edges) == 0:
        return {"boundary_edges": 0, "nonmanifold_edges": 0}
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return {
        "boundary_edges": int((counts == 1).sum()),
        "nonmanifold_edges": int((counts > 2).sum()),
    }


def _mesh_stats(trimesh, np, vertices, faces):
    m = trimesh.Trimesh(vertices=np.asarray(vertices, dtype=float),
                        faces=np.asarray(faces, dtype=int), process=False)
    areas = m.area_faces
    degenerate = int((areas < 1e-9).sum())
    f = np.sort(np.asarray(faces, dtype=int), axis=1)
    _, counts = np.unique(f, axis=0, return_counts=True)
    duplicate = int(counts.sum() - len(counts))
    edges = _edge_stats(m)
    return {
        "vertices": int(len(vertices)),
        "faces": int(len(faces)),
        "degenerate_faces": degenerate,
        "duplicate_faces": duplicate,
        **edges,
        "area_mm2": round(float(m.area), 1),
        "volume_mm3": round(float(m.volume), 1) if m.is_volume else None,
        "watertight": bool(m.is_watertight),
        "bbox_mm": [[round(float(v), 1) for v in m.bounds[0]],
                    [round(float(v), 1) for v in m.bounds[1]]],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="trimesh 网格/三角面体检")
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    if not _ensure_trimesh():
        print("没有 trimesh，也没有插件 .venv；先安装 .venv/trimesh", file=sys.stderr)
        return 3
    import numpy as np
    import trimesh

    p = os.path.abspath(args.path)
    by_group = []
    if p.lower().endswith(".json"):
        data, verts, faces, by_group = _load_mesh_json(p)
        stats = _mesh_stats(trimesh, np, verts, faces)
        source = {"kind": "mesh-json", "layers": data.get("counts", {}).get("layers")}
    else:
        obj = trimesh.load(p, force="scene")
        meshes = list(obj.geometry.values()) if hasattr(obj, "geometry") else [obj]
        allv = []
        allf = []
        off = 0
        for m in meshes:
            allv.extend(m.vertices.tolist())
            allf.extend((np.asarray(m.faces) + off).tolist())
            off += len(m.vertices)
        stats = _mesh_stats(trimesh, np, allv, allf)
        source = {"kind": os.path.splitext(p)[1].lower(), "parts": len(meshes)}

    r = {"schema": SCHEMA, "source": p, "input": source,
         "stats": stats, "groups": by_group[:200],
         "warnings": []}
    if stats["degenerate_faces"]:
        r["warnings"].append(f"退化三角面 {stats['degenerate_faces']}")
    if stats["duplicate_faces"]:
        r["warnings"].append(f"重复面 {stats['duplicate_faces']}")
    if stats["nonmanifold_edges"]:
        r["warnings"].append(f"非流形边 {stats['nonmanifold_edges']}")
    if not stats["watertight"]:
        r["warnings"].append("网格不是 watertight（有开口/边界或非流形）")

    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
    else:
        print(f"=== {p} ===")
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        for w in r["warnings"]:
            print("⚠", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
