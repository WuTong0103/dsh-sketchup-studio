#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D5 Lite CLI 薄封装：状态检查 / 出图。

D5 Lite 是 SketchUp 内的实时渲染器；它自带 D5LiteWorkflowCli。
本脚本不操作 GUI，只通过官方 CLI：
  status  -> 版本 + 在线 doctor
  render  -> lite.render.job.start（high / PNG / 16:9）

注意：D5 Lite 必须已经在 SketchUp 里打开，并且 CLI 能发现 command instance；
否则 status 会显示 lite.rpc 不可用，render 会拒绝执行。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

SCHEMA = "su.d5-lite.v1"


def find_cli():
    cands = [
        os.environ.get("D5_LITE_WORKFLOW_CLI"),
        os.path.join(os.environ.get("APPDATA", ""),
                     "D5 Lite", "D5 Lite for SketchUp", "D5LiteWorkflowCli.exe"),
    ]
    for p in cands:
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return None


def _run(cli, args, timeout=120):
    p = subprocess.run([cli, *args], capture_output=True, text=True,
                       encoding="utf-8", timeout=timeout)
    # CLI 把日志写 stderr，JSON 在 stdout；取最后一个可解析的 JSON 行
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line), p
            except json.JSONDecodeError:
                continue
    return None, p


def version(cli):
    data, p = _run(cli, ["--version", "--json"])
    if not data:
        raise RuntimeError((p.stderr or p.stdout or "")[-1500:])
    return data


def doctor(cli):
    data, p = _run(cli, ["doctor", "--online", "--target", "all",
                         "--timeout-ms", "15000", "--json"], timeout=30)
    if not data:
        return {"ok": False, "error": (p.stderr or p.stdout or "")[-1000:]}
    return data


def status(cli):
    v = version(cli)
    d = doctor(cli)
    return {
        "schema": SCHEMA,
        "action": "status",
        "cli": cli,
        "version": v,
        "online": {
            "ok": d.get("ok"),
            "online": d.get("online"),
            "diagnostics": d.get("diagnostics") or
                           (d.get("online") or {}).get("diagnostics") or [],
        },
    }


def render(cli, out_path, quality="high", fmt="png", aspect="16:9",
           output_type="image", timeout=300):
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    wf = {
        "workflowVersion": "1.0",
        "requires": ["userConfirmation"],
        "operations": [{
            "id": "render",
            "type": "lite.render.job.start",
            "requires": ["userConfirmation"],
            "params": {
                "outputPath": out_path.replace("\\", "/"),
                "format": fmt,
                "quality": quality,
                "aspectRatio": aspect,
                "outputType": output_type,
                "confirmed": True,
            },
        }],
    }
    with tempfile.TemporaryDirectory(prefix="d5lite-") as td:
        wfp = os.path.join(td, "render.json")
        receipt = os.path.join(td, "receipt.json")
        with open(wfp, "w", encoding="utf-8") as f:
            json.dump(wf, f, ensure_ascii=False)
        plan, p = _run(cli, ["workflow", "plan", "--file", wfp, "--json"])
        if not plan or not plan.get("ok"):
            raise RuntimeError(f"plan 失败：{(p.stderr or p.stdout)[-1200:]}")
        digest = (plan.get("plan") or {}).get("planDigest")
        if not digest:
            raise RuntimeError(f"plan 没有 planDigest：{json.dumps(plan)[:1200]}")
        ex, p = _run(cli, ["workflow", "execute", "--file", wfp,
                           "--approve-plan", digest, "--receipt", receipt,
                           "--json"], timeout=timeout)
        if not ex:
            raise RuntimeError(f"execute 失败：{(p.stderr or p.stdout)[-1200:]}")
        return {"schema": SCHEMA, "action": "render", "outputPath": out_path,
                "planDigest": digest, "result": ex}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="D5 Lite CLI 状态/出图")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    r = sub.add_parser("render")
    r.add_argument("--out", required=True)
    r.add_argument("--quality", default="high", choices=["low", "high"])
    r.add_argument("--format", default="png", choices=["png", "jpg"])
    r.add_argument("--aspect", default="16:9")
    r.add_argument("--output-type", default="image", choices=["image", "panorama"])
    r.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    cli = find_cli()
    if not cli:
        print("找不到 D5LiteWorkflowCli.exe；先安装/启动 D5 Lite for SketchUp",
              file=sys.stderr)
        return 3
    try:
        if args.cmd == "status":
            data = status(cli)
        else:
            data = render(cli, args.out, args.quality, args.format,
                          args.aspect, args.output_type)
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 4
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if getattr(args, "json", False):
        print(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
