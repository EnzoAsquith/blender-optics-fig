#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/sync_skill_index.py — 自动同步 SKILL.md 路由索引（防下游 Agent 产生元件/材质/模板幻觉 ID）。

单一事实来源：
  1. references/components_spec.json  -> 支持元件清单、版本号、总数量与特殊端口语义
  2. references/materials_spec.json   -> 标准光学材质预设摘要（含别名映射）
  3. references/topology_templates.json -> 内置光路拓扑模板索引
  4. corpus/structured/*.yaml         -> 开放获取参考光路语料统计

用法：
  python scripts/sync_skill_index.py           # 幂等刷新 SKILL.md
  python scripts/sync_skill_index.py --check   # 仅检测是否漂移（漂移则 exit 1，供 CI / validate_assets 使用）
"""
from __future__ import annotations

import argparse
import difflib
import glob
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bootstrap import bootstrap  # noqa: E402

ROOT = bootstrap()

import yaml  # noqa: E402

from optics_kb.paths import (  # noqa: E402
    COMPONENTS_SPEC,
    CORPUS_DIR,
    MATERIALS_SPEC,
    TOPOLOGY_TEMPLATES,
)

BEGIN_MARKER = "<!-- BEGIN:AUTO_ASSET_INDEX -->"
END_MARKER = "<!-- END:AUTO_ASSET_INDEX -->"

COMP_CATEGORY_LABELS = [
    ("source", "Sources"),
    ("detector", "Detectors"),
    ("passive_refractive", "Lenses & Refractive Optics"),
    ("imaging", "Microscopy & Imaging"),
    ("passive_reflective", "Mirrors & Reflective Optics"),
    ("passive_splitter", "Beam Splitters & Dichroics"),
    ("passive_polarization", "Polarization & Faraday Isolation"),
    ("passive_filter", "Spectral Filters"),
    ("fiber_optics", "Fiber Optics & Coupling"),
    ("crystal", "Nonlinear & Electro-Optic Crystals"),
    ("support", "Stages, Samples, Apertures & Dumps"),
]

MAT_CLASS_LABELS = [
    ("glass", "Optical Glasses & Substrates"),
    ("crystal", "Nonlinear / EO / AO / Magneto-Optic Crystals"),
    ("dielectric", "Dielectric Thin Films & Waveguides"),
    ("coating", "Optical Coatings"),
    ("metal", "Metals & Mounts"),
    ("semiconductor", "Semiconductors & IR/THz Detectors"),
    ("polymer", "Optical Polymers"),
    ("liquid", "Immersion Liquids"),
    ("generic", "Generic / Helper Presets"),
]


def _load_json(path: str | Path) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _format_comp_id(comp: dict) -> str:
    cid = comp["id"]
    tags: list[str] = []
    if comp.get("unidirectional") or (comp.get("layout_constraints") or {}).get("unidirectional"):
        tags.append("unidirectional")
    modes = comp.get("routing_modes")
    if isinstance(modes, list) and modes:
        tags.append(f"mode: {'|'.join(modes)}")
    if tags:
        return f"`{cid}` *({', '.join(tags)})*"
    return f"`{cid}`"


def render_asset_index_block(
    *,
    components_path: str | Path = COMPONENTS_SPEC,
    materials_path: str | Path = MATERIALS_SPEC,
    templates_path: str | Path = TOPOLOGY_TEMPLATES,
    corpus_dir: str | Path = Path(CORPUS_DIR) / "structured",
) -> tuple[str, dict]:
    comp_doc = _load_json(components_path)
    mat_doc = _load_json(materials_path)
    tpl_doc = _load_json(templates_path)

    comp_ver = comp_doc.get("meta", {}).get("version", "1.0.0")
    comps = comp_doc.get("components", [])
    mats = mat_doc.get("materials", {})
    aliases = mat_doc.get("aliases", {})
    templates = tpl_doc.get("templates", [])

    # 语料库统计
    corpus_files = sorted(glob.glob(str(Path(corpus_dir) / "*.yaml")))
    corpus_cats: list[str] = []
    corpus_entries = 0
    for yf in corpus_files:
        with open(yf, encoding="utf-8") as f:
            cd = yaml.safe_load(f) or {}
        if cd.get("category"):
            corpus_cats.append(cd["category"])
        corpus_entries += len(cd.get("entries") or [])

    lines: list[str] = [
        BEGIN_MARKER,
        f"## Supported Asset Routing Index (`v{comp_ver}` — {len(comps)} Components | {len(mats)} Materials | {len(templates)} Templates)",
        "",
        "> Auto-synced from `references/components_spec.json`, `references/materials_spec.json`, "
        "`references/topology_templates.json`, and `corpus/structured/*.yaml` via `python scripts/sync_skill_index.py`. "
        "Do **not** invent component, material, or template IDs outside this index.",
        "",
        f"### Component Vocabulary ({len(comps)} Components, Dual LOD: `schematic <= 2k tris`, `hero <= 50k tris`)",
        "",
        "| Category | Count | Canonical Component IDs |",
        "|---|---:|---|",
    ]

    by_cat: dict[str, list[dict]] = defaultdict(list)
    for c in comps:
        by_cat[c.get("category", "other")].append(c)

    known_cat_keys = [k for k, _ in COMP_CATEGORY_LABELS]
    ordered_cats = list(COMP_CATEGORY_LABELS) + [
        (k, k.replace("_", " ").title())
        for k in sorted(by_cat.keys())
        if k not in known_cat_keys
    ]
    for ckey, label in ordered_cats:
        items = by_cat.get(ckey, [])
        if not items:
            continue
        id_list = ", ".join(_format_comp_id(c) for c in sorted(items, key=lambda x: x["id"]))
        lines.append(f"| **{label}** | {len(items)} | {id_list} |")

    lines.extend([
        "",
        "- **Fiber Routing (`single_mode_fiber_patch`)**: supports `mode: \"patch\"` (straight inline or curved 3D C1 Bezier fiber routing with `route_bezier: true`, automatic obstacle avoidance `>= 5 mm`, and `< 0.01°` port tangent match without disturbing free-space straight-line solving) and `mode: \"spool\"` (standalone coiled fiber spool).",
        "- **Unidirectional Isolation (`optical_isolator`)**: modeled with a raised directional arrow relief along `+X` and enforced in `layout_solver` & `physics_check` (`E_ISOLATOR_REVERSE` rejects beams entering `out`, exiting `in`, or opposing the forward port polarity).",
        "",
        f"### Optical Material Presets ({len(mats)} Canonical Materials + {len(aliases)} Compatibility Aliases)",
        "",
        "| Material Class | Count | Canonical Material IDs (`references/materials_spec.json`) |",
        "|---|---:|---|",
    ])

    by_mclass: dict[str, list[str]] = defaultdict(list)
    for mid, mdef in mats.items():
        by_mclass[mdef.get("material_class", "generic")].append(mid)

    known_mkeys = [k for k, _ in MAT_CLASS_LABELS]
    ordered_mclasses = list(MAT_CLASS_LABELS) + [
        (k, k.replace("_", " ").title())
        for k in sorted(by_mclass.keys())
        if k not in known_mkeys
    ]
    for mkey, mlabel in ordered_mclasses:
        mids = sorted(by_mclass.get(mkey, []))
        if not mids:
            continue
        lines.append(f"| **{mlabel}** | {len(mids)} | {', '.join(f'`{m}`' for m in mids)} |")

    if aliases:
        alias_str = ", ".join(f"`{a}` -> `{t}`" for a, t in sorted(aliases.items()))
        lines.extend(["", f"- **Registered Aliases**: {alias_str}."])

    lines.extend([
        "",
        f"### Built-in Optical Topology Templates ({len(templates)} Ready-to-Solve Templates)",
        "",
        "| Template ID (`references/topology_templates.json`) | Description | Nodes / Beams |",
        "|---|---|---:|",
    ])
    for t in templates:
        tid = t["id"]
        desc = t.get("name_zh") or t.get("name_en") or t.get("description") or ""
        n_nodes = len(t.get("nodes") or [])
        n_beams = len(t.get("beams") or [])
        lines.append(f"| `{tid}` | {desc} | {n_nodes} / {n_beams} |")

    if corpus_entries > 0:
        lines.extend([
            "",
            f"- **Structured Reference Corpus (`corpus/structured/*.yaml`)**: {corpus_entries} verified OA/vendor setups across {len(corpus_cats)} categories ({', '.join(f'`{c}`' for c in corpus_cats)}).",
        ])

    lines.append(END_MARKER)

    meta = {
        "component_version": comp_ver,
        "components": len(comps),
        "materials": len(mats),
        "aliases": len(aliases),
        "templates": len(templates),
        "corpus_entries": corpus_entries,
    }
    return "\n".join(lines), meta


def sync_skill_markdown(
    skill_md_path: str | Path,
    *,
    components_path: str | Path = COMPONENTS_SPEC,
    materials_path: str | Path = MATERIALS_SPEC,
    templates_path: str | Path = TOPOLOGY_TEMPLATES,
    corpus_dir: str | Path = Path(CORPUS_DIR) / "structured",
    write: bool = True,
) -> tuple[bool, str, str]:
    """返回 (changed, old_text, new_text)。"""
    p = Path(skill_md_path)
    old_text = p.read_text(encoding="utf-8")
    block, meta = render_asset_index_block(
        components_path=components_path,
        materials_path=materials_path,
        templates_path=templates_path,
        corpus_dir=corpus_dir,
    )

    new_text = old_text
    # 1) 同步 Progressive Disclosure 表格中的计数行
    new_text = re.sub(
        r"\| Available \d+ optical component IDs \([^)]+\), default dimensions, port names/directions, and `handedness` \| `references/components_spec\.json` \|",
        f"| Available {meta['components']} optical component IDs (v{meta['component_version']}), default dimensions, port names/directions, and `handedness` | `references/components_spec.json` |",
        new_text,
    )
    new_text = re.sub(
        r"\| Dual-layer optical material registry \(\d+ canonical materials \+ \d+ aliases: physical \$n\(\\lambda\)\$ \+ Blender 5\.1\+ PBR\) \| `references/materials_spec\.json` \|",
        lambda _m: f"| Dual-layer optical material registry ({meta['materials']} canonical materials + {meta['aliases']} aliases: physical $n(\\lambda)$ + Blender 5.1+ PBR) | `references/materials_spec.json` |",
        new_text,
    )

    # 2) 替换或插入 AUTO_ASSET_INDEX 区块
    pattern = re.compile(
        re.escape(BEGIN_MARKER) + r".*?" + re.escape(END_MARKER),
        flags=re.DOTALL,
    )
    if pattern.search(new_text):
        new_text = pattern.sub(lambda _m: block, new_text, count=1)
    else:
        # 兼容尚未插入哨兵标记的 SKILL.md：替换旧的 Supported *-Component Library 区块，或在 SOP 前插入
        legacy_pat = re.compile(
            r"## Supported \d+-Component Library.*?(?=\n---\n\n## Standard Operating Procedure)",
            flags=re.DOTALL,
        )
        if legacy_pat.search(new_text):
            new_text = legacy_pat.sub(lambda _m: block, new_text, count=1)
        elif "## Standard Operating Procedure" in new_text:
            new_text = new_text.replace(
                "## Standard Operating Procedure",
                block + "\n\n---\n\n## Standard Operating Procedure",
                1,
            )
        else:
            new_text = new_text.rstrip() + "\n\n" + block + "\n"

    changed = new_text != old_text
    if changed and write:
        p.write_text(new_text, encoding="utf-8", newline="\n")
    return changed, old_text, new_text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Auto-sync SKILL.md asset routing index from references/.")
    ap.add_argument("--skill-md", default=str(ROOT / "SKILL.md"), help="Target SKILL.md path")
    ap.add_argument("--components", default=COMPONENTS_SPEC)
    ap.add_argument("--materials", default=MATERIALS_SPEC)
    ap.add_argument("--templates", default=TOPOLOGY_TEMPLATES)
    ap.add_argument("--corpus-dir", default=str(Path(CORPUS_DIR) / "structured"))
    ap.add_argument("--check", action="store_true", help="Check only (exit 1 if SKILL.md is out of sync)")
    args = ap.parse_args(argv)

    changed, old_text, new_text = sync_skill_markdown(
        args.skill_md,
        components_path=args.components,
        materials_path=args.materials,
        templates_path=args.templates,
        corpus_dir=args.corpus_dir,
        write=not args.check,
    )

    if args.check:
        if changed:
            diff = list(difflib.unified_diff(
                old_text.splitlines(), new_text.splitlines(),
                fromfile="SKILL.md (current)", tofile="SKILL.md (expected)", n=2,
            ))
            print("SKILL.md routing index is OUT OF SYNC:")
            for ln in diff[:40]:
                print(" ", ln)
            return 1
        print("SKILL.md routing index is IN SYNC.")
        return 0

    if changed:
        print(f"Updated SKILL.md routing index: {args.skill_md}")
    else:
        print(f"SKILL.md already up to date: {args.skill_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
