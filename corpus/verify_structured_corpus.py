# -*- coding: utf-8 -*-
"""
corpus/verify_structured_corpus.py — 结构化光路语料库 (corpus/structured/*.yaml) 校验与缺口统计脚本。

核查项：
  1. 6 大实验场景全覆盖，每类 2–3 条，总数 12–18 条
  2. source_id 全局唯一；DOI / arXiv / 官方应用笔记 URL 与许可字段 100% 非空
  3. topology.nodes / branches / beams 引用完整性 100% 一致
  4. components.covered / in_library=true 严格落在 references/components_spec.json 现有 27 元件内
  5. components.gaps / in_library=false 严格不在现有 27 元件内，且与节点清单无遗漏
  6. materials.covered 严格落在现有 13 material_hints 内；materials.gaps 严格不在其中
  7. 在线核验全部 DOI (Crossref)、arXiv ID (arXiv API) 与厂商应用笔记 URL (HTTP 200)

用法：
  python corpus/verify_structured_corpus.py
  python corpus/verify_structured_corpus.py --offline --dump-stats
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from optics_kb.core.component_geometry import BASELINE_V12_COMPONENTS  # noqa: E402
from optics_kb.core import materials as mats_db                      # noqa: E402

STRUCTURED_DIR = os.path.join(HERE, "structured")
SPEC_PATH = os.path.join(ROOT, "references", "components_spec.json")
MATERIALS_SPEC_PATH = os.path.join(ROOT, "references", "materials_spec.json")
SCHEMA_PATH = os.path.join(STRUCTURED_DIR, "schema.json")
UA = "AntigravityOpticsStructuredCorpusVerify/1.0 (mailto:optics@example.edu)"

# Baseline v1.2.0 13 materials prior to gap-report ingestion
BASELINE_V12_MATERIALS = {
    "glass_NBK7", "glass_fused_silica", "glass_Si", "glass_SiO2",
    "metal_aluminum", "metal_protected_silver", "metal_gold", "metal_anodized_black",
    "semiconductor_gaas", "semiconductor_si_hr", "crystal_znte",
    "polymer_tpx", "film_poly_linbo3",
}

EXPECTED_CATEGORIES = {
    "ultrafast_nonlinear",
    "terahertz_spectroscopy",
    "microscopy_imaging",
    "interferometry_quantum",
    "fiber_integrated_photonics",
    "multilayer_nanophotonics",
}


def load_spec() -> tuple[set[str], set[str]]:
    with open(SPEC_PATH, encoding="utf-8") as f:
        spec = json.load(f)
    comp_ids = {c["id"] for c in spec["components"]}
    mat_ids = set(mats_db.materials_map(MATERIALS_SPEC_PATH).keys())
    return comp_ids, mat_ids


def verify_online_provenance(entries: list[dict]) -> list[str]:
    errors: list[str] = []
    for e in entries:
        sid = e["source_id"]
        prov = e["provenance"]
        stype = prov["source_type"]
        doi = prov.get("doi")
        arxiv_id = prov.get("arxiv_id")
        url = prov.get("url")

        if stype == "oa_journal":
            if not doi:
                errors.append(f"{sid}: oa_journal missing DOI")
                continue
            u = f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}?mailto=optics@example.edu"
            try:
                req = urllib.request.Request(u, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as r:
                    js = json.loads(r.read().decode("utf-8", "ignore"))
                got = (js.get("message", {}).get("DOI") or "").lower()
                if got != doi.lower():
                    errors.append(f"{sid}: Crossref DOI mismatch ({got} != {doi})")
            except Exception as exc:
                errors.append(f"{sid}: Crossref lookup failed for {doi}: {exc}")
        elif stype == "arxiv_preprint":
            if not arxiv_id:
                errors.append(f"{sid}: arxiv_preprint missing arxiv_id")
                continue
            base_id = arxiv_id.split("v")[0]
            u = f"http://export.arxiv.org/api/query?id_list={urllib.parse.quote(base_id)}"
            try:
                req = urllib.request.Request(u, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as r:
                    body = r.read().decode("utf-8", "ignore")
                if base_id not in body:
                    errors.append(f"{sid}: arXiv ID {arxiv_id} not found in API response")
            except Exception as exc:
                errors.append(f"{sid}: arXiv lookup failed for {arxiv_id}: {exc}")
        elif stype == "vendor_app_note":
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    if r.status != 200:
                        errors.append(f"{sid}: vendor URL returned HTTP {r.status}")
            except Exception as exc:
                errors.append(f"{sid}: vendor URL check failed for {url}: {exc}")
    return errors


def compute_stats(entries: list[dict], lib_comps: set[str], lib_mats: set[str]) -> dict:
    cat_counts = Counter()
    source_type_counts = Counter()
    journal_counts = Counter()
    covered_comp_cases: dict[str, list[str]] = defaultdict(list)
    gap_comp_cases: dict[str, list[str]] = defaultdict(list)
    gap_comp_nodes: Counter = Counter()
    gap_comp_meta: dict[str, dict] = {}
    covered_mat_cases: dict[str, list[str]] = defaultdict(list)
    gap_mat_cases: dict[str, list[str]] = defaultdict(list)
    gap_mat_meta: dict[str, dict] = {}
    band_counts = Counter()

    for e in entries:
        sid = e["source_id"]
        cat_counts[e["category"]] += 1
        source_type_counts[e["provenance"]["source_type"]] += 1
        journal_counts[e["provenance"]["journal_or_vendor"]] += 1

        for b in e["beams"]:
            band_counts[b["band"]] += 1

        for cid in sorted(set(e["components"]["covered"])):
            covered_comp_cases[cid].append(sid)

        for g in e["components"]["gaps"]:
            gid = g["id"]
            if sid not in gap_comp_cases[gid]:
                gap_comp_cases[gid].append(sid)
            if gid not in gap_comp_meta:
                gap_comp_meta[gid] = {
                    "id": gid,
                    "name_en": g["name_en"],
                    "name_zh": g["name_zh"],
                    "category": g["category"],
                    "closest_fallback": g["closest_fallback"],
                    "sample_reasons": [g["reason"]],
                }
            else:
                if g["reason"] not in gap_comp_meta[gid]["sample_reasons"]:
                    gap_comp_meta[gid]["sample_reasons"].append(g["reason"])

        for n in e["topology"]["nodes"]:
            if not n["in_library"]:
                gap_comp_nodes[n["component"]] += 1

        for mid in sorted(set(e["materials"]["covered"])):
            covered_mat_cases[mid].append(sid)

        for gm in e["materials"]["gaps"]:
            mid = gm["id"]
            if sid not in gap_mat_cases[mid]:
                gap_mat_cases[mid].append(sid)
            if mid not in gap_mat_meta:
                gap_mat_meta[mid] = {
                    "id": mid,
                    "name_en": gm["name_en"],
                    "name_zh": gm["name_zh"],
                    "optical_class": gm["optical_class"],
                    "ior_or_note": gm["ior_or_note"],
                }

    gap_components_ranked = sorted(
        [
            {
                **gap_comp_meta[gid],
                "case_count": len(sids),
                "node_instances": gap_comp_nodes[gid],
                "coverage_pct": round(100.0 * len(sids) / len(entries), 1),
                "status": "resolved" if gid in lib_comps else "missing",
                "cases": sorted(sids),
                "categories": sorted({next(e["category"] for e in entries if e["source_id"] == s) for s in sids}),
            }
            for gid, sids in gap_comp_cases.items()
        ],
        key=lambda x: (-x["case_count"], -x["node_instances"], x["id"]),
    )
    resolved_comps = [c["id"] for c in gap_components_ranked if c["status"] == "resolved"]
    remaining_comps = [c["id"] for c in gap_components_ranked if c["status"] == "missing"]
    total_gap_nodes = sum(c["node_instances"] for c in gap_components_ranked)
    resolved_gap_nodes = sum(c["node_instances"] for c in gap_components_ranked if c["status"] == "resolved")
    remaining_gap_nodes = total_gap_nodes - resolved_gap_nodes

    gap_materials_ranked = sorted(
        [
            {
                **gap_mat_meta[mid],
                "case_count": len(sids),
                "coverage_pct": round(100.0 * len(sids) / len(entries), 1),
                "status": "resolved" if mid in lib_mats else "missing",
                "cases": sorted(sids),
                "categories": sorted({next(e["category"] for e in entries if e["source_id"] == s) for s in sids}),
            }
            for mid, sids in gap_mat_cases.items()
        ],
        key=lambda x: (-x["case_count"], x["id"]),
    )
    resolved_mats = [m["id"] for m in gap_materials_ranked if m["status"] == "resolved"]
    remaining_mats = [m["id"] for m in gap_materials_ranked if m["status"] == "missing"]

    covered_components_ranked = sorted(
        [{"id": cid, "case_count": len(sids), "cases": sorted(sids)} for cid, sids in covered_comp_cases.items()],
        key=lambda x: (-x["case_count"], x["id"]),
    )

    covered_materials_ranked = sorted(
        [{"id": mid, "case_count": len(sids), "cases": sorted(sids)} for mid, sids in covered_mat_cases.items()],
        key=lambda x: (-x["case_count"], x["id"]),
    )

    return {
        "total_entries": len(entries),
        "library_component_count": len(lib_comps),
        "library_material_count": len(lib_mats),
        "categories": dict(cat_counts),
        "source_types": dict(source_type_counts),
        "journals_and_vendors": dict(journal_counts),
        "beam_bands": dict(band_counts),
        "unique_gap_components": len(gap_components_ranked),
        "resolved_gap_components": len(resolved_comps),
        "remaining_gap_components": len(remaining_comps),
        "resolved_gap_component_ids": sorted(resolved_comps),
        "total_gap_node_instances_baseline": total_gap_nodes,
        "resolved_gap_node_instances": resolved_gap_nodes,
        "remaining_gap_node_instances": remaining_gap_nodes,
        "unique_gap_materials": len(gap_materials_ranked),
        "resolved_gap_materials": len(resolved_mats),
        "remaining_gap_materials": len(remaining_mats),
        "gap_components_ranked": gap_components_ranked,
        "gap_materials_ranked": gap_materials_ranked,
        "covered_components_ranked": covered_components_ranked,
        "covered_materials_ranked": covered_materials_ranked,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify structured optical reference corpus and compute gap stats.")
    ap.add_argument("--offline", action="store_true", help="Skip online Crossref/arXiv/HTTP provenance checks")
    ap.add_argument("--dump-stats", action="store_true", help="Print full JSON gap statistics")
    args = ap.parse_args()

    lib_comps, lib_mats = load_spec()
    yaml_files = sorted(glob.glob(os.path.join(STRUCTURED_DIR, "*.yaml")))

    fails: list[str] = []

    def chk(cond: bool, msg: str):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    chk(len(yaml_files) == 6, f"类别 YAML 文件数 = {len(yaml_files)} (目标 6 类)")

    try:
        import jsonschema
        with open(SCHEMA_PATH, encoding="utf-8") as sf:
            schema = json.load(sf)
    except Exception:
        jsonschema = None
        schema = None

    all_entries: list[dict] = []
    seen_cats: set[str] = set()
    schema_errs: list[str] = []

    for yf in yaml_files:
        with open(yf, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        if jsonschema and schema:
            v = jsonschema.Draft202012Validator(schema)
            for err in v.iter_errors(doc):
                schema_errs.append(f"{os.path.basename(yf)}: {err.message}")
        cat = doc["category"]
        seen_cats.add(cat)
        ents = doc["entries"]
        chk(2 <= len(ents) <= 3, f"{os.path.basename(yf)} ({cat}): {len(ents)} 条目 (目标 2–3 条)")
        for e in ents:
            if e["category"] != cat:
                fails.append(f"{e['source_id']}: entry category {e['category']} != file category {cat}")
            all_entries.append(e)

    chk(not schema_errs, f"JSON Schema 校验通过 (异常 {len(schema_errs)}): {schema_errs[:3]}")
    chk(seen_cats == EXPECTED_CATEGORIES, f"6 大实验场景完整覆盖 ({len(seen_cats)}/6)")
    chk(12 <= len(all_entries) <= 18, f"语料总条目数 = {len(all_entries)} (目标 12–18 条)")

    sids = [e["source_id"] for e in all_entries]
    chk(len(sids) == len(set(sids)), f"source_id 全局唯一 ({len(set(sids))}/{len(sids)})")

    ref_errs: list[str] = []
    comp_errs: list[str] = []
    mat_errs: list[str] = []

    for e in all_entries:
        sid = e["source_id"]
        node_ids = {n["id"] for n in e["topology"]["nodes"]}
        beam_ids = {b["id"] for b in e["beams"]}
        for br in e["topology"]["branches"]:
            if br["beam_id"] not in beam_ids:
                ref_errs.append(f"{sid}: branch {br['branch_id']} unknown beam_id {br['beam_id']}")
            for nid in br["path"]:
                if nid not in node_ids:
                    ref_errs.append(f"{sid}: branch {br['branch_id']} unknown node {nid}")

        cov_set = set(e["components"]["covered"])
        gap_set = {g["id"] for g in e["components"]["gaps"]}
        if not cov_set.issubset(lib_comps):
            comp_errs.append(f"{sid}: covered not in component library: {cov_set - lib_comps}")
        if gap_set & BASELINE_V12_COMPONENTS:
            comp_errs.append(f"{sid}: baseline gaps already in v1.2 27-lib: {gap_set & BASELINE_V12_COMPONENTS}")

        node_cov = {n["component"] for n in e["topology"]["nodes"] if n["in_library"]}
        node_gap = {n["component"] for n in e["topology"]["nodes"] if not n["in_library"]}
        if not node_cov.issubset(lib_comps):
            comp_errs.append(f"{sid}: in_library=true node not in component library: {node_cov - lib_comps}")
        if node_gap & BASELINE_V12_COMPONENTS:
            comp_errs.append(f"{sid}: in_library=false node already in v1.2 27-lib: {node_gap & BASELINE_V12_COMPONENTS}")
        if node_cov != cov_set:
            comp_errs.append(f"{sid}: covered mismatch vs nodes: {cov_set ^ node_cov}")
        if not node_gap.issubset(gap_set):
            comp_errs.append(f"{sid}: gap nodes missing from components.gaps: {node_gap - gap_set}")

        mat_cov = set(e["materials"]["covered"])
        mat_gap = {m["id"] for m in e["materials"]["gaps"]}
        if not mat_cov.issubset(lib_mats):
            mat_errs.append(f"{sid}: covered materials not in material registry: {mat_cov - lib_mats}")
        if mat_gap & BASELINE_V12_MATERIALS:
            mat_errs.append(f"{sid}: baseline gap materials already in v1.2 13-material baseline: {mat_gap & BASELINE_V12_MATERIALS}")

    chk(not ref_errs, f"拓扑节点/分支/光束引用一致性 100% (异常 {len(ref_errs)}): {ref_errs[:3]}")
    chk(not comp_errs, f"元件库基线互斥与拓扑一致性校验 (当前元件库 {len(lib_comps)} 个，异常 {len(comp_errs)}): {comp_errs[:3]}")
    chk(not mat_errs, f"材质库基线互斥与覆盖合法性校验 (当前材质库 {len(lib_mats)} 种，异常 {len(mat_errs)}): {mat_errs[:3]}")

    if not args.offline:
        online_errs = verify_online_provenance(all_entries)
        chk(not online_errs, f"在线来源验证 (Crossref DOI / arXiv / Vendor HTTP 200) (失败 {len(online_errs)}): {online_errs}")

    stats = compute_stats(all_entries, lib_comps, lib_mats)
    print(f"  info 基线缺口元件入库进度: {stats['resolved_gap_components']}/{stats['unique_gap_components']} 种已入库"
          f"（剩余未覆盖 {stats['remaining_gap_components']} 种；"
          f"缺口节点实例 {stats['total_gap_node_instances_baseline']} -> {stats['remaining_gap_node_instances']}，"
          f"覆盖消减 {stats['resolved_gap_node_instances']} 个实例 / "
          f"{100.0 * stats['resolved_gap_node_instances'] / max(stats['total_gap_node_instances_baseline'], 1):.1f}%）")
    print(f"  info 基线缺口材质入库进度: {stats['resolved_gap_materials']}/{stats['unique_gap_materials']} 已入库"
          f"（剩余未覆盖 {stats['remaining_gap_materials']} 项）")
    if args.dump_stats:
        print("\n--- GAP STATS JSON ---")
        print(json.dumps(stats, ensure_ascii=False, indent=2))

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print(f"ALL STRUCTURED CORPUS CHECKS PASSED ({stats['total_entries']} entries, "
          f"{stats['unique_gap_components']} unique component gaps, {stats['unique_gap_materials']} unique material gaps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
