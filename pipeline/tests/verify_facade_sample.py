#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成立面样例（facade_sample.json）的回归测试。

离线：校验器通过、有疑问清单、包围盒与 JSON 一致。
真机（可选，--touching-model）：用 build_facade.rb 建模后回传的包围盒与 JSON 一致。

跑法：
    python tests/verify_facade_sample.py
    python tests/verify_facade_sample.py --touching-model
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

SAMPLE = os.path.join(ROOT, "examples", "facade_sample.json")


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
    data = json.loads(open(SAMPLE, encoding="utf-8").read())
    errors, _ = bf.validate(data)
    c = Check()
    c.ok("合成样例校验通过", not errors, str(errors))
    c.ok("样例给出疑问清单", bool(data.get("questions")), f"{len(data.get('questions') or [])} 条")

    xs, ys, zs = [], [], []
    for group in ("masses", "fixtures"):
        for s in data[group]:
            if all(k in s for k in ("x0", "x1", "y0", "y1", "z0", "z1")):
                xs += [float(s["x0"]), float(s["x1"])]
                ys += [float(s["y0"]), float(s["y1"])]
                zs += [float(s["z0"]), float(s["z1"])]
    size = [round(max(xs) - min(xs)), round(max(ys) - min(ys)), round(max(zs) - min(zs))]
    expected = [6000, 4000, 4200]
    c.ok("JSON 计算包围盒 6000×4000×4200", size == expected, str(size))
    total = c.report("A. 合成立面样例校验（离线）")

    if "--touching-model" not in sys.argv:
        print("\n   ⏭  真机部分跳过：加 --touching-model 才会建模（会清空当前文档）。")
        print("\n" + ("✅ 离线部分通过" if total == 0 else f"❌ 有 {total} 项未通过"))
        return 0 if total == 0 else 1

    errs = bf.resolve_textures(data, os.path.dirname(SAMPLE))
    c2 = Check()
    c2.ok("贴图路径解析", not errs, str(errs))
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(data, tmp, ensure_ascii=False)
    tmp.close()
    builder = os.path.join(ROOT, "build_facade.rb").replace("\\", "/")
    code = "\n".join([
        f"load '{builder}'",
        f"data = JSON.parse(File.read('{tmp.name.replace(chr(92), '/')}'), symbolize_names: false)",
        "data['clear'] = true",
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])
    client = SC(timeout=180)
    reply = client.ruby(code, undo=True, op_name="facade sample test", timeout=180)
    out = str(reply.get("output", ""))
    blob = None
    try:
        start = out.find('{"units"')
        blob = json.loads(out[start:out.rindex("}") + 1]) if start >= 0 else None
    except (ValueError, json.JSONDecodeError):
        blob = None
    c2.ok("生成器回传 JSON", blob is not None)
    if blob:
        bbox = (blob.get("bbox_mm") or {}).get("size") or []
        c2.ok("建模包围盒 6000×4000×4200", bbox == [6000.0, 4000.0, 4200.0], str(bbox))
        parts = blob.get("parts") or []
        c2.ok("生成构件数 ≥ 3", len(parts) >= 3, f"{len(parts)}")
    total += c2.report("B. 真机合成样例")
    client.ruby("Sketchup.active_model.entities.clear!", undo=False)
    print("\n" + ("✅ 合成样例验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
