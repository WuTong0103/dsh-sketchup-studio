#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立面材质贴图 + 剖面（SectionPlane）测试。

离线：贴图路径解析（相对 facade JSON 目录）、缺贴图会报错、section 校验。
真机：舞台示例的 LED 材质必须带上纹理；剖面示例必须生成 1 个 SectionPlane。

跑法：
    python tests/verify_texture_section.py --touching-model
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
SECTION = os.path.join(ROOT, "examples", "facade_section.json")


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


def build(client, path: str):
    # 走和 CLI 一样的贴图解析：相对路径先解析成绝对路径，再交给 Ruby。
    data = json.loads(open(path, encoding="utf-8").read())
    errors = bf.resolve_textures(data, os.path.dirname(path))
    if errors:
        raise RuntimeError("; ".join(errors))
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(data, tmp, ensure_ascii=False)
    tmp.close()
    plan = tmp.name.replace("\\", "/")
    builder = os.path.join(ROOT, "build_facade.rb").replace("\\", "/")
    code = "\n".join([
        f"load '{builder}'",
        f"data = JSON.parse(File.read('{plan}'), symbolize_names: false)",
        "data['clear'] = true",
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])
    return client.ruby(code, undo=True, op_name="facade texture/section", timeout=180)


def main() -> int:
    # ---- 离线 -----------------------------------------------------------
    stage = json.loads(open(STAGE, encoding="utf-8").read())
    base = os.path.dirname(STAGE)
    tex_errors = bf.resolve_textures(stage, base)
    errors, _ = bf.validate(stage)
    c = Check()
    c.ok("舞台示例贴图路径可解析", not tex_errors, str(tex_errors))
    c.ok("舞台示例整体校验通过", not errors, str(errors))
    led = [f for f in stage["fixtures"] if f.get("kind") == "led"][0]
    c.ok("LED 贴图已转绝对路径", os.path.isabs(led["material"]["texture"]), led["material"]["texture"])

    bad = json.loads(json.dumps(stage))
    bad["fixtures"][0]["material"]["texture"] = "textures/does-not-exist.png"
    c.ok("缺贴图会被拦", bool(bf.resolve_textures(bad, base)))

    sec = json.loads(open(SECTION, encoding="utf-8").read())
    sec_errors, _ = bf.validate(sec)
    c.ok("剖面示例通过校验", not sec_errors, str(sec_errors))
    total = c.report("A. 贴图/剖面校验（离线）")

    if "--touching-model" not in sys.argv:
        print("\n   ⏭  真机部分跳过：加 --touching-model 才会建模（会清空当前文档）。")
        print("\n" + ("✅ 离线部分通过" if total == 0 else f"❌ 有 {total} 项未通过"))
        return 0 if total == 0 else 1

    client = SC(timeout=180)

    # ---- 真机：贴图 ------------------------------------------------------
    reply = build(client, STAGE)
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
    c2.ok("舞台模型回传 JSON", blob is not None)
    tex = client.ruby(
        "m = Sketchup.active_model; mat = m.materials['FD-LED图']; "
        "puts 'TEX=' + (mat && mat.texture ? mat.texture.filename.to_s : 'nil')",
        undo=False,
    )
    tex_out = str(tex.get("output", ""))
    c2.ok("LED 材质带纹理", "sample-led" in tex_out.lower(), tex_out.strip())
    shot = client.shot("texture-demo", width=1400, height=950)
    c2.ok("贴图截图已写出", bool(shot.get("path")), str(shot.get("path")))

    # ---- 真机：剖面 ------------------------------------------------------
    reply2 = build(client, SECTION)
    blob2 = None
    for line in reversed(str(reply2.get("output", "")).splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                blob2 = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    c2.ok("剖面模型回传 JSON", blob2 is not None)
    planes = client.ruby(
        "m = Sketchup.active_model; puts 'PLANES=' + m.entities.grep(Sketchup::SectionPlane).length.to_s",
        undo=False,
    )
    c2.ok("生成了 1 个 SectionPlane", "PLANES=1" in str(planes.get("output", "")),
          str(planes.get("output", "")).strip())
    shot2 = client.shot("section-demo", width=1400, height=950)
    c2.ok("剖面截图已写出", bool(shot2.get("path")), str(shot2.get("path")))

    total += c2.report("B. 真机贴图 + 剖面")
    client.ruby(
        "m = Sketchup.active_model; m.entities.grep(Sketchup::SectionPlane).each(&:erase!); m.entities.clear!",
        undo=False,
    )
    print("\n" + ("✅ 贴图/剖面验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())


