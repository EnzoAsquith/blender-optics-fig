# 极简 3D 科研光路视觉规范（Style Guide → bpy 参数）

<!-- non-normative:start -->
> **2026-12-01 修订（1.2.0，C3 语料回填）**：引入 `corpus/` 顶刊开放获取图例语料统计（`n = 64`，4 大类，Crossref 100% 验证），用语料中位数/IQR 替换多处旧经验数值并保留“历史值”注释；其余未由语料覆盖的工程参数统一显式标记为**经验值**。
> **2026-12-01 修订（1.1.0）**：相机补 `clip_end`（原预设 C 会全黑）；灯光按 1 BU = 1 mm 重算并给出标定流程；背景函数补白背板；配色表改为 Hex→linear 同源换算；光束着色器换成实测通过的居中/指数版本。改动依据见 `docs/archive/REVIEW_2026-12-01.md`。

> 目标：把顶刊 3D 实验装置图（*Light: Science & Applications*、*Optica*、*Optics Express*、*Nature Photonics*、arXiv `physics.optics`）的视觉共性，转译成下游 Agent 可直接执行的 `bpy` 参数与着色器节点片段。
>
> 规范依据：基于顶刊 OA 语料统计（`corpus/corpus_stats.json`）与本仓核心配色/材质模块（`optics_kb/core/utils.py`、`optics_kb/blender/builders.py`）；上游开源参考链接见 `docs/references.md`。约定：**右手系，+Z 上，主光轴 +X，1 BU = 1 mm**。
<!-- non-normative:end -->

---

## 0. 一句话总原则与顶刊语料基准

**光束是"光"不是"塑料"**：光束永远用「半透明发光核心 + 更淡的光晕外壳」，厚度 ≈ 通光孔径的 10–20%（**经验值**），且不可见波段（紫外/红外/太赫兹）一律用**伪彩**并在图注说明。元件**只保留光学功能面**，剔除螺丝、旋钮、散热片、屏幕、警示标签等工业细节。

### 0.1 顶刊语料定量基准（`corpus/corpus_stats.json`，C2/C3）

- **白底占比**：推荐 37%–64%（语料 n=64，中位数 56.1%，IQR 27.2%，其中器件结构 59.8%、自由空间光路 60.0%；历史值：经验要求“纯白无影”未给占比区间）。
- **外边距留白比例**：推荐 5.7%–9.4%（语料 n=64，中位数 7.5%，IQR 3.7%；历史值：仅按正交 `1.6×` 经验估计）。
- **主色数（前景 k-means）**：顶刊复合图常见 7–8 种区分色（语料 n=64，中位数 8，IQR 1；历史值：经验限定 ≤4 色）。
- **文字高度 / 图宽比**：推荐 0.78%–1.09%（语料 n=64，中位数 0.90%，IQR 0.31%，折合 174 mm 双栏图 cap height ≈ 1.56 mm ≈ 6.2 pt；历史值：经验 6–7 pt 未按图宽归一）。
- **归一化线宽（细笔画 / 图宽）**：推荐 0.0016–0.0031（语料 n=64，中位数 0.00313，IQR 0.00157；历史值：经验目测调线宽）。
- **阴影 / 渐变使用率**：前景中平滑渐变/柔光阴影占比 14%–34%（语料 n=64，中位数 22.1%，IQR 20.4%，显微类达 34.2%；历史值：早期 S1 建议“完全无影 0% 渐变”）。

---

## 1. 相机设置（正交 vs 长焦透视）

三档方案，按"图是原理示意还是实物感渲染"选择：

| 方案 | 投影 | 典型焦距/ortho_scale | 俯仰角(elev) | 方位角(azimuth) | 适用 |
|---|---|---|---|---|---|
| A 正视图示意 | 正交 `ORTHO` | `ortho_scale ≈ 1.15–1.35×场景跨度`（语料 n=64，外边距留白中位数 7.5% / IQR 3.7%；历史值：1.6×） | 0–6°（经验值） | 0°（正前） | 纯 2.5D 光路示意、复刻论文示意图 |
| B 轴测示意 | 正交 `ORTHO` | 同上（语料 n=64，中位数 7.5% / IQR 3.7%） | 15–20°（经验值） | 30–40°（经验值） | 等轴测/斜轴测，需同时看清 XZ 与 Y 向折叠 |
| C 实物感 3/4 | 透视 `PERSP` | 60–85 mm（经验值） | 12–18°（下俯） | 30–40° | 论文 hero 图、产品级渲染 |

```python
import bpy, math
from mathutils import Vector

def set_camera(preset="A", target=(0, 0, 60), scene_span=400.0):
    """preset: 'A' 正交正视图 / 'B' 正交轴测 / 'C' 长焦透视。target 为被摄主体中心。"""
    scn = bpy.context.scene
    o = bpy.data.objects.get("MainCam")
    if o: bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.object.camera_add(location=(0, -600, 80))
    cam = bpy.context.active_object; cam.name = "MainCam"; scn.camera = cam
    # 1 BU = 1 mm 时，Blender 默认 clip_end = 1000 会把米级机位下的主体整个裁掉
    cam.data.clip_start = 10.0
    cam.data.clip_end = max(30000.0, 4.0 * scene_span)
    cam.data.sensor_fit = 'AUTO'
    C = Vector(target)
    if preset == "A":
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = scene_span * 1.25          # 正交：对齐语料留白中位数 7.5%（1.15–1.35×）
        cam.location = C + Vector((0, -600, 40))          # 近乎正前，微抬
    elif preset == "B":
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = scene_span * 1.30
        az, el = math.radians(35), math.radians(18)
        r = 700
        cam.location = C + Vector((r*math.sin(az), -r*math.cos(az), r*math.sin(el)))
    else:  # C 长焦透视
        cam.data.type = 'PERSP'
        cam.data.lens = 70
        az, el = math.radians(35), math.radians(15)
        r = 3.5 * scene_span
        cam.location = C + Vector((r*math.sin(az), -r*math.cos(az), r*math.sin(el)))
    cam.rotation_euler = (C - cam.location).to_track_quat('-Z', 'Y').to_euler()
    return cam
```

要点：
- **示意图优先正交**（无透视畸变、元件比例不失真，符合多数论文示意图）；要"空间纵深感/封面感"才用长焦透视。
- 长焦（60–85 mm，**经验值**）压缩透视，避免广角把光路拍变形；切勿用短焦广角。

---

## 2. 场景布光（纯白无影背景）

白底柔光的实现：**世界背景打底 + 独立纯白背板 + 大面积柔光区光**，在保证白底占比（语料 n=64，中位数 56.1% / IQR 27.2%）的同时保留适度柔和体积渐变（语料 n=64，中位数 22.1% / IQR 20.4%）。光源色温统一 D65 中性白（**经验值**，Blender 灯光色用 `(1,1,1)` 即可）。

```python
import math
from mathutils import Vector

# 1 BU = 1 mm。下面的尺寸全部是 mm、功率是 W。
# 若从 1 BU = 62.5 mm 的旧配方迁移：功率 ×62.5² ≈ 3906、尺寸 ×62.5、距离 ×62.5。
SCALE_FROM_62_5 = 62.5 ** 2      # = 3906.25

def studio_white_bg(scene_span=400.0, lavender=False):
    """纯白底 + 无影柔光。scene_span = 被摄物最大跨度（mm）。"""
    scn = bpy.context.scene
    w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World"); scn.world = w
    w.use_nodes = True; nt = w.node_tree; nt.nodes.clear()
    bg = nt.nodes.new('ShaderNodeBackground'); out = nt.nodes.new('ShaderNodeOutputWorld')
    # 纯白用 (1,1,1)；要 STYLES.md 的薰衣草边框才用 (0.80,0.78,0.93)
    bg.inputs['Color'].default_value = (0.80, 0.78, 0.93, 1) if lavender else (1, 1, 1, 1)
    bg.inputs['Strength'].default_value = 1.0
    nt.links.new(bg.outputs['Background'], out.inputs['Surface'])

    # 白色背板：没有它，背景就是世界色（薰衣草），不是"纯白"
    bpy.ops.mesh.primitive_plane_add(size=scene_span * 4,
                                     location=(0, scene_span * 1.2, scene_span * 0.5))
    board = bpy.context.active_object; board.name = "Backdrop"
    board.rotation_euler = (math.radians(90), 0, 0)
    bm = bpy.data.materials.new("Backdrop_White"); bm.use_nodes = True
    bb = next(n for n in bm.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bb.inputs['Base Color'].default_value = (0.93, 0.93, 0.96, 1)
    bb.inputs['Emission Color'].default_value = (0.93, 0.93, 0.96, 1)
    bb.inputs['Emission Strength'].default_value = 0.6
    bb.inputs['Roughness'].default_value = 1.0
    board.data.materials.append(bm)

    # 三点柔光；功率随场景尺度平方缩放，400 mm 场景为基准
    k = (scene_span / 400.0) ** 2
    for nm, (loc, en, sz) in {
        "Key":  ((-0.50, -1.00, 0.65), 7.0e5 * k, 1.5 * scene_span),
        "Fill": (( 0.75, -1.00, 0.10), 3.1e5 * k, 1.8 * scene_span),
        "Rim":  (( 0.00,  0.75, 0.65), 4.3e5 * k, 1.5 * scene_span),
    }.items():
        p = (loc[0] * scene_span, loc[1] * scene_span, loc[2] * scene_span)
        bpy.ops.object.light_add(type='AREA', location=p)
        L = bpy.context.active_object; L.name = nm
        L.data.energy = en; L.data.size = sz
        L.rotation_euler = (Vector((0, 0, 60)) - Vector(p)).to_track_quat('-Z', 'Y').to_euler()
```

**曝光标定（必做，约半分钟）**：上面是起点值，不同场景要按灰卡回测一次。

```python
def calibrate_lights(lo=0.16, hi=0.26):
    """渲染 18% 灰卡并返回平均亮度；不在 [lo, hi] 就按 1/sqrt(实测) 调 Key 功率。"""
    import numpy as np, bpy
    scn = bpy.context.scene
    bpy.ops.mesh.primitive_plane_add(size=60, location=(0, 0, 30))
    card = bpy.context.active_object; card.name = "Grey18"
    m = bpy.data.materials.new("Grey18"); m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.18, 0.18, 0.18, 1)
    b.inputs['Roughness'].default_value = 1.0
    card.data.materials.append(m)
    scn.render.resolution_x = scn.render.resolution_y = 64
    scn.render.filepath = "/tmp/_grey_card.png"
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(scn.render.filepath)
    px = np.array(img.pixels[:]).reshape(64, 64, 4)[:, :, :3]
    mean = float(px.mean())
    key = bpy.data.objects["Key"]
    if not (lo <= mean <= hi):
        key.data.energy *= (0.2 / max(mean, 1e-4)) ** 0.5
    print(f"grey-card {mean:.3f} -> Key {key.data.energy:.3g} W")
    return mean
```

要点（来源 `STYLES.md`，已按 1 mm/BU 换算）：
- 面积光比点光更柔，消影；`size` 越大越柔。400 mm 场景基准：主光:辅光:轮廓 ≈ **7.0e5 : 3.1e5 : 4.3e5 W**（尺寸 ≈ 1.5×跨度，**经验值**）。换尺度时功率按平方缩放。
- **不要直接照抄旧尺度下的小功率值**：按 1 BU = 1 mm 标定后的功率较 1 BU = 62.5 mm 旧配方高约 3906 倍（实测标定记录见 `REVIEW_2026-12-01.md`）。
- **不要用合成器 Glare/Bloom**（Blender 5.x 会把整帧打白），光晕靠光束自带的"光晕外壳"实现。
- 若要地面软阴影（S3 真实感档），加一张 `Roughness 0.85` 的浅色平面当"投影捕捉面"。
- 所有光束材质都要 `ob.visible_shadow = False`（否则光束会在元件上投出灰影）。

---

## 3. 元件简化原则（保留 / 剔除）

| 必须保留 | 必须剔除 |
|---|---|
| 光学功能面：透镜曲面/边缘倒角、反射镜镀膜面、物镜锥形鼻、狭缝、光敏窗 | 螺丝、沉头孔、散热鳍片、风扇 |
| 决定光路的几何：折转镜倾角、OAP 离轴正交折转、NA 聚焦锥、分束膜对角线 | 调节旋钮、刻度、数字屏幕、警示贴纸 |
| 材质区分色：玻璃(透)、金属(反)、黑铝(吸光) | 商标、序列号、线缆（除非图需要） |
| 关键坐标标注：入射/出射端口、波长、角度 θ、延迟 τ | 大面积说明文字、装饰性台面纹理 |

关键渲染细节：
- **透镜边缘加小倒角**（`BEVEL` 修饰器，`width≈0.05–0.12`），捕捉高光，否则渲染成"扁平色块"失去玻璃体积感。
- **物镜聚焦锥半角 = `asin(NA/n)` 必须精确**（NA=0.75 空气 → 48.6°），不能随手画。
- 不可见波段（IR/UV/THz）光束画成**伪彩**，且在图注写"false-color"。
- **多层膜器件允许非等比厚度**：当纳米级薄膜与亚毫米衬底相差数个量级时，等比例画则薄膜只剩单像素。做法是 `display_thickness`（图示）与 `real_thickness_nm`（真实）分开存（见 `components_spec.json` 的 `multilayer_sample`），图注写 **not to scale**，正文不要用图去反推厚度比。

---

## 4. 光束配色表（波长 → 颜色）

线性色用于 Blender 发射节点 `default_value`；sRGB Hex 用于出图/示意图上色参考。红外/太赫兹/紫外均为伪彩（不可见，需图注）。

| 波段 | 代表 λ | sRGB Hex | Blender 线性 RGB（发射节点） | 建议强度 |
|---|---|---|---|---|
| 紫外 UV | 355/375 | `#8A5CF5` | `(0.254, 0.107, 0.913)` | 1.5 |
| 紫 | 405 | `#7A2BFF` | `(0.195, 0.024, 1.000)` | 1.5 |
| 蓝 | 445 | `#2E6BFF` | `(0.027, 0.147, 1.000)` | 1.5 |
| 青 | 488 | `#00B4FF` | `(0.000, 0.456, 1.000)` | 1.5 |
| 绿 | 515 | `#00E000` | `(0.000, 0.745, 0.000)` | 1.5 |
| 绿 | 532 | `#19B34D` | `(0.010, 0.451, 0.074)` | 1.5 |
| 黄绿 | 561 | `#A8E000` | `(0.392, 0.745, 0.000)` | 1.5 |
| 橙 | 594 | `#FF8C00` | `(1.000, 0.262, 0.000)` | 1.5 |
| 红 | 633/660 | `#FF0000` | `(1.000, 0.000, 0.000)` | 1.5 |
| 近红外 NIR | 780–1064 | `#D81E0E`（伪彩） | `(0.687, 0.013, 0.004)` | 1.5 |
| 通信 C/O | 1310/1550 | `#E6001A`（伪彩） | `(0.791, 0.000, 0.010)` | 1.5 |
| 中红外 MIR | 3–8 µm | `#CC3300`（伪彩） | `(0.604, 0.033, 0.000)` | 1.5 |
| 太赫兹 THz | 0.3–3 THz | `#F08C00`（默认伪彩橙；备选品红 `#B34CFF`） | `(0.871, 0.262, 0.000)` | 1.5 |

> 两列是**同源换算**：linear = sRGB→linear(Hex)，可直接用 `optics_kit.srgb_to_linear()` 复核（改版前这两列各写一套，对不上）。
> **强度别超过 2**：实测 `strength=6` 时红通道饱和，整个光束截面的 RGB 被压成常数，颜色和"中心亮"的层次全部丢失。

> 可见光用感知色（Dan Bruton 近似），红外/太赫兹/紫外用伪彩并**图注**。可直接调用本仓 `optics_kb.core.utils.wavelength_to_hex(nm)` 与 `hex_to_linear()`。THz 建议用与近红外区分开的品红或橙色，避免与泵浦深红混淆。

---

## 5. 着色器节点代码片段（bpy 可直接执行）

### 5.1 高透光学玻璃（透镜 / 分束立方）

```python
import bpy

def glass_material(name, ior=1.5195, base=(0.86, 0.94, 0.97)):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    b.inputs['Base Color'].default_value = (*base, 1.0)
    b.inputs['Metallic'].default_value = 0.0
    b.inputs['Roughness'].default_value = 0.0
    b.inputs['Transmission Weight'].default_value = 1.0   # 全透射
    b.inputs['IOR'].default_value = ior                   # N-BK7 1.5195 / 熔石英 1.4607 / Si 3.47@1550
    b.inputs['Coat Weight'].default_value = 0.25          # 轻微镀膜反射高光
    nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
    # 开启 EEVEE 折射（真实玻璃）
    for a in ("use_screen_refraction", "use_raytrace_refraction"):
        try: setattr(m, a, True)
        except Exception: pass
    return m
```

### 5.2 镀金反射镜 / 分光棱镜

```python
def gold_mirror_material(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    b.inputs['Base Color'].default_value = (1.0, 0.766, 0.336, 1.0)  # 金
    b.inputs['Metallic'].default_value = 1.0
    b.inputs['Roughness'].default_value = 0.12
    b.inputs['Coat Weight'].default_value = 0.12
    nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
    return m
```

### 5.3 阳极氧化黑铝（探测器/支架吸光件）

```python
def anodized_black_material(name):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    b.inputs['Base Color'].default_value = (0.05, 0.05, 0.06, 1.0)
    b.inputs['Metallic'].default_value = 1.0
    b.inputs['Roughness'].default_value = 0.50    # 磨砂哑光，吸光不反光
    nt.links.new(b.outputs['BSDF'], out.inputs['Surface'])
    return m
```

> 常用金属色（`Base Color` 线性 / `Roughness`）：镀银 `(0.97,0.96,0.91)/0.02`；镀铝 `(0.91,0.91,0.92)/0.03`；拉丝铝壳 `(0.78,0.79,0.82)/0.42`；黑铝 `(0.05,0.05,0.06)/0.5`。

### 5.4 半透明发光激光束（含聚焦束腰）

**核心思路**：用「锥体/圆柱 mesh」表示光束包络（半径 = 该段束腰 `w(z)` 的包络），材质用**径向高斯衰减**让边缘渐隐，再叠一层更大的"光晕外壳"。锥体两端的半径分别对应两处束腰 → 天然表达"聚焦→束腰→发散"。

```python
import bpy, math
from mathutils import Vector

def make_gaussian_beam_material(name, lin_rgb, strength=1.5, k=3.0):
    """径向衰减的发光光束：轴心不透明、边缘渐隐。

    坐标约定（改版修正）：`Generated` 是**包围盒归一化坐标，中心在 (0.5, 0.5)**，
    所以必须先把 X/Y 各减 0.5 再乘 4，r² 才是「轴心 0、边缘 1」。
    原来直接写 X²+Y²，轴心落在 r²=0.5，核心永远只有 ~0.7 不透明。
    alpha = exp(-k·r²)，k 越大边缘越锐。实测剖面（半径 0→0.97R）：
    1.00 → 0.93 → 0.55 → 0.24 → 0.13；strength=1.5 时颜色不再饱和。
    """
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    tc = nt.nodes.new('ShaderNodeTexCoord'); sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(tc.outputs['Generated'], sep.inputs['Vector'])

    def centred(inp):                      # (x-0.5)²
        s = nt.nodes.new('ShaderNodeMath'); s.operation = 'SUBTRACT'
        s.inputs[1].default_value = 0.5
        nt.links.new(inp, s.inputs[0])
        p = nt.nodes.new('ShaderNodeMath'); p.operation = 'POWER'
        p.inputs[1].default_value = 2.0
        nt.links.new(s.outputs[0], p.inputs[0])
        return p

    add = nt.nodes.new('ShaderNodeMath'); add.operation = 'ADD'
    nt.links.new(centred(sep.outputs[0]).outputs[0], add.inputs[0])
    nt.links.new(centred(sep.outputs[1]).outputs[0], add.inputs[1])
    norm = nt.nodes.new('ShaderNodeMath'); norm.operation = 'MULTIPLY'
    norm.inputs[1].default_value = 4.0     # r² ∈ [0,1] at the rim
    nt.links.new(add.outputs[0], norm.inputs[0])
    expo = nt.nodes.new('ShaderNodeMath'); expo.operation = 'MULTIPLY'
    expo.inputs[1].default_value = -k
    nt.links.new(norm.outputs[0], expo.inputs[0])
    fall = nt.nodes.new('ShaderNodeMath'); fall.operation = 'EXPONENT'
    nt.links.new(expo.outputs[0], fall.inputs[0])

    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*lin_rgb, 1.0)
    em.inputs['Strength'].default_value = strength
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(fall.outputs[0], mix.inputs['Fac'])
    nt.links.new(tr.outputs['BSDF'], mix.inputs[1])
    nt.links.new(em.outputs['Emission'], mix.inputs[2])
    nt.links.new(mix.outputs['Shader'], out.inputs['Surface'])
    return m


def _wavelength_to_rgb(nm):
    """可见光感知色 / 红外伪彩（线性发射色）。完整配色表见 optics_kb/core/utils.py。"""
    LASER_LINES = {405:(0.30,0.0,1.0), 445:(0.10,0.02,1.0), 488:(0.0,0.55,1.0),
                   515:(0.10,1.0,0.02), 532:(0.033,1.0,0.0), 561:(0.45,1.0,0.0),
                   594:(1.0,0.45,0.0), 633:(1.0,0.05,0.02), 660:(1.0,0.02,0.005),
                   780:(1.0,0.012,0.005), 980:(1.0,0.012,0.005), 1064:(1.0,0.012,0.005),
                   1550:(1.0,0.012,0.005)}
    for k, v in LASER_LINES.items():
        if abs(nm - k) <= 3: return v
    if nm >= 700: return (1.0, 0.012, 0.005)   # 红外伪彩红
    if nm < 380: return (0.30, 0.0, 1.0)        # 紫外伪彩紫
    # Dan Bruton 可见光谱近似（sRGB）→ 转线性
    if 380 <= nm < 440: r,g,b = -(nm-440)/(440-380), 0.0, 1.0
    elif 440 <= nm < 490: r,g,b = 0.0, (nm-440)/(490-440), 1.0
    elif 490 <= nm < 510: r,g,b = 0.0, 1.0, -(nm-510)/(510-490)
    elif 510 <= nm < 580: r,g,b = (nm-510)/(580-510), 1.0, 0.0
    elif 580 <= nm < 645: r,g,b = 1.0, -(nm-645)/(645-580), 0.0
    else: r,g,b = 1.0, 0.0, 0.0
    return tuple((v/12.92 if v <= 0.04045 else ((v+0.055)/1.055)**2.4) for v in (r,g,b))

def focused_beam(p_waist1, p_waist2, w1, w2, wavelength_nm, name="beam"):
    """在两点束腰之间画发光锥（表达聚焦/发散）。
    w1,w2 为两处 1/e² 束腰半径(mm)；wavelength_nm 决定颜色。"""
    lin = _wavelength_to_rgb(wavelength_nm)   # 见下方辅助函数（或调用 optics_kb.core.utils.wavelength_to_hex）
    p1, p2 = Vector(p_waist1), Vector(p_waist2)
    d = p2 - p1; L = d.length; mid = (p1 + p2) / 2
    core_m = make_gaussian_beam_material(f"{name}_core", lin, strength=1.5, k=4.0)
    # 核心锥
    bpy.ops.mesh.primitive_cone_add(radius1=w1, radius2=w2, depth=L, location=mid)
    core = bpy.context.active_object; core.name = name
    core.rotation_euler = d.to_track_quat('Z', 'Y').to_euler()
    core.data.materials.append(core_m)
    # 光晕外壳（更粗、更淡）
    halo_m = make_gaussian_beam_material(f"{name}_halo", tuple(min(1, c*1.6+0.05) for c in lin), strength=0.8, k=2.2)
    bpy.ops.mesh.primitive_cone_add(radius1=w1*2.4, radius2=max(w2*2.4, 0.004), depth=L, location=mid)
    halo = bpy.context.active_object; halo.name = name + "_halo"
    halo.rotation_euler = core.rotation_euler
    halo.data.materials.append(halo_m)
    return core
```

> 束腰物理：高斯光束 `w(z) = w0·sqrt(1 + (z/zR)²)`，瑞利长度 `zR = π·w0²/λ`。若下游 Agent 需要真实束腰渐变，用该式沿光束轴向设置多个锥段（`radius1/radius2` 逐段逼近 `w(z)`）。

---

## 6. 三档风格预设速查

| 档 | 引擎/采样 | View Transform | 世界/背板 | 灯光 | 相机 |
|---|---|---|---|---|---|
| S1 平面示意 | EEVEE, TAA 64–128, 折射开（经验值） | `Standard`, look None | 淡薰衣草 `(0.80,0.78,0.93)` + 白背板（白底占比参考语料 n=64，中位数 56.1% / IQR 27.2%） | 2–3 大 AREA 低对比 | 近正前，58–66 mm |
| S2 亮铬插画 | EEVEE, TAA 64–128, 折射开（经验值） | `Standard`, exposure −0.5 | 浅灰薰衣草 `(0.80,0.79,0.90)` + 白场 `(0.95)` + 中灰地 `(0.42)` | Key/Fill/Rim 三点柔光 | 正面或浅 3/4，58–70 mm |
| S3 真实 3/4 | Cycles GPU(OPTIX) 256–512, 降噪（经验值） | `AgX — Medium High Contrast` | 薰衣草垂直渐变 + 哑光地面（阴影/渐变参考语料 n=64，中位数 22.1% / IQR 20.4%） | 四点柔光（按尺度标定） | 70 mm，3/4，下俯 12–18°，浅景深 f/5.6–f/8 |

**跨档铁律**：
1. 光束半透明发光，厚度 ≈ 通光孔径 10–20%（**经验值**）；不可见波段伪彩并图注。
2. 不用合成器 Glare。
3. 标签深色、面向相机、低/无自发光；字高/图宽比保持在 0.78%–1.09%（语料 n=64，中位数 0.90% / IQR 0.31%），归一化线宽 0.0016–0.0031（语料 n=64，中位数 0.00313 / IQR 0.00157）。
4. 先低采样预览，定稿再提采样/分辨率，最终渲染用 headless（`blender -b -P render.py`）。

---

## 7. 一键场景初始化（下游 Agent 起手式）

```python
import bpy

def minimal_scene():
    scn = bpy.context.scene
    scn.render.engine = 'BLENDER_EEVEE'
    try:
        scn.eevee.use_raytracing = True          # 玻璃/镀铬反射
        scn.eevee.taa_render_samples = 128
    except Exception:
        pass
    scn.view_settings.view_transform = 'Standard'  # 保住饱和波长色
    scn.view_settings.look = 'None'
    scn.render.resolution_x, scn.render.resolution_y = 1920, 1200
    # 清理默认立方体/灯光/相机
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
```
