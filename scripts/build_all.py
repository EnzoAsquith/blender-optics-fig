# -*- coding: utf-8 -*-
"""
build_all.py — 一键生成 27 个元件的“接触表”（A2 验收用）。

  blender -b -P build_all.py -- [--res 1600 1200] [--out out/]

产出
  out/contact_sheet_top.png   9×3 正交俯视（元件放平，便于正对观察）
  out/contact_sheet_iso.png   9×3 45° 轴测（元件保持 spec 的“光轴沿 +X”姿态）
  out/contact_sheet.json      每个元件的对象数 / 材质 / 包围盒 / 建模耗时

不要用 read_factory_settings（会掐断 MCP socket，见知识库“已知坑”#1）。
灯光按 1 BU = 1 mm 标定，但面积光功率过大会在白底上过曝 —— 这里用
“白色世界 + 太阳光”定基调。
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import bpy
from mathutils import Vector

from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from optics_kb.blender import builders  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RES = (3600, 2400)
OUT = os.path.abspath(os.path.join(os.getcwd(), "out"))
LOD = "schematic"
i = 0
while i < len(ARGS):
    if ARGS[i] == "--res":
        RES = (int(ARGS[i + 1]), int(ARGS[i + 2]))
        i += 3
    elif ARGS[i] in ("--out", "--output-dir"):
        OUT = os.path.abspath(os.path.expandvars(os.path.expanduser(ARGS[i + 1])))
        i += 2
    elif ARGS[i] == "--lod":
        LOD = ARGS[i + 1]
        i += 2
    else:
        i += 1
os.makedirs(OUT, exist_ok=True)


def clear_scene():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)
    for cu in list(bpy.data.curves):
        if cu.users == 0:
            bpy.data.curves.remove(cu)
    for mat in list(bpy.data.materials):
        if mat.users == 0:
            bpy.data.materials.remove(mat)


def setup_world(strength=0.85):
    w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg_node = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg_node.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    bg_node.inputs[1].default_value = 1.0


def add_lights(span=1000.0):
    sd = bpy.data.lights.new("Sun", "SUN")
    sd.energy = 1.4
    sd.angle = math.radians(25)          # 柔和阴影
    sun = bpy.data.objects.new("Sun", sd)
    sun.rotation_euler = (math.radians(38), 0, math.radians(28))
    bpy.context.scene.collection.objects.link(sun)
    # 1 BU = 1 mm：面积光功率按 (span/400)² 标定（见 style_guide §2）
    k = (span / 400.0) ** 2
    for nm, loc, en in (("Key", (-0.6, -0.8, 0.9), 3.0e4),
                        ("Fill", (0.8, -0.6, 0.3), 1.2e4)):
        ld = bpy.data.lights.new(nm, "AREA")
        ld.energy = en * k
        ld.size = span * 0.8
        lo = bpy.data.objects.new(nm, ld)
        lo.location = (loc[0] * span, loc[1] * span, loc[2] * span)
        d = Vector((0, 0, 0)) - Vector(lo.location)
        lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.collection.objects.link(lo)


def add_scale_bar(span):
    """20 mm 比例尺，放在左下角一行之外。"""
    me = bpy.data.meshes.new("scalebar")
    x0, y0 = -span * 0.52, -span * 0.46
    me.from_pydata([(x0, y0, 0.2), (x0 + 20, y0, 0.2),
                    (x0 + 20, y0 + 1.6, 0.2), (x0, y0 + 1.6, 0.2)],
                   [], [(0, 1, 2, 3)])
    me.update()
    mat = builders.new_material("scalebar_mat", (0.05, 0.05, 0.06, 1.0),
                                roughness=0.9)
    ob = bpy.data.objects.new("scalebar", me)
    ob.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(ob)
    label("20 mm", (x0 + 26, y0 + 0.8, 0.5), 11.0)


def label(text, loc, size):
    cu = bpy.data.curves.new(type="FONT", name=f"lbl_{text}")
    cu.body = text
    cu.size = size
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    ob = bpy.data.objects.new(f"lbl_{text}", cu)
    ob.location = loc
    m = bpy.data.materials.new(f"mat_lbl_{text}")
    m.use_nodes = True
    b = builders._bsdf(m)
    b.inputs["Base Color"].default_value = (0.02, 0.02, 0.02, 1)
    b.inputs["Roughness"].default_value = 0.9
    cu.materials.append(m)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def camera(name, loc, look_at, ortho_scale):
    cd = bpy.data.cameras.new(name)
    cd.type = "ORTHO"
    cd.ortho_scale = ortho_scale
    cd.clip_start = 10.0
    cd.clip_end = 30000.0
    ob = bpy.data.objects.new(name, cd)
    ob.location = loc
    d = Vector(look_at) - Vector(loc)
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(ob)
    return ob


COLS, ROWS, SP = 9, 3, 132.0


def _eval_tris(objs) -> int:
    dg = bpy.context.evaluated_depsgraph_get()
    total = 0
    for ob in objs:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        total += sum(max(0, len(p.vertices) - 2) for p in me.polygons)
        eo.to_mesh_clear()
    return total


def build_grid(flat, lod="schematic"):
    """flat=True: 元件绕 Y 转 90° 放平，供俯视正对观察。"""
    report = []
    for k, cid in enumerate(sorted(builders.BUILDERS)):
        c, r = k % COLS, k // COLS
        x = (c - (COLS - 1) / 2.0) * SP
        y = ((ROWS - 1) / 2.0 - r) * SP
        params = {"rotation_deg": [0.0, 90.0, 0.0]} if flat else None
        t1 = time.perf_counter()
        objs = builders.build(cid, params, anchor=(x, y, 0), lod=lod)
        ms = (time.perf_counter() - t1) * 1000.0
        bpy.context.view_layer.update()      # 刷新 matrix_world，否则包围盒读到旧值
        tris = _eval_tris(objs)
        lo = Vector((1e9, 1e9, 1e9))
        hi = Vector((-1e9, -1e9, -1e9))
        for ob in objs:
            for corner in ob.bound_box:
                w = ob.matrix_world @ Vector(corner)
                lo = Vector((min(lo[j], w[j]) for j in range(3)))
                hi = Vector((max(hi[j], w[j]) for j in range(3)))
        mats = {m.name for ob in objs for m in ob.data.materials if m}
        label(cid, (x, y - SP * 0.44, 0.5), 10.0)
        report.append({
            "id": cid, "lod": lod, "objects": len(objs), "triangles": tris,
            "materials": sorted(mats),
            "bbox_size": [round(hi[j] - lo[j], 2) for j in range(3)],
            "bbox_center": [round((hi[j] + lo[j]) / 2, 2) for j in range(3)],
            "build_ms": round(ms, 2),
        })
    return report


def render(stem, flat, cam_loc, ortho, lod="schematic"):
    clear_scene()
    setup_world(0.55)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = RES
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.view_settings.view_transform = 'Standard'   # 默认 AgX 会把白底压成灰、颜色发闷
    try:
        sc.eevee.taa_render_samples = 32
    except Exception:                     # noqa: BLE001
        pass
    add_lights(COLS * SP)
    add_scale_bar(COLS * SP)
    rep = build_grid(flat, lod=lod)
    cam = camera(f"Cam_{stem}", cam_loc, (0, 0, 0), ortho)
    sc.camera = cam
    sc.render.filepath = os.path.join(OUT, f"contact_sheet_{stem}.png")
    bpy.ops.render.render(write_still=True)
    print(f"rendered {sc.render.filepath}")
    return rep


def main():
    t0 = time.time()
    span = COLS * SP
    if LOD == "both":
        rep_sch = render("schematic", False,
                         (span * 0.55, -span * 0.70, span * 0.60), span * 0.98, lod="schematic")
        rep_hero = render("hero", False,
                          (span * 0.55, -span * 0.70, span * 0.60), span * 0.98, lod="hero")
        with open(os.path.join(OUT, "contact_sheet_lod.json"), "w",
                  encoding="utf-8", newline="\n") as f:
            json.dump({"schematic": rep_sch, "hero": rep_hero,
                       "grid": [COLS, ROWS], "spacing_mm": SP,
                       "resolution": list(RES),
                       "total_s": round(time.time() - t0, 1)},
                      f, ensure_ascii=False, indent=2)
        print(f"done LOD both in {time.time() - t0:.1f}s")
        return

    rep_iso = render("iso", False,
                     (span * 0.55, -span * 0.70, span * 0.60), span * 0.98, lod=LOD)
    rep_top = render("top", True, (0, 0, span * 1.3), span * 1.04, lod=LOD)
    with open(os.path.join(OUT, "contact_sheet.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump({"lod": LOD, "iso": rep_iso, "top": rep_top,
                   "grid": [COLS, ROWS], "spacing_mm": SP,
                   "resolution": list(RES),
                   "total_s": round(time.time() - t0, 1)},
                  f, ensure_ascii=False, indent=2)
    print(f"done in {time.time() - t0:.1f}s")


main()
