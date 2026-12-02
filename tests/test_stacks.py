# -*- coding: utf-8 -*-
"""
tests/test_stacks.py — A6 验收测试（在 Blender 内运行）。

验收项（对应 PROMPT_ROADMAP §A6）：
  1. 用 multilayer_sample 的 3 层表 + 10 对 PhC 复刻 Fig.1 几何，
     整体尺寸与现有 device_fig1_v7.blend ([8.0, 8.0, 5.5] mm) 偏差 < 10%
  2. 自动图注含全部层名与真实厚度（nm/µm），且含 'not to scale'
  3. exploded=0 与 exploded=0.05 两种模式 + cross_section 都能渲（非空/非纯白/不破面）
  4. 构建 + 渲低模总耗时 < 60 s

用法：
  blender -b --python-exit-code 1 -P tests/test_stacks.py
"""
from __future__ import annotations

import os
import sys
import time

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.blender import stacks  # noqa: E402

REF_SIZE = [8.0, 8.0, 5.5]
OUT_DIR = os.path.join(ROOT, "out", "_tests", "stacks")

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def clear_all():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for b in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for it in list(b):
            if it.users == 0:
                b.remove(it)


def image_has_content(path: str) -> tuple[bool, float]:
    im = bpy.data.images.load(path, check_existing=False)
    w, h = im.size[0], im.size[1]
    px = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)[:, :, :3]
    bpy.data.images.remove(im)
    # 非纯白像素占比（线性值 < 0.92）
    nonwhite = float((px.min(axis=-1) < 0.92).mean())
    return (0.02 < nonwhite < 0.98), nonwhite


def main() -> int:
    t0 = time.perf_counter()
    os.makedirs(OUT_DIR, exist_ok=True)
    layers = stacks.fig1_layers()

    print("[1] 复刻 Fig.1 几何尺寸对比（ref = [8.0, 8.0, 5.5] mm）")
    clear_all()
    info0 = stacks.build_stack(layers, exploded=0.0, to_scale=False, footprint=(8.0, 8.0))
    sz = info0["total_size"]
    rel_err = max(abs(a - b) / b for a, b in zip(sz, REF_SIZE))
    chk(len(info0["objects"]) == 23, f"层数 = {len(info0['objects'])}（3 基底 + 20 PhC）")
    chk(rel_err < 0.10, f"尺寸 {sz} vs {REF_SIZE}，最大相对误差 {rel_err * 100:.2f}% < 10%")

    # 检查网格无退化/破面（每个对象顶点数=8、面数=6）
    valid_mesh = all(len(o.data.vertices) == 8 and len(o.data.polygons) == 6 for o in info0["objects"])
    chk(valid_mesh, "全部 23 层网格闭合无破面")

    print("[2] 自动图注检查")
    cap_en = stacks.generate_caption(layers, to_scale=False, lang="en")
    cap_zh = stacks.generate_caption(layers, to_scale=False, lang="zh")
    for tok in ("Fused silica", "500 µm", "Au", "30 nm", "LiNbO3", "60 nm", "SiO2", "Ta2O5", "not to scale"):
        chk(tok in cap_en, f"英文图注含 '{tok}'")
    chk("not to scale" in cap_zh, "中文图注含 'not to scale'")

    print("[3] 渲染 exploded=0 / exploded=0.05 / cross_section")
    p_iso0 = os.path.join(OUT_DIR, "fig1_stack_exploded0.png")
    stacks.render_stack_view(info0, p_iso0, mode="iso", resolution=(640, 480))
    ok0, nw0 = image_has_content(p_iso0)
    chk(ok0, f"exploded=0 渲染有效（前景占比 {nw0:.3f}）→ {p_iso0}")

    clear_all()
    info_exp = stacks.build_stack(layers, exploded=0.05, to_scale=False, footprint=(8.0, 8.0))
    chk(info_exp["total_size"][2] > info0["total_size"][2],
        f"exploded=0.05 总高 {info_exp['total_size'][2]} > {info0['total_size'][2]}")
    p_iso1 = os.path.join(OUT_DIR, "fig1_stack_exploded005.png")
    stacks.render_stack_view(info_exp, p_iso1, mode="iso", resolution=(640, 480))
    ok1, nw1 = image_has_content(p_iso1)
    chk(ok1, f"exploded=0.05 渲染有效（前景占比 {nw1:.3f}）→ {p_iso1}")

    p_cs = os.path.join(OUT_DIR, "fig1_stack_cross_section.png")
    stacks.cross_section(layers, out_path=p_cs, exploded=0.0, to_scale=False,
                         footprint=(8.0, 8.0), resolution=(640, 480))
    ok_cs, nw_cs = image_has_content(p_cs)
    chk(ok_cs, f"cross_section 渲染有效（前景占比 {nw_cs:.3f}）→ {p_cs}")

    elapsed = time.perf_counter() - t0
    print(f"[4] 总耗时 = {elapsed:.2f} s")
    chk(elapsed < 60.0, f"构建 + 渲低模 {elapsed:.2f} s < 60 s")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
