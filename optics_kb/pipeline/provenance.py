# -*- coding: utf-8 -*-
"""
provenance.py — E1 科研图表全链路溯源与复现验证（M1/M2 重构版）。

每张出图记录：
  * spec 文件及全部核心脚本 sha256
  * Blender 版本、Python 版本、操作系统
  * 实际嵌入 PDF 字体列表 + matplotlib 字体栈
  * 色板（YAML 声明光束波长→Hex + 标注色板）
  * 产物文件（render 纯像素 sha256、最终输出 .png 文件级 sha256）与尺寸

用法：
  python provenance.py record specs/thz_tds.yaml [--out out/_tests/prov] [--report-out r.json]
  python provenance.py --reproduce out/_tests/prov/provenance.json [--report-out r.json]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import subprocess
import sys
import tempfile

import matplotlib as mpl
import pymupdf
from PIL import Image

from optics_kb.core.utils import (
    get_blender_version,
    relpath_safe,
    resolve_path,
    sha256_file,
    sha256_image_pixels,
    wavelength_to_hex,
)
from optics_kb.paths import REPO_ROOT, is_within
from optics_kb.pipeline import figure

TRACKED_SCRIPTS = [
    "optics_kb/core/utils.py",
    "optics_kb/pipeline/figure.py",
    "optics_kb/pipeline/annotate.py",
    "optics_kb/blender/builders.py",
    "optics_kb/core/layout_solver.py",
    "optics_kb/blender/stacks.py",
    "optics_kb/core/component_geometry.py",
    "references/components_spec.json",
]


def extract_pdf_fonts(pdf_path: str) -> list[str]:
    if not pdf_path or not os.path.isfile(pdf_path):
        return []
    doc = pymupdf.open(pdf_path)
    fonts = sorted({f[3] for f in doc[0].get_fonts(full=True) if len(f) > 3 and f[3]})
    doc.close()
    return fonts


def extract_palette(spec: dict) -> dict:
    beams = {}
    for b in spec.get("beams") or []:
        name = b.get("name") or b.get("material") or "beam"
        hexcol = b.get("color_hex")
        if not hexcol and b.get("wavelength_nm") is not None:
            hexcol = wavelength_to_hex(float(b["wavelength_nm"]))
        beams[name] = {
            "material": b.get("material"),
            "wavelength_nm": b.get("wavelength_nm"),
            "hex": hexcol,
        }
    return {"beams": beams, "ink": "#1D2024", "background": "#FFFFFF"}


def _run_figure_all(spec_path: str, out_dir: str) -> dict:
    rep_file = os.path.join(out_dir, "_figure_report.json")
    cmd = [
        sys.executable, "-m", "optics_kb.pipeline.figure",
        "all", spec_path, "--out", out_dir, "--report-out", rep_file,
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = REPO_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"figure.py all 失败 (rc={proc.returncode}):\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}")
    if os.path.isfile(rep_file):
        with open(rep_file, encoding="utf-8") as f:
            return json.load(f)
    return {}


def record(spec_path: str, out_dir: str | None = None) -> dict:
    abs_spec = os.path.abspath(spec_path)
    spec, base_dir = figure.load_spec(abs_spec)
    work_dir = figure._work_dir(spec, base_dir, out_dir)

    summary = _run_figure_all(abs_spec, work_dir)
    render_png = os.path.join(work_dir, "render.png")
    stem = os.path.join(work_dir, spec["output"]["stem"])
    final_png = stem + ".png"
    final_pdf = stem + ".pdf"

    script_hashes = {}
    for rel in TRACKED_SCRIPTS:
        p = os.path.join(REPO_ROOT, rel)
        if os.path.isfile(p):
            script_hashes[rel] = sha256_file(p)

    labels_rel = (spec.get("annotation") or {}).get("labels")
    labels_abs = figure._resolve_path(labels_rel, base_dir) if labels_rel else None
    if labels_abs and os.path.isfile(labels_abs):
        script_hashes["labels_spec"] = sha256_file(labels_abs)

    with Image.open(final_png) as im:
        final_size = list(im.size)

    prov = {
        "schema_version": "1.0",
        "recorded_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "figure_id": spec["id"],
        "spec_path": relpath_safe(abs_spec, REPO_ROOT if is_within(abs_spec, REPO_ROOT) else work_dir),
        "spec_sha256": sha256_file(abs_spec),
        "seed": (spec.get("scene") or {}).get("seed"),
        "engine": (spec.get("scene") or {}).get("engine"),
        "samples": (spec.get("scene") or {}).get("samples"),
        "blender_version": get_blender_version(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "fonts": {
            "matplotlib_sans_serif": list(mpl.rcParams.get("font.sans-serif", [])),
            "pdf_embedded": extract_pdf_fonts(final_pdf),
        },
        "palette": extract_palette(spec),
        "script_hashes": script_hashes,
        "artifacts": {
            "render_png": relpath_safe(render_png, work_dir),
            "render_pixels_sha256": sha256_image_pixels(render_png),
            "final_png": relpath_safe(final_png, work_dir),
            "final_png_sha256": sha256_file(final_png),
            "final_png_size": final_size,
            "final_pdf": relpath_safe(final_pdf, work_dir) if os.path.isfile(final_pdf) else None,
        },
        "figure_summary": {
            "width_mm": (summary.get("annotate") or {}).get("width_mm"),
            "height_mm": (summary.get("annotate") or {}).get("height_mm"),
        },
    }

    prov_path = os.path.join(work_dir, "provenance.json")
    with open(prov_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(prov, f, ensure_ascii=False, indent=2)
    prov["provenance_path"] = prov_path
    return prov


def reproduce(prov_path: str) -> dict:
    with open(prov_path, encoding="utf-8") as f:
        orig = json.load(f)

    spec_path = resolve_path(orig["spec_path"], os.path.dirname(os.path.abspath(prov_path)), root_dir=REPO_ROOT)
    mismatches = []

    cur_spec_hash = sha256_file(spec_path)
    if cur_spec_hash != orig["spec_sha256"]:
        mismatches.append(f"spec_sha256 变更: {orig['spec_sha256'][:12]} != {cur_spec_hash[:12]}")

    for rel, old_h in (orig.get("script_hashes") or {}).items():
        if rel == "labels_spec":
            continue
        p = os.path.join(REPO_ROOT, rel)
        if not os.path.isfile(p) or sha256_file(p) != old_h:
            mismatches.append(f"脚本 {rel} 哈希变更")

    spec, _ = figure.load_spec(spec_path)
    with tempfile.TemporaryDirectory(prefix="repro_") as td:
        _run_figure_all(spec_path, td)
        new_render = os.path.join(td, "render.png")
        new_final = os.path.join(td, spec["output"]["stem"] + ".png")
        h_render_new = sha256_image_pixels(new_render)
        h_final_new = sha256_file(new_final)

    h_render_orig = orig["artifacts"]["render_pixels_sha256"]
    h_final_orig = orig["artifacts"]["final_png_sha256"]
    if h_render_new != h_render_orig:
        mismatches.append(f"render.png 像素 sha256 不一致: orig={h_render_orig[:16]} vs new={h_render_new[:16]}")
    if h_final_new != h_final_orig:
        mismatches.append(f"final PNG sha256 不一致: orig={h_final_orig[:16]} vs new={h_final_new[:16]}")

    return {
        "ok": len(mismatches) == 0,
        "figure_id": orig["figure_id"],
        "orig_final_sha256": h_final_orig,
        "repro_final_sha256": h_final_new,
        "orig_render_sha256": h_render_orig,
        "repro_render_sha256": h_render_new,
        "blender_version": get_blender_version(),
        "mismatches": mismatches,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="E1 图表溯源记录与复现验证")
    ap.add_argument("action", nargs="?", choices=["record"], help="record: 生成图表并写入 provenance.json")
    ap.add_argument("spec", nargs="?", help="figure YAML 路径（record 模式必填）")
    ap.add_argument("--out", "--output-dir", dest="out", help="输出目录（record 模式可选）")
    ap.add_argument("--reproduce", metavar="PROVENANCE_JSON", help="读取 provenance.json 重跑并比对 PNG sha256")
    ap.add_argument("--report-out", help="将结构化结果写入指定 JSON 文件")
    args = ap.parse_args(argv)

    def _emit(res: dict, rc: int) -> int:
        if args.report_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.report_out)), exist_ok=True)
            with open(args.report_out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(res, f, ensure_ascii=False, indent=2)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return rc

    if args.reproduce:
        res = reproduce(args.reproduce)
        return _emit(res, 0 if res["ok"] else 1)

    if args.action == "record" and args.spec:
        res = record(args.spec, out_dir=args.out)
        return _emit(res, 0)

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
