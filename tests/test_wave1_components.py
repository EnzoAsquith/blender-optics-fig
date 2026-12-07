# -*- coding: utf-8 -*-
"""
tests/test_wave1_components.py — Wave 1 新增 5 个高频光学元件（27 -> 32, v1.3.0）综合验收测试。

覆盖：
  1. Schema 与单一数据源校验（references/components_spec.json + references/materials_spec.json）
  2. 端口归一化、局部坐标系与 AABB 合法性校验
  3. single_mode_fiber_patch 双模式语义（mode='patch' 3D Bezier 避障路由 + mode='spool' 光纤盘绕卷）
  4. optical_isolator 单向传输语义（正向通过 + 反向接入/反向极性触发 E_ISOLATOR_REVERSE）
  5. layout_solver + checks/physics.py 端到端集成（含 5 套原有自由空间模板零回归）
  6. Blender 5.1 无头建模验证（双 LOD 面数预算、patch/spool/多段 Bezier、隔离器方向箭头几何体、scene_builder）

用法：
  python tests/test_wave1_components.py
  pytest tests/test_wave1_components.py -v
"""
from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from optics_kb.checks import physics
from optics_kb.core import component_geometry as cg
from optics_kb.core import layout_solver as ls
from optics_kb.core import materials as mat_reg
from optics_kb.core.utils import find_blender
from optics_kb.paths import COMPONENTS_SPEC, SCHEMAS_DIR

WAVE1_IDS = [
    "single_mode_fiber_patch",
    "optical_filter_bandpass_notch",
    "fiber_collimator",
    "aspheric_achromatic_lens",
    "optical_isolator",
]


def _load_spec() -> dict:
    with open(COMPONENTS_SPEC, encoding="utf-8") as f:
        return json.load(f)


def test_wave1_schema_and_single_source_materials():
    """1. 32 元件注册、Schema 校验通过，且所有材质均来自标准材质注册表（无硬编码）。"""
    import jsonschema

    spec = _load_spec()
    with open(os.path.join(SCHEMAS_DIR, "components.schema.json"), encoding="utf-8") as sf:
        schema = json.load(sf)

    jsonschema.Draft202012Validator(schema).validate(spec)
    assert spec["meta"]["version"] == "1.3.0", f"expected version 1.3.0, got {spec['meta'].get('version')}"
    by_id = {c["id"]: c for c in spec["components"]}
    assert len(by_id) == 32, f"expected 32 components, got {len(by_id)}"

    canonical_mats = set(mat_reg.materials_map().keys())
    for cid in WAVE1_IDS:
        assert cid in by_id, f"missing Wave 1 component {cid}"
        comp = by_id[cid]
        prims = comp.get("geometry", {}).get("primitives", [])
        assert prims, f"{cid} missing geometry.primitives"
        for pdef in prims:
            m = pdef.get("material")
            if m is not None:
                assert m in canonical_mats, f"{cid}.{pdef.get('name')} uses unregistered material '{m}'"

    # 特殊语义字段检查
    iso = by_id["optical_isolator"]
    assert iso.get("unidirectional") is True
    assert cg.is_unidirectional("optical_isolator") is True
    assert iso["ports"]["in"].get("directionality") == "forward_only"
    assert iso["ports"]["out"].get("directionality") == "forward_only"

    fib = by_id["single_mode_fiber_patch"]
    assert set(fib.get("routing_modes", [])) == {"patch", "spool"}


def test_wave1_port_normalization_and_aabb():
    """2. 5 个新增元件端口方向严格单位化、局部坐标系一致、AABB 净空合法。"""
    for cid in WAVE1_IDS:
        ports = cg.ports(cid)
        assert "in" in ports and "out" in ports, f"{cid} missing in/out ports"
        lo, hi = cg.aabb_local(cid)
        dims = hi - lo
        assert all(d > 0.5 for d in dims), f"{cid} degenerate AABB: {dims}"
        for pname, pdef in ports.items():
            d = cg.port_dir_local(cid, pname)
            norm = float(np.linalg.norm(d))
            assert abs(norm - 1.0) < 1e-6, f"{cid}.{pname} non-unit dir norm={norm}"
            # 验证端口点落在 AABB 包络内（允许 0.5 mm 端面贴合容差）
            p = cg.port_pos_local(cid, pname)
            for axis in range(3):
                assert lo[axis] - 0.5 <= p[axis] <= hi[axis] + 0.5, (
                    f"{cid}.{pname} pos {p} outside AABB [{lo}, {hi}]"
                )


def test_wave1_inline_bench_with_fiber_spool():
    """3. 全套 Wave 1 元件直通光路（含 spool 光纤卷 + 正向光隔离器）求解与物理检查通过。"""
    tpl = {
        "id": "wave1_inline_fiber_bench",
        "nodes": [
            {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
            {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
            {"id": "ACH", "component": "aspheric_achromatic_lens", "position": [200, 0, 0]},
            {"id": "FLT", "component": "optical_filter_bandpass_notch", "position": [260, 0, 0]},
            {"id": "FC1", "component": "fiber_collimator", "position": [330, 0, 0]},
            {"id": "FIB", "component": "single_mode_fiber_patch", "mode": "spool", "position": [440, 0, 0]},
            {"id": "FC2", "component": "fiber_collimator", "position": [550, 0, 0]},
            {"id": "PD", "component": "detector_photodiode", "position": [630, 0, 0]},
        ],
        "beams": [
            {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b2", "from": "ISO", "from_port": "out", "to": "ACH", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b3", "from": "ACH", "from_port": "out", "to": "FLT", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b4", "from": "FLT", "from_port": "out", "to": "FC1", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b5", "from": "FC1", "from_port": "out", "to": "FIB", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b6", "from": "FIB", "from_port": "out", "to": "FC2", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b7", "from": "FC2", "from_port": "out", "to": "PD", "to_port": "in", "wavelength_nm": 1550},
        ],
    }
    lay = ls.solve_one(tpl)
    assert lay["feasible"], f"inline Wave 1 bench infeasible: {lay['conflicts']}"
    assert not lay["conflicts"]

    by_id = {n["id"]: n for n in lay["nodes"]}
    assert by_id["FIB"]["fiber_mode"] == "spool"
    assert by_id["ISO"]["unidirectional"] is True

    # 验证任意两元件 AABB 净空 >= 5.0 mm
    nlist = lay["nodes"]
    for i in range(len(nlist)):
        lo1, hi1 = np.array(nlist[i]["aabb"][0]), np.array(nlist[i]["aabb"][1])
        for j in range(i + 1, len(nlist)):
            lo2, hi2 = np.array(nlist[j]["aabb"][0]), np.array(nlist[j]["aabb"][1])
            gap = float(np.max(np.maximum(lo2 - hi1, lo1 - hi2)))
            assert gap >= 5.0 - 1e-6, f"gap {nlist[i]['id']}-{nlist[j]['id']} = {gap:.2f} mm < 5 mm"

    phys = physics.check_layout(lay)
    assert phys["ok"], f"physics check failed: {phys['errors']}"


def test_wave1_curved_bezier_fiber_routing_and_obstacle_avoidance():
    """4. single_mode_fiber_patch (mode='patch', route_bezier=True) 3D Bezier 曲线路由与避障测试。"""
    # 4a) 独立跨台面 U 形光纤互联：发射臂 (+X, y=0) 通过 3D Bezier 光纤连至接收臂 (-X, y=120, z=25)
    tpl_uturn = {
        "id": "wave1_curved_fiber_uturn",
        "nodes": [
            {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
            {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
            {"id": "FC1", "component": "fiber_collimator", "position": [200, 0, 0]},
            {"id": "PATCH", "component": "single_mode_fiber_patch", "mode": "patch", "route_bezier": True,
             "position": [240, 60, 12]},
            {"id": "FC2", "component": "fiber_collimator", "position": [200, 120, 25],
             "rotation_deg": [0, 0, 180]},
            {"id": "FLT", "component": "optical_filter_bandpass_notch", "position": [140, 120, 25]},
            {"id": "PD", "component": "detector_photodiode", "position": [70, 120, 25]},
        ],
        "beams": [
            {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b2", "from": "ISO", "from_port": "out", "to": "FC1", "to_port": "in", "wavelength_nm": 1550},
            {"id": "bf_in", "from": "FC1", "from_port": "out", "to": "PATCH", "to_port": "in", "wavelength_nm": 1550},
            {"id": "bf_out", "from": "PATCH", "from_port": "out", "to": "FC2", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b3", "from": "FC2", "from_port": "out", "to": "FLT", "to_port": "in", "wavelength_nm": 1550},
            {"id": "b4", "from": "FLT", "from_port": "out", "to": "PD", "to_port": "in", "wavelength_nm": 1550},
        ],
    }
    lay = ls.solve_one(tpl_uturn)
    assert lay["feasible"], f"U-turn curved fiber infeasible: {lay['conflicts']}"
    patch_node = next(n for n in lay["nodes"] if n["id"] == "PATCH")
    route = patch_node["fiber_route"]
    assert route["curved"] is True
    assert route["entry_tangent_err_deg"] < 0.01
    assert route["exit_tangent_err_deg"] < 0.01
    assert route["min_clearance_mm"] >= 5.0
    assert route["length_mm"] > 120.0

    phys = physics.check_layout(lay)
    assert phys["ok"], f"curved fiber physics check failed: {phys['errors']}"

    # 4b) 直线上存在障碍物 AABB：compute_fiber_bezier_route 自动升级为两段 C1 平滑避障曲线
    obstacle_aabb = (np.array([95.0, -20.0, -20.0]), np.array([125.0, 20.0, 20.0]))
    route_detour = ls.compute_fiber_bezier_route(
        p0=[0.0, 0.0, 0.0],
        t0=[1.0, 0.0, 0.0],
        p1=[220.0, 0.0, 0.0],
        t1=[1.0, 0.0, 0.0],
        obstacles=[obstacle_aabb],
        min_clearance=5.0,
    )
    assert len(route_detour["segments"]) == 2, "expected 2-segment C1 detour around inline obstacle"
    assert route_detour["min_clearance_mm"] >= 5.0, f"detour clearance too small: {route_detour['min_clearance_mm']}"
    assert route_detour["entry_tangent_err_deg"] < 0.01
    assert route_detour["exit_tangent_err_deg"] < 0.01


def test_wave1_optical_isolator_reverse_rejection():
    """5. optical_isolator 反向接入或反向极性必须被 layout_solver 与 physics_check 双重拦截。"""
    # 5a) 拓扑反向接入：激光射入 ISO.out，从 ISO.in 出射
    tpl_rev = {
        "id": "wave1_isolator_reverse_negative",
        "nodes": [
            {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
            {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
            {"id": "PD", "component": "detector_photodiode", "position": [220, 0, 0]},
        ],
        "beams": [
            {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "out", "wavelength_nm": 1064},
            {"id": "b2", "from": "ISO", "from_port": "in", "to": "PD", "to_port": "in", "wavelength_nm": 1064},
        ],
    }
    lay_rev = ls.solve_one(tpl_rev)
    assert not lay_rev["feasible"], "reversed optical_isolator must be rejected"
    codes = {c["code"] for c in lay_rev["conflicts"]}
    assert ls.E_ISOLATOR_REVERSE in codes, f"expected E_ISOLATOR_REVERSE, got {codes}"

    phys_rev = physics.check_layout(lay_rev)
    assert not phys_rev["ok"]
    assert "E_ISOLATOR_REVERSE" in {e["code"] for e in phys_rev["errors"]}

    # 5b) 极性反转负样本：端口名称正确 (in/out) 但器件被旋转 180° 倒装
    tpl_fwd = {
        "id": "wave1_isolator_polarity_test",
        "nodes": [
            {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
            {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
            {"id": "PD", "component": "detector_photodiode", "position": [220, 0, 0]},
        ],
        "beams": [
            {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "in", "wavelength_nm": 1064},
            {"id": "b2", "from": "ISO", "from_port": "out", "to": "PD", "to_port": "in", "wavelength_nm": 1064},
        ],
    }
    lay_fwd = ls.solve_one(tpl_fwd)
    assert lay_fwd["feasible"] and physics.check_layout(lay_fwd)["ok"]

    lay_flipped = copy.deepcopy(lay_fwd)
    for n in lay_flipped["nodes"]:
        if n["id"] == "ISO":
            n["ports"]["in"]["dir"] = [-x for x in n["ports"]["in"]["dir"]]
            n["ports"]["out"]["dir"] = [-x for x in n["ports"]["out"]["dir"]]
    phys_flip = physics.check_layout(lay_flipped)
    assert not phys_flip["ok"]
    assert "E_ISOLATOR_REVERSE" in {e["code"] for e in phys_flip["errors"]}


def test_existing_five_templates_no_regression():
    """6. 原有 5 套自由空间拓扑模板零回归校验。"""
    doc = ls.load_templates()
    assert len(doc["templates"]) == 5
    for tpl in doc["templates"]:
        lay = ls.solve_one(tpl)
        assert lay["feasible"], f"template {tpl['id']} regressed: {lay['conflicts']}"
        phys = physics.check_layout(lay)
        assert phys["ok"], f"template {tpl['id']} physics regressed: {phys['errors']}"


def test_wave1_blender_dual_lod_and_scene_builder():
    """7. Blender 5.1 无头校验：Wave 1 双 LOD 面数、patch/spool/多段 Bezier、隔离器方向箭头与 scene_builder。"""
    blender = find_blender()
    if not blender:
        print("  skip Blender executable not found (CI host without Blender)")
        return

    script = r"""
import json, sys, os
import bpy
sys.path.insert(0, os.getcwd())
from optics_kb.blender import builders, scene_builder
from optics_kb.core import layout_solver as ls
from optics_kb.core.utils import clear_blender_scene as clear_all, eval_blender_tris as eval_tris

wave1 = [
    "single_mode_fiber_patch",
    "optical_filter_bandpass_notch",
    "fiber_collimator",
    "aspheric_achromatic_lens",
    "optical_isolator",
]
stats = {}
for cid in wave1:
    clear_all()
    os_ = builders.build(cid, lod="schematic")
    ts = eval_tris(os_)
    clear_all()
    oh_ = builders.build(cid, lod="hero")
    th = eval_tris(oh_)
    assert 0 < ts <= 2000, f"{cid} schematic tris={ts}"
    assert ts < th <= 50000, f"{cid} hero tris={th} vs sch={ts}"
    stats[cid] = {"schematic": ts, "hero": th}

# 检查 single_mode_fiber_patch 的 spool 与多段 Bezier 模式
for mode_tag, params in (
    ("spool", {"mode": "spool"}),
    ("bezier_2seg", {"mode": "patch", "segments": [
        [[0, 0, 0], [40, 0, 0], [80, 50, 10], [110, 50, 10]],
        [[110, 50, 10], [140, 50, 10], [180, 0, 0], [220, 0, 0]],
    ]}),
):
    clear_all()
    o_s = builders.build("single_mode_fiber_patch", params=params, lod="schematic")
    t_s = eval_tris(o_s)
    clear_all()
    o_h = builders.build("single_mode_fiber_patch", params=params, lod="hero")
    t_h = eval_tris(o_h)
    assert 0 < t_s <= 2000, f"fiber {mode_tag} schematic tris={t_s}"
    assert t_s < t_h <= 50000, f"fiber {mode_tag} hero tris={t_h}"
    stats[f"fiber_{mode_tag}"] = {"schematic": t_s, "hero": t_h}

# 检查 optical_isolator 几何体包含方向箭头浮雕（箭杆 + 箭尖）
clear_all()
iso_objs = builders.build("optical_isolator", lod="hero")
iso_names = {ob.name for ob in iso_objs}
assert any("arrow_shaft" in n for n in iso_names), f"missing arrow_shaft in {iso_names}"
assert any("arrow_head" in n for n in iso_names), f"missing arrow_head in {iso_names}"

# 检查 scene_builder 完整构建曲线光纤 U 形光路场景
tpl_uturn = {
    "id": "wave1_scene_test",
    "nodes": [
        {"id": "L1", "component": "laser_source", "position": [0, 0, 0]},
        {"id": "ISO", "component": "optical_isolator", "position": [110, 0, 0]},
        {"id": "FC1", "component": "fiber_collimator", "position": [200, 0, 0]},
        {"id": "PATCH", "component": "single_mode_fiber_patch", "mode": "patch", "route_bezier": True,
         "position": [240, 60, 12]},
        {"id": "FC2", "component": "fiber_collimator", "position": [200, 120, 25], "rotation_deg": [0, 0, 180]},
        {"id": "PD", "component": "detector_photodiode", "position": [110, 120, 25]},
    ],
    "beams": [
        {"id": "b1", "from": "L1", "from_port": "out", "to": "ISO", "to_port": "in", "wavelength_nm": 1550},
        {"id": "b2", "from": "ISO", "from_port": "out", "to": "FC1", "to_port": "in", "wavelength_nm": 1550},
        {"id": "bf_in", "from": "FC1", "from_port": "out", "to": "PATCH", "to_port": "in", "wavelength_nm": 1550},
        {"id": "bf_out", "from": "PATCH", "from_port": "out", "to": "FC2", "to_port": "in", "wavelength_nm": 1550},
        {"id": "b3", "from": "FC2", "from_port": "out", "to": "PD", "to_port": "in", "wavelength_nm": 1550},
    ],
}
lay = ls.solve_one(tpl_uturn)
assert lay["feasible"]
res = scene_builder.build_scene_from_layout(lay, lod="schematic", resolution=(800, 600))
assert res["n_components"] == 6
assert res["n_beams"] == 3  # 2 个 fiber_coupling 零长耦合跳过，保留 3 条自由空间光束
print("WAVE1_BLENDER_OK " + json.dumps(stats))
"""
    proc = subprocess.run(
        [blender, "-b", "--python-exit-code", "1", "--python-expr", script],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, f"Blender check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "WAVE1_BLENDER_OK" in proc.stdout, f"missing marker in stdout:\n{proc.stdout}"


def main() -> int:
    tests = [
        test_wave1_schema_and_single_source_materials,
        test_wave1_port_normalization_and_aabb,
        test_wave1_inline_bench_with_fiber_spool,
        test_wave1_curved_bezier_fiber_routing_and_obstacle_avoidance,
        test_wave1_optical_isolator_reverse_rejection,
        test_existing_five_templates_no_regression,
        test_wave1_blender_dual_lod_and_scene_builder,
    ]
    for fn in tests:
        fn()
        print(f"  ok   {fn.__name__}")
    print(f"\nALL {len(tests)} WAVE 1 TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
