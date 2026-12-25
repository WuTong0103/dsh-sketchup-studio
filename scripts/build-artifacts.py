#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""打包发布产物（不依赖第三方库，只用标准库 zipfile）。

产物：
  dist/dsh-sketchup-studio-<version>.rbz   SketchUp 扩展（Extension Manager 直接装）
  dist/dsh-sketchup-studio-<version>.zip   DSH 插件包（可发给别人 link/file 安装）

用法：
    python scripts/build-artifacts.py           # 两个都打
    python scripts/build-artifacts.py --rbz     # 只打 rbz
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
PACKAGE = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
VERSION = PACKAGE["version"]
NAME = PACKAGE["name"]

# rbz 必须是"loader + 扩展目录"直接位于 zip 根，Extension Manager 才能识别。
RBZ_ENTRIES = [
    "sketchup/dsh_su_studio.rb",
    "sketchup/dsh_su_studio",
]

# 插件 zip 按 package.json 的 files 白名单来，避免把测试/缓存打进去。
PLUGIN_ENTRIES = [
    "package.json",
    "index.js",
    "cordis.patch.yml",
    "README.md",
    "README.en.md",
    "CHANGELOG.md",
    "LICENSE",
    "PROVENANCE.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "requirements.txt",
    "lib",
    "sketchup",
    "skills",
    "pipeline",
    "docs",
    "locale",
    "icon.svg",
    "scripts",
    "tests",
]

EXCLUDE_DIRS = {"__pycache__", "node_modules", ".git", "dist", ".test-extension", ".venv", "vendor"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}
# 维护者给 GitHub 用的发布清单，不随插件包分发（避免包内引用自身哈希）
EXCLUDE_PATHS = {"docs/GITHUB-RELEASE.md"}


def iter_files(path: Path):
    if path.is_file():
        yield path
        return
    for current, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for name in sorted(files):
            if Path(name).suffix.lower() in EXCLUDE_SUFFIXES:
                continue
            yield Path(current) / name


def add_tree(zf: zipfile.ZipFile, entry: str, prefix: str):
    source = ROOT / entry
    if not source.exists():
        raise SystemExit(f"缺少打包文件：{entry}")
    for file in iter_files(source):
        relative = file.relative_to(ROOT).as_posix()
        if relative in EXCLUDE_PATHS:
            continue
        arcname = f"{prefix}{relative}" if prefix else relative
        zf.write(file, arcname)


def build_rbz() -> Path:
    """rbz 的根必须是 loader + dsh_su_studio/（把 sketchup/ 这一层剥掉）。"""
    DIST.mkdir(exist_ok=True)
    target = DIST / f"{NAME}-{VERSION}.rbz"
    base = ROOT / "sketchup"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(base / "dsh_su_studio.rb", "dsh_su_studio.rb")
        for file in iter_files(base / "dsh_su_studio"):
            zf.write(file, file.relative_to(base).as_posix())
    return target


def build_plugin_zip() -> Path:
    DIST.mkdir(exist_ok=True)
    target = DIST / f"{NAME}-{VERSION}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for entry in PLUGIN_ENTRIES:
            add_tree(zf, entry, f"{NAME}-{VERSION}/")
    return target


def summarize(path: Path):
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    print(f"   {path.relative_to(ROOT)}  {path.stat().st_size / 1024:.1f} KB  {len(names)} 个文件")
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description="打包发布产物")
    ap.add_argument("--rbz", action="store_true", help="只打 SketchUp 扩展 .rbz")
    ap.add_argument("--zip", action="store_true", help="只打插件 .zip")
    args = ap.parse_args()
    only_rbz = args.rbz and not args.zip
    only_zip = args.zip and not args.rbz

    print(f"== {NAME} {VERSION}")
    if not only_zip:
        rbz = build_rbz()
        names = summarize(rbz)
        assert any(n.startswith("dsh_su_studio.rb") for n in names), "rbz 根缺少 loader"
        assert any(n.startswith("dsh_su_studio/") for n in names), "rbz 缺少扩展目录"
    if not only_rbz:
        plugin = build_plugin_zip()
        names = summarize(plugin)
        assert any(n.endswith(f"{NAME}-{VERSION}/index.js") for n in names), "zip 缺少 index.js"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())




