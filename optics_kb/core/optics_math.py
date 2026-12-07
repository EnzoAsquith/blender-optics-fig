# -*- coding: utf-8 -*-
"""
optics_math.py — 高斯光束与薄膜界面的解析式（A3）。

设计原则：光束半径、焦点位置、发散角**由物理算出**，不再由出图脚本手调常数。

公式出处
  * 高斯光束 w(z)、瑞利长度 z_R、透镜成像后的束腰：
      Born & Wolf, *Principles of Optics*, 7th ed., §8.4.2 (eq. 8.4.19–8.4.22);
      亦见 Siegman, *Lasers*, §17.1（q 参数与 ABCD 法则）。
  * 薄透镜 ABCD 矩阵与 q 变换 q' = (Aq+B)/(Cq+D)：Siegman §15.2 / §17.3。
  * NA 与半角：sinθ = NA/n（Born & Wolf §4.5.1 的数值孔径定义）。
  * 正入射菲涅耳反射率 R = ((n1-n2)/(n1+n2))²：Born & Wolf §1.5.2 (eq. 1.5.36)。

单位约定：长度一律 mm，波长 mm（800 nm = 8e-4 mm），角度返回度。
"""
from __future__ import annotations

import math

import numpy as np


# ----------------------------------------------------------------- 高斯光束
def zR(w0: float, lam: float) -> float:
    """瑞利长度 z_R = π w0² / λ。"""
    return math.pi * w0 * w0 / lam


def w(z: float, w0: float, lam: float) -> float:
    """位置 z 处的 1/e² 半径：w(z) = w0·sqrt(1+(z/z_R)²)。"""
    zr = zR(w0, lam)
    return w0 * math.sqrt(1.0 + (z / zr) ** 2)


def divergence_half_angle(w0: float, lam: float) -> float:
    """远场发散半角 θ ≈ λ/(π w0)，返回弧度。"""
    return lam / (math.pi * w0)


def focus_after_lens(w0_in: float, f: float, lam: float) -> float:
    """准直高斯光（半径 w0_in）经焦距 f 的薄透镜后的束腰半径。

    解析式 w0' = λ f / (π w_in)（即衍射极限光斑），代价是忽略透镜像差与入射曲率。
    """
    return lam * f / (math.pi * w0_in)


def focus_distance(w0_in: float, f: float, lam: float) -> float:
    """透镜后焦点位置（距透镜）。入射为准直光时恰为 f。"""
    zr_in = zR(w0_in, lam)
    # q 变换：q_in = i z_R（平面波前），1/q_out = 1/q_in - 1/f
    q_in = 1j * zr_in
    q_out = 1.0 / (1.0 / q_in - 1.0 / f)
    return float(np.real(-q_out))


def na_half_angle(NA: float, n: float = 1.0) -> float:
    """数值孔径对应的半角（度）：θ = asin(NA/n)。"""
    s = min(1.0, NA / n)
    return math.degrees(math.asin(s))


def fresnel_R(n1: float, n2: float, theta_deg: float = 0.0) -> float:
    """菲涅耳功率反射率。theta=0 用正入射式；否则用非偏振平均（s+p）/2。"""
    if abs(theta_deg) < 1e-12:
        return ((n1 - n2) / (n1 + n2)) ** 2
    t = math.radians(theta_deg)
    s2 = (n1 * math.sin(t) / n2) ** 2
    if s2 >= 1.0:
        return 1.0
    ct = math.sqrt(1.0 - s2)
    rs = (n1 * math.cos(t) - n2 * ct) / (n1 * math.cos(t) + n2 * ct)
    rp = (n2 * math.cos(t) - n1 * ct) / (n2 * math.cos(t) + n1 * ct)
    return 0.5 * (rs * rs + rp * rp)


# ----------------------------------------------------------------- ABCD
def m_free(d: float) -> np.ndarray:
    """自由空间传播 d。"""
    return np.array([[1.0, d], [0.0, 1.0]])


def m_lens(f: float) -> np.ndarray:
    """薄透镜（焦距 f）。"""
    return np.array([[1.0, 0.0], [-1.0 / f, 1.0]])


def m_flat_interface(n1: float, n2: float) -> np.ndarray:
    """平面折射界面。"""
    return np.array([[1.0, 0.0], [0.0, n1 / n2]])


def abcd(*mats: np.ndarray) -> np.ndarray:
    """按光学传播顺序相乘：abcd(M1, M2) = M2 @ M1。"""
    out = np.eye(2)
    for m in mats:
        out = np.asarray(m, float) @ out
    return out


def q_transform(q: complex, M: np.ndarray) -> complex:
    """q' = (Aq+B)/(Cq+D)。"""
    A, B = M[0]
    C, D = M[1]
    return (A * q + B) / (C * q + D)


def q_from_waist(w0: float, lam: float, z: float = 0.0) -> complex:
    return z + 1j * zR(w0, lam)


def waist_from_q(q: complex, lam: float) -> tuple[float, float]:
    """由 q 反解 (束腰半径, 束腰位置)。"""
    inv = 1.0 / q
    z = float(np.real(q))
    zr = -1.0 / float(np.imag(inv))    # Im(1/q) = -z_R/|q|²...
    w0 = math.sqrt(zr * lam / math.pi)
    return w0, z


# ----------------------------------------------------------------- 场景集成
def beam_envelope(z0: float, z1: float, w0: float, lam: float,
                  z_waist: float = 0.0, n: int = 33) -> list:
    """一段光束的半径包络：[(z, w)]，z 从 z0 到 z1。

    光束段沿光轴，束腰位于 z_waist；半径取 w(z-z_waist)。
    渲染时按此表生成“两端细、中间粗”或“焦点最细”的锥形。
    """
    zs = np.linspace(z0, z1, n)
    return [(float(z), float(w(z - z_waist, w0, lam))) for z in zs]


def segment_ratio(w_focus: float, w_coll: float) -> float:
    """聚焦段 / 准直段的半径比。"""
    return w_focus / w_coll


def is_monotone(seq: list) -> bool:
    """半径序列是否单调（非严格）。"""
    return all(b[1] >= a[1] - 1e-12 for a, b in zip(seq, seq[1:])) or \
        all(b[1] <= a[1] + 1e-12 for a, b in zip(seq, seq[1:]))


# ----------------------------------------------------------------- 材料物理折射率
def material_ior(
    material_id: str,
    wavelength_nm: float | None = None,
    polarization: str = "o",
) -> float:
    """从单一材质源 references/materials_spec.json 查询材料在指定波长与偏振下的物理折射率 n(λ)。"""
    from optics_kb.core import materials as _mats  # noqa: PLC0415
    return _mats.get_ior(material_id, wavelength_nm=wavelength_nm, polarization=polarization)


def fresnel_R_material(
    mat1: str,
    mat2: str,
    wavelength_nm: float | None = None,
    theta_deg: float = 0.0,
    pol1: str = "o",
    pol2: str = "o",
) -> float:
    """基于单一材质源物理折射率计算两光学材料界面的菲涅耳功率反射率。"""
    n1 = 1.0 if mat1.lower() in ("air", "vacuum") else material_ior(mat1, wavelength_nm, pol1)
    n2 = 1.0 if mat2.lower() in ("air", "vacuum") else material_ior(mat2, wavelength_nm, pol2)
    return fresnel_R(n1, n2, theta_deg=theta_deg)
