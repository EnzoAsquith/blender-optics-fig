# -*- coding: utf-8 -*-
"""
build_all.py — 一键生成光学元件库“接触表”总览矩阵、双 LOD 对比图与孤立缩略图（含 ID / 端口箭头 / 包围盒）。

  # 1) 全库 32 元件 8×4 双 LOD 接触表（可加 --show-ports --show-bbox --update-showcase）
  blender -b --python-exit-code 1 -P scripts/build_all.py -- --lod both --res 3200 2000 --out out/ --update-showcase

  # 2) 一键批量渲染新增元件的孤立缩略图（自动标出 ID、3D 端口箭头、3D 包围盒与实测尺寸）
  blender -b --python-exit-code 1 -P scripts/build_all.py -- --new-only --thumbnails --show-ports --show-bbox --lod hero --out out/

  # 3) 指定元件子集双 LOD 对比验证图
  blender -b --python-exit-code 1 -P scripts/build_all.py -- --only optical_isolator,fiber_collimator --compare-lod --show-ports --show-bbox --out out/

不要用 read_factory_settings（会掐断 MCP socket，见知识库“已知坑”#1）。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time

import bpy
from mathutils import Vector

from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from optics_kb.blender import builders              # noqa: E402
from optics_kb.core import component_geometry as cg  # noqa: E402
from optics_kb.core.component_geometry import BASELINE_V12_COMPONENTS  # noqa: E402
from optics_kb.core.utils import clear_blender_scene as clear_scene, eval_blender_tris as _eval_tris  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RES = (3200, 2000)
THUMB_RES = (900, 700)
OUT = os.path.abspath(os.path.join(os.getcwd(), "out"))
LOD = "schematic"
ONLY_IDS: list[str] = []
NEW_ONLY = False
SHOW_PORTS = False
SHOW_BBOX = False
COMPARE_LOD = False
THUMBNAILS = False
UPDATE_SHOWCASE = False
STEM = "wave1_verification_sheet"
i = 0
while i < len(ARGS):
    if ARGS[i] == "--res":
        RES = (int(ARGS[i + 1]), int(ARGS[i + 2]))
        i += 3
    elif ARGS[i] == "--thumb-res":
        THUMB_RES = (int(ARGS[i + 1]), int(ARGS[i + 2]))
        i += 3
    elif ARGS[i] in ("--out", "--output-dir"):
        OUT = os.path.abspath(os.path.expandvars(os.path.expanduser(ARGS[i + 1])))
        i += 2
    elif ARGS[i] == "--lod":
        LOD = ARGS[i + 1]
        i += 2
    elif ARGS[i] == "--only":
        ONLY_IDS = [x.strip() for x in ARGS[i + 1].split(",") if x.strip()]
        i += 2
    elif ARGS[i] == "--new-only":
        NEW_ONLY = True
        i += 1
    elif ARGS[i] == "--show-ports":
        SHOW_PORTS = True
        i += 1
    elif ARGS[i] == "--show-bbox":
        SHOW_BBOX = True
        i += 1
    elif ARGS[i] == "--compare-lod":
        COMPARE_LOD = True
        i += 1
    elif ARGS[i] == "--thumbnails":
        THUMBNAILS = True
        i += 1
    elif ARGS[i] == "--update-showcase":
        UPDATE_SHOWCASE = True
        i += 1
    elif ARGS[i] == "--stem":
        STEM = ARGS[i + 1]
        i += 2
    else:
        i += 1
os.makedirs(OUT, exist_ok=True)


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


def add_scale_bar(x0, y0, length=20.0, text_size=11.0):
    """比例尺，放在指定左下角坐标处。"""
    me = bpy.data.meshes.new("scalebar")
    me.from_pydata([(x0, y0, 0.2), (x0 + length, y0, 0.2),
                    (x0 + length, y0 + 2.0, 0.2), (x0, y0 + 2.0, 0.2)],
                   [], [(0, 1, 2, 3)])
    me.update()
    mat = builders.new_material("scalebar_mat", (0.05, 0.05, 0.06, 1.0),
                                roughness=0.9)
    ob = bpy.data.objects.new("scalebar", me)
    ob.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(ob)
    label(f"{int(length)} mm", (x0 + length + 18.0, y0 + 1.0, 0.5), text_size)


def _port_arrow_material(name: str, rgba):
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = rgba
    em.inputs["Strength"].default_value = 1.65
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return m


def add_port_indicators(cid: str, objs, scale: float = 1.0):
    """在元件的世界端口处绘制 3D 方向箭头（in=青绿色入端，out=珊瑚红出端）。"""
    pw = builders.ports_world(objs)
    mat_in = _port_arrow_material("PortArrow_IN", (0.02, 0.48, 0.42, 1.0))
    mat_out = _port_arrow_material("PortArrow_OUT", (0.82, 0.14, 0.08, 1.0))
    mat_other = _port_arrow_material("PortArrow_OTHER", (0.12, 0.35, 0.85, 1.0))
    shaft_len = 11.0 * scale
    shaft_r = 1.05 * scale
    head_len = 5.8 * scale
    head_r = 2.5 * scale
    gap = 2.0 * scale
    for pname, (pos, direction) in pw.items():
        if cg.port_kind(cid, pname) != "propagation":
            continue
        p = Vector(pos)
        d = Vector(direction).normalized()
        if pname == "in":
            tip_c = p - d * (gap + 0.5 * head_len)
            shaft_c = p - d * (gap + head_len + 0.5 * shaft_len)
            mat = mat_in
        elif pname == "out":
            shaft_c = p + d * (gap + 0.5 * shaft_len)
            tip_c = p + d * (gap + shaft_len + 0.5 * head_len)
            mat = mat_out
        else:
            shaft_c = p + d * (gap + 0.5 * shaft_len)
            tip_c = p + d * (gap + shaft_len + 0.5 * head_len)
            mat = mat_other
        qrot = d.to_track_quat("X", "Z").to_euler()
        me_s = builders._mesh(f"m_pa_s_{cid}_{pname}", *builders.g_disc(shaft_r, shaft_len, n=12, axis="x"), smooth=True)
        ob_s = builders._obj(f"pa_s_{cid}_{pname}", me_s, mat)
        ob_s.location = shaft_c
        ob_s.rotation_euler = qrot
        ob_s.visible_shadow = False
        me_h = builders._mesh(f"m_pa_h_{cid}_{pname}", *builders.g_cone(head_r, 0.05, head_len, n=14, axis="x"), smooth=True)
        ob_h = builders._obj(f"pa_h_{cid}_{pname}", me_h, mat)
        ob_h.location = tip_c
        ob_h.rotation_euler = qrot
        ob_h.visible_shadow = False


def add_bbox_wireframe(cid: str, lo: Vector, hi: Vector, thickness: float = 0.45):
    """在元件真实世界包围盒 (lo..hi) 外侧绘制 12 条极细钢蓝色 3D 线框，用于人工快速核查比例与净空。"""
    mat_bb = _port_arrow_material("BBoxWire_Mat", (0.18, 0.42, 0.82, 1.0))
    dx = max(float(hi[0] - lo[0]), 0.1)
    dy = max(float(hi[1] - lo[1]), 0.1)
    dz = max(float(hi[2] - lo[2]), 0.1)
    cx = 0.5 * (float(lo[0]) + float(hi[0]))
    cy = 0.5 * (float(lo[1]) + float(hi[1]))
    cz = 0.5 * (float(lo[2]) + float(hi[2]))
    t = max(0.15, float(thickness))
    edges = []
    # 4 条沿 X 的边
    for y in (lo[1], hi[1]):
        for z in (lo[2], hi[2]):
            edges.append(((dx, t, t), (cx, float(y), float(z))))
    # 4 条沿 Y 的边
    for x in (lo[0], hi[0]):
        for z in (lo[2], hi[2]):
            edges.append(((t, dy, t), (float(x), cy, float(z))))
    # 4 条沿 Z 的边
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            edges.append(((t, t, dz), (float(x), float(y), cz)))
    for idx, (sz, loc) in enumerate(edges):
        me = builders._mesh(f"m_bb_{cid}_{idx}", *builders.g_box(*sz), smooth=False)
        ob = builders._obj(f"bb_{cid}_{idx}", me, mat_bb)
        ob.location = Vector(loc)
        ob.visible_shadow = False


def _world_bbox(objs) -> tuple[Vector, Vector]:
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objs:
        for corner in ob.bound_box:
            w = ob.matrix_world @ Vector(corner)
            lo = Vector((min(lo[j], w[j]) for j in range(3)))
            hi = Vector((max(hi[j], w[j]) for j in range(3)))
    return lo, hi


def label(text, loc, size, align_x="CENTER"):
    cu = bpy.data.curves.new(type="FONT", name=f"lbl_{text}")
    cu.body = text
    cu.size = size
    cu.align_x = align_x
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


ALL_CIDS = sorted(builders.BUILDERS)
if ONLY_IDS:
    SELECTED_CIDS = [c for c in ONLY_IDS if c in builders.BUILDERS]
elif NEW_ONLY:
    SELECTED_CIDS = [c for c in ALL_CIDS if c not in BASELINE_V12_COMPONENTS] or ALL_CIDS
else:
    SELECTED_CIDS = ALL_CIDS
COLS = 8 if len(SELECTED_CIDS) > 8 else max(1, len(SELECTED_CIDS))
ROWS = max(1, math.ceil(len(SELECTED_CIDS) / COLS))
SP = 136.0


def build_grid(flat, lod="schematic", cids=None, show_ports=False):
    """flat=True: 元件绕 Y 转 90° 放平，供俯视正对观察。"""
    cids = cids or SELECTED_CIDS
    cols = 8 if len(cids) > 8 else max(1, len(cids))
    rows = max(1, math.ceil(len(cids) / cols))
    report = []
    for k, cid in enumerate(cids):
        c, r = k % cols, k // cols
        x = (c - (cols - 1) / 2.0) * SP
        y = ((rows - 1) / 2.0 - r) * SP
        params = {"rotation_deg": [0.0, 90.0, 0.0]} if flat else None
        t1 = time.perf_counter()
        objs = builders.build(cid, params, anchor=(x, y, 0), lod=lod)
        ms = (time.perf_counter() - t1) * 1000.0
        bpy.context.view_layer.update()      # 刷新 matrix_world，否则包围盒读到旧值
        tris = _eval_tris(objs)
        lo, hi = _world_bbox(objs)
        mats = {m.name for ob in objs for m in ob.data.materials if m}
        if show_ports:
            add_port_indicators(cid, objs)
        if SHOW_BBOX:
            add_bbox_wireframe(cid, lo, hi, thickness=0.55)
        lbl_txt = cid if len(cid) <= 24 else cid.replace("_bandpass_notch", "\n_bandpass_notch").replace("_achromatic_lens", "\n_achromatic_lens")
        label(lbl_txt, (x, y - SP * 0.44, 0.5), 8.8)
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
    span_x = COLS * SP
    span_y = ROWS * SP
    add_lights(max(span_x, span_y))
    add_scale_bar(-span_x * 0.43, -span_y * 0.56, length=20.0, text_size=10.5)
    rep = build_grid(flat, lod=lod, show_ports=SHOW_PORTS)
    cam = camera(f"Cam_{stem}", cam_loc, (0, 0, 0), ortho)
    sc.camera = cam
    sc.render.filepath = os.path.join(OUT, f"contact_sheet_{stem}.png")
    bpy.ops.render.render(write_still=True)
    print(f"rendered {sc.render.filepath}")
    return rep


def render_compare_lod(cids: list[str], stem: str):
    """渲染子集元件双 LOD (schematic 上行 vs hero 下行) 对比验证图，含 ID 标签、面数与 3D 端口箭头。"""
    clear_scene()
    setup_world(0.55)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = RES
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.view_settings.view_transform = "Standard"
    try:
        sc.eevee.taa_render_samples = 32
    except Exception:  # noqa: BLE001
        pass

    # 若包含 single_mode_fiber_patch，同时展开展示 patch 与 spool 两种模式
    slots: list[tuple[str, dict | None, str]] = []
    for cid in cids:
        if cid == "single_mode_fiber_patch":
            slots.append((cid, {"mode": "patch"}, "single_mode_fiber_patch\n(mode=patch)"))
            slots.append((cid, {"mode": "spool"}, "single_mode_fiber_patch\n(mode=spool)"))
        else:
            tag = " [FWD ONLY]" if cg.is_unidirectional(cid) else ""
            slots.append((cid, None, f"{cid}{tag}"))

    n_cols = len(slots)
    sp_x = 158.0
    sp_y = 148.0
    span_x = n_cols * sp_x
    add_lights(max(span_x, 600.0))

    report = []
    for r_idx, lod in enumerate(("schematic", "hero")):
        y = (0.5 - r_idx) * sp_y
        # 左侧行标题
        x_hdr = -(n_cols / 2.0) * sp_x - 36.0
        label(lod.upper(), (x_hdr, y, 2.0), 14.0, align_x="RIGHT")
        for c_idx, (cid, extra_params, disp_title) in enumerate(slots):
            x = (c_idx - (n_cols - 1) / 2.0) * sp_x
            t1 = time.perf_counter()
            objs = builders.build(cid, params=extra_params, anchor=(x, y, 0.0), lod=lod)
            ms = (time.perf_counter() - t1) * 1000.0
            bpy.context.view_layer.update()
            tris = _eval_tris(objs)
            lo, hi = _world_bbox(objs)
            if SHOW_PORTS:
                add_port_indicators(cid, objs)
            if SHOW_BBOX:
                add_bbox_wireframe(f"{cid}_{r_idx}_{c_idx}", lo, hi, thickness=0.5)
            if r_idx == 0:
                label(disp_title, (x, y + sp_y * 0.44, 2.0), 8.2)
            label(f"{tris:,} tris", (x, y - sp_y * 0.36, 1.0), 8.0)
            report.append({
                "id": cid,
                "mode": (extra_params or {}).get("mode", "default"),
                "lod": lod,
                "triangles": tris,
                "build_ms": round(ms, 2),
                "unidirectional": cg.is_unidirectional(cid),
            })

    # 底部图例与比例尺（留足间距不与 hero 行面数重叠）
    y_leg = -sp_y * 1.18
    add_scale_bar(-span_x * 0.44, y_leg, length=20.0, text_size=9.5)
    label("Port Arrows:  Cyan = IN (+dir)    |    Red = OUT (+dir)    |    Optical Axis = +X",
          (55.0, y_leg + 1.0, 1.0), 9.5)

    # 正面俯仰 3/4 视图（极小偏航，避免横向长排斜切浪费画面）
    ortho = span_x * 1.22
    cam = camera(
        f"Cam_{stem}",
        (span_x * 0.04, -span_x * 0.46, span_x * 0.58),
        (-42.0, -14.0, 0.0),
        ortho,
    )
    sc.camera = cam
    out_png = os.path.join(OUT, f"{stem}.png")
    sc.render.filepath = out_png
    bpy.ops.render.render(write_still=True)
    out_json = os.path.join(OUT, f"{stem}.json")
    with open(out_json, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"cells": report, "resolution": list(RES), "show_ports": SHOW_PORTS},
                  f, ensure_ascii=False, indent=2)
    print(f"rendered {out_png}")
    return report


def render_thumbnails(cids: list[str], lod: str = "hero"):
    """一键批量渲染每个元件的孤立缩略图（含 ID 标签、实测包围盒线框、3D 端口箭头与尺寸/面数标注）。"""
    thumb_dir = os.path.join(OUT, "thumbnails")
    os.makedirs(thumb_dir, exist_ok=True)
    # 若 --lod both，默认取 hero 档渲染缩略图（细节更清晰）
    eff_lod = "hero" if lod == "both" else lod

    # 展开 single_mode_fiber_patch 的 patch/spool 双模式
    jobs: list[tuple[str, dict | None, str]] = []
    for cid in cids:
        if cid == "single_mode_fiber_patch":
            jobs.append((cid, {"mode": "patch"}, f"{cid}_patch"))
            jobs.append((cid, {"mode": "spool"}, f"{cid}_spool"))
        else:
            jobs.append((cid, None, cid))

    manifest = []
    for cid, extra_params, stem in jobs:
        clear_scene()
        setup_world(0.55)
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_EEVEE"
        sc.render.resolution_x, sc.render.resolution_y = THUMB_RES
        sc.render.resolution_percentage = 100
        sc.render.film_transparent = False
        sc.view_settings.view_transform = "Standard"
        try:
            sc.eevee.taa_render_samples = 32
        except Exception:  # noqa: BLE001
            pass

        t1 = time.perf_counter()
        objs = builders.build(cid, params=extra_params, anchor=(0.0, 0.0, 0.0), lod=eff_lod)
        ms = (time.perf_counter() - t1) * 1000.0
        bpy.context.view_layer.update()
        tris = _eval_tris(objs)
        lo, hi = _world_bbox(objs)
        sz = [round(float(hi[j] - lo[j]), 2) for j in range(3)]
        center = Vector(((lo[j] + hi[j]) * 0.5 for j in range(3)))
        span = max(max(sz), 22.0)

        # 按元件跨度自适应灯光、端口箭头、包围盒线宽与文字尺寸
        add_lights(max(span * 3.0, 180.0))
        arrow_scale = max(0.35, min(1.15, span / 55.0))
        if SHOW_PORTS:
            add_port_indicators(cid, objs, scale=arrow_scale)
        if SHOW_BBOX:
            add_bbox_wireframe(cid, lo, hi, thickness=max(0.18, span * 0.006))

        # 顶/底文字标注（面向 3/4 相机略微抬起便于阅读）
        txt_sz = max(2.2, span * 0.072)
        tag = " [FWD ONLY]" if cg.is_unidirectional(cid) else ""
        mode_s = f" ({extra_params['mode']})" if extra_params and "mode" in extra_params else ""
        title_txt = f"{cid}{mode_s}{tag}"
        meta_txt = f"AABB: {sz[0]:.1f} x {sz[1]:.1f} x {sz[2]:.1f} mm  |  {eff_lod}: {tris:,} tris"
        label(title_txt, (center.x, center.y + span * 0.72, center.z + span * 0.10), txt_sz)
        label(meta_txt, (center.x, center.y - span * 0.72, center.z - span * 0.05), txt_sz * 0.78)

        ortho = span * 2.15
        cam = camera(
            f"Cam_thumb_{stem}",
            (center.x + span * 1.15, center.y - span * 2.10, center.z + span * 1.75),
            (center.x, center.y, center.z),
            ortho,
        )
        sc.camera = cam
        out_png = os.path.join(thumb_dir, f"{stem}_{eff_lod}.png")
        sc.render.filepath = out_png
        bpy.ops.render.render(write_still=True)

        pw = builders.ports_world(objs)
        ports_info = {
            pn: {"pos": [round(float(v), 3) for v in ppos],
                 "dir": [round(float(v), 4) for v in pdir],
                 "kind": cg.port_kind(cid, pn)}
            for pn, (ppos, pdir) in pw.items()
        }
        manifest.append({
            "id": cid,
            "mode": (extra_params or {}).get("mode", "default"),
            "lod": eff_lod,
            "image": out_png,
            "triangles": tris,
            "bbox_size_mm": sz,
            "unidirectional": cg.is_unidirectional(cid),
            "ports": ports_info,
            "build_ms": round(ms, 2),
        })
        print(f"rendered thumbnail {out_png}")

    man_path = os.path.join(thumb_dir, "manifest.json")
    with open(man_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({
            "count": len(manifest),
            "lod": eff_lod,
            "resolution": list(THUMB_RES),
            "show_ports": SHOW_PORTS,
            "show_bbox": SHOW_BBOX,
            "items": manifest,
        }, f, ensure_ascii=False, indent=2)
    return manifest


def main():
    t0 = time.time()
    if THUMBNAILS:
        render_thumbnails(SELECTED_CIDS, lod=LOD)
        print(f"done thumbnails ({len(SELECTED_CIDS)} components) in {time.time() - t0:.1f}s")
        return

    if COMPARE_LOD:
        render_compare_lod(SELECTED_CIDS, STEM)
        print(f"done compare-lod in {time.time() - t0:.1f}s")
        return

    span = max(COLS * SP, ROWS * SP * (RES[0] / max(RES[1], 1)))
    if LOD == "both":
        rep_sch = render("schematic", False,
                         (span * 0.26, -span * 0.66, span * 0.70), span * 1.12, lod="schematic")
        rep_hero = render("hero", False,
                          (span * 0.26, -span * 0.66, span * 0.70), span * 1.12, lod="hero")
        with open(os.path.join(OUT, "contact_sheet_lod.json"), "w",
                  encoding="utf-8", newline="\n") as f:
            json.dump({"schematic": rep_sch, "hero": rep_hero,
                       "count": len(SELECTED_CIDS),
                       "grid": [COLS, ROWS], "spacing_mm": SP,
                       "resolution": list(RES),
                       "show_ports": SHOW_PORTS,
                       "show_bbox": SHOW_BBOX,
                       "total_s": round(time.time() - t0, 1)},
                      f, ensure_ascii=False, indent=2)
        if UPDATE_SHOWCASE:
            dst = os.path.join(str(SKILL_ROOT), "docs", "assets", "contact_sheet_showcase.png")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(OUT, "contact_sheet_hero.png"), dst)
            print(f"updated showcase {dst}")
        print(f"done LOD both ({len(SELECTED_CIDS)} components) in {time.time() - t0:.1f}s")
        return

    rep_iso = render("iso", False,
                     (span * 0.26, -span * 0.66, span * 0.70), span * 1.12, lod=LOD)
    rep_top = render("top", True, (0, 0, span * 1.3), span * 1.08, lod=LOD)
    with open(os.path.join(OUT, "contact_sheet.json"), "w",
              encoding="utf-8", newline="\n") as f:
        json.dump({"lod": LOD, "iso": rep_iso, "top": rep_top,
                   "count": len(SELECTED_CIDS),
                   "grid": [COLS, ROWS], "spacing_mm": SP,
                   "resolution": list(RES),
                   "show_ports": SHOW_PORTS,
                   "show_bbox": SHOW_BBOX,
                   "total_s": round(time.time() - t0, 1)},
                  f, ensure_ascii=False, indent=2)
    if UPDATE_SHOWCASE:
        dst = os.path.join(str(SKILL_ROOT), "docs", "assets", "contact_sheet_showcase.png")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(OUT, "contact_sheet_iso.png"), dst)
        print(f"updated showcase {dst}")
    print(f"done ({len(SELECTED_CIDS)} components) in {time.time() - t0:.1f}s")


main()
