# -*- coding: utf-8 -*-
"""
builders.py — 把 components_spec.json 从“描述”变成“可实例化代码”（A2）。

对外接口
    build(component_id, params=None, anchor=(0,0,0)) -> list[bpy.types.Object]
    BUILDERS: dict[str, Callable]        # 27 个元件全覆盖
    ports_world(objs) -> {port: (pos, dir)}

设计
  * 几何**由 spec 的 primitives 驱动**（单一事实源），不是另写一套 27 个硬编码函数；
    只有 spec 里不足以表达形态的 5 个元件（多层膜、OAP、线栅、回射器、延迟线）
    有专用装配函数。
  * 本模块在 Blender 外也可 import（bpy 缺失时置 None），
    这样 `python -c "import builders; assert len(builders.BUILDERS)==27"` 能跑。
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


def material(name: str):
    """按 components_spec.meta.material_hints 建 PBR 材质（带缓存）。"""
    if bpy is None:
        raise RuntimeError("material() needs Blender")
    if name in _MAT_CACHE and name in bpy.data.materials:
        return _MAT_CACHE[name]
    hints = cg.material_hints().get(name, {})
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = _bsdf(m)
    base = tuple(hints.get("base", [0.6, 0.6, 0.62]))
    _set_input(bsdf, ["Base Color"], (*base, 1.0))
    _set_input(bsdf, ["Metallic"], float(hints.get("metallic", 0.0)))
    _set_input(bsdf, ["Roughness"], float(hints.get("roughness", 0.35)))
    if "IOR" in hints:
        _set_input(bsdf, ["IOR"], float(hints["IOR"]))
    tr = hints.get("transmission")
    if tr is not None:
        _set_input(bsdf, ["Transmission Weight", "Transmission"], float(tr))
    # spec 里出现但 material_hints 未收录的几个名字
    extra = {
        "dichroic_coating": dict(base=(0.30, 0.55, 0.92), metallic=0.6,
                                 roughness=0.15, transmission=0.35),
        "sample_material": dict(base=(0.86, 0.86, 0.84), roughness=0.45),
        "window_red": dict(base=(0.55, 0.06, 0.06), roughness=0.25,
                           transmission=0.2),
        "layer_list": dict(base=(0.7, 0.7, 0.7), roughness=0.4),
        "glass_Si": dict(base=(0.22, 0.22, 0.24), roughness=0.05, IOR=3.47),
    }
    if name in extra and name not in cg.material_hints():
        e = extra[name]
        _set_input(bsdf, ["Base Color"], (*e["base"], 1.0))
        _set_input(bsdf, ["Roughness"], e.get("roughness", 0.35))
        if "metallic" in e:
            _set_input(bsdf, ["Metallic"], e["metallic"])
        if "transmission" in e:
            _set_input(bsdf, ["Transmission Weight", "Transmission"], e["transmission"])
        if "IOR" in e:
            _set_input(bsdf, ["IOR"], e["IOR"])
    _MAT_CACHE[name] = m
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
        mat = material(matname) if matname and matname not in ("layer_list",) else None
        if mat is None and matname == "layer_list":
            mat = material("layer_list")
        if mat is None:
            mat = material("metal_aluminum")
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
                                                                  "layer_list")))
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


SPECIAL = {
    "multilayer_sample": _b_multilayer,
    "oap_mirror": _b_oap,
    "delay_line": _b_delay,
    "objective_lens": _b_objective,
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
