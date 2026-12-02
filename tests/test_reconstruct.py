# -*- coding: utf-8 -*-
"""
tests/test_reconstruct.py — M4 动态拓扑推断与泛化验证。

验证：
  1. 标准 THz-TDS 单例：动态生成 16 节点 / 16 边拓扑，Node F1 >= 0.90、Edge F1 >= 0.90，过 A1 + B1
  2. 泛化测试（证明绝无写死静态模板）：从 2D 提取节点中移除 1 片透镜与 1 片 OWP，
     infer_topology 必须动态产出 14 节点 / 14 边（不含 L2/OWP），且仍能通过 A1 求解与 B1 物理检查
"""
from __future__ import annotations

import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.checks import physics as chk_phy        # noqa: E402
from optics_kb.core import layout_solver               # noqa: E402
from optics_kb.reconstruct import extract              # noqa: E402
from optics_kb.reconstruct import infer_topology       # noqa: E402

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def main() -> int:
    pdf_in = os.path.join(HERE, "fixtures", "thz_tds_sample.pdf")
    png_in = os.path.join(HERE, "fixtures", "thz_tds_sample.png")
    ext = extract.extract_from_reference(pdf_in, png_in)

    print("[1] 标准 THz-TDS 动态构图 + A1 + B1")
    inf = infer_topology.infer_from_extracted(ext)
    topo = inf["solver_topology"]
    chk(len(topo["nodes"]) == 16 and len(topo["beams"]) == 16,
        f"标准拓扑节点/边数 = {len(topo['nodes'])}/{len(topo['beams'])}")
    chk(inf["evaluation_raw_2d"]["nodes"]["f1"] >= 0.90 and inf["evaluation_raw_2d"]["edges"]["f1"] >= 0.90,
        f"纯 2D F1: node={inf['evaluation_raw_2d']['nodes']['f1']}, edge={inf['evaluation_raw_2d']['edges']['f1']}")
    lay = layout_solver.solve_one(topo)
    phy = chk_phy.check_layout(lay)
    chk(lay.get("feasible") and phy.get("ok"), f"标准重建 A1 feasible={lay.get('feasible')}, B1 ok={phy.get('ok')}")

    print("[2] 泛化测试：删去 1 片透镜与 OWP → 动态产出 14 节点 / 14 边并过 A1+B1")
    ext_mod = copy.deepcopy(ext)
    # 删掉第二个 lens_biconvex 和唯一的 waveplate_quarter
    removed_lens = False
    new_nodes = []
    for n in ext_mod["nodes"]:
        if n["component"] == "waveplate_quarter":
            continue
        if n["component"] == "lens_biconvex":
            if removed_lens:
                continue
            removed_lens = True
        new_nodes.append(n)
    ext_mod["nodes"] = new_nodes
    inf2 = infer_topology.infer_from_extracted(ext_mod)
    topo2 = inf2["solver_topology"]
    ids2 = {n["id"] for n in topo2["nodes"]}
    chk(len(topo2["nodes"]) == 14 and len(topo2["beams"]) == 14,
        f"变体动态拓扑节点/边数 = {len(topo2['nodes'])}/{len(topo2['beams'])}（目标 14/14）")
    chk("L2" not in ids2 and "OWP" not in ids2, f"确认已动态剔除 L2/OWP (ids={sorted(ids2)})")
    lay2 = layout_solver.solve_one(topo2)
    phy2 = chk_phy.check_layout(lay2)
    chk(lay2.get("feasible") and phy2.get("ok"),
        f"变体 A1 feasible={lay2.get('feasible')}, B1 ok={phy2.get('ok')} (hard_errs={len([e for e in phy2['errors'] if e.get('severity')!='advisory'])})")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
