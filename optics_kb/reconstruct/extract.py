# -*- coding: utf-8 -*-
"""
reconstruct/extract.py — D1 从 2D 光学示意图提取元件与光束像素特征。

功能：
  1. 解析参考 PDF 真文字层：分离底部图例区（编号 -> 语义描述）与主图区（编号 -> 归一化 2D 坐标）。
  2. 将图例文本自动映射到 components_spec.json 的 27 类标准元件词表，记录精确匹配与功能近似降级。
  3. 对参考 PNG 执行 RGB 颜色分割，提取 800 nm 红光掩膜与 THz 橙光掩膜，计算任意两检测元件之间
     2D 连线走廊的光束像素覆盖率（用于后续拓扑连接推断）。
  4. 支持对旧版描边 PDF（通过 `--legacy-pdf` 传入）做对照诊断，如实暴露
     path_effects 描边转路径导致图内编号不可提取的真实失败案例。
"""
from __future__ import annotations

import json
import math
import os
import re
import sys

import numpy as np
import pymupdf
from PIL import Image

from optics_kb.core.utils import relpath_safe
from optics_kb.paths import REPO_ROOT

# 图例文本关键词 -> (components_spec.json 元件 ID, 匹配类型: exact | approx)
SEMANTIC_RULES: list[tuple[list[str], str, str]] = [
    (["laser", "ti:sapphire", "amplifier"],         "laser_source",        "exact"),
    (["beam splitter", "beamsplitter"],             "bs_cube",             "exact"),
    (["parabolic mirror", "oap"],                   "oap_mirror",          "exact"),
    (["mirror"],                                    "mirror_flat_45",      "exact"),
    (["lens"],                                      "lens_biconvex",       "exact"),
    (["sample", "poly-ln", "linbo3"],               "multilayer_sample",   "exact"),
    (["znte", "crystal", "eo sampling"],            "znte_crystal",        "exact"),
    (["wedge pair", "waveplate", "quarter-wave"],   "waveplate_quarter",   "approx"),
    (["wollaston", "polarizer", "pbs"],             "polarizer",           "approx"),
    (["photodiode", "detector", "balanced"],        "detector_photodiode", "exact"),
    (["delay stage", "delay line"],                 "delay_line",          "exact"),
]


def map_legend_to_component(text: str) -> tuple[str | None, str]:
    t = text.lower()
    # 纯光束说明（非光学元件）
    if "beam" in t and "splitter" not in t and "dump" not in t:
        return None, "beam_label"
    for kws, cid, kind in SEMANTIC_RULES:
        if any(kw in t for kw in kws):
            return cid, kind
    return None, "unmatched"


def parse_pdf_annotations(pdf_path: str) -> dict:
    """用 PyMuPDF 提取底部图例与主图区编号坐标（y 向下归一化 [0,1]）。"""
    doc = pymupdf.open(pdf_path)
    pg = doc[0]
    W, H = float(pg.rect.width), float(pg.rect.height)
    d = pg.get_text("dict")

    # 收集全部行（带中心归一化坐标）
    lines_all = []
    for blk in d.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            txt = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
            if not txt:
                continue
            x0, y0, x1, y1 = ln["bbox"]
            lines_all.append({
                "text": txt,
                "x": 0.5 * (x0 + x1) / W,
                "y": 0.5 * (y0 + y1) / H,
                "bbox_norm": [x0 / W, y0 / H, x1 / W, y1 / H],
            })
    doc.close()

    # 底部图例区（y >= 0.80）配对：编号行与紧邻右侧描述行（同 y 误差 <= 0.012）
    leg_lines = [l for l in lines_all if l["y"] >= 0.80]
    nums_leg = [l for l in leg_lines if re.fullmatch(r"\d{1,2}", l["text"])]
    descs_leg = [l for l in leg_lines if not re.fullmatch(r"\d{1,2}", l["text"])]
    legend: dict[int, str] = {}
    for nl in nums_leg:
        n = int(nl["text"])
        # 找同行且在右侧最近的文本
        cands = [dl for dl in descs_leg if abs(dl["y"] - nl["y"]) <= 0.015 and dl["x"] > nl["x"]]
        if cands:
            best = min(cands, key=lambda dl: dl["x"] - nl["x"])
            legend[n] = best["text"]

    # 主图区（y < 0.80）全部数字标号
    callouts = []
    for l in lines_all:
        if l["y"] < 0.80 and re.fullmatch(r"\d{1,2}", l["text"]):
            callouts.append({
                "n": int(l["text"]),
                "x": round(l["x"], 5),
                "y": round(l["y"], 5),
            })
    callouts.sort(key=lambda c: (c["n"], c["x"], c["y"]))

    return {
        "pdf": pdf_path,
        "page_mm": [round(W / 72.0 * 25.4, 2), round(H / 72.0 * 25.4, 2)],
        "legend": legend,
        "callouts": callouts,
    }


def segment_beams(png_path: str) -> tuple[np.ndarray, np.ndarray, tuple[int, int]]:
    """
    从 2D 图 PNG 分割 800 nm 红光掩膜与 THz 橙光掩膜。
    返回 (red_mask HxW, orange_mask HxW, (W, H))。
    """
    im = Image.open(png_path).convert("RGB")
    rgb = np.asarray(im, dtype=np.int16)
    h, w, _ = rgb.shape
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    # 800 nm 泵浦/探测红光（主色 #D81E0E）
    red_mask = (r > 145) & (r - g > 65) & (r - b > 65) & (g < 110)
    # THz 橙光（主色 #F08C00）
    orange_mask = (r > 180) & (g >= 80) & (g <= 185) & (b < 85) & (r - g > 30)
    return red_mask, orange_mask, (w, h)


def _segment_coverage(mask: np.ndarray, p1: tuple[float, float], p2: tuple[float, float], half_width: int = 8) -> float:
    """计算两点间连线走廊内光束掩膜的覆盖率（剔除两端 10% 元件/标号遮挡）。"""
    h, w = mask.shape
    x1, y1 = p1[0] * w, p1[1] * h
    x2, y2 = p2[0] * w, p2[1] * h
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 8.0:
        return 0.0
    n_steps = max(12, int(dist / 3.0))
    hits = 0
    total = 0
    for i in range(int(n_steps * 0.12), max(int(n_steps * 0.88), int(n_steps * 0.12) + 1)):
        t = i / float(n_steps)
        cx = int(round(x1 + (x2 - x1) * t))
        cy = int(round(y1 + (y2 - y1) * t))
        xa, xb = max(0, cx - half_width), min(w, cx + half_width + 1)
        ya, yb = max(0, cy - half_width), min(h, cy + half_width + 1)
        total += 1
        if mask[ya:yb, xa:xb].any():
            hits += 1
    return round(hits / float(max(1, total)), 4)


def extract_from_reference(pdf_path: str, png_path: str, legacy_pdf_path: str | None = None) -> dict:
    """执行完整 2D 提取，返回结构化检测结果与失败/歧义清单。"""
    parsed = parse_pdf_annotations(pdf_path)
    red_mask, orange_mask, (w, h) = segment_beams(png_path)

    failures = []
    # 对照检查旧版描边 PDF（如实记录 path_effects 描边造成的文本提取失败）
    if legacy_pdf_path and os.path.isfile(legacy_pdf_path):
        leg = parse_pdf_annotations(legacy_pdf_path)
        if len(leg["callouts"]) == 0:
            failures.append({
                "code": "F_OUTLINED_CALLOUTS_LEGACY",
                "severity": "diagnosed",
                "detail": (
                    f"旧版金标 PDF ({os.path.basename(legacy_pdf_path)}) 使用 path_effects 白描边，"
                    f"导致图内 16 个编号被转为矢量路径，PyMuPDF 仅提取到 {len(leg['callouts'])} 个主图编号"
                    f"（图例可提取 {len(leg['legend'])} 条）；改用 fonttype=42 无描边 PDF 后提取率提升至 {len(parsed['callouts'])}/16。"
                ),
            })

    # 将检测到的标号实例化为候选元件节点
    nodes = []
    beam_labels = []
    type_counts: dict[str, int] = {}
    for c in parsed["callouts"]:
        n = c["n"]
        desc = parsed["legend"].get(n, "")
        cid, match_kind = map_legend_to_component(desc)
        if match_kind == "beam_label":
            beam_labels.append({"n": n, "text": desc, "x": c["x"], "y": c["y"]})
            continue
        if cid is None:
            failures.append({
                "code": "F_UNKNOWN_COMPONENT",
                "detail": f"标号 {n} ({desc}) 无法映射到 27 类元件词表",
            })
            continue
        if match_kind == "approx":
            failures.append({
                "code": "F_VOCAB_APPROX",
                "detail": f"标号 {n} ({desc}) 在 27 元件词表中无同名件，功能近似映射为 `{cid}`",
            })
        type_counts[cid] = type_counts.get(cid, 0) + 1
        nodes.append({
            "raw_idx": len(nodes),
            "label_n": n,
            "legend_text": desc,
            "component": cid,
            "match_kind": match_kind,
            "pos_2d": [c["x"], c["y"]],
        })

    # 计算两两连线上的红光/橙光像素覆盖率
    pair_evidence = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            p1 = tuple(nodes[i]["pos_2d"])
            p2 = tuple(nodes[j]["pos_2d"])
            d2d = round(math.hypot(p1[0] - p2[0], p1[1] - p2[1]), 4)
            rcov = _segment_coverage(red_mask, p1, p2, half_width=12)
            ocov = _segment_coverage(orange_mask, p1, p2, half_width=14)
            if rcov >= 0.25 or ocov >= 0.25:
                pair_evidence.append({
                    "i": i, "j": j,
                    "dist_2d": d2d,
                    "red_cov": rcov,
                    "orange_cov": ocov,
                })

    return {
        "input_pdf": os.path.basename(pdf_path),
        "input_png": os.path.basename(png_path),
        "image_size": [w, h],
        "beam_pixel_stats": {
            "red_pixels": int(red_mask.sum()),
            "orange_pixels": int(orange_mask.sum()),
        },
        "legend": parsed["legend"],
        "beam_labels": beam_labels,
        "nodes": nodes,
        "pair_evidence": pair_evidence,
        "failures": failures,
    }


if __name__ == "__main__":
    pdf_p = os.path.join(REPO_ROOT, "tests", "fixtures", "thz_tds_sample.pdf")
    png_p = os.path.join(REPO_ROOT, "tests", "fixtures", "thz_tds_sample.png")
    res = extract_from_reference(pdf_p, png_p)
    print(json.dumps({
        "n_nodes": len(res["nodes"]),
        "n_beam_labels": len(res["beam_labels"]),
        "n_pair_evidence": len(res["pair_evidence"]),
        "beam_pixel_stats": res["beam_pixel_stats"],
        "failures": res["failures"],
        "nodes": [(n["label_n"], n["component"], n["pos_2d"]) for n in res["nodes"]],
    }, ensure_ascii=False, indent=2))
