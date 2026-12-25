#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立面 panel 的矩形洞口测试（不用布尔，拆格子留洞）。

离线：校验器能识别 panel + 洞口。
真机：建 6000×3000 墙、门洞 1000×2100、窗洞 2000×1500，断言
      洞口中心是空的、实墙中心是实的。

跑法：
    python tests/verify_openings.py --touching-model
"""

from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "build"))

import build_facade as bf  # noqa: E402
from sk_client import SC  # noqa: E402

EXAMPLE = os.path.join(ROOT, "examples", "facade_panel.json")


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


def main() -> int:
    with open(EXAMPLE, encoding="utf-8") as f:
        data = json.load(f)

    errors, warnings = bf.validate(data)
    c = Check()
    c.ok("panel 示例通过校验", not errors, str(errors))
    total = c.report("A. panel 校验（离线）")

    if "--touching-model" not in sys.argv:
        print("\n   ⏭  真机部分跳过：加 --touching-model 才会建模（会清空当前文档）。")
        print("\n" + ("✅ 洞口校验通过" if total == 0 else f"❌ 有 {total} 项未通过"))
        return 0 if total == 0 else 1

    plan = EXAMPLE.replace("\\", "/")
    builder = os.path.join(ROOT, "build_facade.rb").replace("\\", "/")
    code = "\n".join([
        f"load '{builder}'",
        f"data = JSON.parse(File.read('{plan}'), symbolize_names: false)",
        "data['clear'] = true",
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])
    client = SC(timeout=180)
    reply = client.ruby(code, undo=True, op_name="panel test", timeout=180)
    blob = None
    for line in reversed(str(reply.get("output", "")).splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                blob = json.loads(line)
                break
            except json.JSONDecodeError:
                continue

    c2 = Check()
    c2.ok("生成器回传 JSON", blob is not None)
    if blob:
        size = (blob.get("bbox_mm") or {}).get("size") or []
        c2.ok("墙板 6000×200×3000", size == [6000.0, 200.0, 3000.0], str(size))
        c2.ok("拆成多块（不是一整块）", len(blob.get("parts", [])) >= 4, f"{len(blob.get('parts', []))} 块")

        # 洞口中心应为空，实墙中心应为实
        probe = """
m = Sketchup.active_model
holes = [[1300.0, 1000.0], [4200.0, 1600.0]]
solid = [3000.0, 2800.0]
def occupied?(m, x, z)
  pt = Geom::Point3d.new((x).mm, (100).mm, (z).mm)
  m.entities.grep(Sketchup::Group).any? { |g| g.bounds.contains?(pt) }
end
puts 'HOLE1=' + occupied?(m, holes[0][0], holes[0][1]).to_s
puts 'HOLE2=' + occupied?(m, holes[1][0], holes[1][1]).to_s
puts 'SOLID=' + occupied?(m, solid[0], solid[1]).to_s
"""
        r2 = client.ruby(probe, undo=False)
        out = str(r2.get("output", ""))
        c2.ok("门洞中心是空的", "HOLE1=false" in out, out.strip().replace("\n", " / "))
        c2.ok("窗洞中心是空的", "HOLE2=false" in out, "")
        c2.ok("实墙中心是实的", "SOLID=true" in out, "")

    total += c2.report("B. 真机洞口（panel）")
    client.ruby("Sketchup.active_model.entities.clear!", undo=False)
    print("\n" + ("✅ 洞口验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
