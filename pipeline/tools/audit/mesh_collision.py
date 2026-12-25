#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三角面级碰撞：读 audit_mesh.rb 的 mesh snapshot，用 trimesh + FCL 精确检测。

输入：
  {schema: su.mesh-snapshot.v1, groups:[{name, triangles:[[p,p,p],...]}]}
输出：
  {schema: su.mesh-collision.v1, checked_pairs, collisions:[...]}

没有 trimesh/FCL 时自动切到插件 .venv。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

SCHEMA = "su.mesh-collision.v1"


def _venv_python():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, "..", "..", ".."))
    p = os.path.join(root, ".venv", "Scripts", "python.exe")
    return p if os.path.exists(p) else None


def _ensure():
    try:
        import trimesh  # noqa
        import fcl  # noqa
        return True
    except Exception:
        vp = _venv_python()
        if vp and os.path.normcase(vp) != os.path.normcase(sys.executable):
            os.execv(vp, [vp, os.path.abspath(__file__)] + sys.argv[1:])
        return False


def _box(tris):
    xs = [p[0] for t in tris for p in t]
    ys = [p[1] for t in tris for p in t]
    zs = [p[2] for t in tris for p in t]
    return [min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="trimesh/FCL 三角面碰撞")
    ap.add_argument("snapshot")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--min-triangles", type=int, default=1)
    args = ap.parse_args(argv)

    if not _ensure():
        print("缺少 trimesh 或 python-fcl；装到插件 .venv 后重试", file=sys.stderr)
        return 3
    import numpy as np
    import trimesh
    from trimesh.collision import CollisionManager

    with open(args.snapshot, encoding="utf-8") as f:
        snap = json.load(f)
    groups = snap.get("groups") or []
    cm = CollisionManager()
    meshes = {}
    boxes = {}
    skipped = []
    for g in groups:
        name = str(g.get("name") or "?")
        tris = g.get("triangles") or []
        if len(tris) < args.min_triangles:
            skipped.append({"name": name, "reason": f"triangles={len(tris)}"})
            continue
        verts = []
        faces = []
        for t in tris:
            if len(t) != 3:
                continue
            base = len(verts)
            verts.extend(t)
            faces.append([base, base + 1, base + 2])
        if not faces:
            continue
        m = trimesh.Trimesh(vertices=np.asarray(verts, dtype=float),
                            faces=np.asarray(faces, dtype=int), process=False)
        meshes[name] = m
        boxes[name] = _box(tris)
        cm.add_object(name, m)

    collisions = []
    try:
        raw = cm.in_collision_internal(return_names=True)
    except Exception as e:
        raw = []
        collisions.append({"error": f"{type(e).__name__}: {e}"})
    # trimesh 不同版本返回 set/list，或 (bool, set)
    if isinstance(raw, tuple) and len(raw) == 2 and isinstance(raw[0], bool):
        raw = raw[1]
    if isinstance(raw, set):
        raw = list(raw)
    for item in raw or []:
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            a, b = str(item[0]), str(item[1])
            collisions.append({"a": a, "b": b})
    checked = len(meshes) * (len(meshes) - 1) // 2
    r = {
        "schema": SCHEMA,
        "source": os.path.abspath(args.snapshot),
        "groups": len(meshes),
        "triangles": int(sum(len(m.faces) for m in meshes.values())),
        "checked_pairs": checked,
        "collision_count": len([c for c in collisions if "a" in c]),
        "collisions": collisions,
        "skipped": skipped,
        "boxes": boxes,
    }
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
    else:
        print(f"groups={r['groups']} triangles={r['triangles']} pairs={checked}")
        for c in collisions:
            print("  ⚠", c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
