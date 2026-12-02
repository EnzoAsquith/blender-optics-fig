# -*- coding: utf-8 -*-
"""
tests/test_annotate.py — A4 验收。

  1. 标签包围盒零重叠（IoU=0）且无一越界
  2. PDF 是可提取真文字（每条标注与图例条目都能被抽出来）
  3. 6.2 pt / 174 mm 宽的 cap height ∈ [1.5, 2.2] mm
  4. 同一输入两次运行，PDF 文字坐标完全一致
  5. 页面宽度 = 174 mm ± 0.1

用法： python tests/test_annotate.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pymupdf
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.pipeline import annotate  # noqa: E402

ANCH = os.path.join(ROOT, "specs", "thz_tds_anchors.json")
LAB = os.path.join(ROOT, "specs", "thz_tds_labels.yaml")
OUT = os.path.join(ROOT, "out", "_tests", "annot", "test")
SYNTH_THZ = os.path.join(ROOT, "out", "_tests", "annot", "_synth_thz.png")
SYNTH_FIG1 = os.path.join(ROOT, "out", "_tests", "annot", "_synth_fig1.png")


def _make_synth_render(path: str, anchors: dict, size=(1600, 910), radius: int = 10) -> str:
    """Create a deterministic white-background synthetic render with colored marks at anchors."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    w, h = size
    arr = np.full((h, w, 3), 255, dtype=np.uint8)
    for idx, (_, (ax, ay)) in enumerate(sorted(anchors.items())):
        cx, cy = int(ax * w), int((1.0 - ay) * h)
        y0, y1 = max(0, cy - radius), min(h, cy + radius)
        x0, x1 = max(0, cx - radius), min(w, cx + radius)
        arr[y0:y1, x0:x1] = (210, 45, 30) if idx % 2 == 0 else (70, 115, 175)
    Image.fromarray(arr).save(path)
    return path

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run_once(stem):
    with open(ANCH, encoding="utf-8") as f:
        anchors = {k: v for k, v in json.load(f).items()
                   if isinstance(v, list) and len(v) == 2}
    img = _make_synth_render(SYNTH_THZ, anchors, size=(1600, 910), radius=10)
    labels = annotate.load_labels(LAB)
    return annotate.build(img, anchors, labels, stem, 174.0, 6.2, 600)


def text_coords(pdf):
    d = pymupdf.open(pdf)
    pg = d[0]
    raw = pg.get_text("rawdict")
    out = []
    for b in raw["blocks"]:
        if b["type"] != 0:
            continue
        for l in b["lines"]:
            for s in l["spans"]:
                for c in s["chars"]:
                    out.append((round(c["origin"][0], 4), round(c["origin"][1], 4),
                                c["c"]))
    return out


def cap_height_mm(pt=6.2, dpi=600):
    """在同样字体/字号/图幅下渲染大写 H，量墨迹高度。"""
    fig = plt.figure(figsize=(174 / 25.4, 20 / 25.4), dpi=dpi)
    fig.patch.set_facecolor("white")
    fig.text(0.5, 0.5, "H", fontsize=pt, ha="center", va="center",
             color="black", fontfamily="sans-serif")
    p = os.path.join(ROOT, "out", "_tests", "annot", "_cap.png")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fig.savefig(p, dpi=dpi, facecolor="white")
    plt.close(fig)
    a = np.asarray(Image.open(p).convert("L"))
    rows = np.where((a < 128).any(axis=1))[0]
    if len(rows) == 0:
        return 0.0
    h_px = rows[-1] - rows[0] + 1
    return h_px / dpi * 25.4


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)

    print("[1] 零重叠 / 不越界")
    rep = run_once(OUT)
    check(rep["max_iou"] == 0.0, f"max IoU = {rep['max_iou']}")
    check(rep["out_of_bounds"] == 0, f"越界标签 = {rep['out_of_bounds']}")

    print("[2] PDF 真文字")
    d = pymupdf.open(rep["pdf"])
    txt = d[0].get_text()
    labels = annotate.load_labels(LAB)
    want = [l["text"] for l in labels["legend"]]
    missing = [t for t in want if t not in txt]
    check(not missing, f"{len(want) - len(missing)}/{len(want)} 图例条目可在 PDF 中提取")
    nums = {str(c["n"]) for c in labels["callouts"]} | {str(l["n"]) for l in labels["legend"]}
    miss_n = [n for n in nums if n not in txt]
    check(not miss_n, f"编号全部可提取（缺 {miss_n}）")

    print("[3] cap height")
    ch = cap_height_mm()
    check(1.5 <= ch <= 2.2, f"6.2 pt @600dpi cap height = {ch:.3f} mm ∈ [1.5, 2.2]")

    print("[4] 确定性")
    r1 = run_once(OUT + "_a")
    r2 = run_once(OUT + "_b")
    c1, c2 = text_coords(r1["pdf"]), text_coords(r2["pdf"])
    check(c1 == c2, f"两次运行文字坐标一致（{len(c1)} 个字符）")

    print("[5] 页面尺寸")
    pg = pymupdf.open(rep["pdf"])[0].rect
    w_mm = pg.width / 72 * 25.4
    check(abs(w_mm - 174.0) <= 0.1, f"页宽 {w_mm:.2f} mm（174 ± 0.1）")

    print("[6] direct 模式（Fig.1）")
    anch2p = os.path.join(ROOT, "specs", "fig1_anchors.json")
    lab2 = annotate.load_labels(os.path.join(ROOT, "specs", "fig1_labels.yaml"))
    with open(anch2p, encoding="utf-8") as f:
        anch2 = {k: v for k, v in json.load(f).items()
                 if isinstance(v, list) and len(v) == 2}
    img2 = _make_synth_render(SYNTH_FIG1, anch2, size=(1200, 800))
    rep2 = annotate.build(img2, anch2, lab2, OUT + "_fig1", 85.0, 5.8, 600)
    check(rep2["mode"] == "direct", f"mode = {rep2['mode']}")
    check(rep2["max_iou"] == 0.0 and rep2["out_of_bounds"] == 0,
          f"Fig.1 无重叠/越界（IoU={rep2['max_iou']}, oob={rep2['out_of_bounds']}）")
    check(rep2["leaders"] == len(lab2["direct"]),
          f"{rep2['leaders']}/{len(lab2['direct'])} 条都画了引线")
    # pump 标签本来就贴着泵浦光晕，允许到 0.55；其余标签在留白里
    check(rep2["content_frac_max"] < 0.55,
          f"Fig.1 标签压图比例 {rep2['content_frac_max']:.3f} < 0.55")
    txt2 = pymupdf.open(rep2["pdf"])[0].get_text()

    def norm(s):
        for tok in ("$", "\\mathrm", "{", "}", "_"):
            s = s.replace(tok, "")
        return "".join(s.split())

    miss2 = [it["text"] for it in lab2["direct"] if norm(it["text"]) not in norm(txt2)]
    check(not miss2, f"Fig.1 六条文字都能从 PDF 提取（缺 {miss2}）")

    print("[7] 内容感知（callout 不压在元件上）")
    check(rep["content_frac_max"] < 0.30,
          f"THz 图最大压图比例 {rep['content_frac_max']:.3f} < 0.30")
    check(rep["leaders"] == rep["n_callouts"],
          f"{rep['leaders']}/{rep['n_callouts']} 个编号都有引线")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
