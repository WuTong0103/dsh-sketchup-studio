#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_kit 的单位契约（1.1.0 起：所有长度一律毫米）。

为什么要单独一条：单位是**静默错误**——模型差 1000 倍不会报错，只会让你在
截图里发现"怎么这么小"。这条测试把"毫米进、毫米出"钉成断言。

跑法：
    python tests/verify_su_kit.py --touching-model
（会在当前文档里建东西；确认没有要紧内容再加这个参数。）
"""

from __future__ import annotations

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from sk_client import SC  # noqa: E402


RUBY = r'''
require 'su_kit'
k = SuKit::Kit.new
k.reset
m = Sketchup.active_model
puts "UNITS=#{m.options['UnitsOptions']['LengthUnit']}"

k.box([0, 0, 0], 2000, 2000, 1200)
puts "BOX_MM=#{k.bbox_mm[:size].inspect}"

k.box_m([5.0, 0, 0], 1.0, 1.0, 1.0)
puts "BOX_M=#{k.bbox_mm[:size].inspect}"

k.cylinder([10_000, 0, 0], 500, 2000)
puts "CYL=#{k.bbox_mm[:size].inspect}"

k.camera([6000, 6000, 4000], [0, 0, 0])
eye = m.active_view.camera.eye.to_a.map { |v| (v * 25.4).round(1) }
puts "EYE=#{eye.inspect}"

puts "LEGACY_M=#{k.bbox_m[:size].inspect}"
puts "SUMMARY=#{k.summary[:bbox_mm][:size].inspect}"

m.entities.clear!
puts "CLEARED=#{m.entities.size}"
'''


def kv(text: str) -> dict:
    return {k: v for k, v in re.findall(r"([A-Z_]+)=(.+)", text)}


def num_list(raw: str):
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", raw or "")]


def close(a, b, tol=0.6) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def main() -> int:
    if "--touching-model" not in sys.argv:
        print("== su_kit 单位契约")
        print("   ⏭  已跳过：会在当前文档里建/清几何。确认文档空了再加 --touching-model。")
        return 0

    c = SC(timeout=180)
    r = c.ruby(RUBY, undo=False, timeout=180)
    out = r.get("output", "")
    vals = kv(out)

    checks = []

    def ok(name, cond, detail=""):
        checks.append((name, bool(cond), detail))

    ok("显示单位 = 毫米（LengthUnit=2）", vals.get("UNITS") == "2", f"实测 {vals.get('UNITS')}")
    ok("k.box 按毫米：2000×2000×1200", close(num_list(vals.get("BOX_MM", "")), [2000, 2000, 1200]),
       f"实测 {vals.get('BOX_MM')}")
    ok("k.box_m 显式米：1 m 放在 x=5000 → 总宽 6000", close(num_list(vals.get("BOX_M", "")), [6000, 2000, 1200]),
       f"实测 {vals.get('BOX_M')}")
    ok("k.cylinder 按毫米：半径 500 / 高 2000", close(num_list(vals.get("CYL", "")), [10500, 2500, 2000]),
       f"实测 {vals.get('CYL')}")
    ok("k.camera 按毫米", close(num_list(vals.get("EYE", "")), [6000, 6000, 4000], 1.0),
       f"实测 {vals.get('EYE')}")
    ok("旧 bbox_m 仍是米（迁移用）", close(num_list(vals.get("LEGACY_M", "")), [10.5, 2.5, 2.0], 0.05),
       f"实测 {vals.get('LEGACY_M')}")
    ok("summary 用 bbox_mm", close(num_list(vals.get("SUMMARY", "")), [10500, 2500, 2000]),
       f"实测 {vals.get('SUMMARY')}")
    ok("收尾清空", vals.get("CLEARED") == "0", f"实测 {vals.get('CLEARED')}")

    print("\n== su_kit 单位契约（毫米）")
    bad = 0
    for name, good, detail in checks:
        print(f"   {'✅' if good else '❌'} {name}" + (f"   {detail}" if detail else ""))
        bad += 0 if good else 1
    print("\n" + ("✅ su_kit 单位契约通过" if bad == 0 else f"❌ 有 {bad} 项未通过"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

