# -*- coding: utf-8 -*-
"""
tests/test_materials.py — 单一光学材质数据源、物理合法性及 Blender 5.1+ PBR 节点验收测试。

用法：
  python tests/test_materials.py
  pytest tests/test_materials.py
  blender -b --python-exit-code 1 -P tests/test_materials.py
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from optics_kb.blender import stacks  # noqa: E402
from optics_kb.core import component_geometry as cg  # noqa: E402
from optics_kb.core import materials as mats_db  # noqa: E402
from optics_kb.core import optics_math as om  # noqa: E402
from optics_kb.core.utils import find_blender, run_blender_script  # noqa: E402
from optics_kb.paths import COMPONENTS_SPEC, MATERIALS_SPEC, SCHEMAS_DIR, SPECS_DIR  # noqa: E402

EXPECTED_15_GAP_MATERIALS = {
    "coating_ito_dichroic",
    "crystal_tgg_yig",
    "semiconductor_ingaas_mct",
    "dielectric_ta2o5",
    "crystal_linbo3_single",
    "dielectric_tio2",
    "crystal_bbo_lbo",
    "crystal_calcite_yvo4",
    "crystal_ktp_ppktp",
    "dielectric_si3n4",
    "glass_ule_zerodur",
    "oil_immersion_index",
    "crystal_gap_gaas_eo",
    "crystal_teo2_ao",
    "glass_caf2_znse_kbr",
}


def test_materials_schema_validation():
    import jsonschema

    schema_path = os.path.join(SCHEMAS_DIR, "materials.schema.json")
    with open(schema_path, encoding="utf-8") as sf:
        schema = json.load(sf)
    doc = mats_db.load_materials_doc(MATERIALS_SPEC)
    validator = jsonschema.Draft202012Validator(schema)
    errs = [f"{list(e.path)}: {e.message}" for e in validator.iter_errors(doc)]
    assert not errs, f"materials_spec.json failed schema validation: {errs[:5]}"


def test_all_15_gap_materials_and_30_total_registered():
    mats = mats_db.materials_map()
    assert len(mats) == 30, f"Expected 30 registered materials, got {len(mats)}"
    missing = EXPECTED_15_GAP_MATERIALS - set(mats.keys())
    assert not missing, f"Missing gap materials: {sorted(missing)}"

    with open(COMPONENTS_SPEC, encoding="utf-8") as f:
        comp_doc = json.load(f)
    mh_meta = comp_doc["meta"]["material_hints"]
    assert mh_meta.get("$ref") == "materials_spec.json", (
        f"components_spec.meta.material_hints must reference materials_spec.json, got {mh_meta}"
    )
    assert set(mats_db.material_hints_view().keys()) == set(mats.keys())
    assert set(cg.material_hints().keys()) == set(mats.keys())


def test_physics_and_pbr_bounds():
    mats = mats_db.materials_map()
    for mid, spec in mats.items():
        phy = spec["physics"]
        pbr = spec["pbr"]

        assert phy.get("source", "").strip(), f"{mid}: missing physics.source"
        assert phy.get("transparent_band_um", "").strip(), f"{mid}: missing physics.transparent_band_um"

        if "n_default" in phy:
            assert float(phy["n_default"]) >= 1.0, f"{mid}: n_default < 1.0"
        for wl_key, val in (phy.get("n_by_wavelength") or {}).items():
            if isinstance(val, dict):
                for pk, pv in val.items():
                    assert float(pv) >= 1.0, f"{mid}@{wl_key}.{pk} = {pv} < 1.0"
            else:
                assert float(val) >= 1.0, f"{mid}@{wl_key} = {val} < 1.0"

        if phy["birefringent"]:
            by_wl = phy.get("n_by_wavelength") or {}
            assert any(isinstance(v, dict) for v in by_wl.values()), (
                f"{mid}: birefringent=true must provide n_o/n_e or n_x/n_y/n_z"
            )

        rgb = pbr["base_color"]
        assert len(rgb) == 3 and all(0.0 <= float(c) <= 1.0 for c in rgb), (
            f"{mid}: invalid base_color {rgb}"
        )
        for fld in ("metallic", "roughness", "transmission_weight"):
            v = float(pbr[fld])
            assert 0.0 <= v <= 1.0, f"{mid}: {fld}={v} out of [0, 1]"
        if "alpha" in pbr:
            assert 0.0 <= float(pbr["alpha"]) <= 1.0, f"{mid}: alpha out of [0, 1]"
        if "coat_weight" in pbr:
            assert 0.0 <= float(pbr["coat_weight"]) <= 1.0, f"{mid}: coat_weight out of [0, 1]"

        assert float(pbr["ior"]) >= 1.0, f"{mid}: pbr.ior < 1.0"
        assert float(pbr["visual_ior"]) >= 1.0, f"{mid}: pbr.visual_ior < 1.0"
        assert isinstance(pbr["transparent_shadow"], bool), f"{mid}: transparent_shadow not bool"


def test_aliases_and_legacy_tech_debt_fixed():
    # 1. Alias resolution
    assert mats_db.resolve_name("dichroic_coating") == "coating_ito_dichroic"
    assert mats_db.resolve_name("phc_ta2o5") == "dielectric_ta2o5"
    assert mats_db.resolve_name("Ta2O5") == "dielectric_ta2o5"
    assert mats_db.resolve_name("phc_sio2") == "glass_SiO2"
    assert mats_db.resolve_name("SiO2") == "glass_SiO2"
    assert mats_db.resolve_name("ito") == "coating_ito_dichroic"
    assert mats_db.resolve_name("silicon") == "glass_Si"

    # Unknown material raises KeyError
    try:
        mats_db.resolve_name("nonexistent_unobtanium")
        raise AssertionError("Unknown material should raise KeyError")
    except KeyError as exc:
        assert "Available" in str(exc)

    # 2. dichroic_mirror updated in components_spec.json
    with open(COMPONENTS_SPEC, encoding="utf-8") as f:
        comp_doc = json.load(f)
    dm = next(c for c in comp_doc["components"] if c["id"] == "dichroic_mirror")
    plate = next(p for p in dm["geometry"]["primitives"] if p["name"] == "plate")
    assert plate["material"] == "coating_ito_dichroic"

    # 3. specs/fig1_device.yaml and stacks.fig1_layers() use dielectric_ta2o5 & glass_SiO2
    import yaml  # noqa: PLC0415

    with open(os.path.join(SPECS_DIR, "fig1_device.yaml"), encoding="utf-8") as f:
        fig1_spec = yaml.safe_load(f)
    layers_yaml = stacks.expand_layers(fig1_spec["source"]["layers"])
    mats_yaml = {l["material"] for l in layers_yaml}
    assert "dielectric_ta2o5" in mats_yaml and "glass_SiO2" in mats_yaml
    assert "phc_ta2o5" not in mats_yaml and "phc_sio2" not in mats_yaml

    layers_py = stacks.expand_layers(stacks.fig1_layers())
    mats_py = {l["material"] for l in layers_py}
    assert "dielectric_ta2o5" in mats_py and "glass_SiO2" in mats_py
    assert "phc_ta2o5" not in mats_py and "phc_sio2" not in mats_py

    # 4. Every component primitive & layer material exists in single source
    for c in comp_doc["components"]:
        for prim in c["geometry"]["primitives"]:
            m = prim.get("material")
            if m and not (prim.get("type") == "layer_stack" and m == "layer_list"):
                assert mats_db.has_material(m), f"{c['id']}.{prim.get('name')}: unregistered material {m}"
        for lyr in c.get("layers", []):
            assert mats_db.has_material(lyr["material"]), f"{c['id']} layer: unregistered {lyr['material']}"


def test_optics_math_material_ior_and_fresnel():
    # Isotropic materials
    assert abs(om.material_ior("glass_NBK7", 532) - 1.5195) < 1e-4
    assert abs(om.material_ior("dielectric_ta2o5", 800) - 2.104) < 1e-3
    assert abs(om.material_ior("dielectric_si3n4", 1550) - 1.996) < 1e-3
    assert abs(om.material_ior("dielectric_tio2", 532) - 2.42) < 1e-2
    assert abs(om.material_ior("oil_immersion_index", 546) - 1.518) < 1e-3

    # Birefringent uniaxial (LiNbO3, BBO, Calcite, TeO2)
    no_ln = om.material_ior("crystal_linbo3_single", 1550, polarization="o")
    ne_ln = om.material_ior("crystal_linbo3_single", 1550, polarization="e")
    assert no_ln > ne_ln and abs(no_ln - 2.211) < 1e-3 and abs(ne_ln - 2.138) < 1e-3

    no_bbo = om.material_ior("crystal_bbo_lbo", 800, polarization="o")
    ne_bbo = om.material_ior("crystal_bbo_lbo", 800, polarization="e")
    assert no_bbo > ne_bbo and abs(no_bbo - 1.660) < 1e-3

    # Biaxial (KTP/PPKTP)
    nx_ktp = om.material_ior("crystal_ktp_ppktp", 1064, polarization="x")
    nz_ktp = om.material_ior("crystal_ktp_ppktp", 1064, polarization="z")
    assert nz_ktp > nx_ktp and abs(nz_ktp - 1.830) < 1e-3

    # Alias + Fresnel reflection
    r_nbk7 = om.fresnel_R_material("air", "glass_NBK7", wavelength_nm=532)
    assert abs(r_nbk7 - ((1.5195 - 1.0) / (1.5195 + 1.0)) ** 2) < 1e-9
    r_alias = om.fresnel_R_material("air", "Ta2O5", wavelength_nm=800)
    r_canon = om.fresnel_R_material("air", "dielectric_ta2o5", wavelength_nm=800)
    assert abs(r_alias - r_canon) < 1e-12


def _verify_blender_nodes_in_process() -> None:
    import bpy
    from optics_kb.blender import builders

    all_mats = mats_db.materials_map()
    all_aliases = mats_db.aliases_map()

    for mid, spec in all_mats.items():
        m = builders.material(mid)
        assert m is not None and m.use_nodes, f"{mid}: Blender material missing node tree"
        nt = m.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        assert bsdf is not None, f"{mid}: missing Principled BSDF"
        pbr = spec["pbr"]
        assert abs(float(bsdf.inputs["IOR"].default_value) - float(pbr["visual_ior"])) < 1e-4, (
            f"{mid}: BSDF IOR mismatch"
        )
        if pbr["transparent_shadow"]:
            types = {n.type for n in nt.nodes}
            assert {"LIGHT_PATH", "BSDF_TRANSPARENT", "MIX_SHADER"}.issubset(types), (
                f"{mid}: transparent_shadow=True missing LightPath/Transparent/Mix nodes ({types})"
            )
        ms = stacks._get_or_make_mat(mid)
        assert ms is not None and ms.use_nodes, f"{mid}: stacks._get_or_make_mat failed"

    for alias, target in all_aliases.items():
        m_alias = builders.material(alias)
        m_target = builders.material(target)
        assert m_alias == m_target, f"alias {alias} -> {target} did not reuse canonical material"
        ms_alias = stacks._get_or_make_mat(alias)
        assert ms_alias.name == f"StackMat_{target}", f"stacks alias {alias} mismatch: {ms_alias.name}"

    # Verify unknown material fails cleanly
    try:
        builders.material("no_such_optical_material")
        raise AssertionError("builders.material should raise KeyError for unknown material")
    except KeyError:
        pass


def test_blender_build_all_30_materials_and_aliases():
    try:
        import bpy  # noqa: F401
        in_blender = True
    except Exception:
        in_blender = False

    if in_blender:
        _verify_blender_nodes_in_process()
        return

    blender_exe = find_blender()
    if not blender_exe or not os.path.isfile(blender_exe):
        print("SKIP Blender shader test: Blender executable not found")
        return

    script = f"""# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, {json.dumps(ROOT)})
from tests.test_materials import _verify_blender_nodes_in_process
_verify_blender_nodes_in_process()
print("BLENDER_MATERIALS_OK")
"""
    rc, out = run_blender_script(script)
    assert rc == 0 and "BLENDER_MATERIALS_OK" in out, f"Blender material node test failed (rc={rc}):\n{out[-1500:]}"


def main() -> int:
    tests = [
        test_materials_schema_validation,
        test_all_15_gap_materials_and_30_total_registered,
        test_physics_and_pbr_bounds,
        test_aliases_and_legacy_tech_debt_fixed,
        test_optics_math_material_ior_and_fresnel,
        test_blender_build_all_30_materials_and_aliases,
    ]
    fails = []
    for fn in tests:
        try:
            fn()
            print(f"  ok   {fn.__name__}")
        except Exception as exc:
            print(f"  FAIL {fn.__name__}: {exc}")
            fails.append((fn.__name__, str(exc)))
    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print(f"ALL MATERIAL CHECKS PASSED ({len(mats_db.materials_map())} materials, {len(mats_db.aliases_map())} aliases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
