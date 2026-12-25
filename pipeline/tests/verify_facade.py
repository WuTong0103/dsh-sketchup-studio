#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立面/门头建模的回归测试。

离线部分：facade JSON 校验器（缺字段 / 尺寸退化会被拦）。
真机部分：把示例门头建出来，核对包围盒、台面、LED、灯数、灯带数。

跑法：
    python tests/verify_facade.py                # 只跑离线校验
    python tests/verify_facade.py --touching-model   # 额外真机建模（会清空当前文档）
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

EXAMPLE = os.path.join(ROOT, "examples", "facade_sample.json")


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


def load_example():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    total = 0

    # ---- 离线：校验器 -------------------------------------------------------
    c = Check()
    data = load_example()
    errors, warnings = bf.validate(data)
    c.ok("示例 facade JSON 通过校验", not errors, str(errors))
    c.ok("示例给出疑问清单", bool(data.get("questions")), f"{len(data.get('questions') or [])} 条")

    bad = json.loads(json.dumps(data))
    bad["masses"][0]["x1"] = bad["masses"][0]["x0"]
    bad_errors, _ = bf.validate(bad)
    c.ok("尺寸退化会被拦", any("退化" in e for e in bad_errors), str(bad_errors))

    bad2 = json.loads(json.dumps(data))
    del bad2["masses"][0]["z0"]
    bad2_errors, _ = bf.validate(bad2)
    c.ok("缺字段会被拦", any("x0/y0/z0" in e for e in bad2_errors), str(bad2_errors))

    total += c.report("A. facade JSON 校验（离线）")

    # ---- 真机 ---------------------------------------------------------------
    if "--touching-model" not in sys.argv:
        print("\n   ⏭  真机部分跳过：加 --touching-model 才会建模（会清空当前文档）。")
        print("\n" + ("✅ 立面校验通过" if total == 0 else f"❌ 有 {total} 项未通过"))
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
    reply = client.ruby(code, undo=True, op_name="facade test", timeout=180)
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
        c2.ok("总宽 16000", abs((size[0] if len(size) > 0 else 0) - 16000) < 1, str(size))
        c2.ok("总高 9000", abs((size[2] if len(size) > 2 else 0) - 9000) < 1, str(size))
        c2.ok("含台阶后深度 23600", abs((size[1] if len(size) > 1 else 0) - 23600) < 1, str(size))

        parts = {p.get("name"): p for p in blob.get("parts", [])}
        platform = parts.get("FD-舞台台面")
        c2.ok("台面 16000×20000×800（X/Y/Z）", platform and platform.get("size_mm") == [16000.0, 20000.0, 800.0],
              str(platform))
        led = parts.get("FD-中心LED大屏")
        c2.ok("LED 10000×7500×80（X/Y/Z）", led and led.get("size_mm") == [10000.0, 80.0, 7500.0], str(led))
        lights = [n for n in parts if n and n.startswith("FD-桁架灯-")]
        c2.ok("9 盏桁架灯", len(lights) == 9, f"{len(lights)} 盏")
        bands = [n for n in parts if n and n.startswith("FD-水纹灯带-")]
        c2.ok("3 道水纹灯带", len(bands) == 3, f"{len(bands)} 道")
        corners = [n for n in parts if n in ("FD-左圆角", "FD-右圆角")]
        truss = [n for n in parts if n and n.startswith("FD-顶部桁架-")]
        c2.ok("两角圆角实体", len(corners) == 2, f"{len(corners)} 个")
        volutes = [n for n in parts if n and n.startswith("FD-") and "卷草" in n]
        c2.ok("两角卷草", len(volutes) == 2, f"{len(volutes)} 个")
        c2.ok("桁架由多根杆件组成", len(truss) >= 8, f"{len(truss)} 根")
        c2.ok("构件全部建成", all(p.get("ok") for p in blob.get("parts", [])))

    total += c2.report("B. 真机建模（stage 示例）")
    client.ruby("Sketchup.active_model.entities.clear!", undo=False)
    print("\n" + ("✅ 立面建模验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

