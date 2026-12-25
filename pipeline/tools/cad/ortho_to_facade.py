#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ortho.json → facade JSON（2D 多视图的 3D 构件候选）。

这是“能建”的第一步，不是精密还原：
  * 用 top 的 X/Y 范围 + front 的 Z 范围生成轴对齐体块；
  * 桁架、灯位、屏体先按体块近似；
  * 输出 assumptions/questions，明确哪些需要细节图；
  * 默认只写 facade JSON，不碰模型；--build --confirm 才调用 build_facade.py。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

SCHEMA = "su.ortho-facade.v1"
ROLE_KIND = {
    "platform": ("masses", "platform"),
    "structure": ("masses", "wall"),
    "wall": ("masses", "wall"),
    "roof": ("masses", "wall"),
    "screen": ("fixtures", "led"),
    "truss": ("fixtures", "truss"),
    "light": ("fixtures", "fixture"),
    "decor": ("fixtures", "fixture"),
    "equipment": ("fixtures", "fixture"),
}
SKIP = {"detail", "dimension", "text", "title", "unknown"}


def union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    mn = [min(b["min"][i] for b in boxes) for i in range(3)]
    mx = [max(b["max"][i] for b in boxes) for i in range(3)]
    return {"min": mn, "max": mx, "size": [mx[i] - mn[i] for i in range(3)]}


def local(box, view_box):
    if not box or not view_box:
        return None
    return {
        "min": [box["min"][i] - view_box["min"][i] for i in range(3)],
        "max": [box["max"][i] - view_box["min"][i] for i in range(3)],
        "size": list(box["size"]),
    }


def build_facade(ortho: dict, name: str | None = None):
    views = ortho.get("views") or {}
    comps = ortho.get("components") or []
    by_role = {}
    for c in comps:
        role = c.get("role")
        if role in SKIP:
            continue
        by_role.setdefault(role, []).append(c)

    masses = []
    fixtures = []
    assumptions = []
    questions = []
    levels = {}

    for role, items in by_role.items():
        target, kind = ROLE_KIND.get(role, ("fixtures", "fixture"))
        front = union([c["bbox"] for c in items if c.get("view") == "front"])
        top = union([c["bbox"] for c in items if c.get("view") == "top"])
        side = union([c["bbox"] for c in items if c.get("view") == "side"])
        fv = (views.get("front") or {}).get("bbox")
        tv = (views.get("top") or {}).get("bbox")
        sv = (views.get("side") or {}).get("bbox")
        f = local(front, fv)
        t = local(top, tv)
        s = local(side, sv)
        # X 取 top（其次 front），Y 取 top，Z 取 front（其次 side）
        xsrc = t or f
        zsrc = f or s
        if not xsrc or not zsrc:
            assumptions.append(f"{role}: 缺少 front/top 视图，未生成")
            continue
        x0, x1 = xsrc["min"][0], xsrc["max"][0]
        y0, y1 = (t["min"][1], t["max"][1]) if t else (0.0, max(1.0, s["size"][0] if s else 100.0))
        z0, z1 = zsrc["min"][1], zsrc["max"][1]
        if x1 <= x0 or z1 <= z0 or y1 <= y0:
            assumptions.append(f"{role}: 尺寸退化，跳过")
            continue
        spec = {
            "kind": kind,
            "name": f"OR-{role}",
            "x0": round(x0, 1), "x1": round(x1, 1),
            "y0": round(y0, 1), "y1": round(y1, 1),
            "z0": round(z0, 1), "z1": round(z1, 1),
            "material": {"name": f"OR-{role}", "rgb": "B8B8B8"},
        }
        (masses if target == "masses" else fixtures).append(spec)
        levels[role] = round(z0, 1)
        if role == "truss":
            assumptions.append("桁架按轴对齐体块近似；弦杆/腹杆需节点图")
        if role == "light":
            assumptions.append("灯位按体块近似；数量/朝向需灯光图")
            questions.append("灯具数量、安装标高、朝向需确认")
        if role == "screen":
            assumptions.append("LED 屏按体块近似；箱体拼缝/弧度需屏体图")

    if not masses and not fixtures:
        questions.append("没有可建构件：ortho 视图/角色为空")
    facade = {
        "schema": SCHEMA,
        "meta": {
            "name": name or os.path.splitext(os.path.basename(ortho.get("source", "ortho")))[0],
            "units": "mm",
            "view": "front",
            "source": ortho.get("source", ""),
            "note": "由 ortho.json bbox 推断；这是候选，不是精密还原",
        },
        "levels": levels,
        "masses": masses,
        "fixtures": fixtures,
        "questions": questions + [
            "确认 top/front 的坐标原点是否一致",
            "确认桁架/灯/屏的细节构造",
        ],
        "assumptions": assumptions,
    }
    return facade


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ortho.json → facade JSON（3D 候选）")
    ap.add_argument("ortho")
    ap.add_argument("--out", default=None)
    ap.add_argument("--name")
    ap.add_argument("--build", action="store_true", help="调用 build_facade.py 建模")
    ap.add_argument("--confirm", action="store_true",
                    help="与 --build 一起使用；没有它只打印命令不执行")
    args = ap.parse_args(argv)

    with open(args.ortho, encoding="utf-8") as f:
        ortho = json.load(f)
    facade = build_facade(ortho, args.name)
    out = args.out or (os.path.splitext(args.ortho)[0] + ".facade.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(facade, f, ensure_ascii=False, indent=2)
    print(out)
    print(f"masses={len(facade['masses'])} fixtures={len(facade['fixtures'])} "
          f"questions={len(facade['questions'])} assumptions={len(facade['assumptions'])}")
    if args.build:
        cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "build_facade.py"), out, "--confirm"]
        print("build:", " ".join(cmd))
        if not args.confirm:
            print("未执行：加 --confirm 才会真的建模")
            return 0
        return subprocess.call(cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
