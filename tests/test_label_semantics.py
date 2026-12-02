# -*- coding: utf-8 -*-
"""
tests/test_label_semantics.py — 编号/文字与锚点的“语义”一致性。

v1.0 的 Fig.1 标注把 2/3/4/5 各错了一层（2 指 PhC 却写 LN、5 指衬底却写 Pump），
而当时的测试只查 IoU/越界，完全发现不了。这个测试补上那一层：

  1. 每个 anchor 都必须在 anchors.json 里存在；
  2. 锚点的 y 必须落在该层在图上的条带内（条带由 Blender 反投影得到，写死在此处）；
  3. 文字必须含该层的关键词，且**不得**含别的层的关键词（防止错位）。

用法： python tests/test_label_semantics.py
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.pipeline import annotate  # noqa: E402

ANCH = os.path.join(ROOT, "specs", "fig1_anchors.json")
LAB = os.path.join(ROOT, "specs", "fig1_labels.yaml")

# 锚点 -> (y 下界, y 上界, 该层关键词, 绝不该出现的关键词)
LAYER_BANDS = {
    "pc_mid":  (0.47, 0.62, "PhC",       ("LiNbO", "Au (", "substrate")),
    "ln_mid":  (0.425, 0.464, "LiNbO",   ("PhC", "Au (", "substrate")),
    "au_mid":  (0.402, 0.426, "Au",      ("PhC", "LiNbO", "substrate")),
    "sub_mid": (0.240, 0.400, "substrate", ("PhC", "LiNbO", "Au (")),
}
# 光束标签：只检查关键词与大致方位
BEAM_ANCHORS = {
    "pump_label": ("pump", 0.35),      # x 应 < 0.35（左上）
    "thz_label": ("THz", 0.45),        # x 应 > 0.45（右上）
}

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main():
    anchors = json.load(open(ANCH, encoding="utf-8"))
    anchors = {k: v for k, v in anchors.items()
               if isinstance(v, list) and len(v) == 2}
    labels = annotate.load_labels(LAB)
    items = labels.get("direct") or labels.get("callouts") or []
    print(f"labels: {len(items)} 条（mode={labels.get('mode', 'callout')}）")

    by_anchor = {}
    for it in items:
        a = it.get("anchor")
        check(a in anchors, f"锚点存在：{a}")
        by_anchor[a] = it

    print("\n[1] 层锚点落在正确条带 + 关键词匹配")
    for a, (lo, hi, kw, bad) in LAYER_BANDS.items():
        it = by_anchor.get(a)
        if it is None:
            check(False, f"{a} 没有对应标注")
            continue
        y = anchors[a][1]
        check(lo <= y <= hi, f"{a} y={y:.3f} ∈ [{lo}, {hi}]")
        text = it.get("text", "")
        check(kw in text, f"{a} 文字含 '{kw}'：{text[:40]}")
        hits = [b for b in bad if b in text]
        check(not hits, f"{a} 文字不含错层关键词 {hits}")

    print("\n[2] 光束标签方位")
    for a, (kw, xlim) in BEAM_ANCHORS.items():
        it = by_anchor.get(a)
        if it is None:
            check(False, f"{a} 没有对应标注")
            continue
        x = anchors[a][0]
        ok = x < xlim if a.startswith("pump") else x > xlim
        check(ok, f"{a} x={x:.3f} 与方位一致（{'<' if a.startswith('pump') else '>'} {xlim}）")
        check(kw in it.get("text", ""), f"{a} 文字含 '{kw}'")

    print("\n[3] 每个锚点的文字互不相同（防止复制粘贴串层）")
    texts = [it.get("text", "") for it in items]
    check(len(texts) == len(set(texts)), f"{len(texts)} 条文字无重复")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
