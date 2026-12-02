# -*- coding: utf-8 -*-
"""
layout_solver.py — 把 topology 模板的“示意坐标”解成物理上成立的 3D 布局与姿态。

算法（对应 PROMPT_ROADMAP §A1）
  1. 端口是**轴线**（双向）：beam 合法 ⇔ 传播方向与两端端口世界方向共线
     （夹角 < 0.01°）。同一根轴上的往返光（返回段、共焦收集段）因此可表达。
  2. 结构（离散）：从源节点 DFS 出一棵“放置树”，记录每个节点的上游 beam、
     段长、滚转角；折转件（镜/OAP/薄分束片）的折转臂记下目标 beam，
     重建时用 auto-aim 指向目标当前端口位置 —— 这样回路能被闭合。
  3. 数值（连续）：对 (段长, 滚转角) 做坐标下降，目标函数 =
     所有 beam 两端“端口轴 vs 传播方向”夹角平方和 + 元件 AABB 过近罚项。
     这就是路线图要求的“回路用最小二乘松弛”。
  4. 失败可见：不可解落成结构化 reason 码（E_PORT_DIR / E_OVERLAP / ...），exit 2。

用法
  python layout_solver.py --template thz_tds --out out/layout_thz_tds.json
  python layout_solver.py --all --out out/
  python layout_solver.py --all --topology topology_templates.completed.json --out out_done/
退出码
  0  全部 feasible
  2  至少一套模板不可解
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

import numpy as np

from optics_kb.core import component_geometry as cg
from optics_kb.core import optics_math as om
from optics_kb.paths import TOPOLOGY_TEMPLATES

TPL_PATH = TOPOLOGY_TEMPLATES

TOL_ANGLE_DEG = 0.01          # A1 验收：端口方向与 beam 夹角
TOL_ORTHO = 1e-3              # 刚性折转的正交容差
MIN_GAP = 5.0                 # 元件 AABB 最小间距 mm
MIN_LEG = 18.0                # 相连元件之间的最短自由段
MAX_LEG = 260.0

E_PORT_DIR = "E_PORT_DIR"
E_CYCLE = "E_CYCLE"
E_OVERLAP = "E_OVERLAP"
E_NO_PATH = "E_NO_PATH"
E_UNKNOWN = "E_UNKNOWN"
E_FOCUS = "E_FOCUS"

#: 平面反射类：镜面倾角自由（角平分线反解），端口方向由实际光路决定，
#: 而不是刚体端口帧 R·dir。立方/OAP 是加工死的几何，仍按刚性 90° 处理。
FREE_ANGLE = {"mirror_flat_45", "bs_plate", "dichroic_mirror"}


# ---------------------------------------------------------------- 线性代数
def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else np.array([1.0, 0.0, 0.0])


def rot_axis(axis, angle) -> np.ndarray:
    a = unit(axis)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(angle) * K + (1 - math.cos(angle)) * (K @ K)


def rot_between(a, b) -> np.ndarray:
    """最小旋转，把单位向量 a 转到 b。"""
    a, b = unit(a), unit(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    s = float(np.linalg.norm(v))
    if s < 1e-12:
        if c > 0:
            return np.eye(3)
        axis = unit(np.cross(a, [1.0, 0.0, 0.0]))
        if np.linalg.norm(axis) < 1e-6:
            axis = unit(np.cross(a, [0.0, 1.0, 0.0]))
        return rot_axis(axis, math.pi)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * ((1 - c) / (s * s))


def rot_euler_deg(rx, ry, rz) -> np.ndarray:
    """R = Rz(rz)·Ry(ry)·Rx(rx)（与 REVIEW P0-5 的约定一致）。"""
    return rot_axis([0, 0, 1], math.radians(rz)) @ \
        rot_axis([0, 1, 0], math.radians(ry)) @ \
        rot_axis([1, 0, 0], math.radians(rx))


def euler_deg(R) -> list:
    sy = max(-1.0, min(1.0, -R[2, 0]))
    b = math.asin(sy)
    if abs(math.cos(b)) > 1e-8:
        a = math.atan2(R[2, 1], R[2, 2])
        c = math.atan2(R[1, 0], R[0, 0])
    else:
        a = math.atan2(-R[1, 2], R[1, 1])
        c = 0.0
    out = [math.degrees(a), math.degrees(b), math.degrees(c)]
    out = [(x + 180.0) % 360.0 - 180.0 for x in out]
    return [0.0 if abs(x) < 1e-9 else round(x, 6) for x in out]


def frame(a1, a2) -> np.ndarray:
    e1 = unit(a1)
    e2 = unit(np.asarray(a2, float) - np.dot(a2, e1) * e1)
    e3 = np.cross(e1, e2)
    return np.column_stack([e1, e2, e3])


def rot_from_pairs(L1, d1, L2, d2):
    """求 R 使 R·L1=d1, R·L2=d2；不可解返回 None。"""
    L1, L2, d1, d2 = unit(L1), unit(L2), unit(d1), unit(d2)
    if abs(abs(np.dot(L1, L2)) - abs(np.dot(d1, d2))) > TOL_ORTHO:
        return None
    R = frame(d1, d2) @ frame(L1, L2).T
    if abs(np.dot(R @ L1, d1) - 1.0) > TOL_ORTHO:
        return None
    if abs(np.dot(R @ L2, d2) - 1.0) > TOL_ORTHO:
        return None
    return R


def angle_axis_deg(a, b) -> float:
    c = abs(float(np.dot(unit(a), unit(b))))
    return math.degrees(math.acos(max(0.0, min(1.0, c))))


def aabb_support(lo, hi, d) -> float:
    half = (np.asarray(hi, float) - np.asarray(lo, float)) / 2.0
    return float(np.dot(half, np.abs(unit(d))))


def rnd(x, n=6):
    v = round(float(x), n)
    return 0.0 if abs(v) < 1e-9 else v


# ---------------------------------------------------------------- 求解器
class Solver:
    def __init__(self, tpl: dict, verbose: bool = False):
        self.tpl = tpl
        self.verbose = verbose
        self.nodes = {n["id"]: n for n in tpl["nodes"]}
        self.order = [n["id"] for n in tpl["nodes"]]
        self.beams = [dict(b) for b in tpl["beams"]]
        self.bidx = {b["id"]: b for b in self.beams}
        self.intent = {}
        for b in self.beams:
            p0 = np.array(self.nodes[b["from"]].get("position", [0, 0, 0]), float)
            p1 = np.array(self.nodes[b["to"]].get("position", [0, 0, 0]), float)
            self.intent[b["id"]] = unit(p1 - p0)
        self.reach = {b["id"]: self._reach(b["to"]) for b in self.beams}

        self.plan = []          # [{'node','via','turn','fallback','root'}]
        self.leg = {}
        self.leg0 = {}
        self.roll = {}
        self.free = {}      # 折转件的平移自由度（镜架位置本来就是任意的）
        self.roff = {}
        self.conflicts = []
        self.pos = {}
        self.rot = {}
        self.builds = 0
        self._cache = {}

    # ------------------------------------------------------------ 图
    def _reach(self, nid, seen=None):
        seen = seen or {nid}
        for b in self.beams:
            if b["from"] != nid or b["to"] in seen:
                continue
            seen.add(b["to"])
            self._reach(b["to"], seen)
        return len(seen)

    def cid(self, nid):
        return self.nodes[nid]["component"]

    def hand(self, nid):
        return self.nodes[nid].get("handedness", "rh")

    def out_beams(self, nid):
        return [b for b in self.beams if b["from"] == nid]

    def beams_at(self, nid):
        return [b for b in self.beams if b["from"] == nid or b["to"] == nid]

    def conflict(self, code, **kw):
        item = {"code": code}
        item.update(kw)
        if item not in self.conflicts:
            self.conflicts.append(item)
        return False

    # ------------------------------------------------------------ 规划（离散）
    def make_plan(self):
        placed = set()
        incoming = {b["to"] for b in self.beams}
        roots = [nid for nid in self.order if nid not in incoming]
        if not roots:
            # 每个节点都有入射光（例如故意做成环路/回射的负样本）：
            # 退化为“以光源为锚点”，光源被打光在物理上是允许的。
            roots = [nid for nid in self.order
                     if cg.COMPS[self.cid(nid)].get("category") in
                     ("source", "crystal")][:1]
        mains = [nid for nid in roots
                 if cg.COMPS[self.cid(nid)].get("category") in ("source", "crystal")]
        roots = mains + [r for r in roots if r not in mains]
        if not roots:
            self.conflict(E_NO_PATH, detail="no root node (every node has an incoming beam)")
            return False
        for r in roots:
            if r in placed:
                continue
            self._plan_node(r, None, placed)
            if not self._plan_expand(r, placed):
                return False
        missing = [n for n in self.order if n not in placed]
        if missing:
            self.conflict(E_NO_PATH, detail=f"unreachable nodes {missing}")
            return False
        return True

    def _plan_node(self, nid, via, placed):
        placed.add(nid)
        entry = {"node": nid, "via": via["id"] if via else None,
                 "turn": None, "fallback": None}
        self.roff.setdefault(nid, np.zeros(3))
        if via is None:
            self.leg[nid] = 0.0
            self.roll[nid] = 0.0
            self.plan.append(entry)
            return entry
        self.leg.setdefault(nid, self._default_leg(via))
        self.leg0.setdefault(nid, self.leg[nid])
        # 浮动镜位：仅“上游也是折转镜”的平面镜（首片镜被上游端口轴线钉住）
        if self.cid(nid) == "mirror_flat_45":
            up = self.cid(via["from"])
            if up == "mirror_flat_45":
                self.free.setdefault(nid, np.zeros(3))
        self.roll.setdefault(nid, self._default_roll(nid, via))
        cid = self.cid(nid)
        cls = cg.port_class(cid)
        if cls in ("TURN_BISECTOR", "TURN_RIGID"):
            p2 = self.turn_port(nid, via["to_port"])
            b2 = None
            for bb in self.beams_at(nid):
                if bb["id"] == via["id"]:
                    continue
                if p2 and ((bb["from"] == nid and bb["from_port"] == p2) or
                           (bb["to"] == nid and bb["to_port"] == p2)):
                    b2 = bb
                    break
            entry["turn"] = b2["id"] if b2 else None
            if b2 is not None:
                it = self.intent[b2["id"]]
                if b2["from"] != nid:
                    it = -it
                d_in = self._dir_proxy(via)
                proj = it - np.dot(it, d_in) * d_in
                entry["fallback"] = unit(proj) if np.linalg.norm(proj) > 1e-6 \
                    else unit(np.cross(d_in, [0, 0, 1.0]))
        self.plan.append(entry)
        return entry

    def _branch_rigid_oap(self, b):
        """统计该出边下游含有的刚性定焦 OAP 数量（刚性焦距臂优先展开，自由折转镜臂负责闭合回路）。"""
        seen, stack, cnt = {b["from"]}, [b["to"]], 0
        while stack:
            k = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            if self.cid(k) == "oap_mirror":
                cnt += 1
            for ob in self.out_beams(k):
                if ob["to"] not in seen:
                    stack.append(ob["to"])
        return cnt

    def _plan_expand(self, nid, placed):
        for b in sorted(self.out_beams(nid),
                        key=lambda x: (-self._branch_rigid_oap(x),
                                       -self.reach.get(x["id"], 0),
                                       self.beams.index(x))):
            if b["to"] in placed:
                continue
            self._plan_node(b["to"], b, placed)
            if not self._plan_expand(b["to"], placed):
                return False
        return True

    def _dir_proxy(self, b):
        """规划期用的方向代理：上游端口轴（上游尚未定姿时用示意方向）。"""
        return self.intent[b["id"]]

    def _default_leg(self, b):
        cid_a, cid_b = self.cid(b["from"]), self.cid(b["to"])
        lo_a, hi_a = cg.aabb_local(cid_a)
        rb = float(np.linalg.norm((np.array(cg.aabb_local(cid_b)[1]) -
                                   np.array(cg.aabb_local(cid_b)[0])) / 2.0))
        clear = MIN_GAP + max(abs(lo_a[0]), abs(hi_a[0])) + rb
        p0 = np.array(self.nodes[b["from"]].get("position", [0, 0, 0]), float)
        p1 = np.array(self.nodes[b["to"]].get("position", [0, 0, 0]), float)
        proj = float(np.dot(p1 - p0, self.intent[b["id"]]))
        leg = max(proj, clear, MIN_LEG)
        fl = cg.focal_length(cid_b) if b["to_port"] == "focus" else None
        if fl:
            leg = max(leg, fl)
        fl2 = cg.focal_length(cid_a) if b["from_port"] == "focus" else None
        if fl2:
            leg = max(leg, fl2)
        return float(min(leg, MAX_LEG))

    def _default_roll(self, nid, via):
        return 0.0

    # ------------------------------------------------------------ 重建（连续）
    def build(self):
        """按 plan + 参数重算全部位姿；返回 (pos, rot)。"""
        self.builds += 1
        pos, rot = {}, {}
        self._plane_out = {}   # 样品面出射方向（透射=入射方向 / 反射=镜面反射）
        self.bad_folds = {}    # 折转不可实现的节点
        indir = {}          # 每个节点的入射方向，供样品面判断透射/反射
        for e in self.plan:
            nid = e["node"]
            cid = self.cid(nid)
            if e["via"] is None:
                base = np.array(self.nodes[nid].get("position", [0, 0, 0]), float)
                pos[nid] = base + self.roff.get(nid, np.zeros(3))
                rd = self.nodes[nid].get("rotation_deg")
                rot[nid] = rot_euler_deg(*rd) if rd else np.eye(3)
                continue
            b = self.bidx[e["via"]]
            a = b["from"]
            R_a, p_a = rot[a], pos[a]
            L_from = cg.port_dir_local(self.cid(a), b["from_port"], self.hand(a))
            if self.cid(a) in cg.PLANE and a in self._plane_out:
                d = self._plane_out[a]
            else:
                d = unit(self._signed(self.cid(a), b["from_port"], "from",
                                      R_a, R_a @ L_from))
            E = p_a + R_a @ cg.port_pos_local(self.cid(a), b["from_port"])
            L1 = cg.port_dir_local(cid, b["to_port"], self.hand(nid))
            cls = cg.port_class(cid)
            indir[nid] = d

            if cls in ("TURN_BISECTOR", "TURN_RIGID"):
                d_out = None
                if e["turn"]:
                    b2 = self.bidx[e["turn"]]
                    other = b2["to"] if b2["from"] == nid else b2["from"]
                    if other in pos:
                        o_port = b2["to_port"] if b2["from"] == nid else b2["from_port"]
                        here = E + self.leg[nid] * d
                        d_out = unit(pos[other] +
                                     rot[other] @ cg.port_pos_local(self.cid(other), o_port)
                                     - here)
                if d_out is None:
                    # 下游尚未就位：用示意方向在**当前入射方向**的垂面上的投影定折向
                    # （不能沿用规划期代理方向算出的 fallback，那会把折向算错平面）
                    if e["turn"]:
                        b2 = self.bidx[e["turn"]]
                        it = self.intent[b2["id"]]
                        if b2["from"] != nid:
                            it = -it
                        proj = it - np.dot(it, d) * d
                        d_out = unit(proj) if np.linalg.norm(proj) > 1e-6 else \
                            unit(np.cross(d, [0, 0, 1.0]))
                    else:
                        d_out = unit(np.cross(d, [0, 0, 1.0]))
                R = self._fold_rot(cid, b["to_port"], e, d, d_out, cls)
                if R is None:
                    self.bad_folds[nid] = {"beam": b["id"], "node": nid,
                                           "d_in": [round(float(x), 4) for x in d],
                                           "d_out": [round(float(x), 4) for x in d_out]}
                    R = rot_between(L1, d)
                pos[nid] = E + self.leg[nid] * d - R @ cg.port_pos_local(cid, b["to_port"]) \
                    + self.free.get(nid, np.zeros(3))
                rot[nid] = R
                continue

            if cls == "PLANE":
                # 样品面：出射方向由“透射/反射”物理决定，而不是端口轴线
                d_out = None
                for bb in self.beams_at(nid):
                    if bb["id"] == b["id"]:
                        continue
                    other = bb["to"] if bb["from"] == nid else bb["from"]
                    if other in pos:
                        o_port = bb["to_port"] if bb["from"] == nid else bb["from_port"]
                        v = unit(pos[other] + rot[other] @
                                 cg.port_pos_local(self.cid(other), o_port) -
                                 (E + self.leg[nid] * d))
                        d_out = v if bb["from"] == nid else -v
                    else:
                        v = self.intent[bb["id"]]
                        d_out = v if bb["from"] == nid else -v
                    break
                rd = self.nodes[nid].get("rotation_deg")
                transmit = d_out is None or np.linalg.norm(d_out - d) < 1e-6
                if rd:
                    R = rot_euler_deg(*rd)
                else:
                    n = -d if transmit else unit(d_out - d)
                    L = cg.port_dir_local(cid, b["to_port"], self.hand(nid))
                    R = rot_between(L, n)
                pos[nid] = E + self.leg[nid] * d - R @ cg.port_pos_local(cid, b["to_port"])
                rot[nid] = R
                self._plane_out[nid] = (d if transmit else
                                        unit(d - 2 * np.dot(d, R @ np.array([0, 0, 1.0]))
                                             * (R @ np.array([0, 0, 1.0]))))
                continue

            # THRU / RETRO：单轴 + 滚转
            R0 = rot_between(L1, d)
            R = rot_axis(d, math.radians(self.roll.get(nid, 0.0))) @ R0
            pos[nid] = E + self.leg[nid] * d - R @ cg.port_pos_local(cid, b["to_port"])
            rot[nid] = R
        return pos, rot

    def _fold_rot(self, cid, port_in, entry, d_in, d_out, cls):
        L1 = cg.port_dir_local(cid, port_in)
        p2 = self.turn_port(entry["node"], port_in)
        if p2 is None:
            return None
        L2 = cg.port_dir_local(cid, p2)
        if cid in FREE_ANGLE:
            # 任意倾角都可实现，但 0°（不折转）与 180°（原路回射）不属于折转镜
            ax = np.cross(np.asarray(d_in, float), np.asarray(d_out, float))
            if np.linalg.norm(ax) < 1e-3:
                return None
            # 法线 = (d_in - d_out) 的角平分；任意折转角都成立
            n_local = unit(L1 - L2)
            n_world = unit(np.asarray(d_in, float) - np.asarray(d_out, float))
            R = rot_between(n_local, n_world)
            # 绕法线滚转，让 in 臂尽量贴合 d_in
            v = R @ L1
            v_p = v - np.dot(v, n_world) * n_world
            d_p = np.asarray(d_in, float) - np.dot(d_in, n_world) * n_world
            if np.linalg.norm(v_p) > 1e-9 and np.linalg.norm(d_p) > 1e-9:
                ang = math.atan2(float(np.dot(np.cross(v_p, d_p), n_world)),
                                 float(np.dot(v_p, d_p)))
                R = rot_axis(n_world, ang) @ R
            return R
        R0 = rot_between(L1, d_in)
        s1 = self._signed(cid, port_in, "to", R0, d_in)
        if cls == "TURN_RIGID" and \
                abs(abs(float(np.dot(L1, L2))) - abs(float(np.dot(d_in, d_out)))) > TOL_ORTHO:
            return None
        R = rot_from_pairs(L1, s1 * d_in, L2, d_out)
        if R is None:
            R = rot_from_pairs(L1, s1 * d_in, L2, -d_out)
        return R

    def _signed(self, cid, port, role, R, a):
        """端口轴线 → 光束方向。

        components_spec.meta.port_convention 已明确：port.dir 就是“光在该端口的
        传播方向”，进入 to 端口与离开 from 端口都沿 +dir。因此这里不做符号翻转
        （早先按“本体在端口哪一侧”翻符号会被直通件/样品台带偏，已废弃）。
        """
        return a

    def turn_port(self, t, port_in):
        """折转臂 = 局部方向与入射端口不平行、且挂有光束的传播端口。"""
        cid = self.cid(t)
        L_in = cg.port_dir_local(cid, port_in, self.hand(t))
        cands = []
        for name in cg.ports(cid):
            if name == port_in or cg.port_kind(cid, name) != "propagation":
                continue
            used = any((bb["from"] == t and bb["from_port"] == name) or
                       (bb["to"] == t and bb["to_port"] == name)
                       for bb in self.beams_at(t))
            if not used:
                continue
            L = cg.port_dir_local(cid, name, self.hand(t))
            parallel = abs(abs(float(np.dot(L, L_in))) - 1.0) < 1e-6
            cands.append((0 if parallel else 1, name))
        if not cands:
            return None
        cands.sort(key=lambda x: -x[0])
        return cands[0][1]

    # ------------------------------------------------------------ 目标函数
    def evaluate(self, pos=None, rot=None):
        if pos is None:
            key = (tuple(round(self.leg.get(n, 0.0), 7) for n in self.order),
                   tuple(round(self.roll.get(n, 0.0), 7) for n in self.order),
                   tuple(round(float(self.free[n][k]), 7)
                         for n in sorted(self.free) for k in range(3)))
            hit = self._cache.get(key)
            if hit is not None:
                return hit
            pos, rot = self.build()
        viol = []
        score = 0.0
        beam_lens = {}
        for b in self.beams:
            a, t = b["from"], b["to"]
            if a not in pos or t not in pos:
                viol.append({"code": E_NO_PATH, "beam": b["id"]})
                score += 1e3
                continue
            pa = pos[a] + rot[a] @ cg.port_pos_local(self.cid(a), b["from_port"])
            pt = pos[t] + rot[t] @ cg.port_pos_local(self.cid(t), b["to_port"])
            v = pt - pa
            blen = float(np.linalg.norm(v))
            if blen < 1e-9:
                viol.append({"code": E_NO_PATH, "beam": b["id"], "detail": "zero length"})
                score += 1e3
                continue
            beam_lens[b["id"]] = blen
            d = v / blen
            for nid, port in ((a, b["from_port"]), (t, b["to_port"])):
                cid = self.cid(nid)
                if cg.port_kind(cid, port) != "propagation":
                    continue
                if cid in FREE_ANGLE:
                    continue          # 镜面倾角由光路反解，端口方向即光路方向
                ax = rot[nid] @ cg.port_dir_local(cid, port, self.hand(nid))
                ang = angle_axis_deg(ax, d)
                if ang > 1e-9:
                    score += 100.0 * ang * ang     # 角度残差权重远高于段长回正
                if ang > TOL_ANGLE_DEG:
                    viol.append({"code": E_PORT_DIR, "beam": b["id"], "node": nid,
                                 "port": port, "angle_deg": round(ang, 4),
                                 "detail": f"port axis {np.round(ax, 4).tolist()} vs "
                                           f"beam {np.round(d, 4).tolist()}"})
        for nid, info in self.bad_folds.items():
            score += 1e3
            viol.append({"code": E_PORT_DIR, "node": nid, "beam": info["beam"],
                         "detail": f"{self.cid(nid)}: 无法以该折转角实现"
                                   f"（d_in={info['d_in']} d_out={info['d_out']}）"})
        for nid, dv in self.free.items():
            if nid in pos:
                score += 0.02 * float(np.dot(dv, dv))
        # 焦段必须落在标称焦距上（用真实端口间光束长度，与 checks/physics.py 口径一致）
        for b in self.beams:
            fl = None
            if b["to_port"] == "focus":
                fl = cg.focal_length(self.cid(b["to"]))
            elif b["from_port"] == "focus":
                fl = cg.focal_length(self.cid(b["from"]))
            if not fl:
                continue
            blen = beam_lens.get(b["id"])
            if blen is None:
                continue
            rel = abs(blen - fl) / fl
            if rel > 0.01:
                score += 800.0 * rel * rel + 250.0 * rel
            if rel > 0.25:
                score += 1e5
                viol.append({"code": E_FOCUS, "beam": b["id"],
                             "detail": f"焦段 {blen:.1f} mm 偏离 EFL {fl:.0f} mm"})
        # 段长回正：没有残差时不要为了“缩短光臂”把布局压扁
        for nid, l0 in self.leg0.items():
            if nid in pos and l0 > 0:
                score += 0.5 * ((self.leg[nid] - l0) / 100.0) ** 2
        # 间距罚项
        ids = [n for n in self.order if n in pos]
        boxes = {n: cg.aabb_world(self.cid(n), pos[n], rot[n]) for n in ids}
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                lo1, hi1 = boxes[ids[i]]
                lo2, hi2 = boxes[ids[j]]
                gap = float(np.max(np.maximum(lo2 - hi1, lo1 - hi2)))
                if gap < MIN_GAP + 0.3:
                    score += 40.0 * (MIN_GAP + 0.3 - gap) ** 2
                if gap < MIN_GAP:
                    viol.append({"code": E_OVERLAP,
                                 "nodes": [ids[i], ids[j]],
                                 "gap_mm": round(gap, 3)})
        res = (score, viol, pos, rot)
        if len(self._cache) < 20000:
            self._cache[key] = res
        return res

    # ------------------------------------------------------------ 松弛
    def optimise(self, passes=2):
        score, viol, pos, rot = self.evaluate()
        best = score
        leg_vals = np.linspace(MIN_LEG, min(MAX_LEG, 240.0), 13)
        movable = [e["node"] for e in self.plan if e["via"]]
        # 为涉及焦段的节点把标称 EFL 注入候选步长，避免粗网格卡在 55 mm
        focus_targets = {}
        for e in self.plan:
            if not e["via"]:
                continue
            bb = self.bidx[e["via"]]
            fl = None
            if bb["to_port"] == "focus":
                fl = cg.focal_length(self.cid(bb["to"]))
            elif bb["from_port"] == "focus":
                fl = cg.focal_length(self.cid(bb["from"]))
            if fl:
                focus_targets[e["node"]] = float(fl)

        for p in range(passes):
            improved = False
            for nid in movable:
                cur = self.leg[nid]
                cand_best, cand_val = best, cur
                cands = list(leg_vals)
                if nid in focus_targets:
                    cands.append(focus_targets[nid])
                for v in cands:
                    if abs(v - cur) < 1e-9:
                        continue
                    self.leg[nid] = float(v)
                    s = self.evaluate()[0]
                    if s < cand_best - 1e-12:
                        cand_best, cand_val = s, float(v)
                self.leg[nid] = cand_val
                best = cand_best
                improved = improved or abs(cand_val - cur) > 1e-9
                if nid in self.free:
                    for ax in range(3):
                        cur_f = float(self.free[nid][ax])
                        cb, cv = best, cur_f
                        for dv in np.linspace(-150.0, 150.0, 11):
                            self.free[nid][ax] = cur_f + float(dv)
                            sc = self.evaluate()[0]
                            if sc < cb - 1e-12:
                                cb, cv = sc, float(cur_f + dv)
                        self.free[nid][ax] = cv
                        best = cb
                if cg.port_class(self.cid(nid)) == "THRU":
                    cur_r = self.roll.get(nid, 0.0)
                    cb, cv = best, cur_r
                    for ang in np.arange(0.0, 360.0, 30.0):
                        self.roll[nid] = float(ang)
                        s = self.evaluate()[0]
                        if s < cb - 1e-12:
                            cb, cv = s, float(ang)
                    self.roll[nid] = cv
                    best = cb
                    improved = improved or abs(cv - cur_r) > 1e-9
            if not improved:
                break
        # 细调：残差还大于 0 就对每个自由度做三分法，收敛到 0.01° 量级
        if best > 1e-9:
            for _round, order in enumerate((movable, movable[::-1])):
                for nid in order:
                    self._ternary(lambda v, n=nid: self.leg.__setitem__(n, v),
                                  max(MIN_LEG, self.leg[nid] - 12.0),
                                  min(MAX_LEG, self.leg[nid] + 12.0))
                    if cg.port_class(self.cid(nid)) == "THRU":
                        self._ternary(lambda v, n=nid: self.roll.__setitem__(n, v),
                                      self.roll.get(nid, 0.0) - 20.0,
                                      self.roll.get(nid, 0.0) + 20.0)
                    if self.evaluate()[0] < 1e-12:
                        break
                if self.evaluate()[0] < 1e-12:
                    break
        # 终段修复：对仍超差的 beam，直接二分调其上游两级段长（位置误差→角度误差）
        for _ in range(3):
            sc, viol, _, _ = self.evaluate()
            bad = [v for v in viol if v["code"] == E_PORT_DIR]
            if not bad:
                break
            b = self.bidx.get(bad[0].get("beam"))
            if b is None:
                break
            chain = []
            n = b["from"]
            while n in self.leg and len(chain) < 3:
                chain.append(n)
                e = next((x for x in self.plan if x["node"] == n), None)
                if not e or not e["via"]:
                    break
                n = self.bidx[e["via"]]["from"]
            # 也允许用“目标节点自身的滚转”来对准：1 自由度对 1 个方向约束
            tgt = b["to"]
            if cg.port_class(self.cid(tgt)) == "THRU":
                base, bv = self.evaluate()[0], self.roll.get(tgt, 0.0)
                for v in np.arange(0.0, 360.0, 5.0):
                    self.roll[tgt] = float(v)
                    sc = self.evaluate()[0]
                    if sc < base - 1e-12:
                        base, bv = sc, float(v)
                self.roll[tgt] = bv
                self._ternary(lambda v, k=tgt: self.roll.__setitem__(k, v),
                              bv - 6.0, bv + 6.0, iters=28)
            for fn in (b["to"], b["from"]):
                if fn not in self.free:
                    continue
                for ax in range(3):
                    self._ternary(lambda v, k=fn, a=ax:
                                  self.free[k].__setitem__(a, v),
                                  float(self.free[fn][ax]) - 160.0,
                                  float(self.free[fn][ax]) + 160.0, iters=18)
                if not [v for v in self.evaluate()[1] if v["code"] == E_PORT_DIR]:
                    break
            for nid in chain:
                self._ternary(lambda v, k=nid: self.leg.__setitem__(k, v),
                              max(MIN_LEG, self.leg[nid] - 30.0),
                              min(MAX_LEG, self.leg[nid] + 30.0), iters=24)
                if not [v for v in self.evaluate()[1] if v["code"] == E_PORT_DIR]:
                    break
        return self.evaluate()

    def _ternary(self, setter, lo, hi, iters=20):
        """对单个自由度做三分法最小化目标函数（局部单峰假设）。"""
        def f(x):
            setter(x)
            return self.evaluate()[0]
        for _ in range(iters):
            m1 = lo + (hi - lo) / 3.0
            m2 = hi - (hi - lo) / 3.0
            if f(m1) < f(m2):
                hi = m2
            else:
                lo = m1
        return f((lo + hi) / 2.0)

    # ------------------------------------------------------------ 主流程
    def solve(self):
        if not self.make_plan():
            return self.result({}, {})
        score, viol, pos, rot = self.optimise()
        self.pos, self.rot = pos, rot
        self.conflicts = [v for v in viol]
        return self.result(pos, rot, score)

    # ------------------------------------------------------------ 输出
    def result(self, pos, rot, score=None):
        # 先算 beam，才能给自由倾角镜面写“实际光路方向”
        beams_out = []
        dyn = {}
        for b in self.beams:
            if b["from"] in pos and b["to"] in pos:
                pa = pos[b["from"]] + rot[b["from"]] @ \
                    cg.port_pos_local(self.cid(b["from"]), b["from_port"])
                pt = pos[b["to"]] + rot[b["to"]] @ \
                    cg.port_pos_local(self.cid(b["to"]), b["to_port"])
                v = pt - pa
                dd = unit(v)
                for nid, port in ((b["from"], b["from_port"]),
                                  (b["to"], b["to_port"])):
                    if self.cid(nid) in FREE_ANGLE:
                        dyn[(nid, port)] = dd
                blen = float(np.linalg.norm(v))
                # A2: 用 optics_math 计算物理光束半径（供 E_NA 校验与 scene_builder 高斯包络放样）
                from_cid = self.cid(b["from"])
                to_cid = self.cid(b["to"])
                is_thz = (b.get("band") == "THZ") or (float(b.get("wavelength_nm") or 800) >= 50000)
                lam_mm = 0.300 if is_thz else float(b.get("wavelength_nm") or 800) * 1e-6
                w_coll = 6.0 if is_thz else 1.8

                opt_meta: dict = {}
                na_from = cg.na(from_cid) if b["from_port"] == "nose" else None
                na_to = cg.na(to_cid) if b["to_port"] == "nose" else None
                if na_from is not None or na_to is not None:
                    na_val = float(na_from if na_from is not None else na_to)
                    theta_rad = math.radians(om.na_half_angle(na_val))
                    r_cone = blen * math.tan(theta_rad)
                    w0_obj = om.focus_after_lens(w_coll, 10.0, lam_mm)
                    r_nose_vis = min(r_cone, 9.5)
                    opt_meta["na"] = na_val
                    opt_meta["radius_mm"] = round(r_cone, 4)
                    opt_meta["waist_radius_mm"] = round(w0_obj, 5)
                    if na_from is not None:
                        opt_meta["radius_from_mm"] = round(r_nose_vis, 4)
                        opt_meta["radius_to_mm"] = round(max(0.45, w0_obj), 4)
                    else:
                        opt_meta["radius_from_mm"] = round(max(0.45, w0_obj), 4)
                        opt_meta["radius_to_mm"] = round(r_nose_vis, 4)
                elif b["from_port"] == "focus" or b["to_port"] == "focus":
                    fl = (cg.focal_length(from_cid) if b["from_port"] == "focus"
                          else cg.focal_length(to_cid)) or 50.0
                    w0 = om.focus_after_lens(w_coll, float(fl), lam_mm)
                    opt_meta["waist_radius_mm"] = round(w0, 5)
                    opt_meta["radius_mm"] = round(0.5 * (w_coll + w0), 4)
                    if b["from_port"] == "focus":
                        opt_meta["radius_from_mm"] = round(w_coll, 4)
                        opt_meta["radius_to_mm"] = round(w0, 5)
                    else:
                        opt_meta["radius_from_mm"] = round(w0, 5)
                        opt_meta["radius_to_mm"] = round(w_coll, 4)
                else:
                    opt_meta["radius_mm"] = round(w_coll, 4)
                    opt_meta["radius_from_mm"] = round(w_coll, 4)
                    opt_meta["radius_to_mm"] = round(w_coll, 4)

                beam_entry = {
                    "id": b["id"], "from": b["from"], "from_port": b["from_port"],
                    "to": b["to"], "to_port": b["to_port"],
                    "band": b.get("band"), "wavelength_nm": b.get("wavelength_nm"),
                    "from_pos": [rnd(x) for x in pa],
                    "to_pos": [rnd(x) for x in pt],
                    "dir": [rnd(x) for x in dd],
                    "length": round(blen, 4),
                }
                beam_entry.update(opt_meta)
                beams_out.append(beam_entry)

        nodes_out = []
        for nid in self.order:
            if nid not in pos:
                nodes_out.append({"id": nid, "component": self.cid(nid),
                                  "placed": False})
                continue
            cid = self.cid(nid)
            R = rot[nid]
            ports_out = {}
            for port in cg.ports(cid):
                dv = dyn.get((nid, port))
                if dv is None:
                    dv = R @ cg.port_dir_local(cid, port, self.hand(nid))
                ports_out[port] = {
                    "pos": [rnd(x) for x in
                            pos[nid] + R @ cg.port_pos_local(cid, port)],
                    "dir": [rnd(x) for x in dv],
                    "kind": cg.port_kind(cid, port),
                }
            lo, hi = cg.aabb_world(cid, pos[nid], R)
            nodes_out.append({
                "id": nid, "component": cid, "placed": True,
                "role": self.nodes[nid].get("role", ""),
                "handedness": self.hand(nid),
                "position": [rnd(x) for x in pos[nid]],
                "rotation_deg": euler_deg(R),
                "rotation_matrix": [[round(float(x), 8) for x in row] for row in R],
                "aabb": [[rnd(x, 4) for x in lo], [rnd(x, 4) for x in hi]],
                "ports": ports_out,
            })

        feasible = bool(nodes_out) and all(n.get("placed") for n in nodes_out) \
            and not self.conflicts
        return {
            "template": self.tpl.get("id"),
            "units": "mm",
            "tolerances": {"angle_deg": TOL_ANGLE_DEG, "min_gap_mm": MIN_GAP,
                           "min_leg_mm": MIN_LEG},
            "solver": {"method": "dfs-plan + coordinate-descent relaxation",
                       "objectives": self.builds, "score": None if score is None
                       else round(float(score), 6)},
            "feasible": feasible,
            "conflicts": self.conflicts,
            "nodes": nodes_out,
            "beams": beams_out,
        }


# ---------------------------------------------------------------- CLI
def load_templates(path=TPL_PATH):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def solve_one(tpl, verbose=False):
    return Solver(tpl, verbose=verbose).solve()


def dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="solve topology -> 3D layout")
    ap.add_argument("--template", help="template id")
    ap.add_argument("--all", action="store_true", help="solve every template")
    ap.add_argument("--topology", default=TPL_PATH, help="topology json path (single template or {templates:[...]})")
    ap.add_argument("--out", "--output-dir", dest="out", default="out/", help="output dir or .json file")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)

    topo_path = os.path.expandvars(os.path.expanduser(args.topology))
    doc = load_templates(topo_path)
    if isinstance(doc, dict) and "templates" in doc:
        tpls = doc["templates"]
    elif isinstance(doc, dict) and "nodes" in doc:
        tpls = [doc]
    elif isinstance(doc, list):
        tpls = doc
    else:
        print(f"ERROR unrecognized topology JSON format in '{topo_path}'")
        return 2

    if args.template:
        tpls = [t for t in tpls if t["id"] == args.template]
        if not tpls:
            print(f"ERROR unknown template '{args.template}'")
            return 2
    elif not args.all and os.path.abspath(topo_path) == os.path.abspath(TPL_PATH):
        ap.print_help()
        return 1

    out_target = os.path.expandvars(os.path.expanduser(args.out))
    single_file = out_target.endswith(".json") and len(tpls) == 1
    if not single_file:
        os.makedirs(out_target, exist_ok=True)

    t0 = time.time()
    bad = 0
    for tpl in tpls:
        lay = solve_one(tpl, verbose=args.verbose)
        path = out_target if single_file else os.path.join(
            out_target, f"layout_{tpl['id']}.json")
        dump(lay, path)
        mark = "OK  " if lay["feasible"] else "FAIL"
        n_pl = sum(1 for n in lay["nodes"] if n.get("placed"))
        print(f"{mark} {tpl['id']:<40} nodes {n_pl}/{len(lay['nodes'])}  "
              f"beams {len(lay['beams'])}  score {lay['solver']['score']}  -> {path}")
        seen = set()
        for c in lay["conflicts"]:
            key = c["code"]
            if key in seen:
                continue
            seen.add(key)
            print(f"      {c['code']}: {c.get('detail', c)}")
        if not lay["feasible"]:
            bad += 1
    dt = time.time() - t0
    print(f"\n{len(tpls)} template(s) in {dt:.2f}s, {bad} infeasible")
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
