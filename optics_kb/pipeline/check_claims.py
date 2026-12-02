# -*- coding: utf-8 -*-
"""
check_claims.py — C3 视觉规范定量主张审计脚本。

扫描 style_guide.md 中的所有定量主张（跳过围栏代码块与物理波长表），
逐条分类：
  * corpus_backed     含 "语料 n="（中位数 / IQR 支撑）
  * empirical_marked  含 "经验值" 显式标记
  * unmarked          既无语料支撑也无 "经验值" 标记（违规）

验收标准（PROMPT_ROADMAP §C3）：
  1. unmarked == 0（每条定量主张要么有语料统计，要么显式标“经验值”）
  2. empirical_marked <= 10
  3. 至少 3 处旧数值被语料区间替换并保留“历史值”注释

用法：
  python check_claims.py [--file style_guide.md]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from optics_kb.paths import STYLE_GUIDE

DEFAULT_MD = STYLE_GUIDE

# 匹配含明确数量词/单位/区间的定量视觉主张
NUM_PAT = re.compile(
    r"(?<!#)\b\d+(?:\.\d+)?(?:\s*[–\-~]\s*\d+(?:\.\d+)?)?\s*"
    r"(?:%|°|mm|nm|µm|um|pt|px|W|K|THz|倍|×|e\d+|k\b|种|个|档|次|秒)",
    re.IGNORECASE,
)

# 跳过的非规范主张行（标题、版本号、引用日期、物理波长色表、纯分隔符）
SKIP_PREFIXES = ("#", "---", "|---", "![")


def scan_claims(md_path: str) -> dict:
    with open(md_path, encoding="utf-8") as f:
        lines = f.readlines()

    in_code = False
    in_non_normative = False
    in_wavelength_table = False
    corpus_backed = []
    empirical_marked = []
    unmarked = []
    history_replacements = []

    for lineno, raw in enumerate(lines, start=1):
        s = raw.strip()
        if s == "<!-- non-normative:start -->":
            in_non_normative = True
            continue
        if s == "<!-- non-normative:end -->":
            in_non_normative = False
            continue
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or in_non_normative or not s:
            continue

        if s.startswith("## 4."):
            in_wavelength_table = True
            continue
        if s.startswith("## ") and not s.startswith("## 4."):
            in_wavelength_table = False

        if s.startswith(SKIP_PREFIXES):
            continue
        # 跳过纯波长→Hex 物理对照表
        if in_wavelength_table and s.startswith("|"):
            continue

        if "历史值" in s:
            history_replacements.append({"line": lineno, "text": s[:140]})

        if not NUM_PAT.search(s):
            continue

        # 跳过纯坐标/物理公式说明（无视觉经验阈值，如 1 BU = 1 mm、右手系、Born & Wolf）
        if any(tok in s for tok in ("1 BU = 1 mm", "1 mm/BU", "w(z) =", "zR =", "asin(NA/n)", "srgb_to_linear")):
            if "经验值" not in s and "语料 n=" not in s:
                continue

        entry = {"line": lineno, "text": s[:160]}
        if "语料 n=" in s and ("中位数" in s or "IQR" in s):
            corpus_backed.append(entry)
        elif "经验值" in s:
            empirical_marked.append(entry)
        else:
            unmarked.append(entry)

    ok = (
        len(unmarked) == 0
        and len(empirical_marked) <= 10
        and len(corpus_backed) >= 3
        and len(history_replacements) >= 3
    )
    return {
        "file": md_path,
        "ok": ok,
        "counts": {
            "corpus_backed": len(corpus_backed),
            "empirical_marked": len(empirical_marked),
            "unmarked": len(unmarked),
            "history_replacements": len(history_replacements),
        },
        "corpus_backed": corpus_backed,
        "empirical_marked": empirical_marked,
        "unmarked": unmarked,
        "history_replacements": history_replacements,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="C3 style_guide.md 定量主张审计")
    ap.add_argument("--file", default=DEFAULT_MD)
    args = ap.parse_args()

    res = scan_claims(args.file)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    c = res["counts"]
    print(
        f"\nSummary: corpus_backed={c['corpus_backed']}, "
        f"empirical_marked={c['empirical_marked']} (<=10), "
        f"unmarked={c['unmarked']} (==0), "
        f"history_replacements={c['history_replacements']} (>=3) -> "
        f"{'PASS' if res['ok'] else 'FAIL'}"
    )
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
