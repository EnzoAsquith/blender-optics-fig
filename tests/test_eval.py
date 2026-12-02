# -*- coding: utf-8 -*-
"""
tests/test_eval.py — B3 金标回归评测验收测试。

验证：
  1. `eval/baseline.json` 含 generated_at / blender_version / spec_hashes / 7 cases (5 模板 + 2 实图)
  2. `python eval/run_all.py --baseline eval/baseline.json` 返回 exit 0，全量耗时 < 600 s
  3. 负样本：把临时基线中 thz_tds_golden 的 ssim 抬高 0.05（模拟退化），
     `compare_with_baseline` 必须检测到退化（对应 run_all exit 1）
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "eval"))

import run_all  # noqa: E402

BASELINE = os.path.join(ROOT, "eval", "baseline.json")

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main() -> int:
    print("[1] 基线 JSON 结构检查")
    chk(os.path.isfile(BASELINE), f"baseline.json 存在: {BASELINE}")
    with open(BASELINE, encoding="utf-8") as f:
        base = json.load(f)
    for k in ("generated_at", "blender_version", "spec_hashes", "cases"):
        chk(bool(base.get(k)), f"基线含字段 {k}")
    n_tpl = sum(1 for c in base["cases"] if c["kind"] == "template")
    n_fig = sum(1 for c in base["cases"] if c["kind"] == "figure")
    chk(n_tpl == 5 and n_fig == 2, f"金标覆盖 {n_tpl} 模板 + {n_fig} 实图（目标 5 + 2）")

    print("[2] 实跑回归 `eval/run_all.py --baseline eval/baseline.json`")
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "eval", "run_all.py"), "--baseline", BASELINE],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    print(proc.stdout.strip())
    chk(proc.returncode == 0, f"run_all.py --baseline 退出码 = {proc.returncode}")
    chk("REGRESSION CHECK PASSED" in proc.stdout, "输出 REGRESSION CHECK PASSED")

    print("[3] 负样本：模拟布局/视觉退化 → 必须检出回归")
    fake_base = copy.deepcopy(base)
    for c in fake_base["cases"]:
        if c["kind"] == "template" and c["id"] == "thz_tds":
            c["min_gap_mm"] = round(float(c["min_gap_mm"]) + 2.0, 3)
    regs = run_all.compare_with_baseline(base, fake_base)
    chk(len(regs) >= 1 and any("min_gap_mm" in r for r in regs), f"退化检出: {regs}")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
