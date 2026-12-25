#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_asset_brief：资产/道具 brief 的校验、归一化与模板。

为什么要有它
------------
给场景加家具、道具、灯具、屏幕、建筑体量时，最容易出问题的不是"建不出来"，
而是"来源、许可、尺寸、支撑关系"没写下来：模型能看但不能商用；比例错了十倍；
吊灯没有吊点。这个脚本把这些事变成可机检的字段，在建模/导入之前先报出来。

它只做三件事：
  1. --template 生成一份带 TODO 的 brief；
  2. --check 读取、校验并归一化 brief；
  3. --json 输出机器可读报告（--out 可落盘）。

它不联网、不下载模型，也不判定许可是否真的有效 ——
许可与来源必须由用户/权利人确认，本脚本只检查"有没有记录、是否自相矛盾"。

用法
----
    python tools/asset/asset_brief.py --template assets/chair.json
    python tools/asset/asset_brief.py --check assets/chair.json
    python tools/asset/asset_brief.py --check assets/chair.json --json
    python tools/asset/asset_brief.py --check assets/chair.json --json --out chair.report.json

退出码：0 = 通过（可有警告）；1 = 校验失败；2 = 文件/参数/JSON 错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from urllib.parse import urlsplit


SCHEMA = "su.asset-brief.v1"
REPORT_SCHEMA = "su.asset-brief-report.v1"

CATEGORIES = ("prop", "furniture", "lighting", "screen", "building", "other")
SOURCE_MODES = ("procedural", "import")
ANCHORS = ("floor", "ground", "wall", "ceiling", "object", "origin", "custom")
SUPPORTS = ("floor", "wall", "ceiling", "truss", "structure", "table", "none", "custom")

# SketchUp 常见可导入格式；不在表里只警告，不硬拦（可能有插件支持其它格式）。
FORMATS = {
    "skp", "obj", "fbx", "glb", "gltf", "dae", "stl", "3ds", "blend",
    "max", "c4d", "dxf", "dwg",
}

# 占位来源不算错，但必须提醒：这些地址不能作为许可证据。
PLACEHOLDER_HOSTS = {
    "example.com", "example.org", "example.net",
    "localhost", "127.0.0.1", "0.0.0.0",
}
PLACEHOLDER_MARKS = ("todo", "tbd", "待填", "占位", "placeholder", "替换成", "待核")

# 超出这些尺寸先提醒"单位/净尺寸是否填错"，不硬拦（舞台道具可以很大）。
SCALE_LIMITS = {
    "furniture": 5000,
    "prop": 20000,
    "lighting": 10000,
    "screen": 50000,
}

KNOWN_FIELDS = {
    "schema", "name", "category", "style", "quantity", "dimensions_mm",
    "placement", "license", "source_mode", "source", "poly_budget", "notes",
}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve(base: str, p: str) -> str:
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(base, p))


def _s(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _num(value):
    """只接受真正的数字；bool 是 int 的子类，必须排除。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        v = float(value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    return v


def _round(value: float):
    """整数毫米输出整数，避免 JSON 里全是 1200.0。"""
    r = round(float(value), 3)
    return int(r) if r.is_integer() else r


def _is_placeholder(value) -> bool:
    s = str(value or "").strip().lower()
    return any(mark in s for mark in PLACEHOLDER_MARKS)


def _url_host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_url(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def _is_placeholder_url(url: str) -> bool:
    host = _url_host(url)
    return host in PLACEHOLDER_HOSTS or host.endswith(".example.com") or _is_placeholder(url)


def _parse_dimensions(value):
    """返回 (归一化尺寸或 None, 错误消息或 None)。"""
    if not isinstance(value, (list, tuple)):
        return None, "dimensions_mm 必须是 [宽, 深, 高] 三个正数（毫米）"
    if len(value) != 3:
        return None, f"dimensions_mm 必须是 3 个数 [宽, 深, 高]，当前有 {len(value)} 个"
    dims = []
    for i, raw in enumerate(value):
        v = _num(raw)
        if v is None:
            return None, f"dimensions_mm[{i}] 不是数字：{raw!r}"
        if v <= 0:
            return None, f"dimensions_mm[{i}] 必须大于 0，当前 {v:g}"
        dims.append(_round(v))
    return dims, None


def validate_brief(brief, base_dir: str = ".", source_label: str = "<memory>") -> dict:
    """校验并归一化 brief，返回报告 dict（不读写文件，便于测试/复用）。"""
    checks: list[dict] = []
    warnings: list[dict] = []
    errors: list[dict] = []

    def add(cid: str, ok: bool, msg: str, detail=None):
        checks.append({
            "id": cid,
            "status": "pass" if ok else "fail",
            "severity": "info" if ok else "error",
            "message": msg,
            "detail": detail,
        })
        if not ok:
            errors.append({
                "id": cid, "severity": "error",
                "message": msg, "detail": detail,
            })

    def warn(cid: str, msg: str, detail=None):
        warnings.append({
            "id": cid, "severity": "warning",
            "message": msg, "detail": detail,
        })

    if not isinstance(brief, dict):
        add("document", False, "brief 顶层必须是 JSON 对象")
        brief = {}

    extra = sorted(set(brief) - KNOWN_FIELDS)
    if extra:
        warn("fields.unknown", "未识别字段（会被忽略，检查是否拼错）：" + ", ".join(extra))

    # --- 基本字段 ---------------------------------------------------------
    schema_ok = brief.get("schema") == SCHEMA
    add("schema", schema_ok, f"schema = {brief.get('schema')!r}",
        {"expected": SCHEMA})

    name = _s(brief.get("name"))
    add("name", bool(name), f"name = {name!r}")

    category = _s(brief.get("category")).lower()
    add("category", category in CATEGORIES, f"category = {category!r}",
        {"allowed": list(CATEGORIES)})

    style = _s(brief.get("style"))
    add("style", bool(style), f"style = {style!r}")

    raw_qty = brief.get("quantity")
    qty = None
    qty_num = _num(raw_qty)
    if isinstance(raw_qty, bool) or qty_num is None or not qty_num.is_integer() or qty_num < 1:
        add("quantity", False,
            f"quantity 必须是 ≥1 的整数，当前 {raw_qty!r}")
    else:
        qty = int(qty_num)
        add("quantity", True, f"quantity = {qty}")

    dims, dim_error = _parse_dimensions(brief.get("dimensions_mm"))
    if dim_error:
        add("dimensions", False, dim_error)
    else:
        add("dimensions", True,
            f"dimensions_mm = {dims[0]:g}×{dims[1]:g}×{dims[2]:g} mm")

    # --- 放置：锚点 / 支撑 / 旋转 ----------------------------------------
    placement = brief.get("placement")
    pl = {"anchor": "", "support": "", "rotation_deg": 0}
    if not isinstance(placement, dict):
        add("placement", False,
            "placement 必须是对象 {anchor, support, rotation_deg}")
    else:
        anchor = _s(placement.get("anchor")).lower()
        support = _s(placement.get("support")).lower()
        pl["anchor"], pl["support"] = anchor, support
        add("placement.anchor", bool(anchor),
            f"placement.anchor = {anchor!r}", {"suggested": list(ANCHORS)})
        add("placement.support", bool(support),
            f"placement.support = {support!r}", {"suggested": list(SUPPORTS)})
        if anchor and anchor not in ANCHORS:
            warn("placement.anchor.vocab",
                 f"anchor={anchor!r} 不在建议词表内，确认是自定义锚点还是拼错")
        if support and support not in SUPPORTS:
            warn("placement.support.vocab",
                 f"support={support!r} 不在建议词表内，确认是自定义支撑还是拼错")

        rot = _num(placement.get("rotation_deg"))
        if rot is None:
            add("placement.rotation_deg", False,
                f"placement.rotation_deg 必须是数字，当前 {placement.get('rotation_deg')!r}")
        else:
            rot = _round(rot % 360.0)
            pl["rotation_deg"] = rot
            add("placement.rotation_deg", True, f"rotation_deg = {rot}°（已按 0~360 归一化）")

        # 支撑关系自检：锚点在地面却由天花/桁架受力，或反过来，都值得人工确认。
        if anchor in ("floor", "ground") and support in ("wall", "ceiling", "truss"):
            warn("placement.support.relation",
                 f"anchor={anchor} 但 support={support}：落地物体通常由地面/结构支撑，确认是否悬挂或斜靠")
        if anchor in ("wall", "ceiling") and support == "floor":
            warn("placement.support.relation",
                 f"anchor={anchor} 但 support=floor：确认是落地后靠墙，还是壁挂/吊挂")

    # --- 许可：必须显式，不允许"默认可以商用" ----------------------------
    lic_obj = brief.get("license")
    lic = {"type": "", "commercial_ok": None, "source_url": "", "author": ""}
    if not isinstance(lic_obj, dict):
        add("license", False,
            "license 必须存在，包含 {type, commercial_ok, source_url, author}")
    else:
        add("license", True, "license 字段存在")

        lic["type"] = _s(lic_obj.get("type"))
        add("license.type", bool(lic["type"]), f"license.type = {lic['type']!r}")
        if lic["type"] and _is_placeholder(lic["type"]):
            warn("license.type.placeholder",
                 "license.type 仍是占位符；必须替换为可核验的许可名称（如 CC0-1.0 / CC-BY-4.0 / 商用授权）")
        if lic["type"].strip().lower() in ("unknown", "n/a", "none", "未知", "不详"):
            warn("license.type.unknown",
                 f"license.type={lic['type']!r} 不能作为商用依据；请用户确认实际许可")

        if "commercial_ok" not in lic_obj:
            add("license.commercial_ok", False,
                "license.commercial_ok 必须显式写 true/false（省略不等于默认可商用）")
        elif not isinstance(lic_obj.get("commercial_ok"), bool):
            add("license.commercial_ok", False,
                f"license.commercial_ok 必须是布尔值 true/false，当前 {lic_obj.get('commercial_ok')!r}")
        else:
            lic["commercial_ok"] = lic_obj["commercial_ok"]
            add("license.commercial_ok", True,
                f"commercial_ok = {lic['commercial_ok']}")
            if lic["commercial_ok"] is False:
                warn("license.commercial",
                     "许可标记为不可商用：只能用于非商业/内部评审；"
                     "商用前必须替换资产或取得书面授权（由用户确认，工具不判定许可有效性）")

        lic["source_url"] = _s(lic_obj.get("source_url"))
        add("license.source_url", bool(lic["source_url"]),
            f"license.source_url = {lic['source_url']!r}")
        if lic["source_url"]:
            if not _is_url(lic["source_url"]):
                warn("license.source_url.scheme",
                     "license.source_url 不是 http(s) 链接，无法作为可核验的来源证据")
            if _is_placeholder_url(lic["source_url"]):
                warn("license.source_url.placeholder",
                     f"license.source_url 是占位地址：{lic['source_url']}；"
                     "请换成实际来源页或写清线下授权凭证")

        lic["author"] = _s(lic_obj.get("author"))
        add("license.author", bool(lic["author"]), f"license.author = {lic['author']!r}")
        if lic["author"] and _is_placeholder(lic["author"]):
            warn("license.author.placeholder",
                 "license.author 仍是占位符；未知时写 unknown，并在 notes 说明查询过程")

    # --- 来源模式与导入资产 ----------------------------------------------
    mode = _s(brief.get("source_mode")).lower()
    add("source_mode", mode in SOURCE_MODES, f"source_mode = {mode!r}",
        {"allowed": list(SOURCE_MODES)})

    src_obj = brief.get("source")
    src = {"url": "", "format": "", "sha256": "", "file": ""}
    if "source" not in brief:
        add("source", False,
            "source 字段必须存在（procedural 可为空对象，import 需 url/format/sha256）")
    elif not isinstance(src_obj, dict):
        add("source", False, "source 必须是对象 {url, format, sha256, file}")
        src_obj = {}
    else:
        add("source", True, "source 字段存在")
        src["url"] = _s(src_obj.get("url"))
        src["format"] = _s(src_obj.get("format")).lower().lstrip(".")
        src["sha256"] = _s(src_obj.get("sha256")).lower()
        src["file"] = _s(src_obj.get("file"))

    if mode == "import":
        add("source.url", bool(src["url"]),
            f"source.url = {src['url']!r}")
        if src["url"]:
            if not _is_url(src["url"]):
                warn("source.url.scheme", "source.url 不是 http(s) 链接")
            if _is_placeholder_url(src["url"]):
                warn("source.url.placeholder",
                     f"source.url 是占位地址：{src['url']}；换成实际资产页")

        add("source.format", bool(src["format"]),
            f"source.format = {src['format']!r}", {"common": sorted(FORMATS)})
        if src["format"] and src["format"] not in FORMATS:
            warn("source.format.unknown",
                 f"source.format={src['format']!r} 不在常见导入格式内，确认 SketchUp 能直接导入")

        if not src["sha256"]:
            add("source.sha256", False,
                "source_mode=import 时必须提供 sha256（64 位十六进制），用于确认文件没换")
        else:
            sha_ok = bool(re.fullmatch(r"[0-9a-f]{64}", src["sha256"]))
            add("source.sha256", sha_ok,
                f"source.sha256 = {src['sha256'][:12]}…（{len(src['sha256'])} 位）" if sha_ok
                else "source.sha256 必须是 64 位十六进制")
    elif src["sha256"] and not re.fullmatch(r"[0-9a-f]{64}", src["sha256"]):
        warn("source.sha256.format",
             "source.sha256 不是 64 位十六进制；procedural 可留空，填了就无法做文件校验")

    # 本地文件：能读到就顺手复核哈希；读不到只警告（brief 可以早于下载/拷贝）。
    if src["file"]:
        fpath = _resolve(base_dir, src["file"])
        if not os.path.exists(fpath):
            warn("source.file", f"source.file 指向的文件不存在：{fpath}")
        elif src["sha256"] and re.fullmatch(r"[0-9a-f]{64}", src["sha256"]):
            try:
                got = sha256_file(fpath)
            except OSError as e:
                warn("source.file.read", f"无法读取 source.file：{fpath}（{e}）")
            else:
                add("source.file.sha256", got == src["sha256"],
                    f"本地文件哈希{'一致' if got == src['sha256'] else '不一致（文件可能被替换）'}："
                    f"{os.path.basename(fpath)}",
                    {"path": fpath, "expected": src["sha256"], "actual": got})
    elif mode == "import":
        warn("source.file",
             "import 资产还没有本地文件（source.file 为空）；"
             "下载/拷贝后补齐 source.file 并复核 sha256")

    # --- 面数预算 ---------------------------------------------------------
    poly_raw = brief.get("poly_budget")
    poly_num = _num(poly_raw)
    poly = None
    if isinstance(poly_raw, bool) or poly_num is None or not poly_num.is_integer() or poly_num < 1:
        add("poly_budget", False,
            f"poly_budget 必须是 ≥1 的整数（三角面预算），当前 {poly_raw!r}")
    else:
        poly = int(poly_num)
        add("poly_budget", True, f"poly_budget = {poly:,}")
        limit = 500_000 if mode == "import" else 1_000_000
        if poly > limit:
            warn("poly_budget.large",
                 f"poly_budget={poly:,} 超过 {mode} 建议上限 {limit:,}，"
                 "先确认导入/渲染性能，必要时减面")

    # --- 备注 -------------------------------------------------------------
    notes = brief.get("notes")
    add("notes", "notes" in brief and isinstance(notes, str),
        f"notes = {str(notes)[:60]!r}" if isinstance(notes, str) else "notes 必须是字符串")
    if not isinstance(notes, str):
        notes = ""

    # --- 归一化输出 -------------------------------------------------------
    asset = {
        "schema": brief.get("schema") if schema_ok else SCHEMA,
        "name": name,
        "category": category,
        "style": style,
        "quantity": qty,
        "dimensions_mm": dims,
        "placement": pl,
        "license": lic,
        "source_mode": mode,
        "source": src,
        "poly_budget": poly,
        "notes": notes.strip(),
    }

    # 尺寸的量纲提醒：单位填错是最常见的"模型看起来对、比例全错"。
    if dims:
        limit = SCALE_LIMITS.get(category)
        if limit and max(dims) > limit:
            warn("scale.large",
                 f"{category} 最大边 {max(dims):g} mm 超过 {limit} mm；"
                 "确认 dimensions_mm 是毫米且量的是净尺寸")
        if category == "building" and max(dims) < 1000:
            warn("scale.small",
                 f"building 最大边只有 {max(dims):g} mm；确认单位是毫米而不是米")
        if min(dims) < 1:
            warn("scale.tiny", f"最小边 {min(dims):g} mm 小于 1 mm，确认单位/数值")

    failed = len(errors)
    overall = "fail" if failed else ("warn" if warnings else "pass")
    return {
        "schema": REPORT_SCHEMA,
        "source": source_label,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "valid": not failed,
        "overall": overall,
        "asset": asset,
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
        "summary": {
            "checks": len(checks),
            "passed": sum(1 for c in checks if c["status"] == "pass"),
            "failed": failed,
            "warnings": len(warnings),
            "name": name,
            "category": category,
            "quantity": qty,
            "dimensions_mm": dims,
            "source_mode": mode,
        },
    }


def template() -> dict:
    """带 TODO 的完整模板：结构可过校验，内容必须人工替换。"""
    return {
        "schema": SCHEMA,
        "name": "TODO：资产名称（如：单人扶手椅）",
        "category": "furniture",
        "style": "TODO：风格/形制（如：现代简约）",
        "quantity": 1,
        "dimensions_mm": [1200, 600, 750],
        "placement": {
            "anchor": "floor",
            "support": "floor",
            "rotation_deg": 0,
        },
        "license": {
            "type": "TODO：许可类型（如 CC0-1.0 / CC-BY-4.0 / 商用授权 / 自建）",
            "commercial_ok": False,
            "source_url": "https://example.com/TODO-source",
            "author": "TODO：作者/权利人（未知写 unknown）",
        },
        "source_mode": "procedural",
        "source": {"url": "", "format": "", "sha256": "", "file": ""},
        "poly_budget": 5000,
        "notes": "TODO：参考依据、尺寸来源、放置说明；导入资产需补 source 并核对许可。",
    }


def print_summary(report: dict) -> None:
    a = report["asset"]
    s = report["summary"]
    dims = a.get("dimensions_mm")
    dim_text = "×".join(f"{v:g}" for v in dims) + " mm" if dims else "未填"
    qty = a.get("quantity")
    pl = a.get("placement") or {}
    lic = a.get("license") or {}
    src = a.get("source") or {}
    title = a.get("name") or os.path.basename(str(report.get("source") or "asset"))

    print(f"=== su_asset_brief：{title} ===")
    print(f"overall: {report['overall']}   valid: {str(report['valid']).lower()}   "
          f"checks={s['checks']}  warnings={s['warnings']}  errors={s['failed']}")
    print(f"类别: {a.get('category') or '?'} ×{qty if qty is not None else '?'}   "
          f"风格: {a.get('style') or '?'}")
    print(f"尺寸: {dim_text}   放置: {pl.get('anchor') or '?'} / "
          f"{pl.get('support') or '?'} / {pl.get('rotation_deg', '?')}°")
    print(f"许可: {lic.get('type') or '?'}  commercial_ok={lic.get('commercial_ok')}  "
          f"author={lic.get('author') or '?'}")
    print(f"来源: {a.get('source_mode') or '?'}  poly_budget={a.get('poly_budget')}  "
          f"file={src.get('file') or '（无）'}")
    for e in report["errors"]:
        print(f"  ❌ {e['id']}: {e['message']}")
    for w in report["warnings"]:
        print(f"  ⚠ {w['id']}: {w['message']}")
    print("（只校验 brief；放置后仍需 preflight / audit / 出图复核）")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="资产/道具 brief 的校验、归一化与模板")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--template", metavar="PATH", help="生成 brief 模板后退出")
    g.add_argument("--check", metavar="PATH", help="校验并归一化 brief（- 表示 stdin）")
    ap.add_argument("--json", action="store_true", help="输出机器可读报告")
    ap.add_argument("--out", metavar="PATH", help="把报告 JSON 另存到文件")
    ap.add_argument("--force", action="store_true", help="--template 允许覆盖已有文件")
    args = ap.parse_args(argv)

    if args.template:
        p = os.path.abspath(args.template)
        if os.path.exists(p) and not args.force:
            print(f"拒绝覆盖已有文件：{p}（用 --force 覆盖）", file=sys.stderr)
            return 2
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(template(), f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(p)
        return 0

    if args.check == "-":
        text = sys.stdin.read()
        base = os.getcwd()
        label = "<stdin>"
    else:
        p = os.path.abspath(args.check)
        if not os.path.exists(p):
            print(f"brief 不存在：{p}\n先运行 --template 生成模板", file=sys.stderr)
            return 2
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            print(f"无法读取 brief：{e}", file=sys.stderr)
            return 2
        base = os.path.dirname(p)
        label = p

    try:
        brief = json.loads(text)
    except json.JSONDecodeError as e:
        print(f"JSON 解析失败：{e}", file=sys.stderr)
        return 2

    report = validate_brief(brief, base_dir=base, source_label=label)
    out_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        op = os.path.abspath(args.out)
        os.makedirs(os.path.dirname(op) or ".", exist_ok=True)
        with open(op, "w", encoding="utf-8") as f:
            f.write(out_text + "\n")
    if args.json:
        print(out_text)
    else:
        print_summary(report)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
