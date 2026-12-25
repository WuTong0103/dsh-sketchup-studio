# facade_schema.md —— 立面/门头数据契约（v1）

面向**正立面**（舞台门头、店招、幕墙、舞台台口）。和 `plan_schema.md`（平面）平级，
但语义不同：这里是"体块 + 构件 + 灯位"，不是"墙/楼板/房间"。

## 坐标系与单位

- 单位：**毫米**（`meta.units` 必须是 `"mm"`）。
- 坐标：`X` = 宽度（居中，左负右正）；`Y` = 深度（**0 = 正立面**，向舞台内为正）；
  `Z` = 高度（**0 = 地面**，向上为正）。
- 所有体块都是**轴对齐长方体**（v1 不支持旋转/曲线；卷草等装饰先按体块近似）。

## 顶层字段

```jsonc
{
  "meta":   {"name": "...", "units": "mm", "view": "front", "source": "..."},
  "levels": {"floor": 0, "stage_top": 800, "portal_top": 8000, "truss_top": 9000, "top": 9000},
  "masses": [ /* 体块：台面、立柱、横梁、台阶… */ ],
  "fixtures": [ /* 构件：LED、桁架、灯排、灯带… */ ],
  "questions": ["建模前必须确认的问题"],
  "assumptions": ["数据里采用的假设，建模后要回读核对"]
}
```

`levels` 只是**标高字典**（用来核对 Z 值），不直接生成几何；缺了会警告。

## 体块（masses）

```jsonc
{"kind": "platform|pylon|lintel|step|wall|mass",
 "name": "舞台台面",
 "x0": -8000, "x1": 8000,
 "y0": 0, "y1": 20000,
 "z0": 0, "z1": 800}
```

- `x1>x0`、`y1>y0`、`z1>z0`，否则判尺寸退化。
- 一个体块 = 一个组（组名 = `name`），便于材质/隐藏/union。

## 构件（fixtures）

普通构件（LED 屏、桁架、灯带）：

```jsonc
{"kind": "led|truss|band|fixture",
 "name": "中心LED大屏",
 "x0": -5000, "x1": 5000,
 "y0": 400, "y1": 480,
 "z0": 900,  "z1": 8400}
```

灯排（按数量均匀排布，每盏一个组）：

```jsonc
{"kind": "light_row", "name": "桁架灯",
 "x0": -7000, "x1": 7000, "count": 9,
 "y": 200, "z": 8700,
 "light_w": 200, "light_d": 200, "light_h": 300}
```


## 可选：材质

任何体块/构件都可以带：

`jsonc
"material": {"name": "FD-门头米白", "rgb": "E8E2D6"}
`

同名材质会复用（不会重复创建）。

## 构件：弧形排布（卷草/圆角过渡的近似）

`jsonc
{"kind": "arc_row", "name": "FD-左圆角",
 "cx": -4800, "cz": 7000, "r": 1000,
 "from": 90, "to": 180, "count": 7,
 "w": 240, "d": 300, "y": 0,
 "material": {...}}
`

在 XZ 平面沿圆弧摆 count 个小盒（w 是径向/切向尺寸，d 是进深）。
只适合做**装饰带**；要实心圆角，用多级阶梯体块（见示例 FD-左圆角-1..3）。



## 构件：圆管桁架弧

```jsonc
{"kind": "arc_truss", "name": "ST-弧形-1",
 "cx": 8000, "cz": 7550, "r": 1250,
 "w": 300, "tube_r": 50, "a0": 0, "a1": 180,
 "y": 600, "segments": 32, "connectors": 12}
```

内外两道圆管弧（r±w/2）+ `connectors` 根径向圆管；弧形桁架。
`r` 必须大于 `w/2 + tube_r`。

## 构件：圆管桁架环

```jsonc
{"kind": "ring_truss", "name": "ST-环梁",
 "cx": 8000, "cy": 10500, "z": 8300, "r": 7000,
 "w": 300, "tube_r": 60, "segments": 48, "connectors": 12}
```

内外两道圆管弦（半径 r±w/2）+ `connectors` 根径向圆管；真正的环形桁架。
`r` 必须大于 `w/2 + tube_r`。

## 构件：圆管环 / 圆管弧（真圆管）

```jsonc
{"kind": "ring_tube", "name": "ST-环梁",
 "cx": 8000, "cy": 10500, "z": 8300, "r": 7000, "tube_r": 80, "segments": 48}

{"kind": "arc_tube", "name": "ST-弧形-1",
 "cx": 8000, "cz": 7680, "r": 1250, "tube_r": 70,
 "a0": 0, "a1": 180, "y": 600, "segments": 32}
```

轮廓圆沿路径 `followme`，得到真正的圆管（环/弧）。`r` 必须大于 `tube_r`。
比 `ring_band`/`arc_band`（环带实体）更接近真实桁架管。

## 构件：水平环梁

```jsonc
{"kind": "ring_band", "name": "ST-环梁",
 "cx": 8000, "cy": 10500, "r": 6300, "w": 200,
 "z0": 8250, "z1": 8400, "segments": 48}
```

XY 平面的圆环带，沿 Z 挤出；做圆形灯架/环梁。`r` 必须大于 `w/2`。

## 构件：弧形带

```jsonc
{"kind": "arc_band", "name": "ST-弧形-1",
 "cx": 8000, "cz": 7680, "r": 1250, "w": 140,
 "a0": 0, "a1": 180, "segments": 24,
 "y0": 400, "y1": 800}
```

XZ 平面的一段圆弧环带，沿 Y 挤出；做弧形桁架、弧形灯架、弧形景片。
`r` 必须大于 `w/2`；`a0/a1` 是角度（度）。超出总高时由 `stage_dxf.py` 自动下移。

## 构件：带洞口的墙板（不用布尔）

`jsonc
{"kind": "panel", "name": "FD-外墙",
 "x0": 0, "x1": 6000, "y0": 0, "y1": 200,
 "z0": 0, "z1": 3000,
 "openings": [
   {"x0": 800,  "x1": 1800, "z0": 0,   "z1": 2100},
   {"x0": 3200, "x1": 5200, "z0": 900, "z1": 2400}
 ],
 "material": {"name": "FD-墙灰", "rgb": "C8C8C8"}}
`

按"洞口边线"把板切成格子，只保留不在洞里的格子——**纯加法，不用 subtract**。
门/窗洞是真的空；一个洞口通常切成 4 块（左/右/上/下），多个洞口切成更多块。
洞口必须在板范围内；窗台/门头就是洞口下沿/上沿。

`plane` 决定板在哪个平面（默认 `xz`）：

| plane | 平面 | 厚度方向 | 洞口字段 |
|---|---|---|---|
| `xz` | 正立面（X 宽 / Z 高） | Y | `x0,x1,z0,z1` |
| `yz` | 侧立面（Y 深 / Z 高） | X | `y0,y1,z0,z1` |
| `xy` | 水平板（X / Y） | Z | `x0,x1,y0,y1` |

## 构件：涡卷 / 卷草

```jsonc
{"kind": "volute", "name": "FD-左卷草",
 "cx": -6900, "cz": 8000,
 "r0": 240, "r1": 800, "turns": 1.3,
 "segments": 44, "w": 180, "dir": -1,
 "y0": 0, "y1": 160}
```

阿基米德螺线带：半径从 `r0` 长到 `r1`，绕 `turns` 圈，带宽 `w`，沿 Y 挤出。
`dir` 取 1 / -1 控制左/右旋；`segments` 越大越圆。`w` 必须小于 `2*r0`，
`r1 + w/2` 决定它会不会超出总高——放样前先核对包围盒。

## 构件：四分之一圆角（门洞上角）

`jsonc
{"kind": "corner_fillet", "name": "FD-左圆角",
 "cx": -5800, "cz": 8000, "r": 1200,
 "segments": 12, "y0": 0, "y1": 300, "dir": "left_top"}
`

用"角点 + 圆弧"围成的扇形多边形沿 Y 挤出，得到一个**实体角块**：
门洞的内角是圆的，不是贴片。dir 取 left_top / 
ight_top。

## 构件：任意轮廓挤出

`jsonc
{"kind": "profile", "name": "装饰线",
 "points": [[0,0], [2000,0], [2000,300], [0,300]], "y0": 0, "y1": 200}
`

points 是 XZ 平面的闭合多边形（毫米），沿 Y 从 y0 挤出到 y1。
卷草、异形线条都走这个；点序要闭合、不能自交。

## 构件：桁架

`jsonc
{"kind": "truss_frame", "name": "FD-顶部桁架",
 "x0": -8000, "x1": 8000, "y0": 0, "y1": 400,
 "z0": 8500, "z1": 9000, "bays": 8, "chord": 120,
 "material": {...}}
`

生成上下弦 + ays+1 根竖杆（轴对齐体块近似；斜撑留给后续版本）。


## 材质贴图

```jsonc
"material": {
  "name": "FD-LED图",
  "rgb": "7A8A96",
  "texture": "textures/sample-led.png",
  "texture_size": [10000, 7500]
}
```

- `texture` 相对 **facade JSON 所在目录**（CLI 会解析成绝对路径；文件必须存在）。
- `texture_size` 是**毫米**的铺贴尺寸：不给就按图片 DPI 平铺（10 m 的屏会铺出几十条），
  给 `[宽, 高]` 就能让一张图正好铺满目标面。
- 贴图只影响外观，不参与几何/洞口计算。

## 视图预设（可选）

```jsonc
"views": {
  "front": {"eye": [0, -30000, 4500], "target": [0, 0, 4500], "perspective": true, "fov": 35},
  "side":  {"eye": [40000, 8000, 4500], "target": [0, 8000, 4500], "perspective": true, "fov": 35}
}
```

`build_facade.py ... --shot name --view front` 会按预设相机截图（前/侧/后/顶）。
不给 `--view` 就退回 `zoom_extents`。`eye/target` 毫米；`perspective:false` 时是正交相机。

## 剖面

```jsonc
{"kind": "section", "name": "A-A 剖面", "axis": "x", "at": 3000}
```

在 `axis`（x/y/z）的 `at` 位置加一个 SectionPlane；`at` 毫米。
一个模型可以放多个，`su_entities erase` 或重新 build 会清掉。

## 开口（可选，仅描述）

```jsonc
"openings": [
  {"kind": "passage", "name": "左演员通道", "x0": -5800, "x1": -3800,
   "z0": 800, "z1": 2800}
]
```

v1 **不做布尔挖洞**：开口应当在 masses 里表现为"本来就留出的空隙"
（例如门头两侧立柱之间不填墙）。`openings` 只用于审查与后续 v2。

## 工作流

1. 从图纸/效果图读**标注尺寸**，不要量像素（透视/光影会让测量失真）。
2. 写 facade JSON；缺的、猜的进 `questions` / `assumptions`。
3. `python tools/build/build_facade.py <facade.json>` —— 只审查，打印体块/构件/疑问。
4. 确认后 `--confirm` 建模，`--shot` 截图，和原图并排核对比例。
5. 用 `su_measure` 回量关键尺寸（总宽、总高、LED、台面高）。

## 边界

- 只支持轴对齐体块；曲线/卷草/斜撑是 v2（或直接在 `su_run` 脚本里补）。
- 不支持从透视效果图自动提尺寸：标注是唯一可信来源。
- 不做结构/材料/节点；这是**形体模型**，不是施工图模型。
