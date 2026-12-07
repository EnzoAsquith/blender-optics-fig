# -*- coding: utf-8 -*-
"""
component_geometry.py — 元件几何的单一事实源（layout_solver / builders / checks 共用）。

职责
  1. 载入 components_spec.json，给出每个元件的端口【局部位置】与【局部方向】。
  2. 给出每个元件的局部 AABB（用于间距/穿模检查）。
  3. 给出元件的光学类别（TURN / THRU / PLANE ...），决定姿态求解策略。
  4. 给出默认尺寸派生量（焦距、NA、EFL、层厚合计）。

零依赖：只用 numpy。可在 Blender 内外同时 import（不 import bpy）。

约定
  - 单位 mm，右手系，+Z 上，主光轴 +X（见 components_spec.meta）。
  - 端口方向是**轴线**（双向）：光束可沿 +dir 或 -dir 传播；符号由
    “光束从 to 端口进入元件 / 从 from 端口离开元件”的几何规则决定，
    见 layout_solver.signed_axis()。
"""
from __future__ import annotations

import io
import json
import os

import numpy as np

from optics_kb.paths import COMPONENTS_SPEC

SPEC_PATH = COMPONENTS_SPEC


def load_spec(path: str = SPEC_PATH) -> dict:
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


SPEC = load_spec()
COMPS = {c["id"]: c for c in SPEC["components"]}

#: v1.2.0 初始 27 元件基线集合（供语料缺口消减统计与 --new-only 增量缩略图筛选复用）
BASELINE_V12_COMPONENTS: frozenset[str] = frozenset({
    "beam_dump", "bs_cube", "bs_plate", "camera_ccd", "delay_line",
    "detector_photodiode", "dichroic_mirror", "laser_source",
    "lens_biconvex", "lens_cylindrical", "lens_plano_convex",
    "mirror_flat_45", "multilayer_sample", "oap_mirror", "objective_lens",
    "pinhole", "polarizer", "prism_retroreflector", "sample_stage",
    "spectrometer", "thz_emitter_pca", "thz_filter", "thz_lens",
    "waveplate_half", "waveplate_quarter", "wire_grid_polarizer",
    "znte_crystal",
})

# ---------------------------------------------------------------- 类别
#: 反射/分束面姿态由 (in, out) 角平分线反解，允许任意折转角
TURN_BISECTOR = {"mirror_flat_45", "oap_mirror", "bs_plate", "dichroic_mirror"}
#: 立方体分束膜锁在 45° 对角面 → 折转必须恰好 90°
TURN_RIGID = {"bs_cube"}
#: 回射器：in/out 反向，姿态只锁一条轴
RETRO = {"prism_retroreflector"}
#: 只有法向端口（样品面），姿态由入射/出射求bisector或垂直
PLANE = {"sample_stage", "multilayer_sample"}

# ---------------------------------------------------------------- 尺寸派生


def dims(cid: str) -> dict:
    """default_dims（缺省补空 dict）。"""
    return COMPS[cid].get("default_dims", {})


def focal_length(cid: str) -> float | None:
    d = dims(cid)
    for k in ("focal_length", "EFL"):
        if k in d:
            return float(d[k])
    return None


def na(cid: str) -> float | None:
    d = dims(cid)
    return float(d["NA"]) if "NA" in d else None


def stack_height(cid: str) -> float:
    """多层膜样品：各层 display_thickness 之和（mm）。"""
    layers = COMPS[cid].get("layers", [])
    return float(sum(float(l.get("display_thickness", 0.0)) for l in layers))


def layer_table(cid: str) -> list:
    return COMPS[cid].get("layers", [])


def is_to_scale(cid: str) -> bool:
    return bool(COMPS[cid].get("thickness_to_scale", True))


def is_unidirectional(cid: str) -> bool:
    c = COMPS[cid]
    if c.get("unidirectional"):
        return True
    return bool(c.get("layout_constraints", {}).get("unidirectional", False))


# ---------------------------------------------------------------- 端口
def ports(cid: str) -> dict:
    return COMPS[cid].get("ports", {})


def port_kind(cid: str, port: str) -> str:
    p = ports(cid).get(port)
    if p is None:
        return "propagation"
    return p.get("kind", "propagation")


def port_dir_local(cid: str, port: str, handedness: str = "rh") -> np.ndarray:
    """端口局部方向（单位向量）。OAP 的 collimated 随 handedness 翻 -Z。"""
    p = ports(cid).get(port)
    if p is None:
        raise KeyError(f"{cid}: no port '{port}' (have {sorted(ports(cid))})")
    d = np.array(p["dir"], dtype=float)
    if cid == "oap_mirror" and port == "collimated" and handedness == "lh":
        d = -d
    return d / np.linalg.norm(d)


def _t(cid: str) -> float:
    """主厚度（沿光轴），用于端口内缩。"""
    d = dims(cid)
    for k in ("center_thickness", "thickness", "depth"):
        if k in d:
            return float(d[k])
    return 0.0


def port_pos_local(cid: str, port: str) -> np.ndarray:
    """端口在元件局部坐标系中的位置（mm）。

    与 components_spec 的 `origin` 定义严格一致：
      - 透镜/波片/偏振片：origin=几何中心 → in/out 在 ±t/2（沿 +X）
      - 反射镜/OAP/薄分束片：origin=反射面中心 → 所有端口都在原点（同一点）
      - 分束立方：origin=立方中心 → in/transmit 在 ∓/±半边长，reflect 在 +Z 面中心
      - 物镜：origin=镜筒上端面中心 → 入瞳在原点，前鼻在 -Z 方向 barrel_length 处
      - 多层膜：origin=衬底底面 → sample_plane 在堆叠顶面
    """
    p_spec = ports(cid).get(port, {})
    if isinstance(p_spec, dict) and "pos" in p_spec and len(p_spec["pos"]) == 3:
        return np.array(p_spec["pos"], dtype=float)
    if cid in ("laser_source",):
        return np.zeros(3)                      # origin = 出光口
    if cid in ("lens_plano_convex", "lens_biconvex", "lens_cylindrical"):
        h = _t(cid) / 2.0
        return {"in": np.array([-h, 0, 0]), "out": np.array([h, 0, 0])}.get(
            port, np.zeros(3))
    if cid in ("polarizer", "waveplate_half", "waveplate_quarter",
               "thz_lens", "thz_filter", "wire_grid_polarizer"):
        h = _t(cid) / 2.0
        return {"in": np.array([-h, 0, 0]), "out": np.array([h, 0, 0])}.get(
            port, np.zeros(3))
    if cid == "pinhole":
        h = float(dims(cid).get("thickness", 0.2)) / 2.0
        return {"in": np.array([-h, 0, 0]), "out": np.array([h, 0, 0])}.get(
            port, np.zeros(3))
    if cid in ("znte_crystal",):
        h = float(dims(cid).get("thickness", 2)) / 2.0
        return {"in": np.array([-h, 0, 0]), "out": np.array([h, 0, 0]),
                "probe": np.array([h, 0, 0])}.get(port, np.zeros(3))
    if cid == "thz_emitter_pca":
        h = float(dims(cid).get("chip", [6, 6, 0.5])[0]) / 2.0
        return {"in": np.array([-h, 0, 0]), "out": np.array([h, 0, 0])}.get(
            port, np.zeros(3))
    if cid in TURN_BISECTOR or cid in TURN_RIGID:
        if cid == "bs_cube":
            h = float(dims(cid).get("cube", [20, 20, 20])[0]) / 2.0
            return {"in": np.array([-h, 0, 0]),
                    "transmit": np.array([h, 0, 0]),
                    "reflect": np.array([0, 0, h])}.get(port, np.zeros(3))
        return np.zeros(3)                      # 薄片/镜面：端口都交于原点
    if cid == "prism_retroreflector":
        # 回射带横向偏移：out 与 in 平行反向、沿 +Y 偏 6 mm
        return {"in": np.zeros(3),
                "out": np.array([0, 6.0, 0])}.get(port, np.zeros(3))
    if cid == "objective_lens":
        L = float(dims(cid).get("barrel_length", 36))
        return {"entrance_pupil": np.zeros(3),
                "nose": np.array([0, 0, -L])}.get(port, np.zeros(3))
    if cid == "sample_stage":
        return np.zeros(3)                      # origin = 承载面中心
    if cid == "multilayer_sample":
        return np.array([0.0, 0.0, stack_height(cid)])   # 顶面
    if cid == "detector_photodiode":
        # in 在光敏面中心；gate 在筒侧 +Y
        r = float(dims(cid).get("body_diameter", 24)) / 2.0
        return {"in": np.zeros(3), "gate": np.array([0.0, r, 0.0])}.get(
            port, np.zeros(3))
    if cid == "delay_line":
        # 双镜折返：out 与 in 同向，横向平移 lateral_shift（局域 +Y）
        sh = float(dims(cid).get("lateral_shift", 60))
        return {"in": np.zeros(3), "out": np.array([0.0, sh, 0.0]),
                "travel_axis": np.zeros(3)}.get(port, np.zeros(3))
    if cid in ("camera_ccd", "spectrometer", "beam_dump"):
        return np.zeros(3)
    return np.zeros(3)


def is_outward_port(cid: str, port: str, tol: float = 1e-9) -> int:
    """端口在元件“外侧”时的外法向符号：+1 表示轴指向元件外部。

    只用于零偏移端口退化为 +1；真正的符号由 layout_solver 的
    “光束进入/离开元件”规则决定。
    """
    p = port_pos_local(cid, port)
    d = port_dir_local(cid, port)
    dot = float(np.dot(p, d))
    if abs(dot) <= tol:
        return 1
    return 1 if dot > 0 else -1


def port_class(cid: str) -> str:
    """元件的光学类别，决定姿态求解分支。"""
    if cid in TURN_RIGID:
        return "TURN_RIGID"
    if cid in TURN_BISECTOR:
        return "TURN_BISECTOR"
    if cid in RETRO:
        return "RETRO"
    if cid in PLANE:
        return "PLANE"
    return "THRU"


def propagation_port_dirs(cid: str, handedness: str = "rh") -> dict:
    """{port: local dir}，只含 kind=propagation 的端口。"""
    out = {}
    for name in ports(cid):
        if port_kind(cid, name) != "propagation":
            continue
        out[name] = port_dir_local(cid, name, handedness)
    return out


# ---------------------------------------------------------------- AABB
#: 圆盘类 primitive 的轴向：默认沿局部 X；物镜筒沿 Z（端口方向为 -Z）。
_AXIS_Z_COMPONENTS = {"objective_lens"}


def _prim_aabb(prim: dict, axis: str = "x") -> tuple[np.ndarray, np.ndarray]:
    t = prim.get("type")
    if t == "box":
        s = np.array(prim.get("size", [10, 10, 10]), dtype=float)
        return -s / 2.0, s / 2.0
    if t == "cylinder":
        r = float(prim.get("r", 5))
        h = float(prim.get("depth", 5))
        half = np.array([h, 2 * r, 2 * r], dtype=float) / 2.0
        if axis == "z":
            half = np.array([2 * r, 2 * r, h], dtype=float) / 2.0
        return -half, half
    if t == "cone":
        r = max(float(prim.get("r1", 5)), float(prim.get("r2", 5)))
        h = float(prim.get("depth", 5))
        half = np.array([h, 2 * r, 2 * r], dtype=float) / 2.0
        if axis == "z":
            half = np.array([2 * r, 2 * r, h], dtype=float) / 2.0
        return -half, half
    if t == "torus":
        R = float(prim.get("major_r", 10)) + float(prim.get("minor_r", 2))
        rr = float(prim.get("minor_r", 2))
        half = np.array([2 * rr, 2 * R, 2 * R], dtype=float) / 2.0
        if axis == "z":
            half = np.array([2 * R, 2 * R, 2 * rr], dtype=float) / 2.0
        return -half, half
    if t == "annulus":
        ro = float(prim.get("r_out", 12.5))
        h = float(prim.get("depth", 0.2))
        return np.array([-h / 2, -ro, -ro]), np.array([h / 2, ro, ro])
    if t == "hemisphere":
        r = float(prim.get("r", 3))
        return np.array([0, -r, -r]), np.array([r, r, r])
    if t == "paraboloid_section":
        a = 12.5
        return np.array([-a / 2, -a, -a]), np.array([a / 2, a, a])
    if t == "tetrahedron_corner":
        # 顶点在 origin：包围盒只有第一象限
        return np.zeros(3), np.array([25.0, 25.0, 19.0])
    if t == "wire_array":
        n = float(prim.get("count", 60))
        pitch = float(prim.get("pitch", 0.5))
        w = min(n * pitch, 30.0)
        return np.array([-1.5, -w / 2, -w / 2]), np.array([1.5, w / 2, w / 2])
    if t == "layer_stack":
        return np.zeros(3), np.array([5, 5, 5])
    return np.array([-5, -5, -5]), np.array([5, 5, 5])


#: 局部 AABB 覆盖：spec 的 primitives 只给尺寸不给偏移，这里补“本体相对 origin
#: 的实际位置”。约定与 port_convention 一致：光沿 port.dir 传播，所以
#:   - 出光口/入射窗为 origin 的器件（激光、探测器、相机、光谱仪）本体落在 -dir 侧；
#:   - 物镜筒沿 -Z 向下；折返式延迟线本体位于 in/out 两端口之间及下方导轨。
AABB_OVERRIDE = {
    "laser_source":       ((-60, -20, -20), (0, 20, 20)),
    "detector_photodiode": ((-2, -12, -12), (50, 12, 12)),
    "camera_ccd":         ((-2, -20, -15), (42, 20, 15)),
    "spectrometer":       ((-1, -20, -15), (62, 20, 15)),
    "objective_lens":     ((-12, -12, -36), (12, 12, 0)),
    "delay_line":         ((-20, -9, -14), (20, 69, 9)),
    "thz_emitter_pca":    ((-3, -3, -3), (3, 3, 3)),
    # spec 注明“外壳/夹持件可省略”，这里按不带外壳的实际几何记
    "bs_cube":            ((-10, -10, -10), (10, 10, 10)),
    "oap_mirror":         ((-1.5, -12.5, -12.5), (1.5, 12.5, 12.5)),
    "mirror_flat_45":     ((-2, -12.5, -12.5), (2, 12.5, 12.5)),
    "dichroic_mirror":    ((-1.5, -12.5, -12.5), (1.5, 12.5, 12.5)),
    "znte_crystal":       ((-1, -5, -5), (1, 5, 5)),
}


def aabb_local(cid: str) -> tuple[np.ndarray, np.ndarray]:
    """元件局部 AABB（mm）。优先读取 spec.layout_constraints.aabb_local_mm 或 AABB_OVERRIDE。"""
    lc_aabb = COMPS[cid].get("layout_constraints", {}).get("aabb_local_mm")
    if isinstance(lc_aabb, dict) and "lo" in lc_aabb and "hi" in lc_aabb:
        return np.array(lc_aabb["lo"], dtype=float), np.array(lc_aabb["hi"], dtype=float)
    if cid in AABB_OVERRIDE:
        lo, hi = AABB_OVERRIDE[cid]
        return np.array(lo, dtype=float), np.array(hi, dtype=float)
    if cid == "multilayer_sample":
        fp = dims(cid).get("footprint", [10, 10])
        h = stack_height(cid)
        return np.array([-fp[0] / 2, -fp[1] / 2, 0.0]), \
            np.array([fp[0] / 2, fp[1] / 2, h])
    prims = COMPS[cid].get("geometry", {}).get("primitives", [])
    axis = "z" if cid in _AXIS_Z_COMPONENTS else "x"
    lo = np.array([np.inf] * 3)
    hi = np.array([-np.inf] * 3)
    for p in prims:
        a, b = _prim_aabb(p, axis)
        lo = np.minimum(lo, a)
        hi = np.maximum(hi, b)
    if not np.all(np.isfinite(lo)):
        return np.array([-5, -5, -5]), np.array([5, 5, 5])
    return lo, hi


def aabb_world(cid: str, pos: np.ndarray, R: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """旋转后的轴对齐包围盒：half' = |R|·half（对盒体是精确解，比 8 角点快一个量级）。"""
    lo, hi = aabb_local(cid)
    c = (lo + hi) / 2.0
    h = (hi - lo) / 2.0
    hw = np.abs(R) @ h
    wc = R @ c + pos
    return wc - hw, wc + hw


def half_extent_along(cid: str, R: np.ndarray, d: np.ndarray) -> float:
    """元件在方向 d 上的半投影长度（用于最小间距）。"""
    lo, hi = aabb_local(cid)
    corners = np.array([[x, y, z] for x in (lo[0], hi[0])
                        for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    w = corners @ R.T
    proj = w @ np.asarray(d, dtype=float)
    return float(max(abs(proj.min()), abs(proj.max())))


def body_center_local(cid: str) -> np.ndarray:
    lo, hi = aabb_local(cid)
    return (lo + hi) / 2.0


# ---------------------------------------------------------------- 材质
def material_hints() -> dict:
    """从单一事实源 references/materials_spec.json 返回全部正式材质的兼容视图。"""
    from optics_kb.core import materials as _mats  # noqa: PLC0415
    return _mats.all_compat_hints()


def resolve_material_name(name: str) -> str:
    """将材质名或别名解析为规范 ID。"""
    from optics_kb.core import materials as _mats  # noqa: PLC0415
    return _mats.resolve_name(name)


def materials_of(cid: str) -> list:
    """元件用到的材质名（去重、保序）。"""
    seen = []
    for p in COMPS[cid].get("geometry", {}).get("primitives", []):
        m = p.get("material")
        if m and m not in seen:
            seen.append(m)
    if cid == "multilayer_sample":
        for l in COMPS[cid].get("layers", []):
            m = l.get("material")
            if m and m not in seen:
                seen.append(m)
    return seen


# ---------------------------------------------------------------- 自检
def _selftest() -> None:
    assert len(COMPS) == 32, len(COMPS)
    for cid in COMPS:
        lo, hi = aabb_local(cid)
        assert np.all(hi >= lo), cid
        for port in ports(cid):
            p = port_pos_local(cid, port)
            assert p.shape == (3,), (cid, port)
            d = port_dir_local(cid, port)
            assert abs(np.linalg.norm(d) - 1) < 1e-9, (cid, port)
        assert materials_of(cid), cid
    print(f"component_geometry OK: {len(COMPS)} components")


if __name__ == "__main__":
    _selftest()
