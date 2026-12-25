#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三视图（前/侧/后/顶）与侧立面 panel（plane=yz）测试。

离线：views 结构合法、侧墙 panel 校验通过。
真机：舞台模型按 4 个 preset 各截一张图；侧墙 panel 的洞中心为空。

跑法：
    python tests/verify_views.py --touching-model
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "build"))

import build_facade as bf  # noqa: E402
from sk_client import SC  # noqa: E402

STAGE = os.path.join(ROOT, "examples", "facade_sample.json")
BUILDER = os.path.join(ROOT, "build_facade.rb").replace("\\", "/")


class Check:
    def __init__(self):
        self.items = []

    def ok(self, name, cond, detail=""):
        self.items.append((name, bool(cond), detail))

    def report(self, title):
        print(f"\n== {title}")
        bad = 0
        for name, good, detail in self.items:
            print(f"   {'✅' if good else '❌'} {name}" + (f"   {detail}" if detail else ""))
            bad += 0 if good else 1
        return bad


def prepare(path: str) -> str:
    data = json.loads(open(path, encoding="utf-8").read())
    errors = bf.resolve_textures(data, os.path.dirname(path))
    if errors:
        raise RuntimeError("; ".join(errors))
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(data, tmp, ensure_ascii=False)
    tmp.close()
    return tmp.name.replace("\\", "/")


def build(client, plan: str):
    code = "\n".join([
        f"load '{BUILDER}'",
        f"data = JSON.parse(File.read('{plan}'), symbolize_names: false)",
        "data['clear'] = true",
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])
    return client.ruby(code, undo=True, op_name="views test", timeout=180)


def main() -> int:
    stage = json.loads(open(STAGE, encoding="utf-8").read())
    views = stage.get("views") or {}
    errors, _ = bf.validate(stage)
    c = Check()
    c.ok("stage 校验通过", not errors, str(errors))
    c.ok("有 4 个视图", set(views) >= {"front", "side", "back", "top"}, str(sorted(views)))
    for name, cam in views.items():
        c.ok(f"{name} 有 eye/target", all(k in cam for k in ("eye", "target")), str(cam))

    side_wall = {
        "meta": {"name": "侧墙", "units": "mm"},
        "levels": {"top": 3000},
        "masses": [],
        "fixtures": [{
            "kind": "panel", "plane": "yz", "name": "FD-侧墙",
            "x0": 0, "x1": 200, "y0": 0, "y1": 6000, "z0": 0, "z1": 3000,
            "openings": [{"y0": 1000, "y1": 2000, "z0": 0, "z1": 2100}],
        }],
    }
    side_errors, _ = bf.validate(side_wall)
    c.ok("侧墙 panel 校验通过", not side_errors, str(side_errors))
    total = c.report("A. 视图/侧墙校验（离线）")

    if "--touching-model" not in sys.argv:
        print("\n   ⏭  真机部分跳过：加 --touching-model 才会建模。")
        print("\n" + ("✅ 离线部分通过" if total == 0 else f"❌ 有 {total} 项未通过"))
        return 0 if total == 0 else 1

    client = SC(timeout=180)
    plan = prepare(STAGE)
    reply = build(client, plan)
    c2 = Check()
    c2.ok("舞台模型回传 JSON", "{" in str(reply.get("output", "")))

    produced = []
    for name in ("front", "side", "back", "top"):
        cam = views[name]
        shot = client.shot(f"view-{name}", width=1200, height=900, camera=cam, zoom=False)
        path = shot.get("path")
        good = bool(path and os.path.isfile(path) and os.path.getsize(path) > 5000)
        c2.ok(f"{name} 视图截图", good, str(path))
        produced.append(path)

    c2.ok("四张图互不相同", len(set(produced)) == 4, str(produced))

    # 侧立面 panel（yz）：y 方向 6000，洞口中心应为空
    tmp_side = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(side_wall, tmp_side, ensure_ascii=False)
    tmp_side.close()
    reply2 = build(client, tmp_side.name.replace("\\", "/"))
    c2.ok("侧墙模型回传 JSON", "{" in str(reply2.get("output", "")))
    probe = """
m = Sketchup.active_model
puts 'SIZE=' + [m.bounds.width * 25.4, m.bounds.height * 25.4, m.bounds.depth * 25.4].map { |v| v.round }.inspect
pt = Geom::Point3d.new(100.mm, 1500.mm, 1000.mm)
puts 'HOLE=' + m.entities.grep(Sketchup::Group).any? { |g| g.bounds.contains?(pt) }.to_s
pt2 = Geom::Point3d.new(100.mm, 3000.mm, 1000.mm)
puts 'SOLID=' + m.entities.grep(Sketchup::Group).any? { |g| g.bounds.contains?(pt2) }.to_s
"""
    r2 = client.ruby(probe, undo=False)
    out = str(r2.get("output", ""))
    c2.ok("侧墙尺寸 200×6000×3000", "SIZE=[200, 6000, 3000]" in out, out.strip().replace("\n", " / "))
    c2.ok("侧墙洞口中心为空", "HOLE=false" in out, "")
    c2.ok("侧墙实墙中心为实", "SOLID=true" in out, "")

    total += c2.report("B. 真机三视图 + 侧墙")
    client.ruby("Sketchup.active_model.entities.clear!", undo=False)
    print("\n" + ("✅ 三视图验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
