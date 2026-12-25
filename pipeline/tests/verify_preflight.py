#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_preflight 离线回归：brief 新鲜度 + 模型硬约束。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
PY = sys.executable
SCRIPT = os.path.join(PIPELINE, "tools", "build", "preflight.py")

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK  {name}")
    else:
        FAIL += 1
        print(f" FAIL {name}  {detail}")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def run(brief, model, extra=None):
    fd, out = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    cmd = [PY, SCRIPT, "--brief", brief, "--model-json", model,
           "--json", "--out", out] + (extra or [])
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    data = None
    if os.path.exists(out):
        try:
            data = json.load(open(out, encoding="utf-8"))
        except Exception:
            data = None
        os.remove(out)
    return p.returncode, data, (p.stdout or "") + (p.stderr or "")


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="preflight-")
    src = os.path.join(tmp, "drawing.dxf")
    with open(src, "w", encoding="utf-8") as f:
        f.write("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
    brief_path = os.path.join(tmp, "project_brief.json")
    model_path = os.path.join(tmp, "model.json")
    expected = [16000, 20000, 9000]
    brief = {
        "schema": "su.project-brief.v1",
        "project": "测试舞台",
        "units": "mm",
        "model": {"path": "D:/test/model.skp", "expected_size_mm": expected,
                  "tolerance_mm": 50},
        "sources": [{"role": "drawing", "path": "drawing.dxf", "sha256": sha(src)}],
        "constraints": [
            {"id": "C1", "text": "尺寸", "check": "bbox"},
            {"id": "C2", "text": "遮挡需人工确认", "check": "manual"},
        ],
        "required_names": ["主屏", "台仓"],
        "forbidden_names": ["临时"],
    }
    with open(brief_path, "w", encoding="utf-8") as f:
        json.dump(brief, f, ensure_ascii=False)
    model = {
        "status": {"model": {
            "title": "测试舞台", "path": "D:/test/model.skp",
            "modified": False, "bounds_m": {"size": [16, 20, 9]},
        }},
        "info": {
            "entities": [
                {"name": "ST-主屏", "min_mm": [0, 0, 0]},
                {"name": "ST-台仓", "min_mm": [0, 0, 0]},
            ],
            "counts": {"top_level": 2, "groups": 2},
        },
    }
    with open(model_path, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False)

    print("[1] 正常通过")
    rc, data, log = run(brief_path, model_path)
    check("退出码 0", rc == 0, log)
    check("overall pass/warn", data and data.get("overall") in ("pass", "warn"), log)
    ids = {c["id"] for c in (data or {}).get("checks", [])}
    check("检查了尺寸", "model.size" in ids, str(ids))
    check("检查了必需构件", "required:主屏" in ids, str(ids))
    check("人工约束有 warning", any("人工约束" in w.get("message", "")
                               for w in (data or {}).get("warnings", [])), log)

    print("[2] 缺必需构件 -> fail")
    bad = json.loads(json.dumps(model))
    bad["info"]["entities"] = [{"name": "ST-台仓"}]
    with open(model_path, "w", encoding="utf-8") as f:
        json.dump(bad, f, ensure_ascii=False)
    rc, data, log = run(brief_path, model_path)
    check("退出码 1", rc == 1, log)
    check("overall fail", data and data.get("overall") == "fail", log)

    print("[3] 来源文件变更 -> fail")
    with open(src, "a", encoding="utf-8") as f:
        f.write("\n999\n")
    rc, data, log = run(brief_path, model_path)
    check("overall fail（stale）", data and data.get("overall") == "fail", log)
    check("有 source 失败", any(c.get("id", "").startswith("source:") and
                              c.get("status") == "fail"
                              for c in (data or {}).get("checks", [])), log)

    print(f"\n[4] starter brief")
    starter = os.path.join(tmp, "starter.json")
    p = subprocess.run([PY, SCRIPT, "--make-starter", starter,
                        "--model-json", model_path],
                       capture_output=True, text=True, encoding="utf-8")
    check("starter 生成成功", p.returncode == 0 and os.path.exists(starter),
          p.stderr)
    if os.path.exists(starter):
        st = json.load(open(starter, encoding="utf-8"))
        check("starter 自动填模型路径",
              st.get("model", {}).get("path") == "D:/test/model.skp",
              str(st.get("model")))
        check("starter 自动填尺寸",
              st.get("model", {}).get("expected_size_mm") == [16000, 20000, 9000],
              str(st.get("model")))
        check("starter 自动列必需构件", "ST-主屏" in st.get("required_names", []) or
              "ST-台仓" in st.get("required_names", []),
              str(st.get("required_names")))

    print(f"\n[5] assets[] 接入 preflight")
    asset_dir = os.path.join(PIPELINE, "examples", "asset_brief.example.json")
    if os.path.exists(asset_dir):
        with open(brief_path, encoding="utf-8") as f:
            b2 = json.load(f)
        b2["sources"][0]["sha256"] = sha(src)
        b2["assets"] = [asset_dir]
        with open(model_path, "w", encoding="utf-8") as f:
            json.dump(model, f, ensure_ascii=False)
        with open(brief_path, "w", encoding="utf-8") as f:
            json.dump(b2, f)
        rc, data, log = run(brief_path, model_path)
        ids = [c["id"] for c in (data or {}).get("checks", [])]
        check("资产检查出现", any(x.startswith("asset:") for x in ids), str(ids))
        check("资产检查通过/warn", data and data.get("overall") in ("pass", "warn"), log)

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
