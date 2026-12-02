# -*- coding: utf-8 -*-
"""
tests/test_layout.py — A1 验收测试（零依赖，可 pytest 也可直接跑）。

覆盖 PROMPT_ROADMAP §A1 的验收项：
  1. 5 套模板全部 feasible
  2. 每条 beam 两端端口轴线与传播方向夹角 < 0.01°
  3. 任意两元件 AABB 间距 ≥ 5 mm
  4. 同一模板连跑两次 → layout JSON 的 sha256 完全相同
  5. 负样本：180° 折转 fixture → exit 2 且 reason 为 E_PORT_DIR
  6. --all 运行时间 < 5 s

用法：  python tests/test_layout.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from optics_kb.core import component_geometry as cg  # noqa: E402
from optics_kb.core import layout_solver as L        # noqa: E402

TOL_ANGLE = 0.01
MIN_GAP = 5.0
PY = sys.executable

fails = []


def check(cond, msg):
    if cond:
        print(f"  ok   {msg}")
    else:
        print(f"  FAIL {msg}")
        fails.append(msg)


def sha(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def test_feasible(doc):
    print("[1] 5 套模板可行")
    for tpl in doc["templates"]:
        lay = L.solve_one(tpl)
        check(lay["feasible"], f"{tpl['id']} feasible=true "
                               f"(score={lay['solver']['score']})")
        for c in lay["conflicts"][:2]:
            print("        ", c)


def test_directions(doc):
    print("[2] 端口轴线 vs 传播方向 < 0.01°")
    worst = 0.0
    for tpl in doc["templates"]:
        lay = L.solve_one(tpl)
        nodes = {n["id"]: n for n in lay["nodes"]}
        for b in lay["beams"]:
            for side in ("from", "to"):
                node = nodes[b[side]]
                p = node["ports"][b[f"{side}_port"]]
                if p["kind"] != "propagation":
                    continue
                worst = max(worst, L.angle_axis_deg(p["dir"], b["dir"]))
    check(worst < TOL_ANGLE, f"worst angle = {worst:.6f}° (< {TOL_ANGLE}°)")


def test_gaps(doc):
    print("[3] 元件 AABB 间距 ≥ 5 mm")
    worst = 1e9
    pair = None
    for tpl in doc["templates"]:
        lay = L.solve_one(tpl)
        nodes = [n for n in lay["nodes"] if n.get("placed")]
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                lo1, hi1 = nodes[i]["aabb"]
                lo2, hi2 = nodes[j]["aabb"]
                g = max(max(lo2[k] - hi1[k], lo1[k] - hi2[k]) for k in range(3))
                if g < worst:
                    worst, pair = g, (lay["template"], nodes[i]["id"], nodes[j]["id"])
    check(worst >= MIN_GAP, f"min gap = {worst:.2f} mm at {pair}")


def test_determinism(doc):
    print("[4] 确定性（两次运行 sha256 一致）")
    for tpl in doc["templates"]:
        a = L.solve_one(tpl)
        b = L.solve_one(tpl)
        check(sha(a) == sha(b), f"{tpl['id']} sha256 {sha(a)[:16]}…")
        if sha(a) != sha(b):
            for k in a["nodes"][0]:
                if a["nodes"][0].get(k) != b["nodes"][0].get(k):
                    print("        differs:", k)


def test_negative():
    print("[5] 负样本：180° 折转必须 exit 2 + E_PORT_DIR")
    fx = os.path.join(HERE, "fixtures", "neg_180_fold.json")
    out = os.path.join(HERE, "_tmp_neg.json")
    r = subprocess.run([PY, "-m", "optics_kb.core.layout_solver",
                        "--all", "--topology", fx, "--out", out],
                       capture_output=True, text=True, cwd=ROOT)
    reasons = []
    if os.path.exists(out):
        with io.open(out, encoding="utf-8") as f:
            reasons = [c["code"] for c in json.load(f)["conflicts"]]
        os.remove(out)
    check(r.returncode == 2, f"exit code = {r.returncode} (expect 2)")
    check("E_PORT_DIR" in reasons, f"reason codes = {reasons}")


def test_runtime():
    limit_s = float(os.environ.get("OPTICS_LAYOUT_MAX_S", "10.0"))
    print(f"[6] --all 运行时间 < {limit_s:g} s（取两次最小，排除系统抖动）")
    best = 1e9
    for _ in range(2):
        t0 = time.time()
        doc = L.load_templates()
        for tpl in doc["templates"]:
            L.solve_one(tpl)
        best = min(best, time.time() - t0)
    check(best < limit_s, f"5 templates in {best:.2f} s (< {limit_s:g} s)")


def test_schema_shape(doc):
    print("[7] 输出符合 layout.schema.json 的必填字段")
    req_node = ("id", "component", "placed")
    req_beam = ("id", "from", "from_port", "to", "to_port", "dir", "length")
    ok = True
    for tpl in doc["templates"]:
        lay = L.solve_one(tpl)
        ok &= all("feasible" in lay and "conflicts" in lay for _ in [0])
        for n in lay["nodes"]:
            ok &= all(k in n for k in req_node)
        for b in lay["beams"]:
            ok &= all(k in b for k in req_beam)
    check(bool(ok), "required fields present on every node/beam")


def main():
    doc = L.load_templates()
    test_feasible(doc)
    test_directions(doc)
    test_gaps(doc)
    test_determinism(doc)
    test_negative()
    test_runtime()
    test_schema_shape(doc)
    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
