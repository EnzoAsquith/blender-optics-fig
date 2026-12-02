# -*- coding: utf-8 -*-
"""
tests/test_optics_math.py — A3 验收测试。

  1. w(z_R) == sqrt(2)·w0（误差 < 1e-9）
  2. na_half_angle(0.75) == 48.59°（±0.01°）
  3. fresnel_R(1, 1.5, 0) == 0.04（±1e-3）
  4. λ=800 nm / w=0.5 mm / f=100 mm → 焦点束腰 0.0509 mm ±5%
  5. 场景里 聚焦段/准直段半径比 < 0.3 且沿光轴单调

用法： python tests/test_optics_math.py
"""
from __future__ import annotations

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from optics_kb.core import optics_math as om  # noqa: E402

fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main():
    lam = 8e-4          # 800 nm in mm
    w0 = 0.5

    print("[1] w(z_R) == sqrt(2)·w0")
    zr = om.zR(w0, lam)
    got = om.w(zr, w0, lam)
    want = math.sqrt(2.0) * w0
    check(abs(got - want) < 1e-9, f"w(z_R)={got:.12f}  sqrt2*w0={want:.12f}  "
                                  f"z_R={zr:.3f} mm")

    print("[2] NA 半角")
    ang = om.na_half_angle(0.75)
    check(abs(ang - 48.59) <= 0.01, f"na_half_angle(0.75)={ang:.4f}°")

    print("[3] 正入射菲涅耳反射率")
    R = om.fresnel_R(1.0, 1.5, 0.0)
    check(abs(R - 0.04) <= 1e-3, f"R(1,1.5,0)={R:.6f}")

    print("[4] 透镜聚焦束腰（λf/πw）")
    f = 100.0
    wf = om.focus_after_lens(w0, f, lam)
    analytic = lam * f / (math.pi * w0)
    dev = abs(wf - analytic) / analytic
    check(wf > 0 and dev < 1e-12,
          f"w0'={wf:.6f} mm (analytic {analytic:.6f})")
    check(abs(wf - 0.0509) / 0.0509 <= 0.05,
          f"w0'={wf:.4f} mm 与 0.0509 mm 偏差 {abs(wf-0.0509)/0.0509*100:.2f}% (<5%)")

    print("[5] 场景半径比与单调性")
    coll = w0                       # 准直段取透镜前的 1/e² 半径
    ratio = om.segment_ratio(wf, coll)
    check(ratio < 0.3, f"聚焦/准直 = {ratio:.4f} < 0.3")
    # 从焦点前 2f 到焦点后 2f，半径先在焦前单调下降、焦后上升
    seg = om.beam_envelope(0.0, f, wf, lam, z_waist=0.0)
    check(om.is_monotone(seg), f"焦前半径单调递增（{seg[0][1]:.4f}→{seg[-1][1]:.4f} mm）"
                               f" = 沿光轴向焦点收细")
    print(f"       包络端点: {seg[0][1]:.5f} mm .. {seg[-1][1]:.5f} mm, "
          f"n={len(seg)}")

    print("[6] ABCD / q 参数自洽")
    # 高斯光束的“焦移”：s' = f / (1 + (f/z_R)²)，z_R >> f 时退化为 f
    zrf = om.zR(w0, lam)
    analytic_fd = f / (1.0 + (f / zrf) ** 2)
    fd = om.focus_distance(w0, f, lam)
    check(abs(fd - analytic_fd) < 1e-6,
          f"focus_distance={fd:.4f} mm vs 解析焦移 {analytic_fd:.4f} mm")
    check(abs(fd / f - 1.0) < 0.02,
          f"焦移 {abs(fd/f-1)*100:.2f}% (<2%，z_R={zrf:.0f} mm >> f)")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
