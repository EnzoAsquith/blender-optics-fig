# -*- coding: utf-8 -*-
"""
checks/visual.py — 视觉检查器（B2）。

对成品图（PNG + 可选 PDF / report.json / 金标参考图）做确定性视觉检查，
**不抛异常，返回结构化警告/指标**：

  W_LABEL_OVERLAP   标签包围盒两两重叠（IoU > max_label_iou）
  W_MIN_FONT        PDF 中存在字号 < min_font_pt 的文字
  W_WHITESPACE      画面留白比例超出 [min_whitespace_ratio, max_whitespace_ratio]
  W_COLOR_DE        与参考图（或目标主色）的 CIELAB ΔE76 > max_delta_e
  W_SSIM            与金标参考图的灰度 SSIM < min_ssim

依赖：仅 numpy + PIL + PyMuPDF（无 scipy/skimage/opencv）。
阈值全部从 checks/thresholds.json 读取。

用法
  python checks/visual.py --image fig.png [--pdf fig.pdf] [--ref golden.png] [--report report.json]
  python checks/visual.py --selftest        # 金标图通过 + 3 个负样本 + 2000px 计时
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
import time

import numpy as np
from PIL import Image

try:
    import pymupdf
except Exception:                     # noqa: BLE001
    pymupdf = None

from optics_kb.core.utils import box_iou as _iou
from optics_kb.paths import REPO_ROOT, THRESHOLDS_JSON

THRESHOLDS_PATH = THRESHOLDS_JSON
_IMG_CACHE: dict[tuple[str, float], tuple[np.ndarray, np.ndarray]] = {}


def load_thresholds(path: str = THRESHOLDS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ============================================================ 颜色空间 (CIELAB)
def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """rgb: (..., 3) float in [0, 255] or [0, 1] -> CIELAB (D65) (..., 3)。"""
    arr = np.asarray(rgb, dtype=np.float64)
    if arr.max() > 1.0 + 1e-6:
        arr = arr / 255.0
    arr = np.clip(arr, 0.0, 1.0)
    lin = np.where(arr <= 0.04045, arr / 12.92, ((arr + 0.055) / 1.055) ** 2.4)
    # sRGB -> XYZ (D65)
    M = np.array([
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ], dtype=np.float64)
    xyz = lin @ M.T
    # Normalize by D65 white point
    xyz = xyz / np.array([0.95047, 1.00000, 1.08883])
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16.0) / 116.0)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def delta_e76(rgb1: np.ndarray, rgb2: np.ndarray) -> np.ndarray:
    """CIELAB ΔE76 欧氏距离。"""
    lab1 = srgb_to_lab(rgb1)
    lab2 = srgb_to_lab(rgb2)
    return np.linalg.norm(lab1 - lab2, axis=-1)


# ============================================================ 图像工具 & SSIM
def _load_rgb_white(path: str) -> tuple[np.ndarray, np.ndarray]:
    """加载图像，透明底合成到纯白，返回 (rgb uint8 HxWx3, content_mask bool HxW)；带进程内 mtime 缓存。"""
    abs_p = os.path.abspath(path)
    key = (abs_p, os.path.getmtime(abs_p))
    if key in _IMG_CACHE:
        return _IMG_CACHE[key]
    im = Image.open(abs_p).convert("RGBA")
    canvas = Image.new("RGBA", im.size, (255, 255, 255, 255))
    canvas.alpha_composite(im)
    rgb = np.asarray(canvas.convert("RGB"), dtype=np.uint8)
    alpha = np.asarray(im)[:, :, 3]
    if (alpha < 250).mean() > 0.05:
        mask = alpha > 8
    else:
        lum = np.asarray(canvas.convert("L"))
        mask = lum < 245
    if len(_IMG_CACHE) > 16:
        _IMG_CACHE.clear()
    _IMG_CACHE[key] = (rgb, mask)
    return rgb, mask


def _box_filter(img: np.ndarray, radius: int = 3) -> np.ndarray:
    """纯 numpy 积分图均值滤波，O(HW) 复杂度。"""
    k = 2 * radius + 1
    padded = np.pad(img, ((radius, radius), (radius, radius)), mode="reflect")
    # 沿行、列前缀和
    cs = np.cumsum(padded, axis=0)
    cs = np.pad(cs, ((1, 0), (0, 0)), mode="constant", constant_values=0.0)
    v = cs[k:, :] - cs[:-k, :]
    cs2 = np.cumsum(v, axis=1)
    cs2 = np.pad(cs2, ((0, 0), (1, 0)), mode="constant", constant_values=0.0)
    out = cs2[:, k:] - cs2[:, :-k]
    return out / (k * k)


def compute_ssim(rgb1: np.ndarray, rgb2: np.ndarray, max_dim: int = 1024) -> float:
    """灰度 SSIM（Wang et al., IEEE TIP 2004），自动对齐分辨率并降采样加速。"""
    im1 = Image.fromarray(rgb1).convert("L")
    im2 = Image.fromarray(rgb2).convert("L")
    w, h = im1.size
    scale = min(1.0, max_dim / max(w, h))
    nw, nh = max(16, int(round(w * scale))), max(16, int(round(h * scale)))
    if im1.size != (nw, nh):
        im1 = im1.resize((nw, nh), Image.Resampling.BILINEAR)
    if im2.size != (nw, nh):
        im2 = im2.resize((nw, nh), Image.Resampling.BILINEAR)

    x = np.asarray(im1, dtype=np.float64)
    y = np.asarray(im2, dtype=np.float64)
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2

    mu_x = _box_filter(x, radius=3)
    mu_y = _box_filter(y, radius=3)
    mu_x2 = mu_x * mu_x
    mu_y2 = mu_y * mu_y
    mu_xy = mu_x * mu_y

    sig_x2 = np.maximum(0.0, _box_filter(x * x, radius=3) - mu_x2)
    sig_y2 = np.maximum(0.0, _box_filter(y * y, radius=3) - mu_y2)
    sig_xy = _box_filter(x * y, radius=3) - mu_xy

    num = (2.0 * mu_xy + c1) * (2.0 * sig_xy + c2)
    den = (mu_x2 + mu_y2 + c1) * (sig_x2 + sig_y2 + c2)
    ssim_map = num / np.maximum(den, 1e-12)
    return float(np.mean(ssim_map))


def _dominant_color_delta_e(
    rgb: np.ndarray,
    ref_rgb: np.ndarray,
    sample_points: list[list[float]] | None = None,
    grid: int = 16,
) -> tuple[float, list[dict]]:
    """
    计算两图主色采样点的 ΔE76。
    若提供 sample_points（归一化坐标 [[x,y], ...]），在对应点 5×5 邻域取中值色比较；
    否则在非白前景区域的确定性网格采样点上比较，返回最大/90分位代表值及详情。
    """
    h, w, _ = rgb.shape
    if ref_rgb.shape[:2] != (h, w):
        ref_im = Image.fromarray(ref_rgb).resize((w, h), Image.Resampling.BILINEAR)
        ref_rgb = np.asarray(ref_im, dtype=np.uint8)

    details = []
    if sample_points:
        des = []
        for pt in sample_points:
            px = int(np.clip(round(pt[0] * (w - 1)), 0, w - 1))
            py = int(np.clip(round((1.0 - pt[1]) * (h - 1)), 0, h - 1))
            y0, y1 = max(0, py - 2), min(h, py + 3)
            x0, x1 = max(0, px - 2), min(w, px + 3)
            c1 = np.median(rgb[y0:y1, x0:x1].reshape(-1, 3), axis=0)
            c2 = np.median(ref_rgb[y0:y1, x0:x1].reshape(-1, 3), axis=0)
            de = float(delta_e76(c1, c2))
            des.append(de)
            details.append({"pt": pt, "de": round(de, 3)})
        return (max(des) if des else 0.0), details

    # 无显式采样点：按确定性色相/前景分桶，取参考图非白像素的均值主色对比
    # 降采样到 256px 边长保证极快且抗单像素锯齿
    scale = min(1.0, 256.0 / max(w, h))
    nw, nh = max(16, int(round(w * scale))), max(16, int(round(h * scale)))
    a = np.asarray(Image.fromarray(rgb).resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.float64)
    b = np.asarray(Image.fromarray(ref_rgb).resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.float64)
    lum_b = 0.299 * b[..., 0] + 0.587 * b[..., 1] + 0.114 * b[..., 2]
    fg = lum_b < 240.0
    if fg.sum() < 10:
        de_mean = float(delta_e76(a.mean(axis=(0, 1)), b.mean(axis=(0, 1))))
        return de_mean, [{"region": "global", "de": round(de_mean, 3)}]

    # 按参考图饱和度与色相分主色桶（中性灰 + 红/橙黄/绿青/蓝紫）
    mx = b.max(axis=-1)
    mn = b.min(axis=-1)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    buckets = {
        "neutral_fg": fg & (sat < 0.20),
        "warm_fg": fg & (sat >= 0.20) & (b[..., 0] >= b[..., 2]),
        "cool_fg": fg & (sat >= 0.20) & (b[..., 2] > b[..., 0]),
    }
    des = []
    for name, m in buckets.items():
        if m.sum() >= 10:
            c1 = np.median(a[m], axis=0)
            c2 = np.median(b[m], axis=0)
            de = float(delta_e76(c1, c2))
            des.append(de)
            details.append({"bucket": name, "pixels": int(m.sum()), "de": round(de, 3)})
    if not des:
        c1 = np.median(a[fg], axis=0)
        c2 = np.median(b[fg], axis=0)
        de = float(delta_e76(c1, c2))
        des.append(de)
        details.append({"bucket": "fg", "pixels": int(fg.sum()), "de": round(de, 3)})
    return max(des), details


# ============================================================ 标签 & PDF 检查
def _inspect_pdf(pdf_path: str) -> dict:
    """
    用 PyMuPDF 提取行/跨度（line/span）级真实文本重叠与最小字号：
    避免直接使用 MuPDF 启发式聚合后的 block 外包矩形 `blk["bbox"]`——在 PyMuPDF 2.x 中，
    对角分散的独立编号标注（如 callout 6/7/8/9）会被合并成一个中空的超大 block 矩形，
    导致位于其空白内部的其他编号（如 3）产生跨版本误报。
    检测：
      (1) 同行内不同 span 之间的水平压字 IoU；
      (2) 同 block 内不同行在垂直中心距 < 0.70 * min(h1, h2) 时的真实重叠（排除正常多行标签行距）；
      (3) 不同 block 之间任意两行真实文本包围盒 `ln["bbox"]` 的 IoU。
    """
    if pymupdf is None:
        return {"available": False, "min_font_pt": None, "max_iou": 0.0, "n_spans": 0, "overlaps": []}
    doc = pymupdf.open(pdf_path)
    try:
        pg = doc[0]
        d = pg.get_text("dict")
    finally:
        doc.close()
    min_pt = None
    n_spans = 0
    n_lines = 0
    block_lines: list[list[tuple[tuple[float, float, float, float], str]]] = []
    overlaps: list[dict] = []
    max_iou = 0.0

    for blk in d.get("blocks", []):
        if blk.get("type") != 0:
            continue
        same_blk_lines: list[tuple[tuple[float, float, float, float], str]] = []
        for ln in blk.get("lines", []):
            txt = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
            if not txt:
                continue
            n_lines += 1
            same_blk_lines.append((tuple(float(v) for v in ln["bbox"]), txt))
            span_sizes = [float(s["size"]) for s in ln.get("spans", []) if s.get("text", "").strip()]
            if span_sizes:
                n_spans += len(span_sizes)
                line_max = max(span_sizes)
                main_sizes = [sz for sz in span_sizes if sz >= 0.75 * line_max]
                sz_eff = min(main_sizes) if main_sizes else line_max
                if min_pt is None or sz_eff < min_pt:
                    min_pt = sz_eff
            # 检查同行内是否有多个独立 span 水平压字重叠
            spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
            for si in range(len(spans)):
                sb1 = tuple(float(v) for v in spans[si]["bbox"])
                for sj in range(si + 1, len(spans)):
                    sb2 = tuple(float(v) for v in spans[sj]["bbox"])
                    ov = _iou(sb1, sb2)
                    if ov > max_iou:
                        max_iou = ov
                    if ov > 0.0:
                        overlaps.append({"a": spans[si]["text"][:24], "b": spans[sj]["text"][:24], "iou": round(ov, 4)})
        # 同 block 内若两行垂直中心距 < 0.70 * min(h1, h2)，必然不是正常多行排版的行距而是真实压字
        for li in range(len(same_blk_lines)):
            b1, t1 = same_blk_lines[li]
            h1 = max(b1[3] - b1[1], 1e-6)
            cy1 = 0.5 * (b1[1] + b1[3])
            for lj in range(li + 1, len(same_blk_lines)):
                b2, t2 = same_blk_lines[lj]
                h2 = max(b2[3] - b2[1], 1e-6)
                cy2 = 0.5 * (b2[1] + b2[3])
                if abs(cy1 - cy2) < 0.70 * min(h1, h2):
                    ov = _iou(b1, b2)
                    if ov > max_iou:
                        max_iou = ov
                    if ov > 0.0:
                        overlaps.append({"a": t1[:24], "b": t2[:24], "iou": round(ov, 4)})
        if same_blk_lines:
            block_lines.append(same_blk_lines)

    # 跨独立文本块按真实行包围盒逐对检测 IoU（杜绝中空聚合 block 误报）
    for bi in range(len(block_lines)):
        for bj in range(bi + 1, len(block_lines)):
            for b1, t1 in block_lines[bi]:
                for b2, t2 in block_lines[bj]:
                    ov = _iou(b1, b2)
                    if ov > max_iou:
                        max_iou = ov
                    if ov > 0.0:
                        overlaps.append({"a": t1[:24], "b": t2[:24], "iou": round(ov, 4)})

    return {
        "available": True,
        "min_font_pt": round(min_pt, 3) if min_pt is not None else None,
        "max_iou": round(max_iou, 4),
        "n_spans": n_spans,
        "n_lines": n_lines,
        "overlaps": overlaps,
    }


def _content_bbox_norm(mask: np.ndarray) -> list[float] | None:
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return None
    h, w = mask.shape
    return [
        round(float(xs.min()) / w, 4),
        round(1.0 - float(ys.max()) / h, 4),
        round(float(xs.max()) / w, 4),
        round(1.0 - float(ys.min()) / h, 4),
    ]


# ============================================================ 主检查入口
def check_visual(
    image_path: str,
    pdf_path: str | None = None,
    ref_image_path: str | None = None,
    report_path: str | None = None,
    sample_points: list[list[float]] | None = None,
    thresholds: dict | None = None,
) -> dict:
    """
    执行全部视觉检查，不抛异常，返回：
      {"ok": bool, "warnings": [...], "metrics": {...}, "elapsed_s": float}
    """
    t0 = time.perf_counter()
    th = thresholds or load_thresholds()
    warnings: list[dict] = []
    metrics: dict = {}

    try:
        rgb, mask = _load_rgb_white(image_path)
    except Exception as exc:          # noqa: BLE001
        return {
            "ok": False,
            "warnings": [{"code": "W_IO", "detail": str(exc)}],
            "metrics": {},
            "elapsed_s": round(time.perf_counter() - t0, 4),
        }

    h, w, _ = rgb.shape
    metrics["resolution"] = [w, h]

    # 1) 留白比例
    white_thr = int(th.get("white_lum_threshold", 245))
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    ws_ratio = float((lum >= white_thr).mean())
    metrics["whitespace_ratio"] = round(ws_ratio, 4)
    metrics["content_bbox"] = _content_bbox_norm(mask)
    ws_lo = float(th.get("min_whitespace_ratio", 0.15))
    ws_hi = float(th.get("max_whitespace_ratio", 0.90))
    if ws_ratio < ws_lo or ws_ratio > ws_hi:
        warnings.append({
            "code": "W_WHITESPACE",
            "value": round(ws_ratio, 4),
            "range": [ws_lo, ws_hi],
            "detail": f"留白比例 {ws_ratio:.3f} 超出 [{ws_lo}, {ws_hi}]",
        })

    # 2) 标签重叠 & 最小字号（来自 report.json 和/或 PDF）
    max_iou = 0.0
    if report_path and os.path.isfile(report_path):
        try:
            with open(report_path, encoding="utf-8") as f:
                rep = json.load(f)
            max_iou = max(max_iou, float(rep.get("max_iou", 0.0)))
        except Exception as exc:      # noqa: BLE001
            warnings.append({"code": "W_REPORT_IO", "detail": str(exc)})

    if pdf_path and os.path.isfile(pdf_path):
        try:
            pdf_info = _inspect_pdf(pdf_path)
            metrics["pdf"] = {
                "min_font_pt": pdf_info["min_font_pt"],
                "max_iou": pdf_info["max_iou"],
                "n_lines": pdf_info.get("n_lines", 0),
            }
            max_iou = max(max_iou, float(pdf_info["max_iou"]))
            min_pt = pdf_info["min_font_pt"]
            thr_pt = float(th.get("min_font_pt", 5.0))
            if min_pt is not None and min_pt < thr_pt:
                warnings.append({
                    "code": "W_MIN_FONT",
                    "value": min_pt,
                    "threshold": thr_pt,
                    "detail": f"最小字号 {min_pt:.2f} pt < {thr_pt:.2f} pt",
                })
        except Exception as exc:      # noqa: BLE001
            warnings.append({"code": "W_PDF_IO", "detail": str(exc)})

    metrics["max_label_iou"] = round(max_iou, 4)
    iou_thr = float(th.get("max_label_iou", 0.01))
    if max_iou > iou_thr:
        warnings.append({
            "code": "W_LABEL_OVERLAP",
            "value": round(max_iou, 4),
            "threshold": iou_thr,
            "detail": f"标签最大 IoU = {max_iou:.4f} > {iou_thr}",
        })

    # 3) 与参考图的 主色 ΔE + SSIM
    if ref_image_path and os.path.isfile(ref_image_path):
        try:
            ref_rgb, ref_mask = _load_rgb_white(ref_image_path)
            de_val, de_details = _dominant_color_delta_e(
                rgb, ref_rgb, sample_points=sample_points,
                grid=int(th.get("delta_e_sample_grid", 16)),
            )
            ssim_val = compute_ssim(rgb, ref_rgb, max_dim=int(th.get("ssim_max_dim", 1024)))
            metrics["delta_e"] = round(de_val, 3)
            metrics["delta_e_details"] = de_details
            metrics["ssim"] = round(ssim_val, 4)

            # 内容包围盒偏差（若两图均有内容）
            bb1 = metrics.get("content_bbox")
            bb2 = _content_bbox_norm(ref_mask)
            if bb1 and bb2:
                metrics["bbox_max_diff"] = round(max(abs(a - b) for a, b in zip(bb1, bb2)), 4)

            de_thr = float(th.get("max_delta_e", 3.0))
            if de_val > de_thr:
                warnings.append({
                    "code": "W_COLOR_DE",
                    "value": round(de_val, 3),
                    "threshold": de_thr,
                    "detail": f"主色 ΔE = {de_val:.2f} > {de_thr}",
                })
            ssim_thr = float(th.get("min_ssim", 0.90))
            if ssim_val < ssim_thr:
                warnings.append({
                    "code": "W_SSIM",
                    "value": round(ssim_val, 4),
                    "threshold": ssim_thr,
                    "detail": f"SSIM = {ssim_val:.4f} < {ssim_thr}",
                })
        except Exception as exc:      # noqa: BLE001
            warnings.append({"code": "W_REF_IO", "detail": str(exc)})

    elapsed = round(time.perf_counter() - t0, 4)
    return {
        "ok": len(warnings) == 0,
        "warnings": warnings,
        "metrics": metrics,
        "elapsed_s": elapsed,
    }


# ============================================================ 自测（含 3 负样本）
def _make_pdf_sample(pdf_path: str, overlap: bool = False, font_pt: float = 6.2) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams["pdf.fonttype"] = 42
    fig = plt.figure(figsize=(100 / 25.4, 60 / 25.4), dpi=150)
    fig.patch.set_facecolor("white")
    if overlap:
        fig.text(0.40, 0.50, "Label Alpha", fontsize=font_pt)
        fig.text(0.41, 0.50, "Label Beta", fontsize=font_pt)
    else:
        fig.text(0.20, 0.70, "Label Alpha", fontsize=font_pt)
        fig.text(0.20, 0.30, "Label Beta", fontsize=font_pt)
    fig.savefig(pdf_path)
    plt.close(fig)


def selftest() -> int:
    fails = []

    def chk(cond: bool, msg: str):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    thz_png = os.path.join(REPO_ROOT, "tests", "fixtures", "thz_tds_sample.png")
    thz_pdf = os.path.join(REPO_ROOT, "tests", "fixtures", "thz_tds_sample.pdf")

    print("[1] 样例图通过（THz-TDS 174mm）")
    r_thz = check_visual(thz_png, pdf_path=thz_pdf, ref_image_path=thz_png)
    chk(r_thz["ok"], f"THz-TDS 样例 ok={r_thz['ok']} warnings={[w['code'] for w in r_thz['warnings']]} "
        f"(ws={r_thz['metrics'].get('whitespace_ratio')}, min_pt={r_thz['metrics'].get('pdf',{}).get('min_font_pt')}, "
        f"ssim={r_thz['metrics'].get('ssim')}, {r_thz['elapsed_s']}s)")

    print("[2] 3 个负样本分别触发专属警告")
    with tempfile.TemporaryDirectory() as td:
        # 构造 2000×1333 测试基图（白底 + 色块，用于精确计时和改色测试）
        base = np.full((1333, 2000, 3), 255, dtype=np.uint8)
        base[300:1000, 300:900] = [216, 30, 14]      # 泵浦红
        base[300:1000, 1100:1700] = [60, 120, 200]   # 蓝玻璃
        base_png = os.path.join(td, "base.png")
        Image.fromarray(base).save(base_png)

        # 负样本 1：压字重叠
        pdf_ov = os.path.join(td, "neg_overlap.pdf")
        _make_pdf_sample(pdf_ov, overlap=True, font_pt=7.0)
        r1 = check_visual(base_png, pdf_path=pdf_ov)
        codes1 = [w["code"] for w in r1["warnings"]]
        chk("W_LABEL_OVERLAP" in codes1, f"负样本1（压字重叠）→ {codes1} (IoU={r1['metrics']['max_label_iou']})")

        # 负样本 2：字号 4 pt
        pdf_sm = os.path.join(td, "neg_font4.pdf")
        _make_pdf_sample(pdf_sm, overlap=False, font_pt=4.0)
        r2 = check_visual(base_png, pdf_path=pdf_sm)
        codes2 = [w["code"] for w in r2["warnings"]]
        chk("W_MIN_FONT" in codes2, f"负样本2（字号 4 pt）→ {codes2} (min_pt={r2['metrics']['pdf']['min_font_pt']})")

        # 负样本 3：改色 ΔE ≈ 10+
        shifted = base.copy()
        shifted[300:1000, 300:900] = [180, 55, 45]   # 明显偏色
        shift_png = os.path.join(td, "neg_color.png")
        Image.fromarray(shifted).save(shift_png)
        r3 = check_visual(shift_png, ref_image_path=base_png)
        codes3 = [w["code"] for w in r3["warnings"]]
        chk("W_COLOR_DE" in codes3, f"负样本3（改色 ΔE）→ {codes3} (ΔE={r3['metrics']['delta_e']})")

        print("[3] 2000 px 图检查耗时 < 5 s")
        chk(r3["elapsed_s"] < 5.0, f"2000×1333 图全检耗时 {r3['elapsed_s']:.3f} s < 5.0 s")

    print()
    if fails:
        print(f"SELFTEST FAILED ({len(fails)})")
        return 1
    print("SELFTEST PASSED")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="B2 视觉检查器")
    ap.add_argument("--image", help="待检 PNG 路径")
    ap.add_argument("--pdf", help="对应 PDF 路径（用于真文字字号与重叠检测）")
    ap.add_argument("--ref", help="金标参考图 PNG 路径（用于 ΔE 与 SSIM）")
    ap.add_argument("--report", help="annotate.py 输出的 report.json")
    ap.add_argument("--thresholds", default=THRESHOLDS_PATH, help="阈值 JSON 路径")
    ap.add_argument("--selftest", action="store_true", help="运行金标 + 3 负样本 + 性能自测")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.image:
        ap.error("需要 --image 或 --selftest")
    res = check_visual(
        args.image,
        pdf_path=args.pdf,
        ref_image_path=args.ref,
        report_path=args.report,
        thresholds=load_thresholds(args.thresholds),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
