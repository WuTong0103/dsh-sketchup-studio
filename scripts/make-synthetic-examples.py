#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the synthetic, project-authored sample files in pipeline/examples/.

These fixtures replace older development samples whose provenance could not be
confirmed. They contain no third-party data, no real project/customer names and
no personal paths. Everything here is original to this repository (MIT).

Files written (relative to the repository root):
  pipeline/examples/facade_sample.json     a small synthetic facade plan
  pipeline/examples/textures/sample-led.png simple generated LED-like texture
  pipeline/examples/drawings/sample_plan.dxf minimal synthetic wall plan (DXF R12)

Usage:
  python scripts/make-synthetic-examples.py
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "pipeline" / "examples"


def write_png(path: Path, width: int, height: int) -> None:
    """Write a deterministic RGB PNG without third-party libraries."""
    rows = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            # soft teal/indigo gradient with a few diagonal light bands
            r = 12 + (x * 60) // width
            g = 38 + (y * 90) // height
            b = 74 + ((x + y) * 70) // (width + height)
            if ((x // 32) + (y // 24)) % 7 == 0:
                r, g, b = min(255, r + 50), min(255, g + 45), min(255, b + 30)
            row += bytes((r, g, b))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def facade_sample() -> dict:
    return {
        "meta": {
            "name": "示例立面（合成数据）",
            "units": "mm",
            "view": "front",
            "note": "由 scripts/make-synthetic-examples.py 生成，仅用于示例与测试。",
        },
        "levels": {"floor": 0, "top": 4200},
        "masses": [
            {
                "kind": "platform",
                "name": "M-台仓",
                "x0": 0, "x1": 6000, "y0": 0, "y1": 4000, "z0": 0, "z1": 600,
                "material": {"name": "M-台面灰", "rgb": "B8B8B8"},
            },
            {
                "kind": "box",
                "name": "M-侧墙",
                "x0": 0, "x1": 200, "y0": 0, "y1": 4000, "z0": 0, "z1": 3600,
                "material": {"name": "M-侧墙灰", "rgb": "C8C8C8"},
            },
        ],
        "fixtures": [
            {
                "kind": "panel",
                "name": "FD-背景墙",
                "x0": 600, "x1": 5400, "y0": 3800, "y1": 4000, "z0": 0, "z1": 4200,
                "openings": [
                    {"x0": 1800, "x1": 2800, "z0": 600, "z1": 2700},
                    {"x0": 3600, "x1": 4800, "z0": 1500, "z1": 2700},
                ],
                "material": {"name": "FD-墙灰", "rgb": "C8C8C8"},
            },
            {
                "kind": "led",
                "name": "LED-示例屏",
                "x0": 1500, "x1": 4500, "y0": 3780, "y1": 3800, "z0": 900, "z1": 2588,
                "material": {"name": "LED-示例", "rgb": "2E3B4E", "texture": "textures/sample-led.png"},
            },
        ],
        "views": {
            "front": {"eye": [8000, -15000, 2500], "target": [3000, 1000, 2100], "up": [0, 0, 1]},
            "side": {"eye": [18000, 2000, 2500], "target": [3000, 2000, 2100], "up": [0, 0, 1]},
            "back": {"eye": [3000, 12000, 2500], "target": [3000, 2000, 2100], "up": [0, 0, 1]},
            "top": {"eye": [3000, 2000, 18000], "target": [3000, 2000, 0], "up": [0, 1, 0]},
        },
        "questions": [
            "全部尺寸为合成数据，仅用于验证校验器与建模流程。",
            "示例屏贴图为程序生成的占位纹理，可替换为自有图片。",
        ],
        "assumptions": ["本示例不对应任何真实项目、场地或客户。"],
    }


def dxf_text() -> str:
    """Minimal DXF R12: four 50 mm-thick walls around a 5000 x 5000 mm room."""
    out: list[str] = []

    def pair(code: int, value: str) -> None:
        out.append(str(code))
        out.append(value)

    def line(x1: int, y1: int, x2: int, y2: int) -> None:
        pair(0, "LINE")
        pair(8, "WALL")
        pair(62, "7")
        pair(10, str(x1)); pair(20, str(y1)); pair(30, "0")
        pair(11, str(x2)); pair(21, str(y2)); pair(31, "0")

    # HEADER
    pair(0, "SECTION"); pair(2, "HEADER")
    pair(9, "$INSUNITS"); pair(70, "4")
    pair(0, "ENDSEC")
    # TABLES: one layer
    pair(0, "SECTION"); pair(2, "TABLES")
    pair(0, "TABLE"); pair(2, "LAYER"); pair(70, "1")
    pair(0, "LAYER"); pair(2, "WALL"); pair(70, "0"); pair(62, "7"); pair(6, "CONTINUOUS")
    pair(0, "ENDTAB")
    pair(0, "ENDSEC")
    # ENTITIES: 4 pairs of parallel lines (each pair is one wall)
    pair(0, "SECTION"); pair(2, "ENTITIES")
    line(0, 0, 5000, 0)          # bottom outer
    line(0, 50, 5000, 50)        # bottom inner
    line(0, 4950, 5000, 4950)    # top inner
    line(0, 5000, 5000, 5000)    # top outer
    line(0, 50, 0, 4950)         # left inner
    line(50, 50, 50, 4950)       # left outer-ish
    line(4950, 50, 4950, 4950)   # right inner
    line(5000, 50, 5000, 4950)   # right outer
    pair(0, "ENDSEC")
    pair(0, "EOF")
    return "\n".join(out) + "\n"


def main() -> int:
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    facade = EXAMPLES / "facade_sample.json"
    facade.write_text(json.dumps(facade_sample(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_png(EXAMPLES / "textures" / "sample-led.png", 256, 144)
    dxf = EXAMPLES / "drawings" / "sample_plan.dxf"
    dxf.parent.mkdir(parents=True, exist_ok=True)
    dxf.write_text(dxf_text(), encoding="utf-8")
    print("wrote:")
    for path in (facade, EXAMPLES / "textures" / "sample-led.png", dxf):
        print("  " + str(path.relative_to(ROOT)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
