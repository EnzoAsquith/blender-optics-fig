# -*- coding: utf-8 -*-
"""
tests/test_builders.py — A2 验收（必须在 Blender 内跑）

  blender -b --python-exit-code 1 -P tests/test_builders.py

检查
  1. BUILDERS 覆盖 32 个元件
  2. 逐个实例化：≥1 对象、≥1 材质、包围盒与 spec 派生 AABB 误差 ≤10%
  3. ports_world() 的方向与 spec 夹角 < 0.1°
  4. 未知 id 抛 KeyError 且消息含可用 id 列表
  5. 单个元件构建 < 200 ms
"""
from __future__ import annotations

import os
import sys
import time

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.blender import builders              # noqa: E402
from optics_kb.core import component_geometry as cg  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def clear():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)


def bbox(objs):
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objs:
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            lo = Vector((min(lo[i], w[i]) for i in range(3)))
            hi = Vector((max(hi[i], w[i]) for i in range(3)))
    return lo, hi


def main():
    print("[1] 注册表")
    check(len(builders.BUILDERS) == 32, f"BUILDERS = {len(builders.BUILDERS)}")

    print("[2] 逐个实例化（对象 / 材质 / 包围盒）")
    clear()
    worst_dev, worst_id = 0.0, None
    slowest = (0.0, None)
    for cid in sorted(builders.BUILDERS):
        objs = builders.build(cid, anchor=(0, 0, 0))
        bpy.context.view_layer.update()
        lo, hi = bbox(objs)
        got = [hi[i] - lo[i] for i in range(3)]
        lo0, hi0 = cg.aabb_local(cid)
        want = [hi0[i] - lo0[i] for i in range(3)]
        # 45° 斜置薄片：按“板绕 Y 转 45°”解析算期望包围盒，而不是用未旋转尺寸
        if cid in ("mirror_flat_45", "bs_plate", "dichroic_mirror"):
            import math as _m
            t = {"mirror_flat_45": cg.dims(cid).get("thickness", 4.0),
                 "bs_plate": cg.dims(cid).get("thickness", 3.0),
                 "dichroic_mirror": cg.dims(cid).get("thickness", 3.0)}[cid]
            a = {"mirror_flat_45": cg.dims(cid).get("clear_aperture", 25.0),
                 "bs_plate": cg.dims(cid).get("size", [25, 25])[0],
                 "dichroic_mirror": cg.dims(cid).get("size", [25, 25])[0]}[cid]
            c45, s45 = _m.cos(_m.radians(45)), _m.sin(_m.radians(45))
            want = [a * c45 + t * s45, a, a * s45 + t * c45]
        dev = max(abs(got[i] - want[i]) / max(want[i], 1e-6) for i in range(3))
        mats = {m.name for ob in objs for m in ob.data.materials if m}
        ok = len(objs) >= 1 and len(mats) >= 1 and dev <= 0.10
        if dev > worst_dev:
            worst_dev, worst_id = dev, cid
        ms = max(float(ob.get("build_ms", 0.0)) for ob in objs)
        if ms > slowest[0]:
            slowest = (ms, cid)
        check(ok, f"{cid:24s} obj={len(objs):2d} mat={len(mats)} "
                  f"bbox={[round(x,1) for x in got]} spec={[round(x,1) for x in want]} "
                  f"dev={dev*100:4.1f}% {ms:5.1f}ms")
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)

    print(f"   最差包围盒偏差 {worst_dev*100:.2f}% @ {worst_id}；"
          f"最慢构建 {slowest[0]:.2f} ms @ {slowest[1]}")
    check(worst_dev <= 0.10, f"包围盒误差 {worst_dev*100:.2f}% ≤ 10%")
    check(slowest[0] < 200.0, f"单件构建 {slowest[0]:.2f} ms < 200 ms")

    print("[3] ports_world() 方向")
    clear()
    worst_ang, worst_p = 0.0, None
    for cid in sorted(builders.BUILDERS):
        objs = builders.build(cid, anchor=(0, 0, 0))
        bpy.context.view_layer.update()
        pw = builders.ports_world(objs)
        for name, (pos, d) in pw.items():
            ref = cg.port_dir_local(cid, name)
            dot = abs(sum(a * b for a, b in zip(d, ref)))
            ang = __import__("math").degrees(__import__("math").acos(min(1.0, dot)))
            if ang > worst_ang:
                worst_ang, worst_p = ang, f"{cid}.{name}"
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    check(worst_ang < 0.1, f"最大端口方向误差 {worst_ang:.6f}° @ {worst_p} (< 0.1°)")

    print("[4] 未知 id")
    try:
        builders.build("not_a_component")
        check(False, "unknown id 未抛错")
    except KeyError as exc:
        msg = str(exc)
        check("available" in msg and "laser_source" in msg,
              "KeyError 消息含可用 id 列表")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        sys.exit(1)
    print("ALL CHECKS PASSED")


main()
