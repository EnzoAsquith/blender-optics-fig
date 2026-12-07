# -*- coding: utf-8 -*-
"""
Validate the knowledge base without external dependencies.

Checks
  1. JSON parses and required fields exist (mirrors the two *.schema.json).
  2. ids unique; every node.component / beam endpoint / port exists.
  3. band / wavelength sanity.
  4. Direction check: a beam must leave its `from` port along that port's
     `dir` and enter the `to` port along the same direction. Ports with
     kind != 'propagation' (sample_plane / fast_axis / ...) are skipped.
     Because template positions are illustrative (layout_status), mismatches
     are summarised per template instead of listed one by one.

Usage:  python validate.py [--strict] [--layout out/]
Exit 0 when no errors (and no warnings with --strict).

--layout
  Re-check the *solved* layouts produced by layout_solver.py at their world
  coordinates:
    * every node placed, has position/rotation/ports
    * each beam: angle between the beam direction and both port axes < 0.01 deg
      (port axes are lines: light may run either way, so we compare
      min(angle, 180-angle); ports with kind != 'propagation' are skipped)
    * any two component AABBs stay >= 5 mm apart
  Existing checks (incl. --strict) are untouched.
"""
import argparse
import glob
import io
import json
import math
import os
import sys

from optics_kb.core import materials as mats_db
from optics_kb.paths import COMPONENTS_SPEC, MATERIALS_SPEC, TOPOLOGY_TEMPLATES

C_PATH = COMPONENTS_SPEC
T_PATH = TOPOLOGY_TEMPLATES
BANDS = {"UV", "VIS", "NIR", "MIR", "THZ"}

TOL_ANGLE_DEG = 0.01      # 端口轴线与 beam 方向
MIN_GAP_MM = 5.0          # 元件 AABB 最小间距

errors, warnings = [], []


def load(path):
    with io.open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def port_info(comp, port, node):
    """(direction, kind) of a port, honouring OAP handedness."""
    p = comp["ports"].get(port)
    if p is None:
        return None, None
    d = list(p["dir"])
    if comp["id"] == "oap_mirror" and port == "collimated" \
            and node.get("handedness") == "lh":
        d = [-v for v in d]
    return d, p.get("kind", "propagation")


def _angle_axis_deg(a, b):
    """两条轴线的夹角（0..90°）。"""
    na = sum(x * x for x in a) ** 0.5
    nb = sum(x * x for x in b) ** 0.5
    if na < 1e-12 or nb < 1e-12:
        return 0.0
    c = abs(sum(x * y for x, y in zip(a, b)) / (na * nb))
    c = max(0.0, min(1.0, c))
    return math.degrees(math.acos(c))


def validate_layout(paths):
    """按世界坐标复查 layout_solver 的输出。返回退出码。"""
    n_layouts = n_nodes = n_beams = 0
    dir_warn = 0
    for path in paths:
        name = os.path.basename(path)
        try:
            lay = load(path)
        except Exception as exc:                       # noqa: BLE001
            errors.append(f"{name}: cannot parse ({exc})")
            continue
        if not isinstance(lay, dict) or "nodes" not in lay or "beams" not in lay:
            continue                                   # 跳过 contact_sheet / report 等非布局 JSON
        n_layouts += 1
        tid = lay.get("template", name)
        nodes = lay.get("nodes", [])
        if not lay.get("feasible", True):
            errors.append(f"{tid}: layout marked feasible=false "
                          f"({[c.get('code') for c in lay.get('conflicts', [])]})")
        for n in nodes:
            if not n.get("placed", False):
                errors.append(f"{tid}: node {n.get('id')} not placed")
                continue
            n_nodes += 1
            for key in ("position", "rotation_deg", "ports"):
                if key not in n:
                    errors.append(f"{tid}/{n.get('id')}: missing '{key}'")
            for pname, p in n.get("ports", {}).items():
                if len(p.get("pos", [])) != 3 or len(p.get("dir", [])) != 3:
                    errors.append(f"{tid}/{n.get('id')}.{pname}: pos/dir must be vec3")

        for b in lay.get("beams", []):
            n_beams += 1
            d = b.get("dir", [0, 0, 0])
            for side in ("from", "to"):
                nid = b.get(side)
                port = b.get(f"{side}_port")
                node = next((x for x in nodes if x.get("id") == nid), None)
                if node is None:
                    errors.append(f"{tid}/{b['id']}: {side} node {nid} missing")
                    continue
                p = node.get("ports", {}).get(port)
                if p is None:
                    errors.append(f"{tid}/{b['id']}: port {nid}.{port} missing")
                    continue
                if p.get("kind", "propagation") != "propagation":
                    continue
                ang = _angle_axis_deg(p["dir"], d)
                if ang > TOL_ANGLE_DEG:
                    dir_warn += 1
                    warnings.append(
                        f"{tid}/{b['id']}: {nid}.{port} axis off beam by "
                        f"{ang:.3f} deg (> {TOL_ANGLE_DEG})")

        placed = [n for n in nodes if n.get("placed") and "aabb" in n]
        for i in range(len(placed)):
            for j in range(i + 1, len(placed)):
                lo1, hi1 = placed[i]["aabb"]
                lo2, hi2 = placed[j]["aabb"]
                gap = max(max(lo2[k] - hi1[k], lo1[k] - hi2[k]) for k in range(3))
                if gap < MIN_GAP_MM:
                    errors.append(
                        f"{tid}: {placed[i]['id']} / {placed[j]['id']} "
                        f"AABB gap {gap:.2f} mm < {MIN_GAP_MM} mm")

    print(f"layouts: {n_layouts}   nodes: {n_nodes}   beams: {n_beams}")
    for w in warnings:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"\n{len(errors)} errors, {len(warnings)} warnings "
          f"({dir_warn} direction)")
    return 1 if errors else 0


def main(argv=None):
    errors.clear()
    warnings.clear()
    ap = argparse.ArgumentParser(description="Validate optics components, topology templates, or solved layouts")
    ap.add_argument("--layout", help="Solved layout .json file, glob, or directory to validate")
    ap.add_argument("--topology", default=T_PATH, help="Topology JSON path (single template or {templates:[...]})")
    ap.add_argument("--components", default=C_PATH, help="Components spec JSON path")
    ap.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    args = ap.parse_args(argv)

    if args.layout:
        target = os.path.expandvars(os.path.expanduser(args.layout))
        paths = sorted(x for x in glob.glob(target) if os.path.isfile(x))
        if not paths and os.path.isdir(target):
            paths = sorted(glob.glob(os.path.join(target, "*.json")))
        if not paths:
            print(f"ERROR no layout json matched '{target}'")
            return 1
        return validate_layout(paths)

    comp_path = os.path.expandvars(os.path.expanduser(args.components))
    topo_path = os.path.expandvars(os.path.expanduser(args.topology))
    comp_doc = load(comp_path)
    topo_raw = load(topo_path)
    is_single_topo = isinstance(topo_raw, dict) and "templates" not in topo_raw and "nodes" in topo_raw
    topo_doc = {"meta": {}, "templates": [topo_raw]} if is_single_topo else topo_raw

    for key in ("meta", "components"):
        if key not in comp_doc:
            errors.append(f"components_spec.json: missing '{key}'")
    if not is_single_topo:
        for key in ("meta", "templates"):
            if key not in topo_doc:
                errors.append(f"topology_templates.json: missing '{key}'")
    for doc, name in ((comp_doc, "components_spec"), (topo_raw, "topology")):
        if "$schema" in doc:
            errors.append(f"{name}.json: instance must not declare '$schema'")

    comps = {x["id"]: x for x in comp_doc["components"]}
    if len(comps) != len(comp_doc["components"]):
        errors.append("components_spec.json: duplicate component ids")
    for cid, c in comps.items():
        for field in ("name_en", "name_zh", "category", "geometry",
                      "default_dims", "origin", "ports"):
            if field not in c:
                errors.append(f"component {cid}: missing '{field}'")
        for pid, p in c.get("ports", {}).items():
            if len(p.get("dir", [])) != 3:
                errors.append(f"component {cid} port {pid}: dir must be vec3")
        for prim in c.get("geometry", {}).get("primitives", []):
            mname = prim.get("material")
            if mname and not (prim.get("type") == "layer_stack" and mname == "layer_list"):
                if not mats_db.has_material(mname):
                    errors.append(f"component {cid} primitive '{prim.get('name')}': unknown material '{mname}'")
        for lyr in c.get("layers", []):
            mname = lyr.get("material")
            if mname and not mats_db.has_material(mname):
                errors.append(f"component {cid} layer: unknown material '{mname}'")

    # Validate single-source materials_spec.json reference & compat view
    mat_doc = mats_db.load_materials_doc(MATERIALS_SPEC)
    mat_keys = set(mat_doc.get("materials", {}).keys())
    mh_meta = comp_doc.get("meta", {}).get("material_hints", {})
    if mh_meta.get("$ref") != "materials_spec.json":
        hint_keys = set(mh_meta.keys())
        if mat_keys != hint_keys:
            errors.append(
                f"materials_spec.json ({len(mat_keys)}) out of sync with "
                f"components_spec.meta.material_hints ({len(hint_keys)})"
            )
    if set(mats_db.material_hints_view().keys()) != mat_keys:
        errors.append("materials.material_hints_view() out of sync with materials_spec.json")

    for tp in topo_doc["templates"]:
        tid = tp.get("id", "?")
        nodes, mismatch = {}, []
        for n in tp["nodes"]:
            if n["id"] in nodes:
                errors.append(f"{tid}: duplicate node id {n['id']}")
            nodes[n["id"]] = n
            if n["component"] not in comps:
                errors.append(f"{tid}: node {n['id']} uses unknown component "
                              f"{n['component']}")
            if len(n.get("position", [])) != 3:
                errors.append(f"{tid}: node {n['id']} position must be vec3")
            if n.get("handedness") and n["handedness"] not in ("rh", "lh"):
                errors.append(f"{tid}: node {n['id']} bad handedness")

        for b in tp["beams"]:
            bid = b.get("id", "?")
            for endpoint, pkey in (("from", "from_port"), ("to", "to_port")):
                nid = b.get(endpoint)
                if nid not in nodes:
                    errors.append(f"{tid}/{bid}: {endpoint} '{nid}' not a node")
                    continue
                comp = comps[nodes[nid]["component"]]
                if b[pkey] not in comp["ports"]:
                    errors.append(f"{tid}/{bid}: {pkey} '{b[pkey]}' not in "
                                  f"{comp['id']}.ports")
            if b.get("band") not in BANDS:
                errors.append(f"{tid}/{bid}: band '{b.get('band')}' invalid")
            if b.get("band") in ("THZ", "MIR") and b.get("wavelength_nm") is not None:
                warnings.append(f"{tid}/{bid}: {b['band']} beam carries "
                                f"wavelength_nm; use null + false-colour note")

            nf, nt = nodes.get(b.get("from")), nodes.get(b.get("to"))
            if not nf or not nt:
                continue
            df, kf = port_info(comps[nf["component"]], b["from_port"], nf)
            dt, kt = port_info(comps[nt["component"]], b["to_port"], nt)
            if kf != "propagation" or kt != "propagation":
                continue
            if df and dt and df != dt:
                mismatch.append(f"{bid} {b['from']}.{b['from_port']}{df}"
                                f"->{b['to']}.{b['to_port']}{dt}")

        if mismatch:
            warnings.append(
                f"{tid}: {len(mismatch)} beam(s) whose text direction does not "
                f"match the port directions — {mismatch[0]}"
                + (" ..." if len(mismatch) > 1 else "")
                + (" [positions illustrative]" if tp.get("layout_status")
                   == "illustrative" else ""))

    print(f"components: {len(comps)}   templates: {len(topo_doc['templates'])}")
    for w in warnings:
        print("WARN ", w)
    for e in errors:
        print("ERROR", e)
    print(f"\n{len(errors)} errors, {len(warnings)} warnings")

    return 1 if errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
