# -*- coding: utf-8 -*-
"""
tests/test_figure.py — A5 端到端验收测试（仓内自包含）。

验收项：
  1. `python -m optics_kb.pipeline.figure all specs/pump_probe_demo.yaml --check` 退出码 0，
     产出 174 mm 宽 PDF（±0.1 mm），通过 B1 物理 + B2 视觉双门禁
  2. `python -m optics_kb.pipeline.figure all specs/fig1_device.yaml --check` 退出码 0，
     产出 85 mm 宽 PDF（±0.1 mm）
  3. 改 YAML 里的一个参数（换波长 800 nm -> 532 nm）：
     光束颜色发生显著变化（ΔE > 20），且其余非光束区域像素 SSIM > 0.99

用法：
  python tests/test_figure.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

import numpy as np
import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.checks import visual as chk_vis  # noqa: E402

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run_figure(args: list[str]) -> tuple[int, dict]:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        rep_path = tf.name
    try:
        cmd = [sys.executable, "-m", "optics_kb.pipeline.figure"] + args + ["--report-out", rep_path]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        data = {}
        if os.path.isfile(rep_path) and os.path.getsize(rep_path) > 0:
            with open(rep_path, encoding="utf-8") as f:
                data = json.load(f)
        if proc.returncode != 0 and not data:
            data = {"stderr": (proc.stderr or "")[-500:]}
        return proc.returncode, data
    finally:
        if os.path.exists(rep_path):
            os.remove(rep_path)


def main() -> int:
    print("[1] Pump-Probe 纯拓扑驱动端到端出图 + --check")
    out_pp = os.path.join(ROOT, "out", "_tests", "fig_pump_probe")
    rc, d_pp = run_figure(["all", "specs/pump_probe_demo.yaml", "--out", out_pp, "--check"])
    chk(rc == 0 and d_pp.get("ok"), f"pump_probe_demo all --check 退出码={rc} ok={d_pp.get('ok')} ({d_pp.get('elapsed_s')}s)")
    ann = d_pp.get("annotate") or {}
    pdf_path = ann.get("pdf")
    if pdf_path and os.path.isfile(pdf_path):
        pg = pymupdf.open(pdf_path)[0].rect
        w_mm = pg.width / 72.0 * 25.4
        chk(abs(w_mm - 174.0) <= 0.1, f"Pump-Probe PDF 宽度 {w_mm:.2f} mm（目标 174.0 ± 0.1）")
    else:
        chk(False, f"未生成 PDF: {pdf_path}")
    chk(ann.get("n_legend") == 9 and ann.get("n_callouts") == 9,
        f"标签数一致：callouts={ann.get('n_callouts')}, legend={ann.get('n_legend')}")
    chk(((d_pp.get("check") or {}).get("physics") or {}).get("ok") is True, "B1 物理检查通过")
    chk(((d_pp.get("check") or {}).get("visual") or {}).get("ok") is True, "B2 视觉检查通过")

    print("[2] Fig.1 多层器件叠层端到端出图 + --check")
    out_f1 = os.path.join(ROOT, "out", "_tests", "fig1_device_stack")
    rc2, d_fig1 = run_figure(["all", "specs/fig1_device.yaml", "--out", out_f1, "--check"])
    chk(rc2 == 0 and d_fig1.get("ok"), f"fig1_device all --check 退出码={rc2} ok={d_fig1.get('ok')} ({d_fig1.get('elapsed_s')}s)")
    ann2 = d_fig1.get("annotate") or {}
    pdf2 = ann2.get("pdf")
    if pdf2 and os.path.isfile(pdf2):
        pg2 = pymupdf.open(pdf2)[0].rect
        w2_mm = pg2.width / 72.0 * 25.4
        chk(abs(w2_mm - 85.0) <= 0.1, f"Fig.1 PDF 宽度 {w2_mm:.2f} mm（目标 85.0 ± 0.1）")
    else:
        chk(False, f"未生成 Fig.1 PDF: {pdf2}")

    print("[3] 参数单点变更测试（THz-TDS 拓扑模式换波长 800 nm -> 532 nm，其余像素 SSIM > 0.99）")
    out_base = os.path.join(ROOT, "out", "_tests", "fig_thz_800nm")
    out_532 = os.path.join(ROOT, "out", "_tests", "fig_thz_532nm")
    rc_b, d_b = run_figure(["all", "specs/thz_tds.yaml", "--out", out_base])
    rc_5, d_5 = run_figure(["all", "specs/thz_tds.yaml", "--out", out_532, "--set", "beams.0.wavelength_nm=532"])
    chk(rc_b == 0 and rc_5 == 0, f"800 nm ({d_b.get('elapsed_s')}s) 与 532 nm ({d_5.get('elapsed_s')}s) 出图均成功")

    r_base_png = os.path.join(out_base, "render.png")
    r_532_png = os.path.join(out_532, "render.png")
    if os.path.isfile(r_base_png) and os.path.isfile(r_532_png):
        rgb_a, _ = chk_vis._load_rgb_white(r_base_png)
        rgb_b, _ = chk_vis._load_rgb_white(r_532_png)
        red_mask = (rgb_a[..., 0].astype(int) - rgb_a[..., 1].astype(int) > 55) & (rgb_a[..., 0] > 140)
        if red_mask.sum() > 20:
            de_beam = float(chk_vis.delta_e76(rgb_a[red_mask].mean(axis=0), rgb_b[red_mask].mean(axis=0)))
            chk(de_beam > 20.0, f"光束像素颜色显著改变（ΔE = {de_beam:.1f} > 20）")
            a_bg, b_bg = rgb_a.copy(), rgb_b.copy()
            m_dil = red_mask.copy()
            for dy in (-2, -1, 0, 1, 2):
                for dx in (-2, -1, 0, 1, 2):
                    m_dil |= np.roll(np.roll(red_mask, dy, axis=0), dx, axis=1)
            a_bg[m_dil] = 255
            b_bg[m_dil] = 255
            ssim_rest = chk_vis.compute_ssim(a_bg, b_bg, max_dim=1024)
            chk(ssim_rest > 0.99, f"其余非光束区域 SSIM = {ssim_rest:.5f} > 0.99")
        else:
            chk(False, "未在基图中检测到红光束像素")
    else:
        chk(False, "缺少对比渲染图")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
