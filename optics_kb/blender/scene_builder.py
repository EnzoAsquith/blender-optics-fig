# -*- coding: utf-8 -*-
"""
_common/scene_builder.py — 3D 光学场景统一构建器（A1b，供 figure.py 与 reconstruct/pipeline.py 共享）。

核心职责（在 Blender 进程内调用）：
  1. 按 layout JSON 调用 builders.build(..., lod=lod) 摆放所有光学元件（T @ R 精确变换）；
  2. 自动生成带 25 mm 网格纹理的光学面包板台面（OpticalTable）与自适应高度立柱 + 底盘法兰；
  3. 接入 optics_math.beam_envelope()，按物理束腰/NA 锥角用 bmesh 放样生成“高亮核心 + 柔和光晕”
     双层高斯光束网格（禁投影，支持聚焦收敛/发散与准直段）；
  4. 纯白科研背景 + 按场景跨度 (span/400)^2 缩放的三点 AREA 柔光布光；
  5. 确定性 world_to_camera_view 顶点投影自动框选（Auto-Fit ORTHO 相机），使内容严格贴合
     C2 语料实测中位留白（target_margin ≈ 8%），并导出每个节点的 2D 投影锚点 anchors。
"""
from __future__ import annotations

import math
import os
import sys

from optics_kb.blender import builders
from optics_kb.core import optics_math as om
from optics_kb.core.utils import (
    clear_blender_scene,
    hex_to_linear,
    wavelength_to_hex,
)


def _create_table_material():
    import bpy  # noqa: PLC0415

    mat = bpy.data.materials.new("Optics_BreadboardTable")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Metallic"].default_value = 0.12
    bsdf.inputs["Roughness"].default_value = 0.62

    tc = nt.nodes.new("ShaderNodeTexCoord")
    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.0
    brick.inputs["Color1"].default_value = (*hex_to_linear("#9EA9B8"), 1.0)
    brick.inputs["Color2"].default_value = (*hex_to_linear("#99A4B3"), 1.0)
    brick.inputs["Mortar"].default_value = (*hex_to_linear("#788496"), 1.0)
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Mortar Size"].default_value = 0.04
    brick.inputs["Mortar Smooth"].default_value = 0.1
    brick.inputs["Brick Width"].default_value = 25.0
    brick.inputs["Row Height"].default_value = 25.0

    nt.links.new(tc.outputs["Object"], brick.inputs["Vector"])
    nt.links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _create_post_material():
    import bpy  # noqa: PLC0415

    mat = bpy.data.materials.new("Optics_StainlessPost")
    mat.use_nodes = True
    bsdf = next(nd for nd in mat.node_tree.nodes if nd.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*hex_to_linear("#565D65"), 1.0)
    bsdf.inputs["Metallic"].default_value = 0.80
    bsdf.inputs["Roughness"].default_value = 0.35
    return mat


def _get_beam_materials(hexcol: str, cache: dict):
    """返回 (core_mat, halo_mat)，按颜色复用材质避免冗余数据块。"""
    if hexcol in cache:
        return cache[hexcol]
    import bpy  # noqa: PLC0415

    col = hex_to_linear(hexcol)
    # 1. 高亮核心
    m_core = bpy.data.materials.new(f"BeamCore_{hexcol.lstrip('#')}")
    m_core.use_nodes = True
    nt = m_core.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*col, 1.0)
    em.inputs["Strength"].default_value = 2.2
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])

    # 2. 半透明发光光晕外层（EEVEE / Cycles 通用透明混合）
    m_halo = bpy.data.materials.new(f"BeamHalo_{hexcol.lstrip('#')}")
    m_halo.use_nodes = True
    if hasattr(m_halo, "surface_render_method"):
        m_halo.surface_render_method = "BLENDED"
    nt2 = m_halo.node_tree
    nt2.nodes.clear()
    out2 = nt2.nodes.new("ShaderNodeOutputMaterial")
    mix = nt2.nodes.new("ShaderNodeMixShader")
    trans = nt2.nodes.new("ShaderNodeBsdfTransparent")
    em2 = nt2.nodes.new("ShaderNodeEmission")
    em2.inputs["Color"].default_value = (*col, 1.0)
    em2.inputs["Strength"].default_value = 1.25
    mix.inputs["Fac"].default_value = 0.32
    nt2.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt2.links.new(em2.outputs["Emission"], mix.inputs[2])
    nt2.links.new(mix.outputs["Shader"], out2.inputs["Surface"])

    cache[hexcol] = (m_core, m_halo)
    return m_core, m_halo


def _beam_profile_rings(b: dict, length: float, is_thz: bool) -> list[tuple[float, float]]:
    """计算光束沿轴向 z ∈ [0, length] 的 (z, radius_mm) 包络采样点。

    接入 optics_math.beam_envelope()：
      * 当光束首尾半径不同（聚焦/发散或物镜 NA 锥）时，以较小端为视觉束腰（夹持下限
        0.45 mm 防像素消失），求解等效双曲发散参数并调用 optics_math.beam_envelope()
        生成 17 环平滑高斯包络；
      * 准直段则生成首尾 2 环圆柱。
    """
    r0 = b.get("radius_from_mm")
    r1 = b.get("radius_to_mm")
    r_mid = b.get("radius_mm")

    default_r = 4.2 if is_thz else 1.8
    if r0 is None and r1 is None:
        r = float(r_mid if r_mid is not None else default_r)
        r = max(0.45, min(r, 18.0))
        return [(0.0, r), (length, r)]

    ra = float(r0 if r0 is not None else (r_mid if r_mid is not None else default_r))
    rb = float(r1 if r1 is not None else (r_mid if r_mid is not None else default_r))
    ra_vis = max(0.45, min(ra, 18.0))
    rb_vis = max(0.45, min(rb, 18.0))

    if abs(ra_vis - rb_vis) < 0.08:
        r = 0.5 * (ra_vis + rb_vis)
        return [(0.0, r), (length, r)]

    # 聚焦/发散段：以较细端作为束腰，用 optics_math.beam_envelope 生成精确高斯双曲包络
    w0_vis = min(ra_vis, rb_vis)
    w_far = max(ra_vis, rb_vis)
    z_waist = 0.0 if ra_vis <= rb_vis else length
    # w(L) = w0 * sqrt(1 + (L / zR)^2) = w_far => lam_eff = pi * w0 * sqrt(w_far^2 - w0^2) / L
    lam_eff = math.pi * w0_vis * math.sqrt(max(w_far * w_far - w0_vis * w0_vis, 1e-6)) / max(length, 1e-3)
    return om.beam_envelope(0.0, length, w0_vis, lam_eff, z_waist=z_waist, n=17)


def _create_loft_tube(name: str, rings: list[tuple[float, float]], scale_r: float,
                      n_sides: int, p0, direction, mat):
    """用 bmesh 按 (z, r) 环表放样生成沿 direction 方向的光束网格。"""
    import bmesh  # noqa: PLC0415
    import bpy    # noqa: PLC0415

    bm = bmesh.new()
    prev_ring = None
    for z, r in rings:
        rr = max(0.15, float(r) * scale_r)
        ring = []
        for k in range(n_sides):
            ang = 2.0 * math.pi * k / n_sides
            ring.append(bm.verts.new((rr * math.cos(ang), rr * math.sin(ang), float(z))))
        if prev_ring is not None:
            for k in range(n_sides):
                kn = (k + 1) % n_sides
                bm.faces.new((prev_ring[k], prev_ring[kn], ring[kn], ring[k]))
        prev_ring = ring

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = p0
    obj.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    obj.visible_shadow = False
    obj.data.materials.append(mat)
    return obj


def _create_box_mesh(name: str, sx: float, sy: float, sz: float, location, mat):
    """创建无缩放变换 (scale=1,1,1) 的实尺寸盒体，使 Object 纹理坐标严格对应 mm。"""
    import bmesh  # noqa: PLC0415
    import bpy    # noqa: PLC0415
    from mathutils import Matrix  # noqa: PLC0415

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Diagonal((sx, sy, sz, 1.0)))
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    obj.data.materials.append(mat)
    return obj


def _sample_world_points(objs) -> list:
    """采集场景网格物体的世界坐标采样点（兼顾 schematic 与 hero 精度及速度）。"""
    from mathutils import Vector  # noqa: PLC0415

    pts = []
    for ob in objs:
        if ob.type != "MESH" or ob.data is None:
            continue
        mw = ob.matrix_world
        # 始终加入 8 个局部包围盒角点
        for corner in ob.bound_box:
            pts.append(mw @ Vector(corner))
        verts = ob.data.vertices
        nv = len(verts)
        if nv > 0:
            step = max(1, nv // 48)
            for i in range(0, nv, step):
                pts.append(mw @ verts[i].co)
    return pts


def _autofit_ortho_camera(scn, cam, sample_pts, target_margin: float = 0.08) -> list[float]:
    """基于 world_to_camera_view 顶点投影确定性迭代收敛 ORTHO 相机的 ortho_scale 与 shift。"""
    from bpy_extras.object_utils import world_to_camera_view  # noqa: PLC0415

    if not sample_pts:
        return [0.0, 1.0, 0.0, 1.0]

    w = float(scn.render.resolution_x)
    h = float(scn.render.resolution_y)
    cd = cam.data
    target_span = max(0.2, 1.0 - 2.0 * float(target_margin))

    u_min, u_max, v_min, v_max = 0.0, 1.0, 0.0, 1.0
    for _ in range(4):
        bpy_vl_update()
        us, vs = [], []
        for pt in sample_pts:
            uv = world_to_camera_view(scn, cam, pt)
            us.append(float(uv.x))
            vs.append(float(uv.y))
        u_min, u_max = min(us), max(us)
        v_min, v_max = min(vs), max(vs)
        du = max(u_max - u_min, 1e-4)
        dv = max(v_max - v_min, 1e-4)
        uc = 0.5 * (u_min + u_max)
        vc = 0.5 * (v_min + v_max)

        # 1) 先平移把内容中心移到 (0.5, 0.5)
        if w >= h:
            cd.shift_x += (uc - 0.5)
            cd.shift_y += (vc - 0.5) * (h / w)
        else:
            cd.shift_x += (uc - 0.5) * (w / h)
            cd.shift_y += (vc - 0.5)

        # 2) 再等比缩放 ortho_scale 并同步补偿 shift（因 shift 随 ortho_scale 缩放）
        factor = max(du / target_span, dv / target_span)
        cd.ortho_scale *= factor
        cd.shift_x /= factor
        cd.shift_y /= factor

    bpy_vl_update()
    us = [float(world_to_camera_view(scn, cam, pt).x) for pt in sample_pts]
    vs = [float(world_to_camera_view(scn, cam, pt).y) for pt in sample_pts]
    return [round(min(us), 4), round(max(us), 4), round(min(vs), 4), round(max(vs), 4)]


def bpy_vl_update():
    import bpy  # noqa: PLC0415
    bpy.context.view_layer.update()


def build_scene_from_layout(
    layout: dict,
    *,
    cam_cfg: dict | None = None,
    lod: str = "schematic",
    resolution: tuple[int, int] = (1600, 1067),
    table: bool = True,
    posts: bool = True,
    auto_fit: bool = True,
    target_margin: float = 0.08,
    transparent_bg: bool = False,
) -> dict:
    """将 layout_solver 输出的 3D 布局构建为完整可渲染的 Blender 场景。

    返回 dict:
      {
        "anchors": {nid: [u, v]},
        "span": float,
        "ndc_bounds": [u_min, u_max, v_min, v_max],
        "camera": {"azimuth_deg", "elevation_deg", "ortho_scale", "shift_x", "shift_y"},
        "n_components": int,
        "n_beams": int,
      }
    """
    import bpy  # noqa: PLC0415
    from bpy_extras.object_utils import world_to_camera_view  # noqa: PLC0415
    from mathutils import Matrix, Vector  # noqa: PLC0415

    clear_blender_scene()

    scn = bpy.context.scene
    scn.unit_settings.scale_length = 0.001
    scn.render.engine = "BLENDER_EEVEE"
    scn.view_settings.view_transform = "Standard"
    scn.render.resolution_x = int(resolution[0])
    scn.render.resolution_y = int(resolution[1])
    scn.render.resolution_percentage = 100
    scn.render.film_transparent = bool(transparent_bg)

    node_pos: dict[str, list[float]] = {}
    node_zbot: dict[str, float] = {}
    no_post_nodes: set[str] = set()
    content_objs = []
    xs, ys, zs = [], [], []

    # 1. 实例化所有已放置的光学元件
    for n in layout.get("nodes", []):
        if not n.get("placed"):
            continue
        route = n.get("fiber_route")
        if n["component"] == "single_mode_fiber_patch" and route and route.get("curved"):
            fparams = {
                "mode": "patch",
                "segments": route.get("segments"),
                "control_points": route.get("control_points"),
            }
            objs = builders.build(n["component"], params=fparams, anchor=(0, 0, 0), lod=lod)
            content_objs.extend(objs)
            no_post_nodes.add(n["id"])
        else:
            bparams = {"mode": n["fiber_mode"]} if n.get("fiber_mode") else None
            objs = builders.build(n["component"], params=bparams, anchor=(0, 0, 0), lod=lod)
            R = Matrix([row + [0.0] for row in n["rotation_matrix"]] + [[0.0, 0.0, 0.0, 1.0]])
            T = Matrix.Translation(Vector(n["position"]))
            M = T @ R
            for ob in objs:
                ob.matrix_world = M @ ob.matrix_world
                content_objs.append(ob)
        node_pos[n["id"]] = list(n["position"])
        aabb = n.get("aabb")
        if aabb and len(aabb) == 2:
            lo, hi = aabb[0], aabb[1]
            xs.extend([float(lo[0]), float(hi[0])])
            ys.extend([float(lo[1]), float(hi[1])])
            zs.extend([float(lo[2]), float(hi[2])])
            node_zbot[n["id"]] = float(lo[2])
        else:
            p = n["position"]
            xs.append(float(p[0]))
            ys.append(float(p[1]))
            zs.append(float(p[2]))
            node_zbot[n["id"]] = float(p[2]) - 10.0

    if not xs:
        xs, ys, zs = [-50.0, 50.0], [-50.0, 50.0], [0.0, 50.0]

    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))
    cz = 0.5 * (min(zs) + max(zs))
    z_table = min(zs) - 38.0
    sx = max(max(xs) - min(xs) + 120.0, 180.0)
    sy = max(max(ys) - min(ys) + 120.0, 180.0)
    span = max(sx, sy, max(zs) - min(zs) + 100.0, 150.0)

    # 2. 光学面包板台面 + 自适应立柱与底盘法兰
    table_objs = []
    if table:
        m_table = _create_table_material()
        tb = _create_box_mesh("OpticalTable", sx, sy, 14.0, (cx, cy, z_table - 7.0), m_table)
        table_objs.append(tb)

    if posts:
        m_post = _create_post_material()
        beam_segs = [
            (Vector(b["from_pos"]), Vector(b["to_pos"]))
            for b in layout.get("beams", [])
            if b.get("from_pos") and b.get("to_pos")
        ]

        def _post_hits_beam(px: float, py: float, z0_p: float, z1_p: float) -> bool:
            for a, b_pt in beam_segs:
                for k in range(1, 16):
                    s = k / 16.0
                    q = a.lerp(b_pt, s)
                    if z0_p <= q.z <= z1_p - 2.0:
                        if math.hypot(q.x - px, q.y - py) < 7.0:
                            return True
            return False

        for nid, p3 in node_pos.items():
            if nid in no_post_nodes:
                continue
            z_top = node_zbot.get(nid, p3[2] - 8.0) + 1.5
            h_post = z_top - z_table
            if h_post <= 4.0:
                continue
            px, py = float(p3[0]), float(p3[1])
            offset_xy = (0.0, 0.0)
            if _post_hits_beam(px, py, z_table, z_top):
                # 若正下方存在竖直光束（如分束镜向下折转），将立柱水平侧移 18 mm 并加水平抱箍横臂
                for cand in ((18.0, 0.0), (0.0, 18.0), (-18.0, 0.0), (0.0, -18.0)):
                    if not _post_hits_beam(px + cand[0], py + cand[1], z_table, z_top):
                        offset_xy = cand
                        break
            ppx, ppy = px + offset_xy[0], py + offset_xy[1]
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=16, radius=3.0, depth=h_post,
                location=(ppx, ppy, z_table + 0.5 * h_post),
            )
            po = bpy.context.active_object
            po.name = f"Post_{nid}"
            po.data.materials.append(m_post)
            content_objs.append(po)
            # 底部圆盘法兰
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=20, radius=8.5, depth=3.5,
                location=(ppx, ppy, z_table + 1.75),
            )
            fl = bpy.context.active_object
            fl.name = f"Flange_{nid}"
            fl.data.materials.append(m_post)
            content_objs.append(fl)
            # 侧移时的水平连接横臂
            if offset_xy != (0.0, 0.0):
                arm_len = math.hypot(offset_xy[0], offset_xy[1])
                bpy.ops.mesh.primitive_cylinder_add(
                    vertices=12, radius=2.2, depth=arm_len,
                    location=(px + 0.5 * offset_xy[0], py + 0.5 * offset_xy[1], z_top - 1.5),
                )
                arm = bpy.context.active_object
                arm.name = f"PostArm_{nid}"
                arm.rotation_euler = Vector((offset_xy[0], offset_xy[1], 0.0)).normalized().to_track_quat("Z", "Y").to_euler()
                arm.data.materials.append(m_post)
                content_objs.append(arm)

    # 3. 高斯包络双层光束网格（核心 + 光晕，禁阴影）
    mat_cache: dict = {}
    n_beams_built = 0
    for b in layout.get("beams", []):
        if b.get("kind") == "fiber_coupling":
            continue
        p0 = Vector(b["from_pos"])
        p1 = Vector(b["to_pos"])
        v = p1 - p0
        L = float(v.length)
        if L < 1e-3:
            continue
        direction = v.normalized()
        is_thz = (b.get("band") == "THZ") or (float(b.get("wavelength_nm") or 800) >= 50000)
        lam_nm = 300000.0 if is_thz else float(b.get("wavelength_nm") or 800)
        hexcol = wavelength_to_hex(lam_nm)
        m_core, m_halo = _get_beam_materials(hexcol, mat_cache)
        rings = _beam_profile_rings(b, L, is_thz)

        core_obj = _create_loft_tube(f"BeamCore_{b['id']}", rings, 0.55, 16, p0, direction, m_core)
        halo_obj = _create_loft_tube(f"BeamHalo_{b['id']}", rings, 1.00, 20, p0, direction, m_halo)
        content_objs.extend([core_obj, halo_obj])
        n_beams_built += 1

    # 4. 纯白背景 + 跨度自适应三点柔光
    w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scn.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 1.0
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    k = (span / 400.0) ** 2
    for nm, (loc, en, sz) in {
        "Key":  ((-0.5, -1.0, 0.9), 7.0e5 * k, 1.5 * span),
        "Fill": (( 0.8, -1.0, 0.3), 3.1e5 * k, 1.8 * span),
        "Rim":  (( 0.0,  0.8, 0.9), 4.3e5 * k, 1.5 * span),
    }.items():
        p = (cx + loc[0] * span, cy + loc[1] * span, cz + loc[2] * span)
        ld = bpy.data.lights.new(nm, type="AREA")
        ld.energy = en
        ld.size = sz
        lo = bpy.data.objects.new(nm, ld)
        lo.location = p
        lo.rotation_euler = (Vector((cx, cy, cz)) - Vector(p)).to_track_quat("-Z", "Y").to_euler()
        scn.collection.objects.link(lo)

    # 5. 正交相机 + 确定性顶点投影 Auto-Fit
    cfg = cam_cfg or {}
    az_deg = float(cfg.get("azimuth_deg", -28.0))
    el_deg = float(cfg.get("elevation_deg", 32.0))
    cd = bpy.data.cameras.new("MainCam")
    cd.type = "ORTHO"
    cd.ortho_scale = span * 1.1
    cd.clip_start = 10.0
    cd.clip_end = max(30000.0, span * 15.0)
    cam = bpy.data.objects.new("MainCam", cd)
    scn.collection.objects.link(cam)
    scn.camera = cam

    az, el = math.radians(az_deg), math.radians(el_deg)
    r_cam = span * 3.0
    C = Vector((cx, cy, cz))
    cam.location = C + Vector((r_cam * math.sin(az), -r_cam * math.cos(az), r_cam * math.sin(el)))
    cam.rotation_euler = (C - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy_vl_update()

    fit_objs = content_objs + table_objs
    if auto_fit:
        pts = _sample_world_points(fit_objs)
        ndc_bounds = _autofit_ortho_camera(scn, cam, pts, target_margin=target_margin)
    else:
        pts = _sample_world_points(fit_objs)
        us = [float(world_to_camera_view(scn, cam, pt).x) for pt in pts] or [0.0, 1.0]
        vs = [float(world_to_camera_view(scn, cam, pt).y) for pt in pts] or [0.0, 1.0]
        ndc_bounds = [round(min(us), 4), round(max(us), 4), round(min(vs), 4), round(max(vs), 4)]

    # 6. 导出所有放置节点的 2D 锚点
    anchors = {}
    for nid, p3 in node_pos.items():
        uv = world_to_camera_view(scn, cam, Vector(p3))
        anchors[nid] = [round(float(uv.x), 5), round(float(uv.y), 5)]

    return {
        "anchors": anchors,
        "span": round(float(span), 3),
        "ndc_bounds": ndc_bounds,
        "camera": {
            "azimuth_deg": az_deg,
            "elevation_deg": el_deg,
            "ortho_scale": round(float(cd.ortho_scale), 4),
            "shift_x": round(float(cd.shift_x), 5),
            "shift_y": round(float(cd.shift_y), 5),
        },
        "n_components": len(node_pos),
        "n_beams": n_beams_built,
    }
