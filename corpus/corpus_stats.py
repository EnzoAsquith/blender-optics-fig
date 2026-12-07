# -*- coding: utf-8 -*-
"""
corpus/corpus_stats.py — C2 顶刊图例语料库定量统计。

计算 PROMPT_ROADMAP §C2 要求的全部 7 项视觉统计指标（纯 numpy + PIL + matplotlib，零外部依赖，100% 确定性）：
  1. white_bg_ratio           白底占比（ratio, 0–1）
  2. dominant_color_count     主色数（k-means k<=8，前景占比>=2% 的独立色簇数，count）
  3. norm_stroke_width        线宽 / 图宽比（暗色细笔画中位宽度 / 图宽，ratio）
  4. text_height_ratio        文字高度 / 图宽比（暗色字符连通域中位高度 / 图宽，ratio）
  5. annotation_count         标注数量（字符连通域水平聚类后的标签块数，count）
  6. gradient_shadow_usage    阴影/渐变强度（平滑中低梯度非白像素占比，ratio, 0–1）
  7. margin_whitespace_ratio  四周留白比例（主内容包围盒外面积占比，ratio, 0–1）

输出：
  * corpus/corpus_stats.json     含 n / median / iqr / q25 / q75 / by_category / per_image
  * corpus/corpus_stats.md       指标定义、计算方式、单位及实测统计表
  * corpus/corpus_stats_plots.png 4 指标直方图 + 类别箱线图

用法：
  python corpus/corpus_stats.py
  python corpus/corpus_stats.py --verify-determinism   # 连跑两次验证 JSON sha256 一致
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from optics_kb.core.utils import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()
import time
from collections import deque

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "corpus.csv")
JSON_PATH = os.path.join(HERE, "corpus_stats.json")
MD_PATH = os.path.join(HERE, "corpus_stats.md")
PLOT_PATH = os.path.join(HERE, "corpus_stats_plots.png")

METRIC_META = {
    "white_bg_ratio": {
        "name_zh": "白底占比",
        "unit": "ratio (0-1)",
        "definition": "合成至纯白背景后，灰度亮度 lum >= 245 的像素占全图比例。",
    },
    "dominant_color_count": {
        "name_zh": "主色数 (k<=8)",
        "unit": "count",
        "definition": "对非白前景像素（lum < 240）做确定性 k-means（k=8，固定 seed=42），统计像素占比 >= 3% 且彼此欧氏 RGB 距离 >= 28 的有效主色数。",
    },
    "norm_stroke_width": {
        "name_zh": "归一化线宽",
        "unit": "ratio (px / img_width)",
        "definition": "在暗色细线像素（lum < 140 且非大实心块）上统计水平/垂直连续行程长度（<= 12 px）的中位数，除以图宽。",
    },
    "text_height_ratio": {
        "name_zh": "文字高度 / 图宽比",
        "unit": "ratio (px / img_width)",
        "definition": "在二值化暗色连通域中筛选满足字符尺寸与宽高比约束的候选连通域，取其中位高度除以图宽。",
    },
    "annotation_count": {
        "name_zh": "标注数量",
        "unit": "count",
        "definition": "将检测到的字符级暗色连通域按行距与字距聚类合并为独立文本标签块的总数。",
    },
    "gradient_shadow_usage": {
        "name_zh": "阴影 / 渐变使用率",
        "unit": "ratio (0-1)",
        "definition": "非白前景像素中，空间梯度幅值处于平滑过渡区间 [3, 25]（既非纯平色块也非锐利边缘）的像素占前景比例。",
    },
    "margin_whitespace_ratio": {
        "name_zh": "留白比例（外边距）",
        "unit": "ratio (0-1)",
        "definition": "主内容（lum < 245，去除 1% 边缘噪点）紧致包围盒以外的面积占全图比例。",
    },
}


def _load_resized(path: str, max_dim: int = 640) -> tuple[np.ndarray, int, int]:
    """返回 (RGB uint8 HxWx3, orig_w, orig_h)。"""
    im = Image.open(path).convert("RGBA")
    orig_w, orig_h = im.size
    canvas = Image.new("RGBA", im.size, (255, 255, 255, 255))
    canvas.alpha_composite(im)
    rgb_im = canvas.convert("RGB")
    scale = min(1.0, max_dim / max(orig_w, orig_h))
    nw, nh = max(32, int(round(orig_w * scale))), max(32, int(round(orig_h * scale)))
    if (nw, nh) != (orig_w, orig_h):
        rgb_im = rgb_im.resize((nw, nh), Image.Resampling.BILINEAR)
    return np.asarray(rgb_im, dtype=np.uint8), orig_w, orig_h


def _kmeans_dominant_colors(fg_pixels: np.ndarray, k: int = 8) -> int:
    """确定性 k-means（固定 stride 采样 + 固定 seed=42），返回有效主色数。"""
    n = fg_pixels.shape[0]
    if n < 20:
        return 1
    # 确定性等步长抽样最多 4000 个前景像素
    step = max(1, n // 4000)
    pts = fg_pixels[::step].astype(np.float64)
    if pts.shape[0] < k:
        return max(1, pts.shape[0])

    rng = np.random.default_rng(42)
    idx = rng.choice(pts.shape[0], size=k, replace=False)
    centers = pts[idx].copy()
    for _ in range(15):
        dists = np.linalg.norm(pts[:, None, :] - centers[None, :, :], axis=2)
        labels = np.argmin(dists, axis=1)
        new_c = centers.copy()
        for ci in range(k):
            m = labels == ci
            if m.any():
                new_c[ci] = pts[m].mean(axis=0)
        if np.allclose(new_c, centers, atol=0.5):
            centers = new_c
            break
        centers = new_c

    counts = np.bincount(labels, minlength=k).astype(np.float64)
    fracs = counts / max(1.0, counts.sum())
    order = np.argsort(-fracs)
    kept = []
    for ci in order:
        if fracs[ci] < 0.03:
            continue
        c = centers[ci]
        if all(np.linalg.norm(c - kc) >= 28.0 for kc in kept):
            kept.append(c)
    return max(1, len(kept))


def _estimate_stroke_width(dark_mask: np.ndarray) -> float:
    """在暗色掩膜上统计 <= 12 px 的细笔画游程中位数。"""
    h, w = dark_mask.shape
    runs = []
    # 每隔 2 行/列采样，保证确定性与速度
    for r in range(0, h, 2):
        row = dark_mask[r]
        if not row.any():
            continue
        diff = np.diff(np.concatenate(([0], row.view(np.uint8), [0])))
        starts = np.where(diff == 1)[0]
        ends = np.where(diff == -1)[0]
        lens = ends - starts
        valid = lens[(lens >= 1) & (lens <= 12)]
        if valid.size:
            runs.append(valid)
    for c in range(0, w, 2):
        col = dark_mask[:, c]
        if not col.any():
            continue
        diff = np.diff(np.concatenate(([0], col.view(np.uint8), [0])))
        starts = np.where(diff == 1)[0]
        ends = np.where(diff == -1)[0]
        lens = ends - starts
        valid = lens[(lens >= 1) & (lens <= 12)]
        if valid.size:
            runs.append(valid)
    if not runs:
        return 1.5
    all_runs = np.concatenate(runs)
    return float(np.median(all_runs))


def _connected_text_stats(dark_mask: np.ndarray) -> tuple[float, int]:
    """
    4-连通域检测暗色字符候选，返回 (中位字符高度_px, 聚类后标注块数)。
    """
    h, w = dark_mask.shape
    visited = np.zeros((h, w), dtype=np.uint8)
    ys, xs = np.where(dark_mask)
    char_boxes = []
    min_h = max(3, int(round(h * 0.006)))
    max_h = max(14, int(round(h * 0.045)))
    max_w = max(14, int(round(w * 0.040)))

    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if visited[y0, x0]:
            continue
        q = deque([(y0, x0)])
        visited[y0, x0] = 1
        ymin = ymax = y0
        xmin = xmax = x0
        area = 0
        while q:
            cy, cx = q.popleft()
            area += 1
            if cy < ymin: ymin = cy
            if cy > ymax: ymax = cy
            if cx < xmin: xmin = cx
            if cx > xmax: xmax = cx
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and dark_mask[ny, nx]:
                    visited[ny, nx] = 1
                    q.append((ny, nx))
        bh = ymax - ymin + 1
        bw = xmax - xmin + 1
        if min_h <= bh <= max_h and 2 <= bw <= max_w:
            fill = area / float(bh * bw)
            if 0.12 <= fill <= 0.88 and (bw / float(bh)) <= 2.2:
                char_boxes.append((xmin, ymin, xmax, ymax, bh))

    if not char_boxes:
        return max(6.0, h * 0.014), 0

    med_h = float(np.median([b[4] for b in char_boxes]))

    # 水平聚类：同一行（|cy1 - cy2| <= 0.7*med_h）且水平间距 <= 1.4*med_h 归为同一个标注词/短语
    char_boxes.sort(key=lambda b: (b[1], b[0]))
    clusters: list[list[int]] = []
    used = [False] * len(char_boxes)
    for i in range(len(char_boxes)):
        if used[i]:
            continue
        used[i] = True
        grp = [i]
        q = deque([i])
        while q:
            cur = q.popleft()
            x0, y0, x1, y1, bh = char_boxes[cur]
            cy = 0.5 * (y0 + y1)
            for j in range(len(char_boxes)):
                if used[j]:
                    continue
                ax0, ay0, ax1, ay1, _ = char_boxes[j]
                acy = 0.5 * (ay0 + ay1)
                if abs(cy - acy) <= max(4.0, 0.75 * med_h):
                    hgap = max(0, ax0 - x1, x0 - ax1)
                    if hgap <= max(6.0, 1.5 * med_h):
                        used[j] = True
                        grp.append(j)
                        q.append(j)
        clusters.append(grp)

    # 仅计数含 >=2 个字符或面积显著的单字符编号（如 a/b/c/1/2）
    valid_labels = [g for g in clusters if len(g) >= 2 or (len(g) == 1 and char_boxes[g[0]][4] >= 0.85 * med_h)]
    return med_h, len(valid_labels)


def analyze_image(path: str) -> dict:
    rgb, orig_w, orig_h = _load_resized(path, max_dim=640)
    h, w, _ = rgb.shape
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]

    # 1. 白底占比
    white_bg = float((lum >= 245.0).mean())

    # 2. 主色数
    fg_mask = lum < 240.0
    dom_colors = _kmeans_dominant_colors(rgb[fg_mask], k=8)

    # 3. 归一化线宽
    dark_mask = lum < 140.0
    stroke_px = _estimate_stroke_width(dark_mask)
    norm_stroke = stroke_px / float(w)

    # 4 & 5. 文字高度/图宽比 & 标注数量
    med_char_h, n_annot = _connected_text_stats(dark_mask)
    text_h_ratio = med_char_h / float(w)

    # 6. 阴影/渐变使用率
    gx = np.abs(np.diff(lum, axis=1, append=lum[:, -1:]))
    gy = np.abs(np.diff(lum, axis=0, append=lum[-1:, :]))
    grad = np.hypot(gx, gy)
    if fg_mask.any():
        grad_usage = float(((grad >= 3.0) & (grad <= 25.0) & fg_mask).sum() / float(fg_mask.sum()))
    else:
        grad_usage = 0.0

    # 7. 四周留白比例
    ys, xs = np.where(lum < 245.0)
    if xs.size >= 10:
        # 用 0.5% / 99.5% 分位抗单像素噪点
        x0, x1 = np.percentile(xs, [0.5, 99.5])
        y0, y1 = np.percentile(ys, [0.5, 99.5])
        bbox_area = max(1.0, (x1 - x0 + 1.0) * (y1 - y0 + 1.0))
        margin_ws = max(0.0, 1.0 - bbox_area / float(w * h))
    else:
        margin_ws = 1.0

    return {
        "orig_width_px": orig_w,
        "orig_height_px": orig_h,
        "white_bg_ratio": round(white_bg, 4),
        "dominant_color_count": int(dom_colors),
        "norm_stroke_width": round(norm_stroke, 5),
        "text_height_ratio": round(text_h_ratio, 5),
        "annotation_count": int(n_annot),
        "gradient_shadow_usage": round(grad_usage, 4),
        "margin_whitespace_ratio": round(margin_ws, 4),
    }


def summarize_values(vals: list[float]) -> dict:
    arr = np.asarray(vals, dtype=np.float64)
    q25, med, q75 = np.percentile(arr, [25, 50, 75])
    return {
        "n": int(arr.size),
        "median": round(float(med), 5),
        "iqr": round(float(q75 - q25), 5),
        "q25": round(float(q25), 5),
        "q75": round(float(q75), 5),
        "mean": round(float(arr.mean()), 5),
    }


def make_plots(per_image: list[dict]) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), dpi=180)
    fig.patch.set_facecolor("white")

    cats = sorted({r["category"] for r in per_image})
    short = {
        "chip_photonics": "Chip",
        "device_structure": "Device",
        "free_space_optics": "Free-space",
        "microscopy": "Microscopy",
    }

    # 1. 白底占比（按类别箱线图）
    ax = axes[0, 0]
    data_ws = [[r["white_bg_ratio"] for r in per_image if r["category"] == c] for c in cats]
    ax.boxplot(data_ws, tick_labels=[short.get(c, c) for c in cats], patch_artist=True,
               boxprops=dict(facecolor="#D6E6F4", edgecolor="#1D2024"))
    ax.set_title("White Background Ratio by Category")
    ax.set_ylabel("Ratio (0–1)")
    ax.grid(axis="y", alpha=0.3)

    # 2. 主色数直方图
    ax = axes[0, 1]
    vals_c = [r["dominant_color_count"] for r in per_image]
    bins = np.arange(0.5, 9.5, 1.0)
    ax.hist(vals_c, bins=bins, color="#38AC9B", edgecolor="#1D2024", rwidth=0.78)
    ax.set_xticks(range(1, 9))
    ax.set_title("Dominant Color Count (k-means, k≤8)")
    ax.set_xlabel("Number of Dominant Colors")
    ax.set_ylabel("Figures")
    ax.grid(axis="y", alpha=0.3)

    # 3. 文字高度 / 图宽比直方图
    ax = axes[1, 0]
    vals_th = [r["text_height_ratio"] * 100.0 for r in per_image]
    ax.hist(vals_th, bins=14, color="#E8B33C", edgecolor="#1D2024")
    ax.set_title("Text Height / Image Width (%)")
    ax.set_xlabel("Percent of Figure Width (%)")
    ax.set_ylabel("Figures")
    ax.grid(axis="y", alpha=0.3)

    # 4. 阴影/渐变使用率按类别箱线图
    ax = axes[1, 1]
    data_gr = [[r["gradient_shadow_usage"] for r in per_image if r["category"] == c] for c in cats]
    ax.boxplot(data_gr, tick_labels=[short.get(c, c) for c in cats], patch_artist=True,
               boxprops=dict(facecolor="#F6D5B0", edgecolor="#1D2024"))
    ax.set_title("Gradient / Shadow Usage Ratio by Category")
    ax.set_ylabel("Foreground Ratio (0–1)")
    ax.grid(axis="y", alpha=0.3)

    fig.suptitle(f"Optics Journal Figure Corpus Statistics (n = {len(per_image)})", fontsize=13, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(PLOT_PATH, dpi=180, facecolor="white")
    plt.close(fig)


def write_markdown(summary: dict) -> None:
    n = summary["n"]
    lines = [
        "# 光学顶刊图例定量统计报告（C2）",
        "",
        f"> 样本数 `n = {n}`，来自 `corpus/corpus.csv`（4 类开放获取顶刊图，Crossref 100% 验证）。",
        "> 所有指标由 `corpus/corpus_stats.py` 确定性计算，无随机漂移。",
        "",
        "## 1. 指标定义、单位与总体统计",
        "",
        "| 指标 | 中文名 | 单位 | 中位数 (Median) | IQR (Q75−Q25) | Q25–Q75 | 定义 |",
        "|---|---|---|---:|---:|---|---|",
    ]
    for k, meta in METRIC_META.items():
        st = summary["overall"][k]
        lines.append(
            f"| `{k}` | {meta['name_zh']} | {meta['unit']} | **{st['median']}** | {st['iqr']} | [{st['q25']}, {st['q75']}] | {meta['definition']} |"
        )

    lines.extend([
        "",
        "## 2. 分类别中位数对比",
        "",
        "| 类别 | n | 白底占比 | 主色数 | 归一化线宽 | 字高/图宽 | 标注数 | 阴影/渐变率 | 外边距留白 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for cat, cst in sorted(summary["by_category"].items()):
        lines.append(
            f"| `{cat}` | {cst['n']} | {cst['white_bg_ratio']['median']} | "
            f"{cst['dominant_color_count']['median']} | {cst['norm_stroke_width']['median']} | "
            f"{cst['text_height_ratio']['median']} | {cst['annotation_count']['median']} | "
            f"{cst['gradient_shadow_usage']['median']} | {cst['margin_whitespace_ratio']['median']} |"
        )

    lines.extend([
        "",
        "## 3. 分布可视化",
        "",
        "见 `corpus/corpus_stats_plots.png`（含白底占比箱线图、主色数直方图、字高/图宽比直方图、阴影/渐变使用率箱线图）。",
    ])
    with open(MD_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def compute_all() -> dict:
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    rows.sort(key=lambda r: (r["category"], r["doi"], r["fig_num"]))

    per_image = []
    for r in rows:
        img_path = os.path.join(HERE, r["local_file"])
        st = analyze_image(img_path)
        rec = {
            "doi": r["doi"],
            "fig_num": r["fig_num"],
            "journal": r["journal"],
            "category": r["category"],
            "local_file": r["local_file"],
            **st,
        }
        per_image.append(rec)

    metric_keys = list(METRIC_META.keys())
    overall = {k: summarize_values([r[k] for r in per_image]) for k in metric_keys}
    by_cat = {}
    for cat in sorted({r["category"] for r in per_image}):
        sub = [r for r in per_image if r["category"] == cat]
        by_cat[cat] = {"n": len(sub), **{k: summarize_values([r[k] for r in sub]) for k in metric_keys}}

    return {
        "n": len(per_image),
        "metric_units": {k: v["unit"] for k, v in METRIC_META.items()},
        "overall": overall,
        "by_category": by_cat,
        "per_image": per_image,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="C2 语料库定量统计")
    ap.add_argument("--verify-determinism", action="store_true", help="连跑两次校验 JSON sha256 一致")
    args = ap.parse_args()

    t0 = time.perf_counter()
    res1 = compute_all()
    txt1 = json.dumps(res1, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    h1 = hashlib.sha256(txt1.encode("utf-8")).hexdigest()
    with open(JSON_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt1)
    write_markdown(res1)
    make_plots(res1["per_image"])
    print(f"Computed stats for n={res1['n']} figures in {time.perf_counter() - t0:.2f}s | sha256={h1[:16]}")

    if args.verify_determinism:
        res2 = compute_all()
        txt2 = json.dumps(res2, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        h2 = hashlib.sha256(txt2.encode("utf-8")).hexdigest()
        ok = h1 == h2
        print(f"Determinism check: {'PASS' if ok else 'FAIL'} ({h1[:16]} vs {h2[:16]})")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
