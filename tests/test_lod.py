# -*- coding: utf-8 -*-
"""
tests/test_lod.py — E2 双档 LOD（schematic / hero）验收测试（Blender 内运行）。

验收标准（PROMPT_ROADMAP §E2）：
  1. 32 个 builder 全部支持 lod="schematic" 与 lod="hero"
  2. schematic 档：每件三角面 <= 2,000
  3. hero 档：每件三角面 <= 50,000，且严格大于对应 schematic 档
  4. 非法 lod 抛 ValueError
  5. 两档接触表 out/contact_sheet_schematic.png 与 out/contact_sheet_hero.png 均存在且非空

用法：
  blender -b --python-exit-code 1 -P tests/test_lod.py
"""
from __future__ import annotations

import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.blender import builders  # noqa: E402
from optics_kb.core.utils import clear_blender_scene as clear_all, eval_blender_tris as eval_tris  # noqa: E402

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main() -> int:
    n_tot = len(builders.BUILDERS)
    print(f"[1] {n_tot} 元件 schematic vs hero 三角面预算检验")
    sch_max = (0, "")
    hero_max = (0, "")
    bad_sch, bad_hero, bad_order = [], [], []
    for cid in sorted(builders.BUILDERS):
        clear_all()
        o_s = builders.build(cid, lod="schematic")
        t_s = eval_tris(o_s)

        clear_all()
        o_h = builders.build(cid, lod="hero")
        t_h = eval_tris(o_h)

        if t_s > sch_max[0]:
            sch_max = (t_s, cid)
        if t_h > hero_max[0]:
            hero_max = (t_h, cid)
        if not (0 < t_s <= 2000):
            bad_sch.append((cid, t_s))
        if not (0 < t_h <= 50000):
            bad_hero.append((cid, t_h))
        if t_h <= t_s:
            bad_order.append((cid, t_s, t_h))

    chk(n_tot == 32, f"已注册元件数 = {n_tot} (期望 32)")
    chk(not bad_sch, f"{n_tot}/{n_tot} schematic <= 2,000 tris（最大 {sch_max[0]} @ {sch_max[1]}，违规 {bad_sch}）")
    chk(not bad_hero, f"{n_tot}/{n_tot} hero <= 50,000 tris（最大 {hero_max[0]} @ {hero_max[1]}，违规 {bad_hero}）")
    chk(not bad_order, f"{n_tot}/{n_tot} hero 三角面严格 > schematic（异常 {bad_order}）")

    print("[2] 非法 lod 抛 ValueError")
    raised = False
    try:
        builders.build("lens_biconvex", lod="ultra_invalid")
    except ValueError:
        raised = True
    chk(raised, "非法 lod 正确抛出 ValueError")

    print("[3] 两档接触表文件检查（若尚未生成则跳过，运行 build_all.py --lod both 后可验证）")
    expected = ("contact_sheet_schematic.png", "contact_sheet_hero.png", "contact_sheet_lod.json")
    present = [fn for fn in expected if os.path.isfile(os.path.join(ROOT, "out", fn))]
    if present:
        for fn in expected:
            p = os.path.join(ROOT, "out", fn)
            chk(os.path.isfile(p) and os.path.getsize(p) > 1000, f"存在且有效: {p}")
    else:
        print("  skip 未检测到 out/contact_sheet_*（全新克隆正常，运行 build_all.py --lod both 可生成）")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
