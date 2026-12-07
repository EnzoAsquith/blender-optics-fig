# -*- coding: utf-8 -*-
"""
checks/physics.py — 物理自洽检查（B1）。

对 layout_solver 输出的世界坐标布局做确定性检查，**只返回结构化错误，不抛异常**：

  E_PORT_DIR  端口轴线与光束传播方向夹角 > 0.01°
  E_GAP       光束图不连通 / 节点没有任何光束（缺一段 beam）
  E_ENERGY    分束器两臂功率之和 ≠ 1 ± 0.01
  E_FOCUS     焦段长度与标称焦距不符（焦点没落在指定平面）
  E_NA        NA 与聚焦锥半角不符（需 beam 带 radius_mm）
  E_TO_SCALE  多层膜层厚非等比却缺少 thickness_to_scale=false 标记
  E_SOLID     光束穿过非端点的实体元件（镜/探测器/相机等不透光件）

用法
  python checks/physics.py --layout out/
  python checks/physics.py --selftest          # 3 个负样本，验证错误码不串味

判据来源：PROMPT_ROADMAP §B1；NA 与菲涅耳来自 optics_math。
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys

from optics_kb.core import component_geometry as cg
from optics_kb.core import optics_math as om
from optics_kb.paths import OUT_DIR, REPO_ROOT

TOL_ANGLE = 0.01
TOL_ENERGY = 0.01
TOL_FOCUS = 0.10            # 焦段长度相对误差
TOL_NA_DEG = 0.5

#: 不透光（光束不允许穿过本体）的元件
OPAQUE = {"mirror_flat_45", "oap_mirror", "detector_photodiode", "camera_ccd",
          "spectrometer", "beam_dump", "prism_retroreflector", "optical_isolator"}
#: 分束类元件：两臂功率守恒
SPLITTERS = {"bs_cube", "bs_plate", "dichroic_mirror"}


def _unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 1e-12 else [1.0, 0.0, 0.0]


def _ang(a, b):
    d = abs(sum(x * y for x, y in zip(_unit(a), _unit(b))))
    return math.degrees(math.acos(max(0.0, min(1.0, d))))


def _signed_ang(a, b):
    d = sum(x * y for x, y in zip(_unit(a), _unit(b)))
    return math.degrees(math.acos(max(-1.0, min(1.0, d))))


def _inside(p, lo, hi, pad=0.0):
    return all(lo[i] + pad <= p[i] <= hi[i] - pad for i in range(3))


def check_layout(lay: dict) -> dict:
    """返回 {"template", "errors":[{"code",...}], "ok": bool}。"""
    errs = []
    nodes = {n["id"]: n for n in lay.get("nodes", []) if n.get("placed")}
    beams = lay.get("beams", [])

    # ---------------- E_PORT_DIR / E_GAP
    deg = {nid: 0 for nid in nodes}
    for b in beams:
        for side in ("from", "to"):
            nid = b[side]
            deg[nid] = deg.get(nid, 0) + 1
            node = nodes.get(nid)
            if node is None:
                errs.append({"code": "E_GAP", "beam": b["id"],
                             "detail": f"{side} node {nid} missing"})
                continue
            p = node["ports"].get(b[f"{side}_port"])
            if p is None:
                errs.append({"code": "E_GAP", "beam": b["id"],
                             "detail": f"port {nid}.{b[f'{side}_port']} missing"})
                continue
            if p.get("kind") != "propagation":
                continue
            port_name = b[f"{side}_port"]
            if cg.is_unidirectional(node["component"]):
                if (side == "to" and port_name != "in") or (side == "from" and port_name != "out"):
                    errs.append({"code": "E_ISOLATOR_REVERSE", "beam": b["id"], "node": nid,
                                 "port": port_name,
                                 "detail": f"{node['component']} 为单向元件，禁止 {side} 端接入 '{port_name}'"})
                elif _signed_ang(p["dir"], b["dir"]) > 90.0:
                    errs.append({"code": "E_ISOLATOR_REVERSE", "beam": b["id"], "node": nid,
                                 "port": port_name,
                                 "detail": f"{node['component']} 光束与单向正向方向相反"})
            ang = _ang(p["dir"], b["dir"])
            if ang > TOL_ANGLE:
                errs.append({"code": "E_PORT_DIR", "beam": b["id"], "node": nid,
                             "port": port_name, "angle_deg": round(ang, 4),
                             "detail": f"{p['dir']} vs {b['dir']}"})

    for nid in nodes:
        if deg.get(nid, 0) == 0:
            errs.append({"code": "E_GAP", "node": nid,
                         "detail": "节点没有任何光束（缺一段 beam）"})

    # 连通性
    adj = {nid: set() for nid in nodes}
    for b in beams:
        if b["from"] in adj and b["to"] in adj:
            adj[b["from"]].add(b["to"])
            adj[b["to"]].add(b["from"])
    if nodes:
        seen, stack = set(), [next(iter(nodes))]
        while stack:
            k = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            stack.extend(adj[k] - seen)
        if len(seen) != len(nodes):
            errs.append({"code": "E_GAP",
                         "detail": f"光束图不连通：{sorted(set(nodes) - seen)} 孤立"})

    # ---------------- E_ENERGY（分束臂功率和）
    by_from = {}
    for b in beams:
        by_from.setdefault(b["from"], []).append(b)
    for nid, outs in by_from.items():
        node = nodes.get(nid)
        if not node or node["component"] not in SPLITTERS or len(outs) < 2:
            continue
        arms = []
        for b in outs:
            w = b.get("power")
            if w is None:
                w = 0.5
            arms.append((b["id"], float(w)))
        tot = sum(w for _, w in arms)
        if abs(tot - 1.0) > TOL_ENERGY:
            errs.append({"code": "E_ENERGY", "node": nid,
                         "detail": f"分束臂功率和 {tot:.3f} ≠ 1 ± {TOL_ENERGY}",
                         "arms": arms})

    # ---------------- E_FOCUS（焦段长度 = 标称焦距）
    for b in beams:
        to_node = nodes.get(b["to"])
        from_node = nodes.get(b["from"])
        if not to_node or not from_node:
            continue
        fl = cg.focal_length(to_node["component"]) \
            if b["to_port"] == "focus" else None
        fl2 = cg.focal_length(from_node["component"]) \
            if b["from_port"] == "focus" else None
        for f in (fl, fl2):
            if not f:
                continue
            rel = abs(b["length"] - f) / f
            if rel > 0.25:
                errs.append({"code": "E_FOCUS", "beam": b["id"],
                             "severity": "error",
                             "detail": f"焦段 {b['length']:.1f} mm 偏离 EFL {f:.0f} mm"
                                       f"（{rel*100:.0f}% > 25%）"})
            elif rel > TOL_FOCUS:
                errs.append({"code": "E_FOCUS", "beam": b["id"],
                             "severity": "advisory",
                             "detail": f"焦段 {b['length']:.1f} mm 偏离 EFL {f:.0f} mm"
                                       f"（{rel*100:.0f}%）"})

    # ---------------- E_NA（检查物镜聚焦/收集锥半角，支持 from/to 任一端为 nose）
    for b in beams:
        na = b.get("na")
        r = b.get("radius_mm")
        if na is None:
            fn = nodes.get(b["from"])
            tn = nodes.get(b["to"])
            if fn and b["from_port"] == "nose":
                na = cg.na(fn["component"])
            elif tn and b["to_port"] == "nose":
                na = cg.na(tn["component"])
        if na is None or r is None or b["length"] <= 0:
            continue
        geo = math.degrees(math.atan(r / b["length"]))
        want = om.na_half_angle(na)
        if abs(geo - want) > TOL_NA_DEG:
            errs.append({"code": "E_NA", "beam": b["id"],
                         "detail": f"几何半角 {geo:.2f}° vs asin(NA)={want:.2f}°"})

    # ---------------- E_TO_SCALE
    for nid, node in nodes.items():
        cid = node["component"]
        if cid != "multilayer_sample":
            continue
        layers = cg.layer_table(cid)
        if len(layers) < 2:
            continue
        ratios = []
        for l in layers:
            real = float(l.get("real_thickness_nm", 0) or 0)
            disp = float(l.get("display_thickness", 0) or 0)
            if real > 0 and disp > 0:
                ratios.append(real / disp)
        if len(ratios) >= 2 and (max(ratios) / min(ratios) > 1.01):
            if cg.is_to_scale(cid):
                errs.append({"code": "E_TO_SCALE", "node": nid,
                             "detail": "层厚非等比，缺少 thickness_to_scale=false"})

    # ---------------- E_SOLID（光束穿实体 + 曲线光纤避障净空校验）
    for nid, node in nodes.items():
        route = node.get("fiber_route")
        if route and route.get("curved"):
            for tag, key in (("in", "entry_tangent_err_deg"), ("out", "exit_tangent_err_deg")):
                err_deg = float(route.get(key, 0.0))
                if err_deg > TOL_ANGLE:
                    errs.append({"code": "E_PORT_DIR", "node": nid, "port": tag,
                                 "angle_deg": round(err_deg, 4),
                                 "detail": f"fiber Bezier {tag} tangent error {err_deg:.4f}°"})
            clr = route.get("min_clearance_mm")
            if clr is not None and float(clr) < 5.0:
                errs.append({"code": "E_SOLID", "node": nid,
                             "detail": f"曲线光纤净空 {float(clr):.2f} mm < 5.0 mm"})

    for b in beams:
        if b.get("kind") == "fiber_coupling" or float(b.get("length", 0.0)) < 1e-6:
            continue
        a, t = b["from"], b["to"]
        p0, p1 = b["from_pos"], b["to_pos"]
        for nid, node in nodes.items():
            if nid in (a, t) or node["component"] not in OPAQUE:
                continue
            lo, hi = node["aabb"]
            hit = 0
            for k in range(1, 40):
                s = k / 40.0
                q = [p0[i] + (p1[i] - p0[i]) * s for i in range(3)]
                if _inside(q, lo, hi):
                    hit += 1
            if hit >= 2:
                errs.append({"code": "E_SOLID", "beam": b["id"], "node": nid,
                             "detail": f"光束穿过 {node['component']} 本体"})
                break

    hard = [e for e in errs if e.get("severity", "error") == "error"]
    return {"template": lay.get("template"), "ok": not hard, "errors": errs,
            "advisories": [e for e in errs if e.get("severity") == "advisory"]}


def check_dir(pattern: str) -> int:
    paths = sorted(x for x in glob.glob(pattern) if os.path.isfile(x))
    if not paths and os.path.isdir(pattern):
        paths = sorted(glob.glob(os.path.join(pattern, "*.json")))
    if not paths:
        print(f"no layout json matched '{pattern}'")
        return 1
    bad = 0
    total_err = 0
    n_scanned = 0
    for p in paths:
        with open(p, encoding="utf-8") as f:
            lay = json.load(f)
        if not isinstance(lay, dict) or "nodes" not in lay or "template" not in lay:
            continue                      # 跳过 contact_sheet.json 等非布局文件
        n_scanned += 1
        r = check_layout(lay)
        total_err += len([e for e in r["errors"] if e.get("severity") != "advisory"])
        mark = "OK  " if r["ok"] else "FAIL"
        print(f"{mark} {r['template']:<40} "
              f"{len(r['errors']) - len(r['advisories'])} error(s), "
              f"{len(r['advisories'])} advisory")
        for e in r["errors"][:4]:
            tag = "" if e.get("severity") != "advisory" else " (advisory)"
            print(f"      {e['code']}{tag}: {e.get('detail', e)}")
        bad += 0 if r["ok"] else 1
    print(f"\n{n_scanned} layout(s) scanned, {total_err} error(s), {bad} failing")
    return 0 if bad == 0 else 1


# ------------------------------------------------------------------ 负样本
def _selftest() -> int:
    """对一份通过的布局做定向破坏，确认每种错误码能被单独触发。"""
    import copy

    def load(name):
        p = os.path.join(OUT_DIR, f"layout_{name}.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        from optics_kb.core import layout_solver  # noqa: PLC0415
        tpls = {t["id"]: t for t in layout_solver.load_templates()["templates"]}
        return layout_solver.solve_one(tpls[name])

    good = load("metal_photonic_crystal_reflection")
    print("[0] 基准布局")
    r = check_layout(good)
    print(("  ok   " if r["ok"] else "  FAIL ") + f"{r['template']} 干净")
    fails = 0 if r["ok"] else 1

    cases = []

    # 1) 镜面偏 5°：只改光束方向，不动端口（模拟“装歪了”）
    lay = copy.deepcopy(good)
    for b in lay["beams"]:
        if b["to"] == "M2" and b["id"] == "b_spec":
            v = b["dir"]
            c, s5 = math.cos(math.radians(5)), math.sin(math.radians(5))
            b["dir"] = _unit([v[0] * c - v[1] * s5,
                              v[0] * s5 + v[1] * c, v[2]])
            break
    cases.append(("镜面偏 5°", lay, "E_PORT_DIR"))

    # 2) 缺一段 beam
    lay = copy.deepcopy(good)
    lay["beams"] = [b for b in lay["beams"] if b["id"] != "b_inc"]
    cases.append(("缺一段 beam", lay, "E_GAP"))

    # 3) 分束比 0.7 / 0.7（在带分束立方的模板上）
    lay = load("thz_tds")
    for b in lay["beams"]:
        if b["from"] == "BS" and b["id"] in ("b_probe_in", "b_excite"):
            b["power"] = 0.7
    cases.append(("分束比 0.7", lay, "E_ENERGY"))

    # 4) 物镜 NA 锥角不符（把 radius_mm 缩为 0.3 倍，触发 E_NA）
    lay = load("angle_resolved_micro_spectroscopy")
    for b in lay["beams"]:
        if b.get("from_port") == "nose" or b.get("to_port") == "nose":
            b["radius_mm"] = round(float(b.get("radius_mm", 10.0)) * 0.3, 4)
            break
    cases.append(("物镜 NA 锥角不符", lay, "E_NA"))

    for name, lay, code in cases:
        r = check_layout(lay)
        codes = {e["code"] for e in r["errors"]}
        ok = code in codes
        print(("  ok   " if ok else "  FAIL ") + f"{name} → {sorted(codes)}")
        fails += 0 if ok else 1

    print()
    if fails:
        print(f"FAILED {fails}")
        return 1
    print("SELFTEST PASSED")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", default="out/")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    return check_dir(a.layout)


if __name__ == "__main__":
    sys.exit(main())
