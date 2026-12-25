#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""su_preflight：建模/改模前的项目体检。

它不建模、不改模型，只回答三个问题：
  1. 项目宪法（brief）还在不在、有没有过期？
  2. 当前模型是不是 brief 说的那个模型、尺寸对不对？
  3. brief 里的硬约束（必须有的构件 / 不能出现的东西）满足吗？

设计依据是四象限协作协议里的"隐藏区 -> 开放区"：
把用户脑子里的设计意图、尺寸、禁忌写进 brief，并在每次动手前检查；
brief 引用的图纸变了而 brief 没更新时，明确报 stale，不静默用旧规则。

用法
----
    python preflight.py --brief project_brief.json --live
    python preflight.py --brief project_brief.json --model-json model.json
    python preflight.py --brief project_brief.json --no-live       # 只查 brief/来源文件
    python preflight.py --write-template project_brief.json

--live 需要 SketchUp 桥在线；--model-json 可离线测试/CI。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time


SCHEMA = "su.project-brief.v1"
REPORT_SCHEMA = "su.preflight.v1"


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


def _get_model(status: dict) -> dict:
    if not isinstance(status, dict):
        return {}
    m = status.get("model")
    return m if isinstance(m, dict) else status


def _size_mm(model: dict) -> list[float] | None:
    # 桥 status 用 bounds_m（米）；model-json 也可以直接给 size_mm
    if isinstance(model.get("size_mm"), (list, tuple)) and len(model["size_mm"]) >= 3:
        return [float(v) for v in model["size_mm"][:3]]
    b = model.get("bounds_m") or {}
    sz = b.get("size") if isinstance(b, dict) else None
    if isinstance(sz, (list, tuple)) and len(sz) >= 3:
        return [float(v) * 1000.0 for v in sz[:3]]
    b2 = model.get("bounds") or {}
    sz2 = b2.get("size_mm") if isinstance(b2, dict) else None
    if isinstance(sz2, (list, tuple)) and len(sz2) >= 3:
        return [float(v) for v in sz2[:3]]
    return None


def _entities(info: dict) -> list[dict]:
    if not isinstance(info, dict):
        return []
    rows = info.get("entities")
    return rows if isinstance(rows, list) else []


def load_model(args) -> tuple[dict, dict, str]:
    """返回 (status, info, source)。"""
    if args.model_json:
        with open(args.model_json, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("status") or {}, data.get("info") or {}, "model-json"
    if args.no_live:
        return {}, {}, "none"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from sk_client import SC  # 延迟导入：离线模式不依赖桥

    c = SC(timeout=30)
    st = c.status()
    info = c.info(scope="top", limit=5000)
    # 桥的 status 只有 model_title；完整 path/bounds 在 info.model 里。
    if isinstance(info, dict) and isinstance(info.get("model"), dict):
        st = {"model": info["model"]}
    return st, info, "live"


def check_brief(brief: dict, base_dir: str):
    checks = []
    warnings = []

    def add(cid, ok, msg, detail=None, severity="error"):
        checks.append({
            "id": cid,
            "status": "pass" if ok else "fail",
            "severity": severity if not ok else "info",
            "message": msg,
            "detail": detail,
        })

    add("schema", brief.get("schema") == SCHEMA,
        f"brief schema = {brief.get('schema')!r}", {"expected": SCHEMA})
    add("units", (brief.get("units") or "").lower() == "mm",
        f"units = {brief.get('units')!r}（模型内部统一 mm）")

    for i, src in enumerate(brief.get("sources") or []):
        p = _resolve(base_dir, str(src.get("path") or ""))
        sid = f"source:{src.get('role') or i}"
        if not p or not os.path.exists(p):
            add(sid, False, f"来源文件不存在：{p}", severity="error")
            continue
        want = str(src.get("sha256") or "").strip().lower()
        if not want:
            warnings.append({
                "id": sid, "severity": "warning",
                "message": f"来源 {os.path.basename(p)} 没有 sha256，无法判断是否过期",
            })
            continue
        got = sha256_file(p)
        add(sid, got == want,
            f"来源 {os.path.basename(p)} 哈希{'一致' if got == want else '不一致（brief 可能过期）'}",
            {"path": p, "expected": want, "actual": got})
        if got != want:
            warnings.append({
                "id": sid, "severity": "error",
                "message": f"{os.path.basename(p)} 已变化，brief 需要更新",
            })

    # 人工约束：能机检的只有 bbox/命名；其余明确标 manual，不假装通过
    for c in brief.get("constraints") or []:
        cid = f"constraint:{c.get('id') or '?'}"
        if c.get("check") == "manual":
            warnings.append({
                "id": cid, "severity": "warning",
                "message": f"人工约束未自动检查：{c.get('text') or c.get('id')}",
            })
        else:
            checks.append({
                "id": cid, "status": "info", "severity": "info",
                "message": f"约束由其它检查覆盖：{c.get('text') or c.get('id')}",
            })

    # 资产 brief：brief 里可以列 assets 路径；每个都过大校验
    asset_paths = brief.get("assets") or []
    if asset_paths:
        import sys as _sys
        asset_dir = os.path.normpath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "asset"))
        if os.path.isdir(asset_dir) and asset_dir not in _sys.path:
            _sys.path.insert(0, asset_dir)
        try:
            from asset_brief import validate_brief  # type: ignore
        except Exception as e:
            warnings.append({"id": "assets", "severity": "warning",
                             "message": f"资产校验器不可用：{e}"})
            validate_brief = None
        for i, item in enumerate(asset_paths):
            ap = item.get("path") if isinstance(item, dict) else str(item)
            p = _resolve(base_dir, ap or "")
            aid = f"asset:{os.path.basename(p) or i}"
            if not p or not os.path.exists(p):
                add(aid, False, f"资产 brief 不存在：{p}")
                continue
            try:
                with open(p, encoding="utf-8") as af:
                    ab = json.load(af)
                rep = validate_brief(ab, os.path.dirname(p), p) if validate_brief else None
            except Exception as e:
                add(aid, False, f"资产 brief 读取/校验失败：{e}")
                continue
            if rep is None:
                continue
            if rep.get("overall") == "fail":
                add(aid, False, f"资产 brief 无效：{p}",
                    {"errors": rep.get("errors")})
            else:
                add(aid, True, f"资产 brief 有效：{p}（{rep.get('overall')}）")
                for w in rep.get("warnings") or []:
                    warnings.append({"id": f"{aid}:{w.get('id')}",
                                     "severity": "warning",
                                     "message": w.get("message")})
    return checks, warnings


def check_model(brief: dict, status: dict, info: dict, source: str, allow_other_model=False):
    checks = []
    model = _get_model(status)
    if source == "none":
        return checks, [{"id": "model", "severity": "warning",
                         "message": "未提供模型（--no-live）；只检查了 brief/来源文件"}]
    if not model:
        return checks, [{"id": "model", "severity": "error",
                         "message": "没有拿到模型状态；SketchUp 未开或 --model-json 不完整"}]

    def add(cid, ok, msg, detail=None, severity="error"):
        checks.append({
            "id": cid, "status": "pass" if ok else "fail",
            "severity": severity if not ok else "info",
            "message": msg, "detail": detail,
        })

    title = model.get("title") or ""
    path = model.get("path") or ""
    add("model.present", bool(title or path), f"模型：{title or path}")
    if brief.get("model", {}).get("path"):
        expected = os.path.normcase(os.path.normpath(str(brief["model"]["path"])))
        actual = os.path.normcase(os.path.normpath(str(path))) if path else ""
        ok = expected == actual
        add("model.path", ok or allow_other_model,
            f"模型路径{'一致' if ok else '不一致'}：{path}",
            {"expected": brief["model"]["path"], "actual": path},
            severity="warning" if allow_other_model else "error")

    want = (brief.get("model") or {}).get("expected_size_mm")
    got = _size_mm(model)
    if want and got:
        tol = float((brief.get("model") or {}).get("tolerance_mm", 50) or 0)
        diffs = [abs(float(want[i]) - got[i]) for i in range(3)]
        ok = all(d <= tol for d in diffs)
        add("model.size", ok,
            f"包围盒 {got[0]:.0f}×{got[1]:.0f}×{got[2]:.0f} mm，"
            f"期望 {want[0]}×{want[1]}×{want[2]}，容差 ±{tol:g}",
            {"actual": got, "expected": want, "diffs": diffs, "tolerance": tol})
    elif want and not got:
        add("model.size", False, "brief 有 expected_size_mm，但模型没有 bounds")

    names = [str(e.get("name") or "") for e in _entities(info)]
    for nm in brief.get("required_names") or []:
        hit = any(nm in n for n in names)
        add(f"required:{nm}", hit, f"必须存在：{nm}" + ("" if hit else "（未找到）"))
    for nm in brief.get("forbidden_names") or []:
        hit = any(nm in n for n in names)
        add(f"forbidden:{nm}", not hit,
            f"不应出现：{nm}" + ("（找到了）" if hit else ""))

    if model.get("modified") is True:
        add("model.modified", False, "当前文档有未保存修改；先保存/备份再改",
            severity="warning")
    return checks, []


def make_report(brief_path, brief, checks, warnings, source):
    failed = [c for c in checks if c.get("status") == "fail" and c.get("severity") == "error"]
    warned = [w for w in warnings] + [c for c in checks if c.get("severity") == "warning"]
    overall = "fail" if failed else ("warn" if warned else "pass")
    return {
        "schema": REPORT_SCHEMA,
        "brief": os.path.abspath(brief_path),
        "model_source": source,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "overall": overall,
        "checks": checks,
        "warnings": warnings,
        "summary": {
            "checks": len(checks),
            "failed": len(failed),
            "warnings": len(warned),
        },
    }


def template():
    return {
        "schema": SCHEMA,
        "project": "项目名",
        "units": "mm",
        "updated_at": time.strftime("%Y-%m-%d"),
        "model": {
            "path": "D:/path/to/model.skp",
            "expected_size_mm": [16000, 20000, 9000],
            "tolerance_mm": 50,
        },
        "sources": [
            {"role": "drawing", "path": "D:/path/to/drawing.dxf", "sha256": "填图纸的 sha256"}
        ],
        "constraints": [
            {"id": "C1", "text": "台口 16m、台深 20m、高 9m", "check": "bbox"},
            {"id": "C2", "text": "主屏不能被前区完全遮挡", "check": "manual"},
        ],
        "required_names": ["主屏", "台仓"],
        "forbidden_names": ["临时", "废弃"],
        "non_goals": ["不做结构计算", "不做灯光设计"],
        "approval": {"destructive_requires_confirm": True},
    }


def make_starter(path: str, status: dict, info: dict,
                 source_paths: list[str], tolerance_mm: float = 50.0) -> dict:
    """从当前模型生成 starter brief：机器已知的先填，人工约束留 TODO。"""
    model = _get_model(status)
    size = _size_mm(model)
    names = [str(e.get("name") or "") for e in _entities(info)]
    names = [n for n in names if n]
    keys = ("主屏", "台仓", "桁架", "灯", "屏", "舞台", "台", "柱", "墙",
            "门", "窗", "LED", "灯笼", "景片", "台阶")
    required = []
    for n in names:
        if any(k.lower() in n.lower() for k in keys) and n not in required:
            required.append(n)
    required = required[:12] or names[:5]

    sources = []
    base = os.path.dirname(os.path.abspath(path)) or "."
    for p in source_paths:
        ap = os.path.abspath(p)
        if not os.path.exists(ap):
            continue
        try:
            rel = os.path.relpath(ap, base)
        except ValueError:  # Windows 跨盘符无法相对化
            rel = ap
        sources.append({
            "role": "drawing" if ap.lower().endswith((".dxf", ".dwg")) else "reference",
            "path": rel.replace("\\", "/"),
            "sha256": sha256_file(ap),
        })

    return {
        "schema": SCHEMA,
        "project": os.path.splitext(os.path.basename(model.get("path") or path))[0],
        "units": "mm",
        "starter": True,
        "notes": "由 preflight --make-starter 从当前模型生成；required_names/constraints/non_goals 请人工确认。",
        "updated_at": time.strftime("%Y-%m-%d"),
        "model": {
            "path": model.get("path") or "",
            "expected_size_mm": [round(v, 1) for v in size] if size else None,
            "tolerance_mm": float(tolerance_mm),
        },
        "sources": sources,
        "constraints": [
            {"id": "C1", "text": "总尺寸与模型包围盒一致", "check": "bbox"},
            {"id": "C2", "text": "TODO：写一条只有你知道的设计约束", "check": "manual"},
            {"id": "C3", "text": "TODO：写一条客户/施工禁忌或不可动项", "check": "manual"},
        ],
        "required_names": required,
        "forbidden_names": [],
        "assets": [],
        "non_goals": ["TODO：明确这次不做什么"],
        "approval": {"destructive_requires_confirm": True},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="建模前项目体检（brief + 模型约束）")
    ap.add_argument("--brief", default="project_brief.json")
    ap.add_argument("--live", action="store_true", help="通过 SketchUp 桥读取当前模型")
    ap.add_argument("--model-json", help="离线模型快照（status + info）")
    ap.add_argument("--no-live", action="store_true", help="只检查 brief 和来源文件")
    ap.add_argument("--allow-other-model", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="报告 JSON 输出路径")
    ap.add_argument("--write-template", help="写一份 brief 模板后退出")
    ap.add_argument("--make-starter", metavar="PATH", help="从当前模型生成 starter brief 后退出")
    ap.add_argument("--source", action="append", default=[], help="starter 的关联图纸/参考文件，可重复")
    ap.add_argument("--tolerance-mm", type=float, default=50.0)
    ap.add_argument("--force", action="store_true", help="允许覆盖 starter 目标")
    args = ap.parse_args(argv)

    if args.make_starter:
        if os.path.exists(args.make_starter) and not args.force:
            print(f"拒绝覆盖已有文件：{args.make_starter}（用 --force 覆盖）", file=sys.stderr)
            return 2
        try:
            status, info, source = load_model(args)
        except Exception as e:
            print(f"无法读取模型：{type(e).__name__}: {e}", file=sys.stderr)
            print("先打开 SketchUp，或用 --model-json 生成 starter", file=sys.stderr)
            return 3
        brief = make_starter(args.make_starter, status, info, args.source, args.tolerance_mm)
        p = os.path.abspath(args.make_starter)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(brief, f, ensure_ascii=False, indent=2)
        print(p)
        return 0

    if args.write_template:
        p = os.path.abspath(args.write_template)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        if os.path.exists(p):
            print(f"拒绝覆盖已有文件：{p}", file=sys.stderr)
            return 2
        with open(p, "w", encoding="utf-8") as f:
            json.dump(template(), f, ensure_ascii=False, indent=2)
        print(p)
        return 0

    brief_path = os.path.abspath(args.brief)
    if not os.path.exists(brief_path):
        print(f"brief 不存在：{brief_path}\n先运行 --write-template 生成模板", file=sys.stderr)
        return 2
    with open(brief_path, encoding="utf-8") as f:
        brief = json.load(f)
    base = os.path.dirname(brief_path)

    checks, warnings = check_brief(brief, base)
    if args.live and args.model_json:
        print("--live 和 --model-json 只能选一个", file=sys.stderr)
        return 2
    try:
        status, info, source = load_model(args)
    except Exception as e:  # 桥不在线等
        print(f"无法读取模型：{type(e).__name__}: {e}", file=sys.stderr)
        print("先 su_ensure / 打开 SketchUp，或改用 --model-json / --no-live", file=sys.stderr)
        return 3
    mchecks, mwarn = check_model(brief, status, info, source, args.allow_other_model)
    checks += mchecks
    warnings += mwarn

    report = make_report(brief_path, brief, checks, warnings, source)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    if args.json:
        print(text)
    else:
        print(f"=== su_preflight：{brief.get('project') or brief_path} ===")
        print(f"overall: {report['overall']}   checks={len(checks)}  warnings={len(warnings)}")
        for c in checks:
            mark = "✅" if c["status"] == "pass" else ("❌" if c["status"] == "fail" else "ℹ️")
            print(f"  {mark} {c['id']}: {c['message']}")
        for w in warnings:
            print(f"  ⚠ {w['id']}: {w['message']}")
        print("（这只是前置检查，不替代建模后的 su_audit）")
    return 0 if report["overall"] in ("pass", "warn") else 1


if __name__ == "__main__":
    raise SystemExit(main())
