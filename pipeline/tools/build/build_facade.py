#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""立面/门头参数化建模：facade JSON → SketchUp 几何。

数据契约见 pipeline/facade_schema.md。和 build_from_json.py 的区别：
  · build_from_json.py 是**平面**语义（墙/楼板/房间）
  · 本脚本是**立面**语义（体块/开口/构件/灯位），面向舞台门头、店招、幕墙

默认只审查（打印体块、构件、疑问清单），不碰模型；加 --confirm 才建模。

用法：
    python tools/build/build_facade.py examples/facade_sample.json
    python tools/build/build_facade.py examples/facade_sample.json --confirm --shot facade
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path


def _dsh_bootstrap():
    import os.path as _op
    import sys as _sys

    _cur = _op.dirname(_op.abspath(__file__))
    for _ in range(5):
        if _op.exists(_op.join(_cur, "sk_client.py")):
            break
        _parent = _op.dirname(_cur)
        if _parent == _cur:
            break
        _cur = _parent
    for _d in [".", "tools/build", "tools/cad", "tools/img"]:
        _p = _op.normpath(_op.join(_cur, _d))
        if _p not in _sys.path:
            _sys.path.insert(0, _p)


_dsh_bootstrap()

from sk_client import BridgeError, SC  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BUILDER = os.path.join(ROOT, "build_facade.rb")



TEXTURE_EXTS = {".png", ".jpg", ".jpeg"}


def resolve_textures(data: dict, base_dir: str) -> list[str]:
    """把 material.texture 的相对路径按 facade JSON 所在目录解析成绝对路径。

    SketchUp 的 Ruby 侧只认绝对路径；同时在这里提前报"贴图不存在"，
    不要等到建模到一半才发现。
    """
    errors: list[str] = []
    for group in ("masses", "fixtures"):
        for spec in data.get(group) or []:
            mat = spec.get("material")
            if not isinstance(mat, dict):
                continue
            tex = mat.get("texture")
            if not tex:
                continue
            path = Path(str(tex))
            if not path.is_absolute():
                path = Path(base_dir) / path
            if not path.is_file():
                errors.append(f"{spec.get('name') or group}: 贴图不存在 {path}")
                continue
            if path.suffix.lower() not in TEXTURE_EXTS:
                errors.append(f"{spec.get('name') or group}: 贴图必须是 png/jpg {path}")
                continue
            mat["texture"] = str(path.resolve()).replace("\\", "/")
    return errors

def validate(data: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    meta = data.get("meta") or {}
    if (meta.get("units") or "mm") != "mm":
        errors.append("meta.units 必须是 mm（本工具只接受毫米）")

    levels = data.get("levels") or {}

    def check_box(spec: dict, where: str):
        try:
            x0, y0, z0 = float(spec["x0"]), float(spec["y0"]), float(spec["z0"])
            x1, y1, z1 = float(spec["x1"]), float(spec["y1"]), float(spec["z1"])
        except (KeyError, TypeError, ValueError):
            errors.append(f"{where}: 缺少或非法的 x0/y0/z0/x1/y1/z1")
            return
        if x1 <= x0 or y1 <= y0 or z1 <= z0:
            errors.append(f"{where}: 尺寸退化 ({x0},{y0},{z0})-({x1},{y1},{z1})")
        for key in ("z0", "z1"):
            if "top" in levels and float(spec[key]) > float(levels["top"]) + 0.5:
                warnings.append(f"{where}.{key}={spec[key]} 超过 levels.top={levels['top']}")

    for i, spec in enumerate(data.get("masses") or []):
        check_box(spec, f"masses[{i}] {spec.get('name') or spec.get('kind') or ''}")
    for i, spec in enumerate(data.get("fixtures") or []):
        label = f"fixtures[{i}] {spec.get('name') or spec.get('kind') or ''}"
        kind = spec.get("kind")
        if kind == "light_row":
            count = spec.get("count", 9)
            if not isinstance(count, int) or count < 1:
                errors.append(f"{label}: count 必须是正整数")
            for key in ("x0", "x1", "y", "z"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
        elif kind == "arc_row":
            for key in ("cx", "cz", "r", "from", "to", "count", "y"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= 0:
                errors.append(f"{label}: r 必须为正")
        elif kind == "truss_frame":
            check_box(spec, label)
            bays = spec.get("bays", 8)
            if not isinstance(bays, int) or bays < 1:
                errors.append(f"{label}: bays 必须是正整数")
        elif kind == "corner_fillet":
            for key in ("cx", "cz", "r", "y0", "y1", "dir"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= 0:
                errors.append(f"{label}: r 必须为正")
            if spec.get("dir") not in ("left_top", "right_top"):
                errors.append(f"{label}: dir 必须是 left_top / right_top")
        elif kind == "panel":
            check_box(spec, label)
            plane = spec.get("plane", "xz")
            if plane not in ("xz", "yz", "xy"):
                errors.append(f"{label}: plane 必须是 xz / yz / xy")
            keys = {"xz": ("x0", "x1", "z0", "z1"),
                    "yz": ("y0", "y1", "z0", "z1"),
                    "xy": ("x0", "x1", "y0", "y1")}[plane if plane in ("xz", "yz", "xy") else "xz"]
            holes = spec.get("openings") or []
            if not isinstance(holes, list):
                errors.append(f"{label}: openings 必须是数组")
            for k, h in enumerate(holes):
                if not isinstance(h, dict):
                    errors.append(f"{label}.openings[{k}]: 必须是对象")
                    continue
                for key in keys:
                    if key not in h:
                        errors.append(f"{label}.openings[{k}]: 缺少 {key}")
                if h.get(keys[1], 0) <= h.get(keys[0], 0) or h.get(keys[3], 0) <= h.get(keys[2], 0):
                    errors.append(f"{label}.openings[{k}]: 尺寸退化")
        elif kind == "ring_truss":
            for key in ("cx", "cy", "z", "r"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("w", 300)) / 2 + float(spec.get("tube_r", 60)):
                errors.append(f"{label}: r 必须大于 w/2 + tube_r")
        elif kind == "ring_tube":
            for key in ("cx", "cy", "z", "r"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("tube_r", 80)):
                errors.append(f"{label}: r 必须大于 tube_r")
        elif kind == "arc_truss":
            for key in ("cx", "cz", "r", "a0", "a1", "y"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("w", 300)) / 2 + float(spec.get("tube_r", 50)):
                errors.append(f"{label}: r 必须大于 w/2 + tube_r")
        elif kind == "arc_tube":
            for key in ("cx", "cz", "r", "a0", "a1", "y"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("tube_r", 70)):
                errors.append(f"{label}: r 必须大于 tube_r")
        elif kind == "ring_band":
            for key in ("cx", "cy", "r", "w", "z0", "z1"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("w", 0)) / 2:
                errors.append(f"{label}: r 必须大于 w/2")
            if float(spec.get("z1", 0)) <= float(spec.get("z0", 0)):
                errors.append(f"{label}: z1 必须大于 z0")
        elif kind == "arc_band":
            for key in ("cx", "cz", "r", "w", "a0", "a1", "y0", "y1"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r", 0)) <= float(spec.get("w", 0)) / 2:
                errors.append(f"{label}: r 必须大于 w/2")
        elif kind == "volute":
            for key in ("cx", "cz", "r0", "r1", "y0", "y1"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
            if float(spec.get("r1", 0)) <= float(spec.get("r0", 0)):
                errors.append(f"{label}: r1 必须大于 r0")
            if float(spec.get("w", 0)) >= 2 * float(spec.get("r0", 0)):
                errors.append(f"{label}: w 必须小于 2*r0")
        elif kind == "section":
            if spec.get("axis") not in ("x", "y", "z"):
                errors.append(f"{label}: axis 必须是 x / y / z")
            if "at" not in spec:
                errors.append(f"{label}: 缺少 at")
        elif kind == "profile":
            pts = spec.get("points")
            if not isinstance(pts, list) or len(pts) < 3:
                errors.append(f"{label}: points 至少 3 个 [x,z]")
            for key in ("y0", "y1"):
                if key not in spec:
                    errors.append(f"{label}: 缺少 {key}")
        else:
            check_box(spec, label)

    if not data.get("masses") and not data.get("fixtures"):
        errors.append("masses 和 fixtures 都为空：至少给一个体块或构件")
    views = data.get("views") or {}
    if views and not isinstance(views, dict):
        errors.append("views 必须是 {name: {eye, target}} 的对象")
    else:
        for name, cam in views.items():
            if not isinstance(cam, dict):
                errors.append(f"views.{name} 必须是对象")
                continue
            for key in ("eye", "target"):
                val = cam.get(key)
                if not (isinstance(val, list) and len(val) == 3):
                    errors.append(f"views.{name}.{key} 必须是 [x,y,z]")

    if not levels:
        warnings.append("没有 levels（标高）：建议给 floor/stage_top/portal_top/top，便于核对")
    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="立面/门头参数化建模")
    ap.add_argument("facade", help="facade JSON 文件")
    ap.add_argument("--confirm", action="store_true", help="确认数据无误，开始建几何")
    ap.add_argument("--no-clear", action="store_true", help="不清空当前文档")
    ap.add_argument("--shot", default="", help="建完截图名（空=不截）")
    ap.add_argument("--view", default="", help="用 facade JSON 里的 views[name] 作为相机（前/侧/后/顶）")
    ap.add_argument("--brief", default="",
                    help="project_brief.json；提供时先跑 preflight，失败则拒绝建模")
    ap.add_argument("--no-preflight", action="store_true",
                    help="跳过自动发现的 project_brief.json（不推荐）")
    args = ap.parse_args()
    brief = args.brief
    if not brief and not args.no_preflight:
        cand = os.path.join(os.path.dirname(os.path.abspath(args.facade)),
                            "project_brief.json")
        if os.path.exists(cand):
            brief = cand
    if brief:
        from gate import require_preflight
        require_preflight(brief, live=True)

    with open(args.facade, encoding="utf-8") as f:
        data = json.load(f)

    errors, warnings = validate(data)
    errors = resolve_textures(data, os.path.dirname(os.path.abspath(args.facade))) + errors
    meta = data.get("meta") or {}
    print(f"== 读取 {os.path.basename(args.facade)}：{meta.get('name', '(无名称)')}")
    levels = data.get("levels") or {}
    if levels:
        print("   标高：" + " / ".join(f"{k}={v}mm" for k, v in levels.items()))
    print(f"   体块 {len(data.get('masses') or [])} 个 / 构件 {len(data.get('fixtures') or [])} 组")

    for spec in data.get("masses") or []:
        print(f"   · {spec.get('kind', 'mass'):10s} {spec.get('name', '')}")
    for spec in data.get("fixtures") or []:
        extra = f"×{spec.get('count')}" if spec.get("kind") == "light_row" else ""
        print(f"   · {spec.get('kind', 'fixture'):10s} {spec.get('name', '')}{extra}")

    questions = data.get("questions") or []
    if questions:
        print("\n== 疑问清单（建模前应确认）")
        for q in questions:
            print(f"   ? {q}")
    if warnings:
        print("\n== 警告")
        for w in warnings:
            print(f"   ! {w}")
    if errors:
        print("\n== 错误（必须先修数据）")
        for e in errors:
            print(f"   ❌ {e}")
        return 1

    if not args.confirm:
        print("\n== 只审查，未建模。确认无误后加 --confirm。")
        return 0

    if not os.path.isfile(BUILDER):
        print(f"❌ 找不到生成器 {BUILDER}", file=sys.stderr)
        return 1

    # 注意：贴图路径在 Python 侧已经被解析成绝对路径，必须把**这份数据**交给
    # Ruby；直接让 Ruby 读原 JSON 会拿到相对路径，File.file? 失败 → 贴图被静默跳过。
    data["clear"] = not args.no_clear
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(data, tmp, ensure_ascii=False)
    tmp.close()
    plan = tmp.name.replace("\\", "/")
    builder = BUILDER.replace("\\", "/")
    code = "\n".join([
        f"load '{builder}'",
        f"data = JSON.parse(File.read('{plan}'), symbolize_names: false)",
        "data['clear'] = " + ("false" if args.no_clear else "true"),
        "puts JSON.generate(DSH::SuStudio::FacadeBuild.build(data))",
    ])

    c = SC(timeout=180)
    try:
        r = c.ruby(code, undo=True, op_name="DSH facade build", timeout=180)
    except BridgeError as e:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        print(f"❌ [{e.code}] {e.message[:600]}", file=sys.stderr)
        return 1

    out = str(r.get("output", "")).strip()
    blob = None
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                blob = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if blob is None and "{" in out and "}" in out:
        # 输出里可能混着构件清单；从第一个 { 到最后一个 } 再试一次
        try:
            blob = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except (json.JSONDecodeError, ValueError):
            blob = None
    if blob is None:
        print(f"❌ 生成器没有回传 JSON；输出前 600 字：\n{out[:600]}", file=sys.stderr)
        return 1

    print("\n== 建成")
    print(f"   组数 {blob.get('groups')} / 构件 {blob.get('part_count')}")
    bbox = blob.get("bbox_mm") or {}
    print(f"   包围盒 min={bbox.get('min')} size={bbox.get('size')}")
    failed = [p for p in blob.get("parts", []) if not p.get("ok")]
    if failed:
        print(f"   ⚠️ {len(failed)} 个构件未成功：{failed[:3]}")

    if args.shot:
        camera = None
        if args.view:
            camera = (data.get("views") or {}).get(args.view)
            if not isinstance(camera, dict):
                print(f"❌ 没有 views.{args.view}；可用的有：{list((data.get('views') or {}).keys())}",
                      file=sys.stderr)
                return 1
        shot = c.shot(args.shot, width=1400, height=950,
                      camera=camera, zoom=not bool(camera))
        print(f"   截图：{shot.get('path')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

