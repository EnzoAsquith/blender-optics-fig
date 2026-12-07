# -*- coding: utf-8 -*-
"""
optics_kb/core/materials.py — 光学材料物理层与 Blender 5.1+ PBR 渲染层单一数据源加载器。

职责：
  1. 从 references/materials_spec.json 载入全部正式光学材质与标准别名（零硬编码兜底）；
  2. 提供别名解析 resolve_name() / get_material()，确保 dichroic_coating、phc_ta2o5、
     phc_sio2、Ta2O5、SiO2 等历史/简称 100% 向后兼容；
  3. 提供物理折射率查询 get_ior(material_id, wavelength_nm=None, polarization='o')，
     支持各向同性与双折射晶体（n_o/n_e 或 n_x/n_y/n_z）；
  4. 提供兼容 components_spec.meta.material_hints 与 stacks.LAYER_STYLES 的只读视图。
"""
from __future__ import annotations

import io
import json
import re
from functools import lru_cache

from optics_kb.paths import MATERIALS_SPEC


@lru_cache(maxsize=4)
def load_materials_doc(path: str = MATERIALS_SPEC) -> dict:
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def clear_cache() -> None:
    load_materials_doc.cache_clear()


def materials_map(path: str = MATERIALS_SPEC) -> dict[str, dict]:
    return load_materials_doc(path)["materials"]


def aliases_map(path: str = MATERIALS_SPEC) -> dict[str, str]:
    return load_materials_doc(path).get("aliases", {})


def resolve_name(name: str, path: str = MATERIALS_SPEC) -> str:
    """将材质名或历史别名解析为规范 ID；未知名称抛出 KeyError。"""
    mats = materials_map(path)
    if name in mats:
        return name
    aliases = aliases_map(path)
    if name in aliases and aliases[name] in mats:
        return aliases[name]
    raise KeyError(
        f"Unknown optical material '{name}'. "
        f"Available ({len(mats)}): {sorted(mats)} | Aliases: {sorted(aliases)}"
    )


def has_material(name: str, path: str = MATERIALS_SPEC) -> bool:
    mats = materials_map(path)
    aliases = aliases_map(path)
    return name in mats or (name in aliases and aliases[name] in mats)


def get_material(name: str, path: str = MATERIALS_SPEC) -> tuple[str, dict]:
    """返回 (canonical_id, material_spec_dict)。"""
    cid = resolve_name(name, path)
    return cid, materials_map(path)[cid]


def get_pbr(name: str, path: str = MATERIALS_SPEC) -> dict:
    """返回 Blender 5.1+ PBR 参数字典。"""
    _, spec = get_material(name, path)
    return dict(spec["pbr"])


def _parse_wavelength_key_nm(key: str) -> float | None:
    """将 '532nm' 或 '1THz' 转为等效波长（nm）；无法解析返回 None。"""
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(nm|um|thz)\s*$", key, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit == "nm":
        return val
    if unit == "um":
        return val * 1000.0
    if unit == "thz" and val > 0:
        return 299792.458 / val
    return None


def _extract_pol_n(entry: float | dict, polarization: str = "o") -> float:
    if isinstance(entry, (int, float)):
        return float(entry)
    pol = polarization.lower()
    if pol in ("e", "ne", "n_e") and "n_e" in entry:
        return float(entry["n_e"])
    if pol in ("o", "no", "n_o") and "n_o" in entry:
        return float(entry["n_o"])
    for k in (f"n_{pol}", pol, "n_o", "n_y", "n_x", "n_z", "n_e"):
        if k in entry:
            return float(entry[k])
    raise KeyError(f"Cannot extract polarization '{polarization}' from {entry}")


def get_ior(
    name: str,
    wavelength_nm: float | None = None,
    polarization: str = "o",
    path: str = MATERIALS_SPEC,
) -> float:
    """查询材料的物理折射率 n(λ)。

    - 若提供 wavelength_nm，在 physics.n_by_wavelength 中按最近波长点查找；
    - 双折射晶体按 polarization ('o'/'e'/'x'/'y'/'z') 返回对应主折射率；
    - 金属若无实介质 n_default，则返回 pbr.ior 作为安全回退。
    """
    _, spec = get_material(name, path)
    phy = spec["physics"]
    by_wl = phy.get("n_by_wavelength") or {}
    if wavelength_nm is not None and by_wl:
        parsed = []
        for k, v in by_wl.items():
            wl = _parse_wavelength_key_nm(k)
            if wl is not None:
                parsed.append((abs(wl - float(wavelength_nm)), v))
        if parsed:
            parsed.sort(key=lambda item: item[0])
            return _extract_pol_n(parsed[0][1], polarization=polarization)
    if "n_default" in phy:
        if polarization.lower() in ("e", "x", "y", "z") and by_wl:
            first_val = next(iter(by_wl.values()))
            if isinstance(first_val, dict):
                return _extract_pol_n(first_val, polarization=polarization)
        return float(phy["n_default"])
    return float(spec["pbr"]["ior"])


def to_compat_hint(spec: dict) -> dict:
    """转为兼容旧版 components_spec.meta.material_hints 的字典结构（保留旧键 + 附完整 physics/pbr）。"""
    pbr = spec["pbr"]
    phy = spec["physics"]
    out = {
        "base": list(pbr["base_color"]),
        "metallic": pbr["metallic"],
        "roughness": pbr["roughness"],
        "IOR": pbr["ior"],
        "visual_ior": pbr["visual_ior"],
        "transmission": pbr["transmission_weight"],
        "transparent_shadow": pbr["transparent_shadow"],
        "label": spec["label"],
        "physics": phy,
        "pbr": pbr,
    }
    if "alpha" in pbr:
        out["alpha"] = pbr["alpha"]
    if "coat_weight" in pbr:
        out["coat_weight"] = pbr["coat_weight"]
    if "hex" in pbr:
        out["hex"] = pbr["hex"]
    return out


def all_compat_hints(path: str = MATERIALS_SPEC) -> dict[str, dict]:
    """返回全部正式材质的兼容视图（供 component_geometry.material_hints() 使用）。"""
    return {k: to_compat_hint(v) for k, v in materials_map(path).items()}


# 向后兼容别名：单一数据源动态视图
material_hints_view = all_compat_hints


def to_stack_style(name: str, path: str = MATERIALS_SPEC) -> dict:
    """转为 optics_kb.blender.stacks 使用的叠层样式字典。"""
    _, spec = get_material(name, path)
    pbr = spec["pbr"]
    rgb = pbr["base_color"]
    hex_str = pbr.get("hex") or "#{:02X}{:02X}{:02X}".format(
        *(max(0, min(255, int(round(c * 255)))) for c in rgb)
    )
    return {
        "hex": hex_str,
        "base_color": list(rgb),
        "rough": float(pbr["roughness"]),
        "metal": float(pbr["metallic"]),
        "trans": float(pbr["transmission_weight"]),
        "alpha": float(pbr.get("alpha", 1.0)),
        "ior": float(pbr["ior"]),
        "visual_ior": float(pbr.get("visual_ior", pbr["ior"])),
        "coat_weight": float(pbr.get("coat_weight", 0.0)),
        "transparent_shadow": bool(pbr.get("transparent_shadow", False)),
        "label": spec["label"],
    }


def all_stack_styles(path: str = MATERIALS_SPEC) -> dict[str, dict]:
    """返回全部正式材质 + 别名的叠层样式表（100% 兼容旧 stacks.LAYER_STYLES 键名）。"""
    styles = {k: to_stack_style(k, path) for k in materials_map(path)}
    for alias, target in aliases_map(path).items():
        if target in styles and alias not in styles:
            styles[alias] = dict(styles[target])
    return styles
