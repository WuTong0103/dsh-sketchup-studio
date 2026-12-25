#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ODA File Converter 包装：DWG/DXF 版本转换。

只做格式/版本转换，不把 ACIS/3DSOLID 转成网格。
默认输出到输入同目录的 `oda_out/`，成功时打印输出路径。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time


def find_converter():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.normpath(os.path.join(here, "..", "..", ".."))
    cands = [
        os.path.join(root, "vendor", "oda", "app", "ODAFileConverter.exe"),
        r"C:\Program Files\ODA\ODAFileConverter\ODAFileConverter.exe",
    ]
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ODA File Converter：DWG/DXF 版本转换")
    ap.add_argument("input")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--version", default="ACAD2018")
    ap.add_argument("--format", default="DXF", choices=["DXF", "DWG"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    exe = find_converter()
    if not exe:
        print("找不到 ODAFileConverter.exe（插件 vendor/oda/app 或 Program Files）", file=sys.stderr)
        return 3
    src = os.path.abspath(args.input)
    if not os.path.exists(src):
        print(f"输入不存在：{src}", file=sys.stderr)
        return 2
    ext = os.path.splitext(src)[1].lower()
    if ext not in (".dwg", ".dxf"):
        print(f"只支持 .dwg/.dxf：{ext}", file=sys.stderr)
        return 2
    out_dir = os.path.abspath(args.out_dir or os.path.join(os.path.dirname(src), "oda_out"))
    os.makedirs(out_dir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="oda-", dir=os.path.dirname(src))
    try:
        shutil.copy2(src, os.path.join(work, os.path.basename(src)))
        cmd = [exe, work, out_dir, args.version, args.format, "0", "1", f"*{ext}"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        produced = []
        for _ in range(50):
            produced = []
            for n in os.listdir(out_dir):
                fp = os.path.join(out_dir, n)
                if os.path.isfile(fp):
                    produced.append({"path": fp, "bytes": os.path.getsize(fp)})
            if produced:
                break
            time.sleep(0.1)
        data = {
            "schema": "su.oda-convert.v1",
            "converter": exe,
            "input": src,
            "out_dir": out_dir,
            "version": args.version,
            "format": args.format,
            "exit_code": p.returncode,
            "stdout": (p.stdout or "")[-2000:],
            "stderr": (p.stderr or "")[-2000:],
            "outputs": produced,
            "warning": "ODA Converter 只做 DWG/DXF 版本转换，不转 ACIS/3DSOLID 网格",
        }
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(f"exit={p.returncode} out={out_dir}")
            for x in produced:
                print(f"  {x['path']}  {x['bytes']} bytes")
        return 0 if p.returncode == 0 and produced else 1
    except subprocess.TimeoutExpired:
        print("ODA 转换超时", file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
