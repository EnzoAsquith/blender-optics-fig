# -*- coding: utf-8 -*-
"""
builders.py — 把 components_spec.json 从“描述”变成“可实例化代码”（A2）。

对外接口
    build(component_id, params=None, anchor=(0,0,0)) -> list[bpy.types.Object]
    BUILDERS: dict[str, Callable]        # 与 components_spec.json 全量元件同步（v1.3.0 共 32 个）
    ports_world(objs) -> {port: (pos, dir)}

设计
  * 几何**由 spec 的 primitives 驱动**（单一事实源），不是另写一套硬编码函数；
    仅对复杂几何形态（多层膜、OAP、延迟线、物镜及 Wave 1 专用件等）提供专用参数化装配函数。
  * 本模块在 Blender 外也可 import（bpy 缺失时置 None），
    这样 `python -c "from optics_kb.blender import builders; assert len(builders.BUILDERS)==32"` 能跑。
  * 单位 mm，1 BU = 1 mm；元件局部坐标系与 components_spec 的 origin 一致。

约定补充
  * 圆盘/圆柱类 primitive 的轴线默认沿局部 +X（光轴）；物镜筒沿 Z。
  * 45° 折转镜的镜片在端口帧内绕 Y 转 45°（端口帧本身是“in=+X, reflect=+Z”）。
"""
from __future__ import annotations

import math
import os
import sys
import time

from optics_kb.core import component_geometry as cg
from optics_kb.core import materials as mats_db
from optics_kb.core.utils import srgb_to_linear as _srgb_to_linear

try:                                    # Blender 内才有
    import bpy
    from mathutils import Matrix, Vector
except Exception:                       # noqa: BLE001
    bpy = None
    Matrix = Vector = None


# ==================================================================== 材质
_MAT_CACHE = {}


def _bsdf(m):
    """取（或补建）Principled BSDF 节点：不同版本默认节点名可能不同。"""
    nt = m.node_tree
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    return b


def _set_input(node, names, value):
    for n in names:
        if n in node.inputs:
            try:
                node.inputs[n].default_value = value
                return True
            except Exception:           # noqa: BLE001
                pass
    return False


def _wire_transparent_shadow(nt, bsdf):
    """Blender 5.1+ 纯白背景透明阴影节点：仅对 Shadow Ray 切至 Transparent BSDF，消除玻璃/晶体黑影。"""
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    lp = nt.nodes.new("ShaderNodeLightPath")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    for lk in list(out.inputs["Surface"].links):
        nt.links.remove(lk)
    nt.links.new(lp.outputs["Is Shadow Ray"], mix.inputs["Fac"])
    nt.links.new(bsdf.outputs["BSDF"], mix.inputs[1])
    nt.links.new(tr.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])


def material(name: str):
    """按单一数据源 references/materials_spec.json 建 Blender 5.1+ PBR 材质（带别名解析与缓存，无硬编码兜底）。"""
    if bpy is None:
        raise RuntimeError("material() needs Blender")
    canonical, spec = mats_db.get_material(name)
    if canonical in _MAT_CACHE and canonical in bpy.data.materials:
        return _MAT_CACHE[canonical]
    pbr = spec["pbr"]
    m = bpy.data.materials.new(canonical)
    m.use_nodes = True
    bsdf = _bsdf(m)
    base = tuple(pbr["base_color"])
    _set_input(bsdf, ["Base Color"], (*base, 1.0))
    _set_input(bsdf, ["Metallic"], float(pbr["metallic"]))
    _set_input(bsdf, ["Roughness"], float(pbr["roughness"]))
    _set_input(bsdf, ["IOR"], float(pbr.get("visual_ior", pbr["ior"])))
    tr = float(pbr.get("transmission_weight", 0.0))
    _set_input(bsdf, ["Transmission Weight", "Transmission"], tr)
    coat = float(pbr.get("coat_weight", 0.0))
    if coat > 0.0:
        _set_input(bsdf, ["Coat Weight", "Clearcoat"], coat)
    alpha = float(pbr.get("alpha", 1.0))
    if alpha < 1.0:
        _set_input(bsdf, ["Alpha"], alpha)
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "DITHERED"
    if tr > 0.0:
        for attr in ("use_screen_refraction", "use_raytrace_refraction"):
            if hasattr(m, attr):
                try:
                    setattr(m, attr, True)
                except Exception:       # noqa: BLE001
                    pass
    if pbr.get("transparent_shadow", False):
        _wire_transparent_shadow(m.node_tree, bsdf)
    _MAT_CACHE[canonical] = m
    return m


def new_material(name, rgba, metallic=0.0, roughness=0.4, emission=None,
                 emission_strength=0.0):
    if bpy is None:
        raise RuntimeError("new_material() needs Blender")
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = _bsdf(m)
    _set_input(b, ["Base Color"], tuple(rgba))
    _set_input(b, ["Metallic"], metallic)
    _set_input(b, ["Roughness"], roughness)
    if emission is not None:
        _set_input(b, ["Emission Color", "Emission"], tuple(emission))
        _set_input(b, ["Emission Strength"], emission_strength)
    return m


# ==================================================================== 网格
def _mesh(name, verts, faces, smooth=False):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate(verbose=False)
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    me.update()
    return me


def _obj(name, me, mat, col=None):
    ob = bpy.data.objects.new(name, me)
    if mat is not None:
        me.materials.append(mat)
    (col or bpy.context.scene.collection).objects.link(ob)
    return ob


def g_box(sx, sy, sz):
    hx, hy, hz = sx / 2, sy / 2, sz / 2
    v = [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
         (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, f


def g_disc(r, depth, n=48, axis="x"):
    """圆柱/圆盘，轴线沿 axis。"""
    v, f = [], []
    h = depth / 2
    for s, x in ((0, -h), (1, h)):
        for i in range(n):
            a = 2 * math.pi * i / n
            c, sn = r * math.cos(a), r * math.sin(a)
            v.append((x, c, sn) if axis == "x" else (c, sn, x))
    for i in range(n):
        j = (i + 1) % n
        f.append((i, j, n + j, n + i))
    f.append(tuple(range(n - 1, -1, -1)))
    f.append(tuple(range(n, 2 * n)))
    return v, f


def g_cone(r1, r2, depth, n=48, axis="x"):
    v, f = [], []
    h = depth / 2
    for s, (x, r) in enumerate(((-h, r1), (h, r2))):
        for i in range(n):
            a = 2 * math.pi * i / n
            c, sn = r * math.cos(a), r * math.sin(a)
            v.append((x, c, sn) if axis == "x" else (c, sn, x))
    for i in range(n):
        j = (i + 1) % n
        f.append((i, j, n + j, n + i))
    f.append(tuple(range(n - 1, -1, -1)))
    f.append(tuple(range(n, 2 * n)))
    return v, f


def g_torus(R, r, n_major=40, n_minor=14, axis="x"):
    v, f = [], []
    for i in range(n_major):
        a = 2 * math.pi * i / n_major
        ca, sa = math.cos(a), math.sin(a)
        for k in range(n_minor):
            b = 2 * math.pi * k / n_minor
            rr = R + r * math.cos(b)
            yy, zz = rr * ca, rr * sa
            off = r * math.sin(b)
            v.append((off, yy, zz) if axis == "x" else (yy, zz, off))
    for i in range(n_major):
        for k in range(n_minor):
            a0 = i * n_minor + k
            a1 = i * n_minor + (k + 1) % n_minor
            b0 = ((i + 1) % n_major) * n_minor + k
            b1 = ((i + 1) % n_major) * n_minor + (k + 1) % n_minor
            f.append((a0, a1, b1, b0))
    return v, f


def g_annulus(r_out, r_in, depth, n=48):
    v, f = [], []
    h = depth / 2
    for x in (-h, h):
        for r in (r_out, r_in):
            for i in range(n):
                a = 2 * math.pi * i / n
                v.append((x, r * math.cos(a), r * math.sin(a)))
    outer0, inner0, outer1, inner1 = 0, n, 2 * n, 3 * n
    for i in range(n):
        j = (i + 1) % n
        f.append((outer0 + i, outer0 + j, outer1 + j, outer1 + i))     # 外壁
        f.append((inner0 + j, inner0 + i, inner1 + i, inner1 + j))     # 内壁
        f.append((outer0 + j, outer0 + i, inner0 + i, inner0 + j))     # -X 面
        f.append((outer1 + i, outer1 + j, inner1 + j, inner1 + i))     # +X 面
    return v, f


def g_hemisphere(r, n=32, rings=12):
    """朝 +X 的半球（Si 透镜）。"""
    v, f = [], []
    v.append((0.0, 0.0, 0.0))
    for i in range(1, rings + 1):
        th = (math.pi / 2) * i / rings
        x, rr = r * math.sin(th), r * math.cos(th)
        for k in range(n):
            a = 2 * math.pi * k / n
            v.append((x, rr * math.cos(a), rr * math.sin(a)))
    for k in range(n):
        f.append((0, 1 + k, 1 + (k + 1) % n))
    for i in range(rings - 1):
        for k in range(n):
            a0 = 1 + i * n + k
            a1 = 1 + i * n + (k + 1) % n
            b0 = 1 + (i + 1) * n + k
            b1 = 1 + (i + 1) * n + (k + 1) % n
            f.append((a0, a1, b1, b0))
    # 底面
    base = 1 + (rings - 1) * n
    f.append(tuple(base + k for k in range(n)))
    return v, f


def g_tetra(d, h=None):
    h = d if h is None else h
    v = [(0, 0, 0), (d, 0, 0), (0, d, 0), (0, 0, h)]
    f = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    return v, f


def g_arrow_head(length=7.0, width=5.6, height=1.8):
    """沿 +X 指向的极简三棱箭头（用于光隔离器单向传输标识）。"""
    hx, hy, hz = length / 2.0, width / 2.0, height / 2.0
    v = [
        (-hx, -hy, -hz), (-hx, hy, -hz), (hx, 0.0, -hz),
        (-hx, -hy, hz), (-hx, hy, hz), (hx, 0.0, hz),
    ]
    f = [
        (0, 2, 1),
        (3, 4, 5),
        (0, 1, 4, 3),
        (1, 2, 5, 4),
        (2, 0, 3, 5),
    ]
    return v, f


def g_lathe_x(profile_xr: list[tuple[float, float]], n: int = 48):
    """绕 X 轴旋转轮廓 [(x, r), ...] 生成闭合光滑旋转体（用于非球面/消色差双胶合曲面）。"""
    v, f = [], []
    m = len(profile_xr)
    for x, r in profile_xr:
        rr = max(float(r), 1e-4)
        for i in range(n):
            a = 2.0 * math.pi * i / n
            v.append((float(x), rr * math.cos(a), rr * math.sin(a)))
    for k in range(m - 1):
        b0, b1 = k * n, (k + 1) * n
        for i in range(n):
            j = (i + 1) % n
            f.append((b0 + i, b0 + j, b1 + j, b1 + i))
    # 首尾封口
    f.append(tuple(range(n - 1, -1, -1)))
    last = (m - 1) * n
    f.append(tuple(last + i for i in range(n)))
    return v, f


def _bezier_point_tangent(p0, p1, p2, p3, t: float):
    """三次贝塞尔曲线在参数 t ∈ [0,1] 处的位置与单位切向量。"""
    u = 1.0 - t
    pt = (
        u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
        u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
        u * u * u * p0[2] + 3 * u * u * t * p1[2] + 3 * u * t * t * p2[2] + t * t * t * p3[2],
    )
    tg = (
        3 * u * u * (p1[0] - p0[0]) + 6 * u * t * (p2[0] - p1[0]) + 3 * t * t * (p3[0] - p2[0]),
        3 * u * u * (p1[1] - p0[1]) + 6 * u * t * (p2[1] - p1[1]) + 3 * t * t * (p3[1] - p2[1]),
        3 * u * u * (p1[2] - p0[2]) + 6 * u * t * (p2[2] - p1[2]) + 3 * t * t * (p3[2] - p2[2]),
    )
    nrm = math.sqrt(tg[0] * tg[0] + tg[1] * tg[1] + tg[2] * tg[2])
    if nrm < 1e-9:
        tg = (1.0, 0.0, 0.0)
    else:
        tg = (tg[0] / nrm, tg[1] / nrm, tg[2] / nrm)
    return pt, tg


def _sweep_bishop_tube(pts, tgs, radius: float, sides: int = 12):
    """沿采样点/切线序列按 Bishop 平行传输标架放样平滑圆管（无扭转畸变）。"""
    def _cross(a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

    def _dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    def _norm(a):
        n = math.sqrt(_dot(a, a))
        return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else (0.0, 0.0, 1.0)

    t0 = tgs[0]
    ref = (0.0, 0.0, 1.0) if abs(t0[2]) < 0.9 else (0.0, 1.0, 0.0)
    n_vec = _norm(_cross(t0, ref))
    b_vec = _norm(_cross(t0, n_vec))

    v, f = [], []
    n_pts = len(pts)
    for k in range(n_pts):
        tk = tgs[k]
        if k > 0:
            proj = _dot(n_vec, tk)
            n_try = (n_vec[0] - proj * tk[0], n_vec[1] - proj * tk[1], n_vec[2] - proj * tk[2])
            n_vec = _norm(n_try)
            b_vec = _norm(_cross(tk, n_vec))
        px, py, pz = pts[k]
        for i in range(sides):
            ang = 2.0 * math.pi * i / sides
            ca, sa = math.cos(ang), math.sin(ang)
            v.append((
                px + radius * (ca * n_vec[0] + sa * b_vec[0]),
                py + radius * (ca * n_vec[1] + sa * b_vec[1]),
                pz + radius * (ca * n_vec[2] + sa * b_vec[2]),
            ))
    for k in range(n_pts - 1):
        r0, r1 = k * sides, (k + 1) * sides
        for i in range(sides):
            j = (i + 1) % sides
            f.append((r0 + i, r0 + j, r1 + j, r1 + i))
    f.append(tuple(range(sides - 1, -1, -1)))
    last = (n_pts - 1) * sides
    f.append(tuple(last + i for i in range(sides)))
    return v, f


def g_bezier_tube(p0, p1, p2, p3, radius: float, steps: int = 24, sides: int = 12):
    """沿三次贝塞尔曲线按 Bishop 平行传输标架放样平滑圆管（无扭转畸变）。"""
    pts, tgs = [], []
    for k in range(steps + 1):
        pt, tg = _bezier_point_tangent(p0, p1, p2, p3, k / float(steps))
        pts.append(pt)
        tgs.append(tg)
    return _sweep_bishop_tube(pts, tgs, radius=radius, sides=sides)


def g_bezier_chain_tube(segments, radius: float, steps_per_seg: int = 18, sides: int = 12):
    """沿多段 C1 连续三次贝塞尔曲线放样连续光滑圆管（避障路由无接缝）。"""
    pts, tgs = [], []
    for s_idx, seg in enumerate(segments):
        p0, p1, p2, p3 = [tuple(float(v) for v in pt) for pt in seg]
        k0 = 0 if s_idx == 0 else 1
        for k in range(k0, steps_per_seg + 1):
            pt, tg = _bezier_point_tangent(p0, p1, p2, p3, k / float(steps_per_seg))
            pts.append(pt)
            tgs.append(tg)
    return _sweep_bishop_tube(pts, tgs, radius=radius, sides=sides)


def _finalize_special(objs, cid, anchor, rot=(0.0, 0.0, 0.0), hand="rh", lod="schematic", apply_bevel=True):
    """统一为专用 builder 对象施加局部旋转/平移、元数据与 hero 倒角。"""
    R = Matrix.Identity(3)
    if any(abs(a) > 1e-12 for a in rot):
        from mathutils import Euler
        R = Euler([math.radians(a) for a in rot], "XYZ").to_matrix()
    frame_mw = Matrix.Translation(Vector(anchor)) @ R.to_4x4()
    flat = [float(v) for row in frame_mw for v in row]
    for ob in objs:
        ob.matrix_world = frame_mw @ ob.matrix_basis
        ob["optics_frame"] = flat
        ob["optics_cid"] = cid
        ob["optics_hand"] = hand
        ob["optics_lod"] = lod
        if apply_bevel and LOD_CFG[lod]["bevel"]:
            _apply_hero_detail(ob)
    return objs


# ==================================================================== LOD 配置
VALID_LODS = ("schematic", "hero")
LOD_CFG = {
    "schematic": dict(circ=32, torus_major=28, torus_minor=12, hemi_n=24,
                      hemi_rings=10, wire_n=8, bevel=False, smooth=False),
    "hero":      dict(circ=96, torus_major=72, torus_minor=24, hemi_n=64,
                      hemi_rings=24, wire_n=24, bevel=True, smooth=True),
}


def _resolve_lod(params, lod=None) -> str:
    val = lod if lod is not None else (params or {}).get("lod", "schematic")
    if val not in VALID_LODS:
        raise ValueError(f"unknown lod '{val}'; expected one of {VALID_LODS}")
    return val


def _apply_hero_detail(ob):
    """封面/hero 档：增加轻量倒角修饰器以捕捉光学边缘高光，同时不改变整体包围盒。"""
    if bpy is None or ob.type != "MESH":
        return
    dims = [d for d in ob.dimensions if d > 1e-4]
    min_dim = min(dims) if dims else 1.0
    bev = ob.modifiers.new(name="HeroBevel", type="BEVEL")
    bev.width = max(0.02, min(0.35, 0.035 * min_dim))
    bev.segments = 2
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(30.0)
    bev.use_clamp_overlap = True


# ==================================================================== 装配
def _prim_mesh(prim, cid, override_axis=None, lod="schematic"):
    cfg = LOD_CFG[lod]
    t = prim.get("type")
    axis = override_axis or ("z" if cid == "objective_lens" else "x")
    if t == "box":
        return g_box(*prim.get("size", [10, 10, 10]))
    if t == "cylinder":
        return g_disc(float(prim.get("r", 5)), float(prim.get("depth", 5)),
                      n=cfg["circ"], axis=axis)
    if t == "cone":
        return g_cone(float(prim.get("r1", 5)), float(prim.get("r2", 5)),
                      float(prim.get("depth", 5)), n=cfg["circ"], axis=axis)
    if t == "torus":
        return g_torus(float(prim.get("major_r", 10)), float(prim.get("minor_r", 2)),
                       n_major=cfg["torus_major"], n_minor=cfg["torus_minor"], axis=axis)
    if t == "annulus":
        return g_annulus(float(prim.get("r_out", 12.5)), float(prim.get("r_in", 0.5)),
                         float(prim.get("depth", 0.2)), n=cfg["circ"])
    if t == "hemisphere":
        return g_hemisphere(float(prim.get("r", 3)), n=cfg["hemi_n"], rings=cfg["hemi_rings"])
    if t == "paraboloid_section":
        return g_disc(12.5, 3.0, n=cfg["circ"], axis="x")
    if t == "tetrahedron_corner":
        dd = float(cg.dims(cid).get("diameter", 25))
        hh = float(cg.dims(cid).get("height", dd))
        return g_tetra(dd, hh)
    if t == "wire_array":
        return None                     # 专用装配
    if t == "layer_stack":
        return None                     # 专用装配
    return g_box(10, 10, 10)


#: 支架类盒体只对“背衬式”元件后移（镜/OAP/二向色片）
BACKING = {"mirror_flat_45", "oap_mirror", "dichroic_mirror"}


def _assemble(cid, params, anchor, prims=None, lod="schematic"):
    """按 spec 的 primitives 逐个建面（offset 与 omit_in_builder 均从 components_spec.json 读取，单一事实源）。"""
    p = dict(params or {})
    p.pop("lod", None)
    rot = p.pop("rotation_deg", [0.0, 0.0, 0.0])
    hand = p.pop("handedness", "rh")
    cfg = LOD_CFG[lod]
    objs = []
    z_cursor = 0.0
    for prim in (prims if prims is not None else
                 cg.COMPS[cid]["geometry"]["primitives"]):
        name = prim.get("name", cid)
        if prim.get("type") in ("wire_array", "layer_stack"):
            objs.extend(_special(prim, cid, p, lod=lod))
            continue
        if prim.get("omit_in_builder"):
            continue                       # spec 声明在极简建模中省略的外壳/夹持件
        vf = _prim_mesh(prim, cid, lod=lod)
        if vf is None:
            continue
        is_curved = prim.get("type") in ("cylinder", "cone", "torus", "annulus", "hemisphere", "paraboloid_section")
        me = _mesh(f"m_{cid}_{name}_{lod}", *vf, smooth=(cfg["smooth"] and is_curved))
        matname = prim.get("material")
        mat = material(matname) if matname else material("metal_aluminum")
        ob = _obj(f"{cid}_{name}", me, mat)
        if cid in BACKING and prim.get("type") == "box" and \
                name in ("mount", "housing", "holder"):
            # 背衬式支架：置于光学面背后，避免把反射面埋住
            ob.location = Vector((-(float(prim["size"][0]) / 2.0 + 2.0), 0.0, 0.0))
        if "offset" in prim and len(prim["offset"]) == 3:
            ob.location = Vector(tuple(float(v) for v in prim["offset"]))
        if cid == "objective_lens" and prim.get("type") in ("cylinder", "cone"):
            d = float(prim.get("depth", 8))
            ob.location = Vector((0.0, 0.0, -(z_cursor + d / 2.0)))
            z_cursor += d
        objs.append(ob)

    # 45° 折转镜：在端口帧内把镜片绕 Y 倾 45°
    if cid in ("mirror_flat_45", "bs_plate", "dichroic_mirror"):
        for ob in objs:
            if "mirror" in ob.name or "plate" in ob.name:
                ob.rotation_euler.rotate_axis("Y", math.radians(45.0))

    R = Matrix.Identity(3) if bpy else None
    if any(abs(a) > 1e-12 for a in rot):
        from mathutils import Euler
        R = Euler([math.radians(a) for a in rot], "XYZ").to_matrix()
    frame_mw = Matrix.Translation(Vector(anchor)) @ R.to_4x4()
    flat = [float(v) for row in frame_mw for v in row]
    for ob in objs:
        # 元件级变换 = 平移(anchor) · 旋转 · 对象自身 basis（basis 里可能已有局部偏移）
        ob.matrix_world = frame_mw @ ob.matrix_basis
        ob["optics_frame"] = flat
        ob["optics_cid"] = cid
        ob["optics_hand"] = hand
        ob["optics_lod"] = lod
        if cfg["bevel"]:
            _apply_hero_detail(ob)
    return objs


def _special(prim, cid, params, lod="schematic"):
    """spec 不足以表达形态的两个 primitive。"""
    out = []
    t = prim.get("type")
    if t == "layer_stack":
        z = 0.0
        fp = cg.dims(cid).get("footprint", [10, 10])
        for i, layer in enumerate(cg.layer_table(cid)):
            th = float(layer.get("display_thickness", 0.5))
            vf = g_box(fp[0], fp[1], th)
            me = _mesh(f"m_{cid}_layer{i}_{lod}", *vf)
            ob = _obj(f"{cid}_layer{i}", me, material(layer.get("material",
                                                                  "sample_material")))
            ob.location = Vector((0, 0, z + th / 2))
            z += th
            out.append(ob)
        return out
    if t == "wire_array":
        n_def = LOD_CFG[lod]["wire_n"]
        n = int(params.get("wire_count", n_def))
        n = max(6, min(n, 32 if lod == "hero" else 12))
        span = 22.0
        for i in range(n):
            vf = g_box(0.4, 25.0, 0.35 if lod == "hero" else 0.4)
            me = _mesh(f"m_{cid}_wire{i}_{lod}", *vf)
            ob = _obj(f"{cid}_wire{i}", me, material(prim.get("material",
                                                             "metal_gold")))
            ob.location = Vector((0, 0, -span / 2 + i * (span / max(n - 1, 1))))
            out.append(ob)
        return out
    return out


# --------------------------------------------------------------- 专用 builder
def _b_multilayer(params, anchor, lod="schematic"):
    return _assemble("multilayer_sample", params, anchor, lod=lod)


def _b_oap(params, anchor, lod="schematic"):
    """OAP：示意为浅凹盘 + 支架；handedness 记在对象上供端口求解。"""
    return _assemble("oap_mirror", params, anchor, lod=lod)


def _b_delay(params, anchor, lod="schematic"):
    """延迟线：两片 45° 折转镜 + 导轨 + 载台（in/out 同向，+Y 平移 60 mm）。"""
    sh = float(cg.dims("delay_line").get("lateral_shift", 60))
    objs = []
    for i, y in enumerate((0.0, sh)):
        vf = g_box(3.0, 18.0, 18.0)
        me = _mesh(f"m_delay_line_mirror{i}_{lod}", *vf)
        ob = _obj(f"delay_line_mirror{i}", me, material("metal_protected_silver"))
        ob.rotation_euler.rotate_axis("Z", math.radians(45.0))
        ob.location = Vector((anchor[0], anchor[1] + y, anchor[2]))
        ob["optics_cid"] = "delay_line"
        ob["optics_hand"] = "rh"
        objs.append(ob)
    vf = g_box(40.0, 8.0, 8.0)
    me = _mesh(f"m_delay_line_rail_{lod}", *vf)
    ob = _obj("delay_line_rail", me, material("metal_anodized_black"))
    ob.location = Vector((anchor[0] - 10, anchor[1] + sh / 2, anchor[2] - 12))
    ob["optics_cid"] = "delay_line"
    ob["optics_hand"] = "rh"
    objs.append(ob)
    flat = [float(v) for row in Matrix.Translation(Vector(anchor)) for v in row]
    for o in objs:
        o["optics_frame"] = flat
        o["optics_lod"] = lod
        if LOD_CFG[lod]["bevel"]:
            _apply_hero_detail(o)
    return objs


def _b_objective(params, anchor, lod="schematic"):
    return _assemble("objective_lens", params, anchor, lod=lod)


def _place_x_aligned(ob, pos, direction):
    """将默认沿局部 +X 的网格对象放置到 pos 并使其 +X 对齐 direction。"""
    d = Vector(direction).normalized()
    ob.location = Vector(pos)
    ob.rotation_euler = d.to_track_quat("X", "Z").to_euler()
    return ob


def _b_fiber_patch(params, anchor, lod="schematic"):
    """Wave 1 #1: 单模/保偏光纤跳线（支持 mode='patch' 3D Bezier 路由 与 mode='spool' 盘绕光纤卷）。"""
    p = dict(params or {})
    rot = p.get("rotation_deg", [0.0, 0.0, 0.0])
    mode = p.get("mode", "patch")
    ctrl = p.get("control_points")
    cfg = LOD_CFG[lod]
    is_hero = (lod == "hero")
    circ = 24 if not is_hero else 48
    objs = []

    if mode == "spool":
        # 独立盘绕光纤卷：3 匝（schematic）或 6 匝（hero）紧凑线圈 + 两端切向 FC/APC 尾纤
        turns = 3 if not is_hero else 6
        r_coil = float(p.get("spool_radius_mm", 24.0))
        r_tube = 1.5
        n_maj = 20 if not is_hero else 56
        n_min = 8 if not is_hero else 16
        # 线圈位于 XY 平面（绕 Z 轴），z 堆叠（暗室遮光黑护套，白底极简科研风高对比度）
        for t_idx in range(turns):
            z_off = (t_idx - 0.5 * (turns - 1)) * (2.6 if not is_hero else 2.2)
            vf = g_torus(r_coil - 0.35 * (t_idx % 2), r_tube, n_major=n_maj, n_minor=n_min, axis="z")
            me = _mesh(f"m_fiber_spool_turn{t_idx}_{lod}", *vf, smooth=is_hero)
            ob = _obj(f"single_mode_fiber_patch_coil{t_idx}", me, material("metal_anodized_black"))
            ob.location = Vector((0.0, 0.0, z_off))
            objs.append(ob)
        # 中心轻量化机加工铝制线轴环
        vf_hub = g_annulus(r_coil - 2.0, r_coil - 5.5, turns * 2.4 + 2.0, n=circ)
        me_hub = _mesh(f"m_fiber_spool_hub_{lod}", *vf_hub, smooth=is_hero)
        ob_hub = _obj("single_mode_fiber_patch_hub", me_hub, material("metal_aluminum"))
        ob_hub.rotation_euler = (0.0, math.radians(90.0), 0.0)
        objs.append(ob_hub)
        # 左右切向尾纤与 FC/APC 插芯（与标准 in/out 端口 [-50.25, +50.25] 严格对齐）
        for sgn, tag in ((-1.0, "in"), (1.0, "out")):
            vf_lead = g_disc(1.5, 18.0, n=14 if not is_hero else 24, axis="x")
            ob_lead = _obj(f"single_mode_fiber_patch_lead_{tag}",
                           _mesh(f"m_fiber_lead_{tag}_{lod}", *vf_lead, smooth=is_hero),
                           material("metal_anodized_black"))
            ob_lead.location = Vector((sgn * 28.0, 0.0, 0.0))
            objs.append(ob_lead)
            vf_nut = g_disc(4.5, 12.0, n=circ, axis="x")
            ob_nut = _obj(f"single_mode_fiber_patch_nut_{tag}",
                          _mesh(f"m_fiber_nut_{tag}_{lod}", *vf_nut, smooth=is_hero),
                          material("metal_aluminum"))
            ob_nut.location = Vector((sgn * 36.0, 0.0, 0.0))
            objs.append(ob_nut)
            vf_fer = g_disc(1.25, 10.5, n=circ, axis="x")
            ob_fer = _obj(f"single_mode_fiber_patch_ferrule_{tag}",
                          _mesh(f"m_fiber_fer_{tag}_{lod}", *vf_fer, smooth=is_hero),
                          material("glass_fused_silica"))
            ob_fer.location = Vector((sgn * 45.0, 0.0, 0.0))
            objs.append(ob_fer)
        return _finalize_special(objs, "single_mode_fiber_patch", anchor, rot=rot, lod=lod, apply_bevel=False)

    # mode == "patch": 3D Bezier 曲线跳线（支持多段 segments 或单段 control_points，或默认标准跳线）
    segs = p.get("segments")
    if not segs and ctrl and len(ctrl) == 4:
        segs = [ctrl]
    if segs and len(segs) >= 1 and all(len(s) == 4 for s in segs):
        segs_t = [[tuple(float(v) for v in pt) for pt in s] for s in segs]
        p_start = segs_t[0][0]
        p_end = segs_t[-1][3]
        _, t_in = _bezier_point_tangent(*segs_t[0], 0.0)
        _, t_out = _bezier_point_tangent(*segs_t[-1], 1.0)
        # 在首尾段内缩 16 mm 留给 FC 接头与插芯（保持与端口切线严格共线）
        segs_trim = [list(s) for s in segs_t]
        segs_trim[0][0] = tuple(p_start[k] + 16.0 * t_in[k] for k in range(3))
        segs_trim[-1][3] = tuple(p_end[k] - 16.0 * t_out[k] for k in range(3))
        steps_seg = (18 if len(segs_trim) == 1 else 14) if not is_hero else (40 if len(segs_trim) == 1 else 28)
        sides = 12 if not is_hero else 24
        vf_tube = g_bezier_chain_tube(segs_trim, radius=1.5, steps_per_seg=steps_seg, sides=sides)
        objs.append(_obj("single_mode_fiber_patch_jacket",
                         _mesh(f"m_fiber_bezier_{lod}", *vf_tube, smooth=is_hero),
                         material("metal_anodized_black")))
        for pt_end, tg_end, sgn, tag in ((p_start, t_in, 1.0, "in"), (p_end, t_out, -1.0, "out")):
            fer_pos = tuple(pt_end[k] + sgn * 5.25 * tg_end[k] for k in range(3))
            nut_pos = tuple(pt_end[k] + sgn * 14.25 * tg_end[k] for k in range(3))
            ob_fer = _obj(f"single_mode_fiber_patch_ferrule_{tag}",
                          _mesh(f"m_fiber_fer_{tag}_{lod}", *g_disc(1.25, 10.5, n=circ, axis="x"), smooth=is_hero),
                          material("glass_fused_silica"))
            _place_x_aligned(ob_fer, fer_pos, tg_end)
            objs.append(ob_fer)
            ob_nut = _obj(f"single_mode_fiber_patch_nut_{tag}",
                          _mesh(f"m_fiber_nut_{tag}_{lod}", *g_disc(4.5, 12.0, n=circ, axis="x"), smooth=is_hero),
                          material("metal_aluminum"))
            _place_x_aligned(ob_nut, nut_pos, tg_end)
            objs.append(ob_nut)
            if is_hero:
                boot_pos = tuple(pt_end[k] + sgn * 22.0 * tg_end[k] for k in range(3))
                r1, r2 = (3.4, 1.8) if sgn > 0 else (1.8, 3.4)
                ob_boot = _obj(f"single_mode_fiber_patch_boot_{tag}",
                               _mesh(f"m_fiber_boot_{tag}_{lod}", *g_cone(r1, r2, 7.0, n=circ, axis="x"), smooth=True),
                               material("metal_anodized_black"))
                _place_x_aligned(ob_boot, boot_pos, tg_end)
                objs.append(ob_boot)
        return _finalize_special(objs, "single_mode_fiber_patch", anchor, rot=rot, lod=lod, apply_bevel=False)

    # 默认标准局部跳线（严格落于 AABB [-50.25..50.25, -4.5..4.5, -4.5..4.5]，含微幅平滑 S 弯护套）
    p0, p1, p2, p3 = (-30.0, 0.0, 0.0), (-12.0, 2.2, 0.0), (12.0, -2.2, 0.0), (30.0, 0.0, 0.0)
    steps = 16 if not is_hero else 40
    sides = 12 if not is_hero else 24
    vf_tube = g_bezier_tube(p0, p1, p2, p3, radius=1.5, steps=steps, sides=sides)
    objs.append(_obj("single_mode_fiber_patch_jacket",
                     _mesh(f"m_fiber_jacket_{lod}", *vf_tube, smooth=is_hero),
                     material("metal_anodized_black")))
    for sgn, tag in ((-1.0, "in"), (1.0, "out")):
        ob_nut = _obj(f"single_mode_fiber_patch_nut_{tag}",
                      _mesh(f"m_fiber_nut_{tag}_{lod}", *g_disc(4.5, 12.0, n=circ, axis="x"), smooth=is_hero),
                      material("metal_aluminum"))
        ob_nut.location = Vector((sgn * 36.0, 0.0, 0.0))
        objs.append(ob_nut)
        ob_fer = _obj(f"single_mode_fiber_patch_ferrule_{tag}",
                      _mesh(f"m_fiber_fer_{tag}_{lod}", *g_disc(1.25, 10.5, n=circ, axis="x"), smooth=is_hero),
                      material("glass_fused_silica"))
        ob_fer.location = Vector((sgn * 45.0, 0.0, 0.0))
        objs.append(ob_fer)
        if is_hero:
            # 应力消除锥形护套 boot + FC 防转定位键
            r1, r2 = (3.3, 1.7) if sgn < 0 else (1.7, 3.3)
            ob_boot = _obj(f"single_mode_fiber_patch_boot_{tag}",
                           _mesh(f"m_fiber_boot_{tag}_{lod}", *g_cone(r1, r2, 6.0, n=circ, axis="x"), smooth=True),
                           material("metal_anodized_black"))
            ob_boot.location = Vector((sgn * 27.5, 0.0, 0.0))
            objs.append(ob_boot)
            ob_key = _obj(f"single_mode_fiber_patch_key_{tag}",
                          _mesh(f"m_fiber_key_{tag}_{lod}", *g_box(4.0, 1.6, 1.4)),
                          material("metal_aluminum"))
            ob_key.location = Vector((sgn * 41.5, 0.0, 3.6))
            objs.append(ob_key)
    return _finalize_special(objs, "single_mode_fiber_patch", anchor, rot=rot, lod=lod, apply_bevel=is_hero)


def _b_optical_filter(params, anchor, lod="schematic"):
    """Wave 1 #2: 带通 / 截止 / 陷波光学滤光片（双 LOD：熔石英基片 + 虹彩干涉膜 + 黑铝外环）。"""
    p = dict(params or {})
    rot = p.get("rotation_deg", [0.0, 0.0, 0.0])
    is_hero = (lod == "hero")
    circ = 24 if not is_hero else 64
    tmaj = 24 if not is_hero else 64
    tmin = 10 if not is_hero else 20
    objs = []

    ob_sub = _obj("optical_filter_bandpass_notch_substrate",
                  _mesh(f"m_opt_filt_sub_{lod}", *g_disc(10.55, 2.0, n=circ, axis="x"), smooth=is_hero),
                  material("glass_fused_silica"))
    objs.append(ob_sub)

    ob_coat = _obj("optical_filter_bandpass_notch_coating",
                   _mesh(f"m_opt_filt_coat_{lod}", *g_disc(10.55, 0.3, n=circ, axis="x"), smooth=is_hero),
                   material("coating_ito_dichroic"))
    ob_coat.location = Vector((-1.15, 0.0, 0.0))
    objs.append(ob_coat)

    ob_ring = _obj("optical_filter_bandpass_notch_ring",
                   _mesh(f"m_opt_filt_ring_{lod}", *g_torus(11.6, 1.75, n_major=tmaj, n_minor=tmin, axis="x"), smooth=is_hero),
                   material("metal_anodized_black"))
    objs.append(ob_ring)

    if is_hero:
        # Ta2O5 硬膜边缘反光带（不超出 AABB）
        ob_edge = _obj("optical_filter_bandpass_notch_ta2o5_rim",
                       _mesh(f"m_opt_filt_ta2o5_{lod}", *g_annulus(10.65, 10.1, 1.8, n=circ), smooth=True),
                       material("dielectric_ta2o5"))
        objs.append(ob_edge)
    return _finalize_special(objs, "optical_filter_bandpass_notch", anchor, rot=rot, lod=lod, apply_bevel=is_hero)


def _b_fiber_collimator(params, anchor, lod="schematic"):
    """Wave 1 #3: 光纤准直器 / FiberPort 耦合座（FC/APC 尾座 + Ø12 黑铝镜筒 + 非球面准直镜）。"""
    p = dict(params or {})
    rot = p.get("rotation_deg", [0.0, 0.0, 0.0])
    is_hero = (lod == "hero")
    circ = 24 if not is_hero else 64
    objs = []

    ob_fc = _obj("fiber_collimator_fc_receptacle",
                 _mesh(f"m_fc_rec_{lod}", *g_disc(4.2, 8.0, n=circ, axis="x"), smooth=is_hero),
                 material("metal_aluminum"))
    ob_fc.location = Vector((-14.0, 0.0, 0.0))
    objs.append(ob_fc)

    ob_body = _obj("fiber_collimator_barrel",
                   _mesh(f"m_fc_barrel_{lod}", *g_disc(6.0, 18.0, n=circ, axis="x"), smooth=is_hero),
                   material("metal_anodized_black"))
    ob_body.location = Vector((-1.0, 0.0, 0.0))
    objs.append(ob_body)

    if not is_hero:
        ob_lens = _obj("fiber_collimator_asphere",
                       _mesh(f"m_fc_lens_{lod}", *g_disc(3.0, 2.4, n=circ, axis="x"), smooth=False),
                       material("glass_fused_silica"))
        ob_lens.location = Vector((7.2, 0.0, 0.0))
        objs.append(ob_lens)
    else:
        # 真实凸面非球面旋转体（x 范围 [6.0, 8.4]，严格贴合端口与 AABB）
        prof = [
            (6.0, 3.0), (7.2, 3.0),
            (7.55, 2.6), (7.95, 2.0), (8.25, 1.2), (8.40, 0.15),
        ]
        ob_lens = _obj("fiber_collimator_asphere",
                       _mesh(f"m_fc_lens_{lod}", *g_lathe_x(prof, n=circ), smooth=True),
                       material("glass_fused_silica"))
        objs.append(ob_lens)
        # 前端金属压环
        ob_bezel = _obj("fiber_collimator_bezel",
                        _mesh(f"m_fc_bezel_{lod}", *g_annulus(5.8, 3.1, 1.6, n=circ), smooth=True),
                        material("metal_aluminum"))
        ob_bezel.location = Vector((7.2, 0.0, 0.0))
        objs.append(ob_bezel)

    return _finalize_special(objs, "fiber_collimator", anchor, rot=rot, lod=lod, apply_bevel=is_hero)


def _b_achromatic_lens(params, anchor, lod="schematic"):
    """Wave 1 #4: 消色差双胶合 / 模压非球面透镜（N-BK7 冕牌 + 熔石英胶合界面 + 镜环）。"""
    p = dict(params or {})
    rot = p.get("rotation_deg", [0.0, 0.0, 0.0])
    is_hero = (lod == "hero")
    circ = 24 if not is_hero else 64
    tmaj = 24 if not is_hero else 64
    tmin = 10 if not is_hero else 20
    objs = []

    if not is_hero:
        ob_cr = _obj("aspheric_achromatic_lens_crown",
                     _mesh(f"m_achrom_cr_{lod}", *g_disc(12.7, 6.0, n=circ, axis="x"), smooth=False),
                     material("glass_NBK7"))
        ob_cr.location = Vector((-1.5, 0.0, 0.0))
        objs.append(ob_cr)
        ob_fl = _obj("aspheric_achromatic_lens_flint",
                     _mesh(f"m_achrom_fl_{lod}", *g_disc(12.7, 3.0, n=circ, axis="x"), smooth=False),
                     material("glass_fused_silica"))
        ob_fl.location = Vector((3.0, 0.0, 0.0))
        objs.append(ob_fl)
    else:
        # 冕牌正透镜（x ∈ [-4.5, +1.5] 凸面朝 -X，与 AC254-050-A 9.0 mm 中心厚一致）
        prof_cr = [
            (-4.50, 0.2), (-4.35, 4.5), (-3.95, 8.5), (-3.30, 11.4), (-2.60, 12.7),
            (1.45, 12.7), (1.45, 0.2),
        ]
        objs.append(_obj("aspheric_achromatic_lens_crown",
                         _mesh(f"m_achrom_cr_{lod}", *g_lathe_x(prof_cr, n=circ), smooth=True),
                         material("glass_NBK7")))
        # 胶合后镜片（x ∈ [+1.55, +4.50]，清晰留出 0.1 mm 视觉胶合缝）
        prof_fl = [
            (1.55, 0.2), (1.55, 12.7), (4.35, 12.7), (4.50, 8.0), (4.50, 0.2),
        ]
        objs.append(_obj("aspheric_achromatic_lens_flint",
                         _mesh(f"m_achrom_fl_{lod}", *g_lathe_x(prof_fl, n=circ), smooth=True),
                         material("glass_fused_silica")))

    ob_ring = _obj("aspheric_achromatic_lens_mount",
                   _mesh(f"m_achrom_ring_{lod}", *g_torus(14.2, 2.2, n_major=tmaj, n_minor=tmin, axis="x"), smooth=is_hero),
                   material("metal_aluminum"))
    objs.append(ob_ring)
    return _finalize_special(objs, "aspheric_achromatic_lens", anchor, rot=rot, lod=lod, apply_bevel=is_hero)


def _b_optical_isolator(params, anchor, lod="schematic"):
    """Wave 1 #5: 自由空间法拉第光隔离器（黑铝磁体筒 + TGG 旋光芯 + 顶部清晰单向透射箭头浮雕）。"""
    p = dict(params or {})
    rot = p.get("rotation_deg", [0.0, 0.0, 0.0])
    is_hero = (lod == "hero")
    circ = 24 if not is_hero else 64
    objs = []

    # 1. 黑铝永磁体主筒（中空环筒，使内部 TGG 晶体端面可见）
    ob_body = _obj("optical_isolator_housing",
                   _mesh(f"m_iso_body_{lod}", *g_annulus(14.3, 4.0, 64.0, n=circ), smooth=is_hero),
                   material("metal_anodized_black"))
    objs.append(ob_body)

    # 2. 内部 TGG / YIG 法拉第晶体棒
    ob_tgg = _obj("optical_isolator_tgg_core",
                  _mesh(f"m_iso_tgg_{lod}", *g_disc(3.5, 32.0, n=circ, axis="x"), smooth=is_hero),
                  material("crystal_tgg_yig"))
    objs.append(ob_tgg)

    # 3. 两端银色偏振通光端盖（中空保留通光孔）
    for sgn, tag in ((-1.0, "in"), (1.0, "out")):
        ob_cap = _obj(f"optical_isolator_cap_{tag}",
                      _mesh(f"m_iso_cap_{tag}_{lod}", *g_annulus(9.0, 2.2, 6.0, n=circ), smooth=is_hero),
                      material("metal_aluminum"))
        ob_cap.location = Vector((sgn * 35.0, 0.0, 0.0))
        objs.append(ob_cap)

    # 4. 顶面清晰极简单向透射箭头（箭杆 + 沿 +X 指向的三棱箭头，z 顶 <= 15.8 mm 严格落于 AABB 内）
    ob_shaft = _obj("optical_isolator_arrow_shaft",
                    _mesh(f"m_iso_shaft_{lod}", *g_box(18.0, 2.4, 1.4)),
                    material("metal_aluminum"))
    ob_shaft.location = Vector((-4.0, 0.0, 15.0))
    objs.append(ob_shaft)

    ob_head = _obj("optical_isolator_arrow_head",
                   _mesh(f"m_iso_head_{lod}", *g_arrow_head(length=8.0, width=6.4, height=1.4)),
                   material("metal_aluminum"))
    ob_head.location = Vector((9.0, 0.0, 15.0))
    objs.append(ob_head)

    if is_hero:
        # 前后方解石偏振器视窗环 + 中段银色环带
        for sgn, tag in ((-1.0, "pol_in"), (1.0, "pol_out")):
            ob_pol = _obj(f"optical_isolator_{tag}",
                          _mesh(f"m_iso_{tag}_{lod}", *g_disc(3.2, 3.0, n=circ, axis="x"), smooth=True),
                          material("crystal_calcite_yvo4"))
            ob_pol.location = Vector((sgn * 26.0, 0.0, 0.0))
            objs.append(ob_pol)
        ob_band = _obj("optical_isolator_ring_band",
                       _mesh(f"m_iso_band_{lod}", *g_annulus(14.35, 13.9, 3.0, n=circ), smooth=True),
                       material("metal_aluminum"))
        ob_band.location = Vector((18.0, 0.0, 0.0))
        objs.append(ob_band)

    return _finalize_special(objs, "optical_isolator", anchor, rot=rot, lod=lod, apply_bevel=is_hero)


SPECIAL = {
    "multilayer_sample": _b_multilayer,
    "oap_mirror": _b_oap,
    "delay_line": _b_delay,
    "objective_lens": _b_objective,
    "single_mode_fiber_patch": _b_fiber_patch,
    "optical_filter_bandpass_notch": _b_optical_filter,
    "fiber_collimator": _b_fiber_collimator,
    "aspheric_achromatic_lens": _b_achromatic_lens,
    "optical_isolator": _b_optical_isolator,
}


def _factory(cid):
    def _build(params=None, anchor=(0.0, 0.0, 0.0), lod=None):
        if bpy is None:
            raise RuntimeError("build() must run inside Blender")
        lod_eff = _resolve_lod(params, lod)
        t0 = time.perf_counter()
        if cid in SPECIAL:
            objs = SPECIAL[cid](params or {}, anchor, lod=lod_eff)
        else:
            objs = _assemble(cid, params or {}, anchor, lod=lod_eff)
        if not objs:
            raise RuntimeError(f"{cid}: builder produced no object")
        for ob in objs:
            ob["build_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)
            ob["optics_lod"] = lod_eff
        return objs
    _build.__name__ = f"build_{cid}"
    _build.__doc__ = cg.COMPS[cid].get("name_en", cid)
    return _build


BUILDERS = {cid: _factory(cid) for cid in cg.COMPS}


def build(component_id, params=None, anchor=(0.0, 0.0, 0.0), lod=None):
    """实例化一个元件，返回对象列表。支持 lod='schematic'|'hero'。"""
    if component_id not in BUILDERS:
        raise KeyError(f"unknown component '{component_id}'; "
                       f"available ({len(BUILDERS)}): {sorted(BUILDERS)}")
    return BUILDERS[component_id](params, anchor, lod=lod)


def ports_world(objs):
    """由实例对象反推端口世界坐标与方向。"""
    if not objs:
        return {}
    ob = objs[0]
    cid = ob.get("optics_cid")
    hand = ob.get("optics_hand", "rh")
    flat = ob.get("optics_frame")
    if flat:
        mw = Matrix([list(flat[i * 4:(i + 1) * 4]) for i in range(4)])
    else:                                   # 兜底：用对象自身变换
        mw = ob.matrix_world
    loc = mw.to_translation()
    rotm = mw.to_3x3()
    out = {}
    for name in cg.ports(cid):
        p = cg.port_pos_local(cid, name)
        d = cg.port_dir_local(cid, name, hand)
        wp = loc + rotm @ Vector(p)
        wd = (rotm @ Vector(d)).normalized()
        out[name] = (tuple(wp), tuple(wd))
    return out


# ==================================================================== 自检
def summary():
    return {"components": len(BUILDERS), "ids": sorted(BUILDERS)}


if __name__ == "__main__":
    if bpy is None:
        print(f"builders: {len(BUILDERS)} components registered "
              f"(Blender not available — registry only)")
        print(sorted(BUILDERS))
    else:
        print(summary())
