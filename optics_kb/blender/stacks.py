# -*- coding: utf-8 -*-
"""
stacks.py — 器件叠层图语法（A6）。

把“衬底 / 金属 / 有源层 / 光子晶体（PhC）”等多层薄膜器件做成声明式模板：
  * build_stack(layers, exploded=0.0, to_scale=False, footprint=(8.0, 8.0), ...)
    层表 → Blender 3D 叠层网格，支持 display_thickness 与 real_thickness_nm 分离。
  * cross_section(layers, out_path=None, ...)
    正交侧视截面渲染（Blender 内直接设正交侧视相机渲染；Blender 外回退 matplotlib 矢量截面）。
  * generate_caption(layers, to_scale=False, lang="en")
    自动图注生成器：列出每层材料与真实厚度（nm / µm / mm），非等比时末尾加 "not to scale"。
  * fig1_layers()
    读取 components_spec.json 中 multilayer_sample 的 3 层表 + 10 对 SiO2/Ta2O5 PhC。

约定
  * 单位：1 BU = 1 mm，底面中心在 anchor（默认 (0, 0, 0)），自下而上沿 +Z 堆叠。
  * 在 Blender 外也可 import（bpy 缺失时置 None），方便生成图注与单测。
"""
from __future__ import annotations

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import bpy
    from mathutils import Vector
except Exception:                     # noqa: BLE001
    bpy = None
    Vector = None


from optics_kb.core import materials as _mats
from optics_kb.core.utils import hex_to_linear as _hex_lin, srgb_to_linear as _srgb_to_linear
from optics_kb.paths import COMPONENTS_SPEC

# 从单一数据源 references/materials_spec.json 派生叠层材质样式表（含 phc_ta2o5 / phc_sio2 等兼容别名）
LAYER_STYLES: dict[str, dict] = _mats.all_stack_styles()


def format_thickness(nm: float) -> str:
    """将真实厚度（nm）格式化为易读单位（nm / µm / mm）。"""
    if nm >= 1_000_000:
        v = nm / 1_000_000.0
        return f"{v:g} mm"
    if nm >= 1_000:
        v = nm / 1_000.0
        return f"{v:g} µm"
    return f"{nm:g} nm"


def expand_layers(layers: list[dict]) -> list[dict]:
    """
    展开含 repeat/sublayers 的周期层定义（例如 10 对 PhC）。
    若元素含 'repeat' 与 'sublayers'，则展开为 repeat × len(sublayers) 层，
    并保留 group 标记以便图注聚合显示。
    """
    out = []
    for idx, item in enumerate(layers):
        if "sublayers" in item and int(item.get("repeat", 1)) > 0:
            rep = int(item["repeat"])
            grp = item.get("name") or f"Periodic_{idx}"
            for r in range(rep):
                for s_idx, sub in enumerate(item["sublayers"]):
                    d = dict(sub)
                    d.setdefault("name", f"{grp}_{r:02d}_{s_idx}")
                    d["_group"] = grp
                    d["_repeat"] = rep
                    out.append(d)
        else:
            d = dict(item)
            d.setdefault("name", d.get("role") or d.get("material") or f"Layer_{idx}")
            out.append(d)
    return out


def fig1_layers(spec_path: str | None = None) -> list[dict]:
    """
    从 components_spec.json 读取 multilayer_sample 的 3 层表，
    并叠加 10 对 SiO2/Ta2O5 1D PhC，用于复刻 Fig.1 器件几何（8×8×5.5 mm）。
    """
    path = spec_path or COMPONENTS_SPEC
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    ms = next(c for c in spec["components"] if c["id"] == "multilayer_sample")
    base = [dict(l) for l in ms["layers"]]
    # 标注友好名称
    names = ["Fused silica substrate", "Au back mirror", "LiNbO3 active film"]
    for i, b in enumerate(base):
        if i < len(names):
            b.setdefault("label", names[i])
    phc = {
        "name": "SiO2/Ta2O5 1D PhC",
        "role": "front Bragg mirror",
        "repeat": 10,
        "sublayers": [
            {"material": "dielectric_ta2o5", "label": "Ta2O5", "real_thickness_nm": 95, "display_thickness": 0.11},
            {"material": "glass_SiO2",       "label": "SiO2",  "real_thickness_nm": 135, "display_thickness": 0.11},
        ],
    }
    return base + [phc]


def generate_caption(layers: list[dict], to_scale: bool = False, lang: str = "en") -> str:
    """
    自动图注生成器：列出每层材料与真实厚度（nm/µm），
    若 to_scale=False（默认），末尾附加 'not to scale'。
    """
    parts = []
    for item in layers:
        if "sublayers" in item and int(item.get("repeat", 1)) > 0:
            rep = int(item["repeat"])
            sub_desc = "/".join(
                f"{s.get('label') or LAYER_STYLES.get(s.get('material', ''), {}).get('label', s.get('material', ''))}"
                f" ({format_thickness(float(s['real_thickness_nm']))})"
                for s in item["sublayers"]
            )
            tot_nm = rep * sum(float(s["real_thickness_nm"]) for s in item["sublayers"])
            grp_name = item.get("name", "1D PhC")
            parts.append(f"{grp_name} [{rep} pairs: {sub_desc}, total {format_thickness(tot_nm)}]")
        else:
            mat = item.get("material", "")
            lbl = item.get("label") or LAYER_STYLES.get(mat, {}).get("label") or mat
            role = item.get("role")
            t_str = format_thickness(float(item["real_thickness_nm"]))
            if role and role.lower() not in lbl.lower():
                parts.append(f"{lbl} ({role}, {t_str})")
            else:
                parts.append(f"{lbl} ({t_str})")

    if lang == "zh":
        body = "器件叠层结构（自下而上）：" + " / ".join(parts) + "。"
        if not to_scale:
            body += "注：各层厚度非等比例绘制（not to scale）。"
        return body

    body = "Schematic of the multilayer device stack (bottom to top): " + "; ".join(parts) + "."
    if not to_scale:
        body += " Layer thicknesses are not to scale."
    return body


# ============================================================ Blender 3D 构建
def _get_or_make_mat(mat_key: str, hex_override: str | None = None):
    if _mats.has_material(mat_key):
        canonical = _mats.resolve_name(mat_key)
        style = _mats.to_stack_style(canonical)
    else:
        canonical = mat_key
        style = _mats.to_stack_style("sample_material")
    mname = f"StackMat_{canonical}" + (f"_{hex_override.lstrip('#')}" if hex_override else "")
    existing = bpy.data.materials.get(mname)
    if existing is not None:
        return existing
    m = bpy.data.materials.new(mname)
    m.use_nodes = True
    nt = m.node_tree
    b = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    col = _hex_lin(hex_override) if hex_override else tuple(style["base_color"])
    b.inputs["Base Color"].default_value = (*col, 1.0)
    b.inputs["Metallic"].default_value = float(style.get("metal", 0.0))
    b.inputs["Roughness"].default_value = float(style.get("rough", 0.35))
    if "IOR" in b.inputs:
        b.inputs["IOR"].default_value = float(style.get("visual_ior", style.get("ior", 1.5)))
    if "Transmission Weight" in b.inputs:
        b.inputs["Transmission Weight"].default_value = float(style.get("trans", 0.0))
    if "Coat Weight" in b.inputs and float(style.get("coat_weight", 0.0)) > 0.0:
        b.inputs["Coat Weight"].default_value = float(style["coat_weight"])
    alpha = float(style.get("alpha", 1.0))
    b.inputs["Alpha"].default_value = alpha
    if alpha < 1.0 and hasattr(m, "surface_render_method"):
        m.surface_render_method = "DITHERED"
    if style.get("transparent_shadow", False):
        out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if out is None:
            out = nt.nodes.new("ShaderNodeOutputMaterial")
        lp = nt.nodes.new("ShaderNodeLightPath")
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        for lk in list(out.inputs["Surface"].links):
            nt.links.remove(lk)
        nt.links.new(lp.outputs["Is Shadow Ray"], mix.inputs["Fac"])
        nt.links.new(b.outputs["BSDF"], mix.inputs[1])
        nt.links.new(tr.outputs["BSDF"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return m


def _make_box(name: str, cx: float, cy: float, z0: float, z1: float,
              lx: float, ly: float, mat, col):
    hx, hy = lx / 2.0, ly / 2.0
    verts = [
        (cx - hx, cy - hy, z0), (cx + hx, cy - hy, z0),
        (cx + hx, cy + hy, z0), (cx - hx, cy + hy, z0),
        (cx - hx, cy - hy, z1), (cx + hx, cy - hy, z1),
        (cx + hx, cy + hy, z1), (cx - hx, cy + hy, z1),
    ]
    faces = [
        (0, 3, 2, 1), (4, 5, 6, 7),
        (0, 1, 5, 4), (1, 2, 6, 5),
        (2, 3, 7, 6), (3, 0, 4, 7),
    ]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate(verbose=False)
    me.update()
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    return ob


def build_stack(
    layers: list[dict],
    exploded: float = 0.0,
    to_scale: bool = False,
    footprint: tuple[float, float] = (8.0, 8.0),
    anchor: tuple[float, float, float] = (0.0, 0.0, 0.0),
    name_prefix: str = "Stack",
    collection=None,
) -> dict:
    """
    在 Blender 中自下而上构建多层器件 3D 叠层。
    参数:
      layers     : 层表（支持 repeat/sublayers）
      exploded   : 爆炸图间隙比例（相对于总实体厚度；0.0 表示紧密贴合）
      to_scale   : True 时按 real_thickness_nm * 1e-6 (mm) 建模；False 时按 display_thickness (mm)
      footprint  : (lx, ly) mm，默认 (8.0, 8.0) 与 Fig.1 一致
      anchor     : 底面中心坐标 (x, y, z)
    返回:
      {"objects": [...], "layer_bounds": [...], "total_size": [lx, ly, lz],
       "anchors_3d": {name: [x,y,z]}, "to_scale": bool, "exploded": float}
    """
    if bpy is None:
        raise RuntimeError("build_stack() requires Blender (bpy)")

    flat = expand_layers(layers)
    col = collection or bpy.context.scene.collection
    lx, ly = float(footprint[0]), float(footprint[1])
    ax, ay, az = float(anchor[0]), float(anchor[1]), float(anchor[2])

    thicknesses = []
    for lyr in flat:
        if to_scale:
            th = max(float(lyr["real_thickness_nm"]) * 1e-6, 1e-5)
        else:
            th = float(lyr.get("display_thickness", max(float(lyr["real_thickness_nm"]) * 1e-6, 0.1)))
        thicknesses.append(th)

    solid_total = sum(thicknesses)
    gap = float(exploded) * solid_total if exploded > 0 else 0.0

    z_cur = az
    objs = []
    bounds = []
    anchors_3d = {}
    group_z: dict[str, list[float]] = {}

    for idx, (lyr, th) in enumerate(zip(flat, thicknesses)):
        z0 = z_cur
        z1 = z_cur + th
        mat = _get_or_make_mat(lyr.get("material", "generic"), lyr.get("hex"))
        nm = f"{name_prefix}_{idx:02d}_{lyr.get('name', 'layer')}"
        ob = _make_box(nm, ax, ay, z0, z1, lx, ly, mat, col)
        objs.append(ob)
        bounds.append({
            "name": lyr.get("name"),
            "material": lyr.get("material"),
            "z0": round(z0, 4),
            "z1": round(z1, 4),
            "thickness_mm": round(th, 4),
            "real_thickness_nm": float(lyr["real_thickness_nm"]),
        })
        # 右侧轮廓棱锚点（与 Fig.1 约定一致：x = +lx/2, y = +ly/2）
        z_mid = 0.5 * (z0 + z1)
        anchors_3d[lyr.get("name", f"layer_{idx}")] = [ax + lx / 2.0, ay + ly / 2.0, z_mid]
        if "_group" in lyr:
            g = lyr["_group"]
            group_z.setdefault(g, [z0, z1])
            group_z[g][0] = min(group_z[g][0], z0)
            group_z[g][1] = max(group_z[g][1], z1)
        z_cur = z1 + (gap if idx < len(flat) - 1 else 0.0)

    for g, (gz0, gz1) in group_z.items():
        anchors_3d[g] = [ax + lx / 2.0, ay + ly / 2.0, 0.5 * (gz0 + gz1)]

    bpy.context.view_layer.update()
    total_h = z_cur - az
    return {
        "objects": objs,
        "layer_bounds": bounds,
        "total_size": [round(lx, 4), round(ly, 4), round(total_h, 4)],
        "anchors_3d": anchors_3d,
        "to_scale": to_scale,
        "exploded": exploded,
    }


def _setup_studio_for_stack(span: float, target: tuple[float, float, float]):
    scn = bpy.context.scene
    scn.unit_settings.scale_length = 0.001
    scn.render.engine = "BLENDER_EEVEE"
    scn.view_settings.view_transform = "Standard"
    scn.render.film_transparent = False
    w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scn.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 0.9
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # 三点柔光（按 span/400 平方缩放，兼容 1 BU = 1 mm）
    k = max((span / 400.0) ** 2, 1e-4)
    cx, cy, cz = target
    for nm, (loc, en, sz) in {
        "Stack_Key":  ((-1.5, -2.5, 2.2), 7.0e5 * k, 2.5 * span),
        "Stack_Fill": (( 2.0, -2.0, 0.8), 3.1e5 * k, 3.0 * span),
        "Stack_Rim":  (( 0.0,  2.5, 2.0), 4.3e5 * k, 2.5 * span),
    }.items():
        p = (cx + loc[0] * span, cy + loc[1] * span, cz + loc[2] * span)
        ld = bpy.data.lights.new(nm, type="AREA")
        ld.energy = en
        ld.size = sz
        lo = bpy.data.objects.new(nm, ld)
        lo.location = p
        lo.rotation_euler = (Vector(target) - Vector(p)).to_track_quat("-Z", "Y").to_euler()
        scn.collection.objects.link(lo)


def render_stack_view(
    info: dict,
    out_path: str,
    mode: str = "iso",
    resolution: tuple[int, int] = (800, 600),
) -> str:
    """
    渲染已构建的叠层：
      mode='iso'           : 36° 方位 / 18° 仰角长焦视图（对应 Fig.1）
      mode='cross_section' : 正交侧视截面（从 -Y 看向 +Y）
    """
    if bpy is None:
        raise RuntimeError("render_stack_view() requires Blender (bpy)")

    lx, ly, lz = info["total_size"]
    span = max(lx, ly, lz, 1.0)
    target = (0.0, 0.0, lz * 0.5)
    _setup_studio_for_stack(span, target)

    scn = bpy.context.scene
    cd = bpy.data.cameras.new(f"StackCam_{mode}")
    cd.clip_start = 0.1
    cd.clip_end = max(10000.0, span * 50.0)
    cam = bpy.data.objects.new(f"StackCam_{mode}", cd)
    scn.collection.objects.link(cam)
    scn.camera = cam

    C = Vector(target)
    if mode == "cross_section":
        cd.type = "ORTHO"
        cd.ortho_scale = max(lx, lz) * 1.45
        cam.location = C + Vector((0.0, -span * 4.0, 0.0))
    else:
        cd.type = "PERSP"
        cd.lens = 85.0
        az, el = math.radians(36.0), math.radians(18.0)
        r = span * 4.5
        cam.location = C + Vector((r * math.sin(az), -r * math.cos(az), r * math.sin(el)))

    cam.rotation_euler = (C - cam.location).to_track_quat("-Z", "Y").to_euler()
    scn.render.resolution_x, scn.render.resolution_y = resolution
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    abs_out = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(abs_out), exist_ok=True)
    scn.render.filepath = abs_out
    bpy.ops.render.render(write_still=True)
    return abs_out


def cross_section(
    layers: list[dict],
    out_path: str | None = None,
    exploded: float = 0.0,
    to_scale: bool = False,
    footprint: tuple[float, float] = (8.0, 8.0),
    resolution: tuple[int, int] = (800, 600),
) -> dict:
    """
    正交侧视截面接口（PROMPT_ROADMAP §A6）：
    在 Blender 中清场并构建叠层 + 正交侧视渲染；
    在无 Blender 环境下回退到 matplotlib 2D 矢量截面图。
    """
    if bpy is not None:
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        info = build_stack(layers, exploded=exploded, to_scale=to_scale, footprint=footprint)
        if out_path:
            render_stack_view(info, out_path, mode="cross_section", resolution=resolution)
        return info

    # 无 Blender 回退：matplotlib 2D 正交截面
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    flat = expand_layers(layers)
    lx = float(footprint[0])
    thicknesses = [
        (max(float(l["real_thickness_nm"]) * 1e-6, 1e-5) if to_scale else float(l.get("display_thickness", 0.2)))
        for l in flat
    ]
    solid_total = sum(thicknesses)
    gap = float(exploded) * solid_total if exploded > 0 else 0.0

    fig, ax = plt.subplots(figsize=(resolution[0] / 150.0, resolution[1] / 150.0), dpi=150)
    z = 0.0
    for idx, (lyr, th) in enumerate(zip(flat, thicknesses)):
        st = LAYER_STYLES.get(lyr.get("material", ""), {"hex": "#B0B8C2"})
        ax.add_patch(Rectangle((-lx / 2.0, z), lx, th, facecolor=lyr.get("hex", st["hex"]),
                               edgecolor="#1D2024", linewidth=0.6))
        z += th + (gap if idx < len(flat) - 1 else 0.0)
    ax.set_xlim(-lx * 0.7, lx * 0.7)
    ax.set_ylim(-z * 0.1, z * 1.1)
    ax.set_aspect("equal")
    ax.axis("off")
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return {"total_size": [lx, float(footprint[1]), round(z, 4)], "to_scale": to_scale, "exploded": exploded}
