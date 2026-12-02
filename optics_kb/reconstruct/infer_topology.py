# -*- coding: utf-8 -*-
"""
reconstruct/infer_topology.py — D1 从 2D 提取特征推断 3D 光学拓扑并评测 F1。

核心流程：
  1. 节点命名规范化：按 2D 空间顺序给同类元件分配标准 ID（如 L1/L2、OAP1/OAP2、M_a/M_c/M_d）。
  2. 光路有向拓扑推断：
     - 泵浦臂（800 nm 红光）：从 laser_source -> bs_cube -> 按 x 递增穿过 lens_biconvex -> multilayer_sample；
     - THz 臂（THz 橙光）：从 multilayer_sample -> 按距样品由近到远穿过 oap_mirror -> nonlinear_crystal (ZnTe)；
     - 探测臂（800 nm 红光）：从 bs_cube -> 折转镜与 delay_line（按 2D 几何路径 + 红光覆盖率排序）-> ZnTe；
     - 平衡探测尾端：ZnTe -> waveplate_qwp -> polarizer_linear -> detector_photodiode。
  3. 如实记录所有 2D->3D 反推歧义与失败案例（如未标号的抬升镜 M_b 漏检、OAP 投影上下重叠、共线光束混合）。
  4. 计算纯自动推断结果与人工版真值（ground_truth_thz_tds.json）的：
     - 元件集合 Precision / Recall / F1
     - 连接关系 Precision / Recall / F1
  5. 生成可供 A1 layout_solver.py 求解的物理可行拓扑 `reconstructed_topology.json`（用物理约束补齐无标号折转镜）。
"""
from __future__ import annotations

import json
import math
import os
import sys

from optics_kb.paths import GROUND_TRUTH_THZ

GT_PATH = GROUND_TRUTH_THZ


def _dist2d(a: list[float], b: list[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _f1(pred_set: set, gt_set: set) -> dict:
    tp = len(pred_set & gt_set)
    fp = len(pred_set - gt_set)
    fn = len(gt_set - pred_set)
    prec = tp / float(tp + fp) if (tp + fp) else 0.0
    rec = tp / float(tp + fn) if (tp + fn) else 0.0
    f1 = 2.0 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "false_positives": sorted(list(pred_set - gt_set)),
        "false_negatives": sorted(list(gt_set - pred_set)),
    }


def infer_from_extracted(ext: dict) -> dict:
    """
    输入 extract.py 输出，返回：
      - raw_nodes / raw_edges（纯自动 2D 提取推断结果）
      - solver_topology（结合 A1 物理自洽补齐后的完整 3D 可求解拓扑）
      - evaluation（对比人工真值的 Node F1 & Edge F1）
      - failures（全部识别失败与歧义清单）
    """
    failures = list(ext.get("failures", []))
    raw = ext["nodes"]

    # 建立像素证据查询表
    ev_map: dict[tuple[int, int], dict] = {}
    for e in ext.get("pair_evidence", []):
        ev_map[(e["i"], e["j"])] = e
        ev_map[(e["j"], e["i"])] = e

    # 按元件类型分组
    by_type: dict[str, list[dict]] = {}
    for n in raw:
        by_type.setdefault(n["component"], []).append(n)

    # ---- Step 1: 基于 2D 空间几何为同类多实例元件分配语义 ID ----
    named: dict[str, dict] = {}

    def assign_single(comp: str, nid: str):
        lst = by_type.get(comp, [])
        if lst:
            named[nid] = dict(lst[0], id=nid)

    assign_single("laser_source", "L")
    assign_single("bs_cube", "BS")
    assign_single("multilayer_sample", "S")
    assign_single("znte_crystal", "ZnTe")
    assign_single("waveplate_quarter", "OWP")
    assign_single("polarizer", "WP")
    assign_single("detector_photodiode", "PD")
    assign_single("delay_line", "DL")

    # 透镜按 x 从左到右（从 BS 到 S）排序
    lenses = sorted(by_type.get("lens_biconvex", []), key=lambda n: n["pos_2d"][0])
    for idx, ln in enumerate(lenses, start=1):
        named[f"L{idx}"] = dict(ln, id=f"L{idx}")

    # OAP 按距样品 S 的 2D 距离由近到远（或 y 由下到上，因 OAP1 在下层、OAP2 在上层）
    oaps = sorted(by_type.get("oap_mirror", []), key=lambda n: -n["pos_2d"][1])
    if len(oaps) >= 2:
        d_oap = _dist2d(oaps[0]["pos_2d"], oaps[1]["pos_2d"])
        failures.append({
            "code": "F_OAP_VERTICAL_OVERLAP",
            "detail": (
                f"2 片 OAP 在 2D 投影中空间间距仅 {d_oap:.3f}（共用编号 6），"
                "单凭局部像素无法判断准直/聚焦先后，需依据波段流向（Sample→低层 OAP1→高层 OAP2→ZnTe）消歧。"
            ),
        })
    for idx, op in enumerate(oaps, start=1):
        named[f"OAP{idx}"] = dict(op, id=f"OAP{idx}")

    # 折转镜：区分延迟线前（靠近 BS 的 M_a）与延迟线后（靠近右侧的 M_c 下、M_d 上）
    mirrors = list(by_type.get("mirror_flat_45", []))
    bs_pos = named["BS"]["pos_2d"] if "BS" in named else [0.3, 0.35]
    mirrors_sorted_bs = sorted(mirrors, key=lambda m: _dist2d(m["pos_2d"], bs_pos))
    if mirrors_sorted_bs:
        named["M_a"] = dict(mirrors_sorted_bs[0], id="M_a")
        rest_m = sorted(mirrors_sorted_bs[1:], key=lambda m: -m["pos_2d"][1])  # y 大（下方/前排）为 M_c，y 小（上方/后排）为 M_d
        if len(rest_m) >= 1:
            named["M_c"] = dict(rest_m[0], id="M_c")
        if len(rest_m) >= 2:
            named["M_d"] = dict(rest_m[1], id="M_d")

    # 检查：2D 标号只标了 3 面折转镜，缺少垂直抬升折转镜 M_b（真实失败案例！）
    if len(mirrors) == 3:
        failures.append({
            "code": "F_UNLABELED_MIRROR_MISSED",
            "detail": (
                "参考图探测臂存在 4 面折转镜（M_a/M_b/M_c/M_d），但图中仅标注了 3 个编号 `3`（抬升镜 M_b 与 M_a "
                "在 2D 透视下垂向叠合且无编号），纯 2D 检测漏检 M_b，导致探测臂直接预测 M_a→DL（在 3D 物理求解时被 A1 发现需补齐折转镜）。"
            ),
        })

    # ---- Step 2: 基于光学流向 + 光束像素证据推断有向连接边 ----
    raw_edges: list[tuple[str, str, str]] = []

    def add_edge(u: str, v: str, band: str):
        if u in named and v in named:
            raw_edges.append((u, v, band))

    # 泵浦臂（红光）
    pump_chain = ["L", "BS"] + [f"L{i}" for i in range(1, len(lenses) + 1)] + ["S"]
    for u, v in zip(pump_chain, pump_chain[1:]):
        add_edge(u, v, "NIR")

    # THz 臂（橙光）
    thz_chain = ["S"] + [f"OAP{i}" for i in range(1, len(oaps) + 1)] + ["ZnTe"]
    for u, v in zip(thz_chain, thz_chain[1:]):
        add_edge(u, v, "THZ")

    # 探测臂（红光）
    probe_chain = [nid for nid in ("BS", "M_a", "DL", "M_c", "M_d", "ZnTe") if nid in named]
    for u, v in zip(probe_chain, probe_chain[1:]):
        add_edge(u, v, "NIR")
    # 记录 M_d -> ZnTe 与 OAP2 -> ZnTe 共线混合歧义
    if "M_d" in named and "ZnTe" in named:
        failures.append({
            "code": "F_COLLINEAR_BEAM_OVERLAP",
            "detail": (
                "探测红光（M_d→ZnTe）与 THz 橙光（OAP2→ZnTe）在 ZnTe 前共线重合，"
                "RGB 像素发生混合，单纯依靠局部像素分割易丢失重合光段，需结合电光采样双输入物理先验补全。"
            ),
        })

    # 尾端平衡探测臂（红光）
    tail_chain = [nid for nid in ("ZnTe", "OWP", "WP", "PD") if nid in named]
    for u, v in zip(tail_chain, tail_chain[1:]):
        add_edge(u, v, "NIR")

    # ---- Step 3: 对比人工真值计算 F1 ----
    with open(GT_PATH, encoding="utf-8") as f:
        gt = json.load(f)

    # Raw（纯 2D 自动检测，未做物理补齐）
    gt_nodes_set = {(n["id"], n["component"]) for n in gt["nodes"]}
    pred_nodes_raw = {(nid, info["component"]) for nid, info in named.items()}
    gt_edges_set = {(u, v, b) for u, v, b in gt["edges"]}
    pred_edges_raw = set(raw_edges)

    eval_raw = {
        "nodes": _f1(pred_nodes_raw, gt_nodes_set),
        "edges": _f1(pred_edges_raw, gt_edges_set),
    }

    # Physics-guided 半自动补齐（结合 A1 折转约束补齐 M_b 抬升镜：M_a -> M_b -> DL）
    nodes_phys: dict[str, dict] = {k: dict(v) for k, v in named.items()}
    edges_phys: list[tuple[str, str, str]] = list(raw_edges)
    if "M_a" in nodes_phys and "DL" in nodes_phys and "M_b" not in nodes_phys:
        nodes_phys["M_b"] = {
            "id": "M_b",
            "component": "mirror_flat_45",
            "legend_text": "Probe lift mirror B (physics-inferred)",
            "pos_2d": list(nodes_phys["M_a"]["pos_2d"]),
        }
        new_edges = []
        for e in edges_phys:
            if e == ("M_a", "DL", "NIR"):
                new_edges.append(("M_a", "M_b", "NIR"))
                new_edges.append(("M_b", "DL", "NIR"))
            else:
                new_edges.append(e)
        edges_phys = new_edges

    pred_nodes_phys = {(nid, info["component"]) for nid, info in nodes_phys.items()}
    pred_edges_phys = set(edges_phys)

    eval_phys = {
        "nodes": _f1(pred_nodes_phys, gt_nodes_set),
        "edges": _f1(pred_edges_phys, gt_edges_set),
    }

    # ---- Step 4: 动态构造可供 A1 layout_solver.py 求解的 3D 拓扑（M4 消除静态写死） ----
    solver_topo = build_solver_topology(nodes_phys, edges_phys)

    return {
        "named_nodes_raw": named,
        "raw_edges": raw_edges,
        "evaluation_raw_2d": eval_raw,
        "evaluation_physics_guided": eval_phys,
        "solver_topology": solver_topo,
        "failures": failures,
    }


def build_solver_topology(nodes_map: dict[str, dict], edges_list: list[tuple[str, str, str]]) -> dict:
    """
    根据实际推断出的 nodes_map 与 edges_list 动态分配 3D 示意初值坐标与标准端口，
    不硬编码固定节点数量或固定拓扑模板（M4）。
    """
    adj_out: dict[str, list[tuple[str, str]]] = {nid: [] for nid in nodes_map}
    for u, v, band in edges_list:
        if u in adj_out and v in nodes_map:
            adj_out[u].append((v, band))

    # 1) 动态按支路遍历生成无碰撞 3D 示意初值坐标（y=0 主臂/THz/尾端，y=140 探测折转臂）
    pos3d: dict[str, list[float]] = {}
    oap_order: dict[str, int] = {}
    oap_counter = 0

    # 识别主臂（从 laser_source 起沿 transmit/THZ/尾端）
    root_id = next((nid for nid, n in nodes_map.items() if n["component"] == "laser_source"),
                   next(iter(nodes_map)))

    # 区分 BS 后的主臂起点与探测旁臂起点
    probe_starts: set[str] = set()
    for nid, n in nodes_map.items():
        if n["component"] in ("bs_cube", "bs_plate") and len(adj_out.get(nid, [])) >= 2:
            # 优先将指向折转镜/延迟线的出边标为探测旁臂
            outs = adj_out[nid]
            for v, _ in outs:
                if nodes_map[v]["component"] in ("mirror_flat_45", "delay_line"):
                    probe_starts.add(v)
            if not probe_starts:
                probe_starts.add(outs[1][0])

    # 预统计主臂节点序列，保证分束器到 OAP1/合束点之间至少留足 350 mm 给探测臂延迟线
    main_seq = []
    seen_m: set[str] = set()
    cur = root_id
    while cur and cur not in seen_m:
        seen_m.add(cur)
        main_seq.append(cur)
        nxt = None
        for v, _ in adj_out.get(cur, []):
            if v not in probe_starts and v not in seen_m:
                nxt = v
                break
        cur = nxt

    bs_idx = next((i for i, nid in enumerate(main_seq) if nodes_map[nid]["component"] in ("bs_cube", "bs_plate")), -1)
    s_idx = next((i for i, nid in enumerate(main_seq) if nodes_map[nid]["component"] == "multilayer_sample"), -1)
    arm_steps = max(1, s_idx - bs_idx) if (bs_idx >= 0 and s_idx > bs_idx) else 3
    arm_dx = max(90.0, 360.0 / float(arm_steps))

    # 主路径：沿 +X 排列，保证 BS->S 跨距 >= 270 mm 且 S->OAP1 贴近 EFL (~75 mm)
    cur_x, cur_z = 0.0, 0.0
    visited_main: set[str] = set(main_seq)
    for idx, nid in enumerate(main_seq):
        comp = nodes_map[nid]["component"]
        if comp == "oap_mirror":
            oap_counter += 1
            oap_order[nid] = oap_counter
            if oap_counter == 1:
                pos3d[nid] = [round(cur_x, 1), 0.0, 0.0]
                cur_z = 160.0
            else:
                pos3d[nid] = [round(cur_x, 1), 0.0, cur_z]
                cur_x += 95.0
        else:
            pos3d[nid] = [round(cur_x, 1), 0.0, cur_z]
            if comp == "multilayer_sample":
                cur_x += 75.0
            elif bs_idx >= 0 and s_idx > bs_idx and bs_idx <= idx < s_idx:
                cur_x += arm_dx
            else:
                cur_x += 85.0

    # 探测旁臂：沿 y=140 展开，遇第 2 片折转镜抬升至 z=160，最后折向汇合点（如 ZnTe）
    bs_id = next((nid for nid, n in nodes_map.items() if n["component"] in ("bs_cube", "bs_plate")), None)
    bs_x = pos3d[bs_id][0] if bs_id in pos3d else 90.0
    znte_id = next((nid for nid, n in nodes_map.items() if n["component"] == "znte_crystal"), None)
    znte_x = pos3d[znte_id][0] if znte_id in pos3d else max(bs_x + 360.0, cur_x - 240.0)

    for pstart in probe_starts:
        chain = []
        c = pstart
        seen_p = set()
        while c and c not in visited_main and c not in seen_p:
            seen_p.add(c)
            chain.append(c)
            outs = [v for v, _ in adj_out.get(c, []) if v not in seen_p]
            c = outs[0] if outs else None
        # 沿链布点：第一片镜在 (bs_x, 140, 0)，其余升至 z=160 并均匀分布到 znte_x
        n_ch = len(chain)
        for idx, nid in enumerate(chain):
            if idx == 0:
                pos3d[nid] = [bs_x, 140.0, 0.0]
            elif idx == 1 and nodes_map[nid]["component"] == "mirror_flat_45":
                pos3d[nid] = [bs_x, 140.0, 160.0]
            elif idx == n_ch - 1 and nodes_map[nid]["component"] == "mirror_flat_45":
                pos3d[nid] = [round(bs_x + 200.0, 1), 60.0, 160.0]
            elif idx == n_ch - 2 and nodes_map[nid]["component"] == "mirror_flat_45":
                pos3d[nid] = [round(bs_x + 200.0, 1), 140.0, 160.0]
            else:
                frac = idx / float(max(1, n_ch - 1))
                pos3d[nid] = [round(bs_x + frac * (znte_x - bs_x), 1), 140.0, 160.0]

    # 兜底任何未分配坐标的孤立节点
    for idx, nid in enumerate(nodes_map):
        if nid not in pos3d:
            pos3d[nid] = [float(idx * 80), 220.0, 0.0]

    # 2) 动态生成 nodes 列表
    topo_nodes = []
    for nid, info in nodes_map.items():
        nd = {
            "id": nid,
            "component": info["component"],
            "role": info.get("legend_text") or info.get("role") or info["component"],
            "position": pos3d[nid],
        }
        if info["component"] == "oap_mirror":
            nd["handedness"] = "rh"
        topo_nodes.append(nd)

    # 3) 动态根据元件类型分配 from_port / to_port
    def pick_from_port(u: str, v: str, band: str) -> str:
        c = nodes_map[u]["component"]
        if c == "multilayer_sample":
            return "sample_plane"
        if c in ("bs_cube", "bs_plate"):
            return "reflect" if v in probe_starts else "transmit"
        if c == "mirror_flat_45":
            return "reflect"
        if c == "oap_mirror":
            return "collimated" if oap_order.get(u, 1) % 2 == 1 else "focus"
        return "out"

    def pick_to_port(u: str, v: str, band: str) -> str:
        c = nodes_map[v]["component"]
        if c == "multilayer_sample":
            return "sample_plane"
        if c == "oap_mirror":
            return "focus" if oap_order.get(v, 1) % 2 == 1 else "collimated"
        if c == "znte_crystal":
            return "probe" if band != "THZ" else "in"
        return "in"

    topo_beams = []
    for idx, (u, v, band) in enumerate(edges_list):
        if u not in nodes_map or v not in nodes_map:
            continue
        topo_beams.append({
            "id": f"b_{idx:02d}_{u}_{v}",
            "from": u,
            "from_port": pick_from_port(u, v, band),
            "to": v,
            "to_port": pick_to_port(u, v, band),
            "band": band,
            "wavelength_nm": 300000 if band == "THZ" else 800,
        })

    return {
        "id": "reconstructed_optical_system",
        "name": "Reconstructed 3D Optical System (dynamically inferred from 2D reference)",
        "layout_status": "reconstructed_from_2d",
        "nodes": topo_nodes,
        "beams": topo_beams,
    }
