#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_asset_brief 离线回归：合法/缺字段/导入校验/商用警告/模板。

全部用临时 fixture，不联网、不下载任何真实模型。
"""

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
SCRIPT = os.path.join(PIPELINE, "tools", "asset", "asset_brief.py")
EXAMPLE = os.path.join(PIPELINE, "examples", "asset_brief.example.json")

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


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run_check(path, extra=None):
    cmd = [PY, SCRIPT, "--check", path, "--json"] + (extra or [])
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    data = None
    try:
        data = json.loads(p.stdout)
    except Exception:
        pass
    return p.returncode, data, (p.stdout or "") + (p.stderr or "")


def ids(rows):
    return {r.get("id") for r in (rows or [])}


def base_brief():
    return {
        "schema": "su.asset-brief.v1",
        "name": "测试扶手椅",
        "category": "furniture",
        "style": "现代简约",
        "quantity": 2,
        "dimensions_mm": [620, 600, 780],
        "placement": {"anchor": "floor", "support": "floor", "rotation_deg": 0},
        "license": {
            "type": "CC0-1.0",
            "commercial_ok": True,
            "source_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "author": "Test fixture",
        },
        "source_mode": "procedural",
        "source": {"url": "", "format": "", "sha256": "", "file": ""},
        "poly_budget": 4000,
        "notes": "离线测试；不下载任何真实模型。",
    }


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="asset-brief-")

    print("[1] 合法 procedural brief -> pass")
    brief = base_brief()
    p = os.path.join(tmp, "valid.json")
    write_json(p, brief)
    rc, data, log = run_check(p)
    check("退出码 0", rc == 0, log)
    check("valid=true", bool(data) and data.get("valid") is True, log)
    check("overall=pass", bool(data) and data.get("overall") == "pass", log)
    asset = (data or {}).get("asset") or {}
    check("尺寸被归一化", asset.get("dimensions_mm") == [620, 600, 780],
          str(asset.get("dimensions_mm")))
    check("quantity=2", asset.get("quantity") == 2, str(asset.get("quantity")))
    check("没有 errors", not (data or {}).get("errors"), log)

    print("[2] 缺 dimensions_mm -> fail")
    bad = base_brief()
    bad.pop("dimensions_mm")
    p = os.path.join(tmp, "no-dims.json")
    write_json(p, bad)
    rc, data, log = run_check(p)
    check("退出码 1", rc == 1, log)
    check("valid=false", bool(data) and data.get("valid") is False, log)
    check("报 dimensions 错误", "dimensions" in ids((data or {}).get("errors")), log)

    print("[3] import：完整字段通过；缺 license/sha256 失败")
    fixture = os.path.join(tmp, "fixture.obj")
    with open(fixture, "wb") as f:
        f.write(b"fake obj fixture, not a real model\n")
    with open(fixture, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()

    imported = base_brief()
    imported["source_mode"] = "import"
    imported["source"] = {
        "url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "format": "obj",
        "sha256": digest,
        "file": "fixture.obj",
    }
    p = os.path.join(tmp, "import-ok.json")
    write_json(p, imported)
    rc, data, log = run_check(p)
    check("完整 import 通过", rc == 0 and bool(data) and data.get("valid") is True, log)
    check("本地哈希校验通过",
          "source.file.sha256" in ids((data or {}).get("checks")) and
          all(c.get("status") == "pass" for c in (data or {}).get("checks", [])
              if c.get("id") == "source.file.sha256"), log)

    bad = json.loads(json.dumps(imported))
    bad.pop("license")
    bad["source"]["sha256"] = ""
    p = os.path.join(tmp, "import-bad.json")
    write_json(p, bad)
    rc, data, log = run_check(p)
    errs = (data or {}).get("errors") or []
    check("退出码 1", rc == 1, log)
    check("valid=false", bool(data) and data.get("valid") is False, log)
    check("报 license 缺失", "license" in ids(errs), log)
    check("报 sha256 缺失", "source.sha256" in ids(errs), log)

    print("[4] commercial_ok=false -> 警告但可继续")
    warned = base_brief()
    warned["license"]["commercial_ok"] = False
    p = os.path.join(tmp, "non-commercial.json")
    write_json(p, warned)
    rc, data, log = run_check(p)
    check("退出码 0", rc == 0, log)
    check("valid=true", bool(data) and data.get("valid") is True, log)
    check("overall=warn", bool(data) and data.get("overall") == "warn", log)
    check("有 license.commercial 警告",
          "license.commercial" in ids((data or {}).get("warnings")), log)
    check("警告提到商用风险",
          any("商业" in w.get("message", "") for w in (data or {}).get("warnings", [])), log)
    check("不是 hard error", not (data or {}).get("errors"), log)

    print("[5] 模板生成 + 回读")
    tpl = os.path.join(tmp, "template.json")
    p = subprocess.run([PY, SCRIPT, "--template", tpl],
                       capture_output=True, text=True, encoding="utf-8")
    check("模板生成成功", p.returncode == 0 and os.path.exists(tpl), p.stderr)
    if os.path.exists(tpl):
        with open(tpl, encoding="utf-8") as f:
            payload = json.load(f)
        check("模板 schema 正确", payload.get("schema") == "su.asset-brief.v1", str(payload))
        for key in ("name", "category", "style", "quantity", "dimensions_mm",
                    "placement", "license", "source_mode", "source",
                    "poly_budget", "notes"):
            check(f"模板含 {key}", key in payload, str(payload.keys()))
        rc, data, log = run_check(tpl)
        check("模板可回读（valid=true）", rc == 0 and bool(data) and data.get("valid") is True, log)
        check("模板占位/不可商用有警告",
              "license.commercial" in ids((data or {}).get("warnings")), log)
    p = subprocess.run([PY, SCRIPT, "--template", tpl],
                       capture_output=True, text=True, encoding="utf-8")
    check("默认不覆盖已有模板", p.returncode == 2, p.stdout + p.stderr)

    print("[6] 仓库示例文件可校验")
    rc, data, log = run_check(EXAMPLE)
    check("示例 valid=true", rc == 0 and bool(data) and data.get("valid") is True, log)
    check("示例 overall=warn（占位/不可商用）",
          bool(data) and data.get("overall") == "warn", log)
    check("示例来源是占位地址",
          "license.source_url.placeholder" in ids((data or {}).get("warnings")), log)

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
