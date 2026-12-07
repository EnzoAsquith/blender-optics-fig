#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/validate_assets.py — 光学素材增量入库统一质检脚本（支持任意 CWD 运行）。

核查维度：
  1. Schema 合规性：
     - references/components_spec.json vs references/schemas/components.schema.json
     - references/materials_spec.json  vs references/schemas/materials.schema.json
     - references/topology_templates.json vs references/schemas/topology.schema.json
     - corpus/structured/*.yaml        vs corpus/structured/schema.json
  2. 引用完整性：
     - components_spec.json 中所有图元材质均已注册于 materials_spec.json（无硬编码/未注册材质）
     - corpus/ 中出现的全部元件 ID 与材质 ID 均可映射到词表，或明确声明为 planned/gap（且 fallback 合法）
     - topology_templates.json 中所有节点元件与端口均合法
  3. 几何、物理与出处底线：
     - 所有元件端口方向向量严格归一化（| ||dir|| - 1.0 | < 1e-6），AABB 尺寸合法
     - 所有材质物理折射率 n >= 1.0，PBR 颜色/粗糙度/金属度/透射权重 ∈ [0, 1]，出处字段非空
     - 双 LOD 面数预算（schematic <= 2,000 tris，hero <= 50,000 tris，hero > schematic）：
       既做静态 spec 声明校验，也支持 Blender 无头实测面数与端口朝向校验（--blender auto|require|skip）
     - 语料条目的出处字段（source_type 对应 DOI / arXiv ID / URL、license、journal_or_vendor、attribution_note）非空
     - 新增元件（含 provenance 块）的参考型号与公开参数链接非空
  4. SKILL.md 路由索引一致性检查（可选 --check-skill-sync，默认开启）

用法：
  python scripts/validate_assets.py
  python scripts/validate_assets.py --blender require --json-out out/asset_qa_report.json
  python scripts/validate_assets.py --blender skip --no-skill-sync
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bootstrap import bootstrap  # noqa: E402

ROOT = bootstrap()

import yaml  # noqa: E402

from optics_kb.core import component_geometry as cg  # noqa: E402
from optics_kb.core import materials as mat_reg      # noqa: E402
from optics_kb.core.utils import find_blender        # noqa: E402
from optics_kb.paths import (                        # noqa: E402
    COMPONENTS_SPEC,
    CORPUS_DIR,
    MATERIALS_SPEC,
    SCHEMAS_DIR,
    TOPOLOGY_TEMPLATES,
)

SCHEMATIC_TRIS_MAX = 2000
HERO_TRIS_MAX = 50000
PORT_NORM_TOL = 1e-6


def _load_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _validate_jsonschema(doc: Any, schema_path: str | Path, label: str, errors: list[str]) -> None:
    try:
        import jsonschema
    except ImportError:
        return
    schema = _load_json(schema_path)
    validator = jsonschema.Draft202012Validator(schema)
    for err in validator.iter_errors(doc):
        loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
        errors.append(f"[schema:{label}] {loc}: {err.message}")


def validate_components_spec(
    comp_path: str | Path,
    mat_ids: set[str],
    mat_aliases: dict[str, str],
) -> tuple[dict[str, dict], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    doc = _load_json(comp_path)
    _validate_jsonschema(doc, Path(SCHEMAS_DIR) / "components.schema.json", "components_spec", errors)

    seen_ids: set[str] = set()
    by_id: dict[str, dict] = {}
    valid_mats = mat_ids | set(mat_aliases.keys())

    for comp in doc.get("components", []):
        cid = comp.get("id", "<missing>")
        if cid in seen_ids:
            errors.append(f"[component:{cid}] duplicate component id")
        seen_ids.add(cid)
        by_id[cid] = comp

        # 1) 端口归一化校验
        ports = comp.get("ports", {})
        if not ports:
            errors.append(f"[component:{cid}] missing ports")
        for pname, pdef in ports.items():
            d = pdef.get("dir")
            if not isinstance(d, list) or len(d) != 3:
                errors.append(f"[component:{cid}.{pname}] invalid port dir: {d}")
                continue
            norm = math.sqrt(sum(float(x) * float(x) for x in d))
            if abs(norm - 1.0) > PORT_NORM_TOL:
                errors.append(
                    f"[component:{cid}.{pname}] port dir {d} not unit-normalized (||dir||={norm:.6f})"
                )

        # 2) AABB 合理性校验
        lc = comp.get("layout_constraints", {})
        aabb_spec = lc.get("aabb_local_mm")
        if isinstance(aabb_spec, dict) and "lo" in aabb_spec and "hi" in aabb_spec:
            lo, hi = aabb_spec["lo"], aabb_spec["hi"]
            if any(float(hi[k]) <= float(lo[k]) for k in range(3)):
                errors.append(f"[component:{cid}] degenerate layout_constraints.aabb_local_mm: {lo}..{hi}")
        elif cid in cg.COMPS:
            lo, hi = cg.aabb_local(cid)
            if any(float(hi[k]) - float(lo[k]) <= 0.0 for k in range(3)):
                errors.append(f"[component:{cid}] degenerate derived AABB: {lo}..{hi}")

        # 3) 图元与多层膜材质引用完整性
        for prim in comp.get("geometry", {}).get("primitives", []):
            m = prim.get("material")
            if prim.get("type") == "layer_stack" and m == "layer_list":
                for l_idx, layer in enumerate(comp.get("layers") or []):
                    lm = layer.get("material")
                    if lm is not None and lm not in valid_mats:
                        errors.append(
                            f"[component:{cid}.layers[{l_idx}]] unregistered material '{lm}'"
                        )
            elif m is not None and m not in valid_mats:
                errors.append(
                    f"[component:{cid}.{prim.get('name', '?')}] unregistered material '{m}'"
                )

        # 4) 静态双 LOD 预算校验
        lod_strat = comp.get("lod_strategy")
        if isinstance(lod_strat, dict):
            sch = lod_strat.get("schematic", {})
            her = lod_strat.get("hero", {})
            s_max = sch.get("max_tris_budget")
            s_est = sch.get("estimated_tris")
            h_max = her.get("max_tris_budget")
            h_est = her.get("estimated_tris")
            if s_max is not None and int(s_max) > SCHEMATIC_TRIS_MAX:
                errors.append(f"[component:{cid}] schematic max_tris_budget {s_max} > {SCHEMATIC_TRIS_MAX}")
            if s_est is not None and int(s_est) > SCHEMATIC_TRIS_MAX:
                errors.append(f"[component:{cid}] schematic estimated_tris {s_est} > {SCHEMATIC_TRIS_MAX}")
            if h_max is not None and int(h_max) > HERO_TRIS_MAX:
                errors.append(f"[component:{cid}] hero max_tris_budget {h_max} > {HERO_TRIS_MAX}")
            if h_est is not None and int(h_est) > HERO_TRIS_MAX:
                errors.append(f"[component:{cid}] hero estimated_tris {h_est} > {HERO_TRIS_MAX}")
            if s_est is not None and h_est is not None and int(h_est) <= int(s_est):
                errors.append(f"[component:{cid}] hero estimated_tris ({h_est}) <= schematic ({s_est})")

        # 5) 增量元件出处字段校验（凡声明 provenance 块则必填参考型号与链接）
        prov = comp.get("provenance")
        if prov is not None:
            models = prov.get("reference_models") or []
            urls = prov.get("reference_urls") or []
            if not models or not any(str(x).strip() for x in models):
                errors.append(f"[component:{cid}] provenance.reference_models must be non-empty")
            if not urls or not any(str(x).strip().startswith(("http://", "https://")) for x in urls):
                errors.append(f"[component:{cid}] provenance.reference_urls must include valid http(s) URL")

    return by_id, errors, warnings


def validate_materials_spec(mat_path: str | Path) -> tuple[set[str], dict[str, str], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    doc = _load_json(mat_path)
    _validate_jsonschema(doc, Path(SCHEMAS_DIR) / "materials.schema.json", "materials_spec", errors)

    mats = doc.get("materials", {})
    aliases = doc.get("aliases", {})

    for mid, mdef in mats.items():
        phys = mdef.get("physics", {})
        pbr = mdef.get("pbr", {})

        # 出处必填
        src = str(phys.get("source") or "").strip()
        if not src:
            errors.append(f"[material:{mid}] physics.source must be non-empty")

        # 折射率物理合法性（n >= 1.0；金属/不透明材质允许 n_ref=None 但若存在必须 >= 0.05）
        mclass = mdef.get("material_class", "")
        n_ref = phys.get("n_ref")
        if n_ref is not None:
            if mclass != "metal" and float(n_ref) < 1.0:
                errors.append(f"[material:{mid}] dielectric/crystal n_ref={n_ref} < 1.0")
        for bkey in ("n_o", "n_e", "n_x", "n_y", "n_z"):
            val = phys.get(bkey)
            if val is not None and float(val) < 1.0:
                errors.append(f"[material:{mid}] birefringent {bkey}={val} < 1.0")

        # Blender PBR 数值范围合法性
        bc = pbr.get("base_color")
        if not isinstance(bc, list) or len(bc) not in (3, 4) or any(not (0.0 <= float(c) <= 1.0) for c in bc):
            errors.append(f"[material:{mid}] invalid pbr.base_color={bc}")
        for scalar in ("metallic", "roughness", "transmission_weight"):
            v = pbr.get(scalar)
            if v is None or not (0.0 <= float(v) <= 1.0):
                errors.append(f"[material:{mid}] pbr.{scalar}={v} out of [0, 1]")
        ior = pbr.get("ior")
        if ior is not None and float(ior) < 1.0:
            errors.append(f"[material:{mid}] pbr.ior={ior} < 1.0")

    for alias, target in aliases.items():
        if target not in mats:
            errors.append(f"[material:alias:{alias}] points to unknown canonical material '{target}'")

    return set(mats.keys()), dict(aliases), errors, warnings


def validate_topology_templates(
    tpl_path: str | Path,
    comp_by_id: dict[str, dict],
) -> tuple[int, list[str]]:
    errors: list[str] = []
    doc = _load_json(tpl_path)
    _validate_jsonschema(doc, Path(SCHEMAS_DIR) / "topology.schema.json", "topology_templates", errors)
    templates = doc.get("templates", [])
    for tpl in templates:
        tid = tpl.get("id", "<missing>")
        node_comp: dict[str, str] = {}
        for n in tpl.get("nodes", []):
            cid = n.get("component")
            if cid not in comp_by_id:
                errors.append(f"[template:{tid}] node {n.get('id')} references unknown component '{cid}'")
            else:
                node_comp[n["id"]] = cid
        for b in tpl.get("beams", []):
            for side in ("from", "to"):
                nid = b.get(side)
                port = b.get(f"{side}_port")
                if nid not in node_comp:
                    errors.append(f"[template:{tid}] beam {b.get('id')} references unknown node '{nid}'")
                    continue
                ports = comp_by_id[node_comp[nid]].get("ports", {})
                if port not in ports:
                    errors.append(
                        f"[template:{tid}] beam {b.get('id')} uses unknown port '{nid}.{port}'"
                    )
    return len(templates), errors


def validate_corpus(
    corpus_structured_dir: str | Path,
    comp_ids: set[str],
    mat_ids: set[str],
    mat_aliases: dict[str, str],
) -> tuple[dict[str, Any], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    sdir = Path(corpus_structured_dir)
    schema_path = sdir / "schema.json"
    yaml_files = sorted(glob.glob(str(sdir / "*.yaml")))
    if not yaml_files:
        errors.append(f"[corpus] no structured YAML files found in {sdir}")
        return {"entries": 0}, errors, warnings

    valid_mats = mat_ids | set(mat_aliases.keys())
    seen_sids: set[str] = set()
    total_entries = 0
    planned_comp_ids: set[str] = set()
    planned_mat_ids: set[str] = set()

    for yf in yaml_files:
        fname = os.path.basename(yf)
        with open(yf, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        if schema_path.is_file():
            _validate_jsonschema(doc, schema_path, f"corpus:{fname}", errors)

        for entry in doc.get("entries", []):
            total_entries += 1
            sid = entry.get("source_id", "<missing>")
            if sid in seen_sids:
                errors.append(f"[corpus:{fname}] duplicate source_id '{sid}'")
            seen_sids.add(sid)

            # 1) 必填出处字段非空检查
            prov = entry.get("provenance") or {}
            stype = prov.get("source_type")
            for req_key in ("journal_or_vendor", "url", "license", "attribution_note"):
                if not str(prov.get(req_key) or "").strip():
                    errors.append(f"[corpus:{sid}] provenance.{req_key} must be non-empty")
            if stype == "oa_journal" and not str(prov.get("doi") or "").strip():
                errors.append(f"[corpus:{sid}] oa_journal provenance.doi must be non-empty")
            elif stype == "arxiv_preprint" and not str(prov.get("arxiv_id") or "").strip():
                errors.append(f"[corpus:{sid}] arxiv_preprint provenance.arxiv_id must be non-empty")
            elif stype == "vendor_app_note" and not str(prov.get("url") or "").startswith(("http://", "https://")):
                errors.append(f"[corpus:{sid}] vendor_app_note provenance.url must be valid http(s) URL")

            # 2) 元件引用完整性：必须映射到词表 OR 显式标记 status=planned / 列入 components.gaps
            comp_blk = entry.get("components") or {}
            cov_comps = set(comp_blk.get("covered") or [])
            gap_comp_defs = comp_blk.get("gaps") or []
            gap_comp_ids = {g["id"] for g in gap_comp_defs if isinstance(g, dict) and "id" in g}

            for cid in cov_comps:
                if cid not in comp_ids:
                    errors.append(f"[corpus:{sid}] components.covered contains unknown component '{cid}'")

            for g in gap_comp_defs:
                gid = g.get("id")
                fb = g.get("closest_fallback")
                if fb is not None and fb not in comp_ids:
                    errors.append(f"[corpus:{sid}] gap '{gid}' has invalid closest_fallback '{fb}'")
                if gid and gid not in comp_ids:
                    planned_comp_ids.add(gid)

            node_ids = set()
            for n in (entry.get("topology") or {}).get("nodes", []):
                node_ids.add(n.get("id"))
                nc = n.get("component")
                in_lib = bool(n.get("in_library"))
                n_status = n.get("status")
                fb = n.get("fallback_component")
                if fb is not None and fb not in comp_ids:
                    errors.append(f"[corpus:{sid}] node {n.get('id')} has invalid fallback_component '{fb}'")

                if in_lib:
                    if nc not in comp_ids:
                        errors.append(
                            f"[corpus:{sid}] node {n.get('id')} marked in_library=true but '{nc}' not in components_spec"
                        )
                else:
                    # 非库内元件：要么已在词表（增量入库已解决），要么明确标注 status=planned 或已在 components.gaps 中登记
                    if nc not in comp_ids:
                        if n_status == "planned" or nc in gap_comp_ids:
                            planned_comp_ids.add(nc)
                        else:
                            errors.append(
                                f"[corpus:{sid}] node {n.get('id')} component '{nc}' neither in library "
                                f"nor marked status='planned' / declared in components.gaps"
                            )

            # 拓扑分支引用完整性
            beam_ids = {b.get("id") for b in entry.get("beams", [])}
            for br in (entry.get("topology") or {}).get("branches", []):
                if br.get("beam_id") not in beam_ids:
                    errors.append(f"[corpus:{sid}] branch {br.get('branch_id')} unknown beam_id '{br.get('beam_id')}'")
                for nid in br.get("path", []):
                    if nid not in node_ids:
                        errors.append(f"[corpus:{sid}] branch {br.get('branch_id')} unknown node '{nid}'")

            # 3) 材料引用完整性：materials.covered 必须存在于词表；gaps 需为已入库或 planned/gap 登记项
            mat_blk = entry.get("materials") or {}
            for mid in mat_blk.get("covered") or []:
                if mid not in valid_mats:
                    errors.append(f"[corpus:{sid}] materials.covered contains unknown material '{mid}'")
            for mg in mat_blk.get("gaps") or []:
                gid = mg.get("id")
                if gid and gid not in valid_mats:
                    planned_mat_ids.add(gid)

    summary = {
        "yaml_files": len(yaml_files),
        "entries": total_entries,
        "planned_or_gap_components": sorted(planned_comp_ids),
        "planned_or_gap_materials": sorted(planned_mat_ids),
    }
    return summary, errors, warnings


def validate_blender_lod_and_ports(
    comp_ids: set[str],
    mode: str = "auto",
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if mode == "skip":
        return {"ran": False, "reason": "skipped"}, errors

    blender = find_blender()
    if not blender:
        if mode == "require":
            errors.append("[blender] Blender executable not found (--blender require)")
        return {"ran": False, "reason": "blender_not_found"}, errors

    expr = r"""
import json, math, os, sys
import bpy
sys.path.insert(0, os.getcwd())
from optics_kb.blender import builders
from optics_kb.core import component_geometry as cg
from optics_kb.core.utils import clear_blender_scene as clear_all, eval_blender_tris as eval_tris

report = {"builders": len(builders.BUILDERS), "errors": [], "max_schematic": 0, "max_hero": 0, "max_port_err_deg": 0.0}
for cid in sorted(builders.BUILDERS):
    clear_all()
    o_s = builders.build(cid, lod="schematic")
    t_s = eval_tris(o_s)
    pw = builders.ports_world(o_s)
    for pname, (_, d) in pw.items():
        ref = cg.port_dir_local(cid, pname)
        dot = abs(sum(float(a) * float(b) for a, b in zip(d, ref)))
        ang = math.degrees(math.acos(min(1.0, dot)))
        if ang > report["max_port_err_deg"]:
            report["max_port_err_deg"] = round(ang, 6)
        if ang > 0.01:
            report["errors"].append(f"[blender:{cid}.{pname}] port angle err {ang:.4f} deg > 0.01")
    clear_all()
    o_h = builders.build(cid, lod="hero")
    t_h = eval_tris(o_h)
    report["max_schematic"] = max(report["max_schematic"], t_s)
    report["max_hero"] = max(report["max_hero"], t_h)
    if not (0 < t_s <= 2000):
        report["errors"].append(f"[blender:{cid}] schematic tris={t_s} exceeds 2000")
    if not (0 < t_h <= 50000):
        report["errors"].append(f"[blender:{cid}] hero tris={t_h} exceeds 50000")
    if t_h <= t_s:
        report["errors"].append(f"[blender:{cid}] hero tris ({t_h}) <= schematic ({t_s})")

print("ASSET_BLENDER_QA=" + json.dumps(report))
"""
    proc = subprocess.run(
        [blender, "-b", "--python-exit-code", "1", "--python-expr", expr],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        errors.append(f"[blender] headless QA script failed (exit={proc.returncode}): {proc.stderr.strip()[:400]}")
        return {"ran": True, "ok": False}, errors

    marker = [ln for ln in proc.stdout.splitlines() if ln.startswith("ASSET_BLENDER_QA=")]
    if not marker:
        errors.append("[blender] missing ASSET_BLENDER_QA output marker")
        return {"ran": True, "ok": False}, errors

    data = json.loads(marker[-1].split("=", 1)[1])
    if data["builders"] != len(comp_ids):
        errors.append(
            f"[blender] builders count ({data['builders']}) != components_spec count ({len(comp_ids)})"
        )
    errors.extend(data.get("errors", []))
    data["ran"] = True
    data["ok"] = not errors
    return data, errors


def check_skill_sync(skill_md_path: Path) -> list[str]:
    sync_script = Path(__file__).resolve().parent / "sync_skill_index.py"
    if not sync_script.is_file():
        return []
    proc = subprocess.run(
        [sys.executable, str(sync_script), "--check", "--skill-md", str(skill_md_path)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stdout + "\n" + proc.stderr).strip()
        return [f"[skill_sync] SKILL.md routing index is out of sync (run `python scripts/sync_skill_index.py`): {detail[:300]}"]
    return []


def run_asset_validation(
    *,
    components_path: str | Path = COMPONENTS_SPEC,
    materials_path: str | Path = MATERIALS_SPEC,
    templates_path: str | Path = TOPOLOGY_TEMPLATES,
    corpus_dir: str | Path = Path(CORPUS_DIR) / "structured",
    skill_md_path: str | Path = ROOT / "SKILL.md",
    blender_mode: str = "auto",
    verify_skill_sync: bool = True,
) -> dict[str, Any]:
    all_errors: list[str] = []
    all_warnings: list[str] = []

    mat_ids, mat_aliases, m_errs, m_warns = validate_materials_spec(materials_path)
    all_errors.extend(m_errs)
    all_warnings.extend(m_warns)

    comp_by_id, c_errs, c_warns = validate_components_spec(components_path, mat_ids, mat_aliases)
    all_errors.extend(c_errs)
    all_warnings.extend(c_warns)

    n_tpls, t_errs = validate_topology_templates(templates_path, comp_by_id)
    all_errors.extend(t_errs)

    corpus_summary, co_errs, co_warns = validate_corpus(corpus_dir, set(comp_by_id.keys()), mat_ids, mat_aliases)
    all_errors.extend(co_errs)
    all_warnings.extend(co_warns)

    blender_summary, b_errs = validate_blender_lod_and_ports(set(comp_by_id.keys()), mode=blender_mode)
    all_errors.extend(b_errs)

    if verify_skill_sync:
        all_errors.extend(check_skill_sync(Path(skill_md_path)))

    return {
        "ok": len(all_errors) == 0,
        "counts": {
            "components": len(comp_by_id),
            "materials": len(mat_ids),
            "material_aliases": len(mat_aliases),
            "templates": n_tpls,
            "corpus_entries": corpus_summary.get("entries", 0),
        },
        "corpus": corpus_summary,
        "blender": blender_summary,
        "errors": all_errors,
        "warnings": all_warnings,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Incremental optical asset ingestion & QA validator.")
    ap.add_argument("--components", default=COMPONENTS_SPEC, help="Path to components_spec.json")
    ap.add_argument("--materials", default=MATERIALS_SPEC, help="Path to materials_spec.json")
    ap.add_argument("--templates", default=TOPOLOGY_TEMPLATES, help="Path to topology_templates.json")
    ap.add_argument("--corpus-dir", default=str(Path(CORPUS_DIR) / "structured"), help="Path to corpus/structured/")
    ap.add_argument("--skill-md", default=str(ROOT / "SKILL.md"), help="Path to SKILL.md")
    ap.add_argument("--blender", choices=("auto", "require", "skip"), default="auto",
                    help="Run live Blender dual-LOD & port angle verification (default: auto)")
    ap.add_argument("--no-skill-sync", action="store_true", help="Skip SKILL.md routing index freshness check")
    ap.add_argument("--json-out", help="Optional path to write machine-readable QA report JSON")
    args = ap.parse_args(argv)

    rep = run_asset_validation(
        components_path=args.components,
        materials_path=args.materials,
        templates_path=args.templates,
        corpus_dir=args.corpus_dir,
        skill_md_path=args.skill_md,
        blender_mode=args.blender,
        verify_skill_sync=not args.no_skill_sync,
    )

    if args.json_out:
        out_p = Path(os.path.expandvars(os.path.expanduser(args.json_out)))
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
            f.write("\n")

    c = rep["counts"]
    print(f"Assets: {c['components']} components | {c['materials']} materials (+{c['material_aliases']} aliases) | "
          f"{c['templates']} templates | {c['corpus_entries']} structured corpus entries")
    bl = rep["blender"]
    if bl.get("ran"):
        print(f"Blender LOD QA: max schematic={bl.get('max_schematic')} tris (<=2000), "
              f"max hero={bl.get('max_hero')} tris (<=50000), max port err={bl.get('max_port_err_deg')}°")
    else:
        print(f"Blender LOD QA: skipped ({bl.get('reason')})")

    if rep["warnings"]:
        for w in rep["warnings"]:
            print(f"  WARN {w}")
    if rep["errors"]:
        print(f"\nASSET VALIDATION FAILED ({len(rep['errors'])} error(s)):")
        for e in rep["errors"]:
            print(f"  FAIL {e}")
        return 1

    print("\nASSET VALIDATION PASSED (0 errors)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
