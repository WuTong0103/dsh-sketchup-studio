#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage_dxf.py 的回归。

离线：块展开（旋转/缩放/层继承/块基点/MINSERT）始终执行；
      若设置 SU_TEST_DXF_STAGE 指向一张三视图 DXF，再跑提取器并校验 stage JSON。
真机：加 --touching-model 且样例存在时建模核对包围盒。

没有任何自带的三视图图纸（私有样例不随仓库分发）；未设置环境变量时只做 SKIP 标注，
不会把未执行的样例检查算作通过。

跑法：
    python tests/verify_stage_dxf.py
    python tests/verify_stage_dxf.py --touching-model
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "build"))

import build_facade as bf  # noqa: E402
from sk_client import SC  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools", "cad"))
from stage_dxf import expand_blocks  # noqa: E402
from dxf_import import Block  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "cad", "stage_dxf.py")
DXF = os.environ.get("SU_TEST_DXF_STAGE", "")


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


def block_expansion_checks() -> int:
    c = Check()
    blocks = {"LAMP": [
        {"type": "LINE", "layer": "0", "p1": (0.0, 0.0), "p2": (100.0, 0.0)},
        {"type": "CIRCLE", "layer": "0", "c": (100.0, 0.0), "r": 50.0},
    ]}
    ins = [{"type": "INSERT", "name": "LAMP", "at": (1000.0, 2000.0),
            "sx": 2.0, "sy": 2.0, "rot": 90.0, "layer": "LIGHTING"}]
    exp = expand_blocks(ins, blocks)
    line = next((e for e in exp if e["type"] == "LINE"), None)
    circ = next((e for e in exp if e["type"] == "CIRCLE"), None)
    c.ok("块展开：线旋转/缩放", bool(line) and abs(line["p1"][0] - 1000) < 1e-6
         and abs(line["p1"][1] - 2000) < 1e-6 and abs(line["p2"][1] - 2200) < 1e-6,
         str(line))
    c.ok("块展开：圆半径缩放/层继承", bool(circ) and abs(circ["r"] - 100) < 1e-6
         and circ.get("layer") == "LIGHTING", str(circ))

    blk = Block((10.0, 10.0))
    blk.extend([{"type": "LINE", "layer": "0", "p1": (10.0, 10.0), "p2": (110.0, 10.0)}])
    e2 = expand_blocks([{"type": "INSERT", "name": "B2", "at": (1000.0, 2000.0),
                         "sx": 2.0, "sy": 2.0, "rot": 90.0, "layer": "STRUCTURE"}],
                       {"B2": blk})
    l2 = next((e for e in e2 if e["type"] == "LINE"), None)
    c.ok("块基点被正确扣除", bool(l2) and abs(l2["p1"][0] - 1000) < 1e-6
         and abs(l2["p1"][1] - 2000) < 1e-6 and abs(l2["p2"][1] - 2200) < 1e-6, str(l2))

    blk2 = Block((0.0, 0.0))
    blk2.append({"type": "CIRCLE", "layer": "0", "c": (0.0, 0.0), "r": 10.0})
    e3 = expand_blocks([{"type": "INSERT", "name": "M", "at": (0.0, 0.0),
                         "sx": 1.0, "sy": 1.0, "rot": 0.0, "layer": "LIGHTING",
                         "minsert": True, "rows": 2, "cols": 2,
                         "row_sp": 1000.0, "col_sp": 500.0}], {"M": blk2})
    cs = sorted((round(e["c"][0]), round(e["c"][1])) for e in e3 if e["type"] == "CIRCLE")
    c.ok("MINSERT 展开 4 个", cs == [(0, 0), (0, 1000), (500, 0), (500, 1000)], str(cs))
    return c.report("B. 块展开（离线）")


def main() -> int:
    have = bool(DXF) and os.path.isfile(DXF)
    total = 0
    data = None
    tmp_name = None
    if not have:
        print("  SKIP stage 三视图样例未提供（设置 SU_TEST_DXF_STAGE=<三视图.dxf> 可启用离线提取检查）")
    else:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        tmp.close()
        tmp_name = tmp.name
        proc = subprocess.run([sys.executable, TOOL, DXF, "--out", tmp.name],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        c = Check()
        c.ok("提取器正常退出", proc.returncode == 0, (proc.stderr or "").strip()[:300])
        data = json.loads(open(tmp.name, encoding="utf-8").read()) if proc.returncode == 0 else None
        c.ok("输出 stage JSON", isinstance(data, dict))
        if data:
            errors, _ = bf.validate(data)
            c.ok("stage JSON 通过校验", not errors, str(errors))
            c.ok("有体块或构件", bool(data.get("masses") or data.get("fixtures")))
        total += c.report("A. stage_dxf 自动提取（离线）")

    total += block_expansion_checks()

    if not have or "--touching-model" not in sys.argv or data is None:
        print("\n   ⏭  真机部分跳过（需要 SU_TEST_DXF_STAGE 样例与 --touching-model）。")
        print("\n" + ("✅ 离线部分通过" if total == 0 else f"❌ 有 {total} 项未通过"))
        return 0 if total == 0 else 1

    errs = bf.resolve_textures(data, os.path.dirname(DXF))
    c2 = Check()
    c2.ok("贴图路径解析", not errs, str(errs))
    builder = os.path.join(ROOT, "build_facade.rb").replace("\\", "/")
    code = "\n".join([
        f"load '{builder}'",
        f"data = JSON.parse(File.read('{tmp_name.replace(chr(92), '/')}'), symbolize_names: false)",
        "data['clear'] = true",
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])
    client = SC(timeout=180)
    reply = client.ruby(code, undo=True, op_name="stage dxf test", timeout=180)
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
        c2.ok("包围盒非空", len(bbox) == 3 and all(float(v) > 0 for v in bbox), str(bbox))
    total += c2.report("C. 真机 stage_dxf")
    client.ruby("Sketchup.active_model.entities.clear!", undo=False)
    print("\n" + ("✅ stage_dxf 验证通过" if total == 0 else f"❌ 有 {total} 项未通过"))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
