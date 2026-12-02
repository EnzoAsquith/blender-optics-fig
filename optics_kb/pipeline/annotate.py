# -*- coding: utf-8 -*-
"""
annotate.py — 标注引擎（A4，v1.1）

输入
  render.png        渲染主图（无字层）
  anchors.json      {名字: [x, y]}，归一化图像坐标（y 向上），由
                    Blender world_to_camera_view 反投影得到
  labels.yaml       mode: callout | direct
                    callout: callouts:[{n, anchor}] + legend:[{n, text}]
                    direct : direct:[{anchor, text, side?, color?, bold?, size?}]

输出
  <stem>.png / .pdf / .svg   + 控制台 JSON 报告

规则（对应 PROMPT_ROADMAP §A4，v1.1 修订）
  * **内容感知**：从主图 alpha（无 alpha 时用亮度）建内容掩膜，候选位置按
    “压到图形的面积”打分，优先放到空白处；这条解决了 v1.0 “编号压在镜面上”的问题。
  * **引线**：偏移超过阈值（callout 0.02 / direct 0.012）一律画引线 + 锚点圆点，
    避免“数字悬空、指代不明”。
  * **direct 模式**：文字直接贴在图旁（复刻 Fig.1 这类金标图），不进图例。
  * 字号按最终印刷宽度反算：px = pt · dpi / 72。
  * PDF fonttype=42（真文字），SVG fonttype=none。
  * 全部确定性：候选顺序固定，无随机数。

用法
  python annotate.py --image master.png --anchors anchors.json \
      --labels labels.yaml --out out/fig --width 174 --font 6.2 --dpi 600
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib as mpl
import matplotlib.patheffects as patheffects
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

try:
    import yaml
except Exception:                     # noqa: BLE001
    yaml = None

INK = "#1D2024"
HALO = "white"

mpl.rcParams["font.family"] = "sans-serif"
mpl.rcParams["font.sans-serif"] = ["Arial", "Helvetica", "DejaVu Sans"]
mpl.rcParams["mathtext.fontset"] = "custom"
mpl.rcParams["mathtext.rm"] = "Arial"
mpl.rcParams["mathtext.it"] = "Arial:italic"
mpl.rcParams["mathtext.bf"] = "Arial:bold"
mpl.rcParams["mathtext.default"] = "regular"
mpl.rcParams["svg.fonttype"] = "none"
mpl.rcParams["pdf.fonttype"] = 42
mpl.rcParams["axes.unicode_minus"] = False
mpl.rcParams["text.color"] = INK


def px_font_size(pt: float, dpi: float) -> float:
    """印刷 pt → 设备像素字号。"""
    return pt * dpi / 72.0


def load_labels(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        txt = f.read()
    if path.endswith((".yaml", ".yml")):
        if yaml is None:
            raise RuntimeError("需要 PyYAML 才能读 labels.yaml（或改用 .json）")
        return yaml.safe_load(txt) or {}
    return json.loads(txt)


def load_image(path: str):
    """返回 (RGB 数组, 内容掩膜)。掩膜 True = 有内容。"""
    im = Image.open(path).convert("RGBA")
    canvas = Image.new("RGBA", im.size, (255, 255, 255, 255))
    canvas.alpha_composite(im)
    rgb = np.asarray(canvas.convert("RGB"))
    a = np.asarray(im)[:, :, 3]
    if (a < 250).mean() > 0.05:                # 真有透明背景
        mask = a > 8
    else:                                      # 白底合成图：按亮度判内容
        lum = np.asarray(canvas.convert("L"))
        mask = lum < 245
    return rgb, mask


# --------------------------------------------------------------- 候选与打分
def _ring_candidates(radii=(0.030, 0.055, 0.085, 0.115, 0.150, 0.190)):
    """12 方向 × 若干半径，由近及远；半径要够大，才能把编号推到元件外的空白处。"""
    dirs = [(0, 1), (0, -1), (1, 0), (-1, 0),
            (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7),
            (0.38, 0.92), (-0.38, 0.92), (0.92, 0.38), (-0.92, 0.38)]
    out = []
    for r in radii:
        for dx, dy in dirs:
            out.append((dx * r, dy * r))
    return out


CANDIDATES = _ring_candidates()

SIDE_DIRS = {                      # direct 模式的方向偏好
    "right": (1, 0), "left": (-1, 0), "up": (0, 1), "down": (0, -1),
    "up-right": (0.7, 0.7), "up-left": (-0.7, 0.7),
    "down-right": (0.7, -0.7), "down-left": (-0.7, -0.7),
}


def _est_box(cx, cy, w, h):
    return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


def _overlap(a, b, pad=0.0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or
                a[3] + pad <= b[1] or b[3] + pad <= a[1])


from optics_kb.core.utils import box_iou as _iou


def _content_frac(mask, box):
    """box=(x0,y0,x1,y1)，y 向上；返回掩膜在框内的占比。"""
    if mask is None:
        return 0.0
    h, w = mask.shape
    x0 = int(np.clip(box[0] * w, 0, w - 1))
    x1 = int(np.clip(box[2] * w, 1, w))
    y0 = int(np.clip((1 - box[3]) * h, 0, h - 1))
    y1 = int(np.clip((1 - box[1]) * h, 1, h))
    if x1 <= x0 or y1 <= y0:
        return 0.0
    sub = mask[y0:y1, x0:x1]
    return float(sub.mean()) if sub.size else 0.0


def _text_extent(text: str, font_pt: float, fig_w_in: float, fig_h_in: float):
    """估算文字框（归一化）。mathtext 多加 15% 余量。"""
    n = len(text.replace("$", "").replace("\\mathrm", "").replace("_", ""))
    em = 0.58 * font_pt / 72.0
    w = n * em / fig_w_in * (1.15 if "$" in text else 1.0)
    h = 1.25 * font_pt / 72.0 / fig_h_in
    return max(w, 0.02), max(h, 0.012)


def _content_edge(mask, y0, y1, side):
    """在 y 带内找内容的最外缘（side='right' 取最右，'left' 取最左）。"""
    if mask is None:
        return None
    h, w = mask.shape
    r0 = int(np.clip((1 - y1) * h, 0, h - 1))
    r1 = int(np.clip((1 - y0) * h, 1, h))
    band = mask[r0:r1, :]
    cols = np.where(band.any(axis=0))[0]
    if cols.size == 0:
        return None
    return (cols.max() + 1) / w if side == "right" else cols.min() / w


def place(items, anchors, mask, fig_w_in, fig_h_in, font_pt,
          mode="callout", already=()):
    """挑位置：direct 走“外侧留白栏”，callout 走环形候选；两者都优先不压图元。"""
    placed = list(already)
    out = []
    margin = 0.012

    for it in items:
        a = anchors[it["anchor"]]
        cands = []                      # (x0, y0, x1, y1, ha, dist)

        if it.get("x") is not None and it.get("y") is not None:
            # 显式坐标（复刻金标图时用）：直接放置，引线连回锚点
            w, h = _text_extent(it.get("text", "x"),
                                font_pt * it.get("size", 1.0),
                                fig_w_in, fig_h_in)
            side = it.get("side", "right")
            ha = "left" if side == "right" else ("right" if side == "left" else "center")
            cx, cy = it["x"], it["y"]
            if ha == "left":
                x0, x1 = cx, cx + w
            elif ha == "right":
                x0, x1 = cx - w, cx
            else:
                x0, x1 = cx - w / 2, cx + w / 2
            box = (x0, cy - h / 2, x1, cy + h / 2)
            d = ((min(max(a[0], x0), x1) - a[0]) ** 2 +
                 (min(max(a[1], cy - h / 2), cy + h / 2) - a[1]) ** 2) ** 0.5
            placed.append(box)
            out.append({"item": it, "x": cx, "y": cy, "box": box, "ha": ha,
                        "ax": a[0], "ay": a[1], "leader": d > 0.012,
                        "content": _content_frac(mask, box)})
            continue

        if mode == "direct":
            w, h = _text_extent(it["text"], font_pt * it.get("size", 1.0),
                                fig_w_in, fig_h_in)
            side = it.get("side", "right")
            for dy in (0.0, 0.02, -0.02, 0.04, -0.04, 0.065, -0.065):
                y0, y1 = a[1] + dy - h / 2, a[1] + dy + h / 2
                edge = _content_edge(mask, y0, y1, side)
                if side == "left":
                    x1 = min(a[0] - margin,
                             (edge - margin) if edge is not None else 1e9)
                    x0, ha = x1 - w, "right"
                elif side == "right":
                    x0 = max(a[0] + margin,
                             (edge + margin) if edge is not None else -1e9)
                    x1, ha = x0 + w, "left"
                else:
                    x0, x1, ha = a[0] - w / 2, a[0] + w / 2, "center"
                cands.append((x0, y0, x1, y1, ha, abs(dy)))
        else:
            w = 0.62 * font_pt / 72.0 / fig_w_in * max(1, len(str(it["n"])))
            h = 0.80 * font_pt / 72.0 / fig_h_in
            for dx, dy in CANDIDATES:
                cx, cy = a[0] + dx, a[1] + dy
                x0, y0, x1, y1 = _est_box(cx, cy, w, h)
                cands.append((x0, y0, x1, y1, "center",
                              (dx * dx + dy * dy) ** 0.5))

        best, best_key = None, None
        for x0, y0, x1, y1, ha, dist in cands:
            if x0 < 0.004 or y0 < 0.004 or x1 > 0.996 or y1 > 0.996:
                continue
            box = (x0, y0, x1, y1)
            frac = _content_frac(mask, box)
            hit = sum(1 for p in placed if _overlap(box, p, pad=0.002))
            # 排序键：先看压没压图/别的标签，再看距离
            key = (1 if frac > 0.02 else 0, hit, round(frac, 3), round(dist, 3))
            if best_key is None or key < best_key:
                best_key, best = key, (x0, y0, x1, y1, ha, dist)

        if best is None:                        # 全越界：贴锚点
            best = (a[0] + 0.01, a[1] + 0.01, a[0] + 0.01 + w,
                    a[1] + 0.01 + h, "center", 0.02)
        x0, y0, x1, y1, ha, dist = best
        box = (x0, y0, x1, y1)
        placed.append(box)
        # 引线判据用“锚点到文字框最近点”的真实距离
        d = ((min(max(a[0], x0), x1) - a[0]) ** 2 +
             (min(max(a[1], y0), y1) - a[1]) ** 2) ** 0.5
        out.append({"item": it, "x": (x0 + x1) / 2, "y": (y0 + y1) / 2,
                    "box": box, "ha": ha,
                    "ax": a[0], "ay": a[1], "leader": d > 0.012,
                    "content": _content_frac(mask, box)})
    return out

def _leader_anchor(box, ax, ay):
    """从文字框边缘最近点连到锚点。"""
    x = min(max(ax, box[0]), box[2])
    y = min(max(ay, box[1]), box[3])
    return x, y


def build(image, anchors, labels, out_stem, width_mm=174.0, font_pt=6.2,
          dpi=600, legend_rows_per_col=None, height_mm=None, aspect="equal"):
    mode = labels.get("mode", "callout")
    rgb, mask = load_image(image)
    h_img_mm = width_mm * rgb.shape[0] / rgb.shape[1]

    legend = labels.get("legend") or []
    items = labels["direct"] if mode == "direct" else (labels.get("callouts") or [])
    n_per_col = legend_rows_per_col or max(1, (len(legend) + 1) // 2)
    cols = 2 if len(legend) > 6 else 1
    line_mm = font_pt * 25.4 / 72.0 * 1.75
    band_mm = 0.0 if not legend else (
        6.0 + line_mm * (n_per_col if cols == 2 else len(legend)))
    if height_mm is not None and float(height_mm) >= h_img_mm:
        h_mm = float(height_mm)
        band_mm = h_mm - h_img_mm
    else:
        h_mm = h_img_mm + band_mm
    fig_w_in = width_mm / 25.4
    fig_h_in = h_img_mm / 25.4

    fig = plt.figure(figsize=(width_mm / 25.4, h_mm / 25.4))
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0, band_mm / h_mm if h_mm else 0, 1,
                       h_img_mm / h_mm if h_mm else 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.imshow(rgb, extent=(0, 1, 0, 1), origin="upper", aspect=aspect,
              interpolation="lanczos", zorder=0)

    placed = place(items, anchors, mask, fig_w_in, fig_h_in, font_pt, mode)
    # 白底衬：用 bbox 而不是 path_effects —— 带描边的文字在 PDF 里会变成路径，
    # 不可选中/不可提取（v1.0 的 “PDF 真文字” 就是这样假通过的）。
    BOX = dict(boxstyle="round,pad=0.16", facecolor=HALO, edgecolor="none",
               alpha=0.85)
    for p in placed:
        if p["leader"]:
            lx, ly = _leader_anchor(p["box"], p["ax"], p["ay"])
            ax.plot([lx, p["ax"]], [ly, p["ay"]], color=INK, lw=0.35,
                    zorder=4, solid_capstyle="round")
            ax.plot([p["ax"]], [p["ay"]], marker="o", ms=0.9, color=INK,
                    zorder=5)
        if mode == "direct":
            it = p["item"]
            txt = it["text"]
            ax.text(p["x"], p["y"], txt,
                    fontsize=font_pt * it.get("size", 1.0),
                    color=it.get("color", INK),
                    fontweight="bold" if it.get("bold") else "normal",
                    ha=p["ha"], va="center", zorder=6,
                    bbox=BOX if it.get("halo", True) else None)
        else:
            ax.text(p["x"], p["y"], str(p["item"]["n"]), fontsize=font_pt,
                    color=INK, ha="center", va="center", fontweight="bold",
                    bbox=BOX, zorder=6)

    if legend:
        lax = fig.add_axes([0, 0, 1, band_mm / h_mm])
        lax.set_xlim(0, 1)
        lax.set_ylim(0, 1)
        lax.axis("off")
        groups = [legend[:n_per_col], legend[n_per_col:]] if cols == 2 \
            else [legend]
        xs = [0.030, 0.520] if cols == 2 else [0.030]
        for ci, group in enumerate(groups):
            for i, item in enumerate(group):
                y = 1.0 - (i + 0.8) / (len(group) + 0.6)
                lax.text(xs[ci], y, str(item["n"]), fontsize=font_pt,
                         color=INK, ha="right", va="center", fontweight="bold")
                lax.text(xs[ci] + 0.016, y, item["text"], fontsize=font_pt,
                         color=INK, ha="left", va="center")

    os.makedirs(os.path.dirname(os.path.abspath(out_stem)) or ".", exist_ok=True)
    png, pdf, svg = out_stem + ".png", out_stem + ".pdf", out_stem + ".svg"
    fig.savefig(png, dpi=dpi, facecolor="white")
    fig.savefig(pdf, facecolor="white",
                metadata={"Title": os.path.basename(out_stem),
                          "Creator": "annotate.py (matplotlib, fonttype=42)"})
    fig.savefig(svg, facecolor="white")

    # 复核：用真实文字包围盒
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    boxes = []
    for t in ax.texts:
        e = t.get_window_extent(renderer=rend)
        boxes.append([e.x0 / fig.bbox.width, e.y0 / fig.bbox.height,
                      e.x1 / fig.bbox.width, e.y1 / fig.bbox.height])
    iou_max, oob = 0.0, 0
    for i in range(len(boxes)):
        b = boxes[i]
        if b[0] < -1e-9 or b[1] < -1e-9 or b[2] > 1 + 1e-9 or b[3] > 1 + 1e-9:
            oob += 1
        for j in range(i + 1, len(boxes)):
            iou_max = max(iou_max, _iou(b, boxes[j]))
    content_max = max([_content_frac(mask, b) for b in boxes] or [0.0])
    plt.close(fig)

    return {"png": png, "pdf": pdf, "svg": svg, "mode": mode,
            "width_mm": round(width_mm, 3), "height_mm": round(h_mm, 3),
            "font_pt": font_pt, "dpi": dpi,
            "px_font": round(px_font_size(font_pt, dpi), 2),
            "n_callouts": len(placed), "n_legend": len(legend),
            "max_iou": round(iou_max, 6), "out_of_bounds": oob,
            "leaders": sum(1 for p in placed if p["leader"]),
            "content_frac_max": round(content_max, 4),
            "layout": [{"n": p["item"].get("n", p["item"]["anchor"]),
                        "anchor": p["item"]["anchor"],
                        "x": round(p["x"], 5), "y": round(p["y"], 5),
                        "leader": p["leader"]} for p in placed]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="auto-annotate a render")
    ap.add_argument("--image", required=True)
    ap.add_argument("--anchors", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", required=True, help="output stem (no extension)")
    ap.add_argument("--width", type=float, default=174.0, help="print width mm")
    ap.add_argument("--font", type=float, default=6.2, help="font size pt")
    ap.add_argument("--dpi", type=float, default=600)
    a = ap.parse_args(argv)

    with open(a.anchors, encoding="utf-8") as f:
        anchors = {k: v for k, v in json.load(f).items()
                   if isinstance(v, list) and len(v) == 2}
    labels = load_labels(a.labels)
    rep = build(a.image, anchors, labels, a.out, a.width, a.font, a.dpi)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["max_iou"] == 0 and rep["out_of_bounds"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
