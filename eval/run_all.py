# -*- coding: utf-8 -*-
"""
eval/run_all.py — B3 金标集与回归评测流水线。

覆盖：
  * 5 套拓扑模板：layout_solver 求解 + B1 物理检查（可行性、最差端口角、最小 AABB 间距、物理错误数）
  * 2 张论文金标实图：figure.py all --check 端到端出图 + B2 视觉检查（SSIM、ΔE、包围盒偏差、标签 IoU、最小字号）

用法
  python eval/run_all.py --update-baseline eval/baseline.json   # 生成/刷新基线
  python eval/run_all.py --baseline eval/baseline.json          # 回归比对（退化 > 阈值则 exit 1）
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from optics_kb.checks import physics as chk_phy  # noqa: E402
from optics_kb.core import layout_solver         # noqa: E402
from optics_kb.core.utils import get_blender_version, resolve_path, sha256_file  # noqa: E402

MANIFEST_PATH = os.path.join(HERE, "golden", "manifest.json")

# 回归容差（超过此退化量判定为回归失败 -> exit 1）
REGRESSION_TOL = {
    "max_angle_rise_deg": 0.005,
    "max_gap_drop_mm": 0.5,
    "max_ssim_drop": 0.02,
    "max_delta_e_rise": 1.0,
    "max_bbox_diff_rise": 0.01,
}


def collect_spec_hashes(manifest_path: str = MANIFEST_PATH) -> dict[str, str]:
    targets = [
        "references/components_spec.json",
        "references/materials_spec.json",
        "references/topology_templates.json",
        "optics_kb/checks/thresholds.json",
        "specs/pump_probe_demo.yaml",
        "specs/fig1_device.yaml",
    ]
    out = {}
    for rel in targets:
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            out[rel] = sha256_file(p)
    return out


def eval_template(tpl_id: str, tpl: dict) -> dict:
    t0 = time.perf_counter()
    lay = layout_solver.solve_one(tpl)
    phy = chk_phy.check_layout(lay)

    # 计算最差端口角与最小 AABB 间距
    worst_ang = 0.0
    nodes = {n["id"]: n for n in lay.get("nodes", []) if n.get("placed")}
    for b in lay.get("beams", []):
        for side in ("from", "to"):
            node = nodes.get(b[side])
            if not node:
                continue
            p = node["ports"].get(b[f"{side}_port"])
            if p and p.get("kind") == "propagation":
                ang = chk_phy._ang(p["dir"], b["dir"])
                worst_ang = max(worst_ang, ang)

    # 最小 AABB 间距
    placed = list(nodes.values())
    min_gap = 9999.0
    for i in range(len(placed)):
        a = placed[i]["aabb"]
        a_lo, a_hi = (a["min"], a["max"]) if isinstance(a, dict) else (a[0], a[1])
        for j in range(i + 1, len(placed)):
            b = placed[j]["aabb"]
            b_lo, b_hi = (b["min"], b["max"]) if isinstance(b, dict) else (b[0], b[1])
            dx = max(0.0, a_lo[0] - b_hi[0], b_lo[0] - a_hi[0])
            dy = max(0.0, a_lo[1] - b_hi[1], b_lo[1] - a_hi[1])
            dz = max(0.0, a_lo[2] - b_hi[2], b_lo[2] - a_hi[2])
            g = (dx * dx + dy * dy + dz * dz) ** 0.5
            if g < min_gap:
                min_gap = g
    if min_gap == 9999.0:
        min_gap = 0.0

    hard_errs = [e for e in phy.get("errors", []) if e.get("severity") != "advisory"]
    ok = bool(lay.get("feasible")) and bool(phy.get("ok")) and len(hard_errs) == 0
    return {
        "kind": "template",
        "id": tpl_id,
        "ok": ok,
        "feasible": bool(lay.get("feasible")),
        "physics_errors": len(hard_errs),
        "worst_angle_deg": round(worst_ang, 6),
        "min_gap_mm": round(min_gap, 3),
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }


def eval_figure(entry: dict, manifest_path: str = MANIFEST_PATH) -> dict:
    t0 = time.perf_counter()
    spec_path = resolve_path(entry["spec"], os.path.dirname(os.path.abspath(manifest_path)), root_dir=ROOT)
    out_dir = os.path.join(HERE, "out", entry["id"])
    os.makedirs(out_dir, exist_ok=True)
    rep_file = os.path.join(out_dir, "eval_figure_report.json")
    cmd = [
        sys.executable, "-m", "optics_kb.pipeline.figure",
        "all", spec_path, "--out", out_dir, "--check", "--report-out", rep_file,
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    data = {}
    if os.path.isfile(rep_file):
        try:
            with open(rep_file, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:             # noqa: BLE001
            data = {}
    vis = ((data.get("check") or {}).get("visual") or {})
    vm = vis.get("metrics") or {}
    phy = ((data.get("check") or {}).get("physics") or {})
    return {
        "kind": "figure",
        "id": entry["id"],
        "ok": proc.returncode == 0 and bool(data.get("ok")),
        "exit_code": proc.returncode,
        "ssim": vm.get("ssim"),
        "delta_e": vm.get("delta_e"),
        "bbox_max_diff": vm.get("bbox_max_diff"),
        "max_label_iou": vm.get("max_label_iou"),
        "min_font_pt": (vm.get("pdf") or {}).get("min_font_pt"),
        "whitespace_ratio": vm.get("whitespace_ratio"),
        "physics_ok": phy.get("ok") if phy else None,
        "visual_ok": vis.get("ok"),
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }


def eval_assets_gate(blender_mode: str = "skip") -> dict:
    """运行光学素材增量入库质检门禁（Schema / 引用完整性 / 物理底线 / SKILL.md 同步）。"""
    t0 = time.perf_counter()
    scripts_dir = os.path.join(ROOT, "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import validate_assets  # noqa: PLC0415

    rep = validate_assets.run_asset_validation(
        blender_mode=blender_mode,
        verify_skill_sync=True,
    )
    rep["elapsed_s"] = round(time.perf_counter() - t0, 3)
    return rep


def compare_with_baseline(current: dict, baseline: dict) -> list[str]:
    regressions = []
    base_cases = {c["id"]: c for c in baseline.get("cases", [])}
    tol = baseline.get("regression_tol") or REGRESSION_TOL
    for cur in current.get("cases", []):
        cid = cur["id"]
        if not cur.get("ok"):
            regressions.append(f"{cid}: 当前未通过 (ok=False)")
            continue
        b = base_cases.get(cid)
        if not b:
            continue
        if cur["kind"] == "template":
            if cur["worst_angle_deg"] > b["worst_angle_deg"] + tol["max_angle_rise_deg"]:
                regressions.append(f"{cid}: worst_angle_deg 退化 {b['worst_angle_deg']} -> {cur['worst_angle_deg']}")
            if cur["min_gap_mm"] < b["min_gap_mm"] - tol["max_gap_drop_mm"]:
                regressions.append(f"{cid}: min_gap_mm 退化 {b['min_gap_mm']} -> {cur['min_gap_mm']}")
        else:
            if cur["ssim"] is not None and b.get("ssim") is not None:
                if cur["ssim"] < b["ssim"] - tol["max_ssim_drop"]:
                    regressions.append(f"{cid}: SSIM 退化 {b['ssim']} -> {cur['ssim']}")
            if cur["delta_e"] is not None and b.get("delta_e") is not None:
                if cur["delta_e"] > b["delta_e"] + tol["max_delta_e_rise"]:
                    regressions.append(f"{cid}: ΔE 退化 {b['delta_e']} -> {cur['delta_e']}")
            if cur["bbox_max_diff"] is not None and b.get("bbox_max_diff") is not None:
                if cur["bbox_max_diff"] > b["bbox_max_diff"] + tol["max_bbox_diff_rise"]:
                    regressions.append(f"{cid}: bbox_max_diff 退化 {b['bbox_max_diff']} -> {cur['bbox_max_diff']}")
    return regressions


def print_table(result: dict) -> None:
    print(f"{'ID':38s} {'KIND':9s} {'OK':5s} {'KEY METRICS':46s} {'TIME':>7s}")
    print("-" * 109)
    for c in result["cases"]:
        if c["kind"] == "template":
            m = f"ang={c['worst_angle_deg']:.4f}°  gap={c['min_gap_mm']:.2f}mm  err={c['physics_errors']}"
        else:
            m = (f"SSIM={c['ssim']}  ΔE={c['delta_e']}  "
                 f"bbox={c['bbox_max_diff']}  pt={c['min_font_pt']}")
        print(f"{c['id']:38s} {c['kind']:9s} {('PASS' if c['ok'] else 'FAIL'):5s} {m:46s} {c['elapsed_s']:6.2f}s")
    print("-" * 109)
    print(f"Total: {len(result['cases'])} cases, {sum(1 for c in result['cases'] if c['ok'])} passed, "
          f"elapsed {result['elapsed_s']:.2f}s")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="B3 回归评测流水线")
    ap.add_argument("--manifest", default=MANIFEST_PATH, help="评测清单 JSON 路径（支持指向 local/golden_manifest.json）")
    ap.add_argument("--baseline", help="基线 JSON 路径（对比模式）")
    ap.add_argument("--update-baseline", help="将本次结果写为基线 JSON")
    ap.add_argument("--json-out", help="保存本次评测结果 JSON")
    ap.add_argument("--workers", type=int, default=3, help="并行评测线程数（默认 3）")
    ap.add_argument("--assets-only", action="store_true", help="仅运行素材增量入库质检门禁（Schema/引用/物理/SKILL.md 同步）")
    ap.add_argument("--assets-blender", choices=("auto", "require", "skip"), default="skip",
                    help="素材质检是否同时拉起 Blender 校验双 LOD 面数（默认 skip，避免重复启动 Blender）")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    assets_qa = eval_assets_gate(blender_mode=args.assets_blender)
    if args.assets_only:
        c = assets_qa["counts"]
        print(f"ASSETS QA {'PASS' if assets_qa['ok'] else 'FAIL'} | "
              f"{c['components']} components, {c['materials']} materials, "
              f"{c['templates']} templates, {c['corpus_entries']} corpus entries | "
              f"{len(assets_qa['errors'])} error(s) in {assets_qa['elapsed_s']:.2f}s")
        for err in assets_qa["errors"]:
            print("  FAIL", err)
        if args.json_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
            with open(args.json_out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(assets_qa, f, ensure_ascii=False, indent=2)
        return 0 if assets_qa["ok"] else 1

    manifest_path = os.path.abspath(os.path.expandvars(os.path.expanduser(args.manifest)))
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)

    raw_tpls = layout_solver.load_templates()
    items = raw_tpls.get("templates", raw_tpls) if isinstance(raw_tpls, dict) else raw_tpls
    tpls = {t["id"]: t for t in items} if isinstance(items, list) else items

    # M3：模板（CPU 轻量）与实图（Blender 串行不争抢）双通道并行，按 manifest 原序汇总
    def _run_figures_seq():
        return [eval_figure(fig, manifest_path=manifest_path) for fig in manifest["figures"]]

    with ThreadPoolExecutor(max_workers=2) as ex:
        fig_fut = ex.submit(_run_figures_seq)
        tpl_cases = [eval_template(tid, tpls[tid]) for tid in manifest["templates"]]
        fig_cases = fig_fut.result()
    cases = tpl_cases + fig_cases

    result = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "blender_version": get_blender_version(),
        "spec_hashes": collect_spec_hashes(manifest_path),
        "regression_tol": REGRESSION_TOL,
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "assets_qa": {
            "ok": assets_qa["ok"],
            "counts": assets_qa["counts"],
            "errors": assets_qa["errors"],
            "elapsed_s": assets_qa["elapsed_s"],
        },
        "cases": cases,
        "all_ok": bool(assets_qa["ok"]) and all(c["ok"] for c in cases),
    }

    print_table(result)
    print(f"Assets QA: {'PASS' if assets_qa['ok'] else 'FAIL'} "
          f"({assets_qa['counts']['components']} comps / {assets_qa['counts']['materials']} mats / "
          f"{assets_qa['counts']['corpus_entries']} corpus, {len(assets_qa['errors'])} error(s))")
    if not assets_qa["ok"]:
        for err in assets_qa["errors"]:
            print("  FAIL", err)

    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

    if args.update_baseline:
        os.makedirs(os.path.dirname(os.path.abspath(args.update_baseline)), exist_ok=True)
        with open(args.update_baseline, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"Baseline written to {args.update_baseline}")
        return 0 if result["all_ok"] else 1

    if args.baseline:
        with open(args.baseline, encoding="utf-8") as f:
            base = json.load(f)
        regs = compare_with_baseline(result, base)
        if regs or not assets_qa["ok"]:
            print("REGRESSIONS DETECTED:")
            for r in regs:
                print("  -", r)
            for err in assets_qa["errors"]:
                print("  - [assets_qa]", err)
            return 1
        print(f"REGRESSION CHECK PASSED (baseline: {base.get('generated_at')}, {base.get('blender_version')})")
        return 0

    return 0 if result["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
