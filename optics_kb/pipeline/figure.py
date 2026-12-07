# -*- coding: utf-8 -*-
"""
figure.py — 图规格 DSL 执行器（A5，M1/M2 重构版）。

把一张图的全部参数声明在 YAML 里，一条命令完成：
  spec.yaml → build（求解/建场景）→ render（Blender 渲染）→ annotate（自动标注）→ --check（B1+B2 检查）

优化（M2）：
  * `all` 模式下 build + save + render 在**单次 Blender 会话**内完成，省去二次冷启动开销；
  * 新增 `--report-out <json>` 传递结构化结果，避免调用方脆弱解析 stdout。

用法
  python figure.py build|render|annotate|all <spec.yaml> [--check] [--out dir] [--set k=v] [--report-out report.json]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import time

import yaml

from optics_kb.blender import stacks
from optics_kb.checks import physics as chk_phy
from optics_kb.checks import visual as chk_vis
from optics_kb.core import layout_solver
from optics_kb.core.utils import (
    WAVELENGTH_PALETTE,
    find_blender,
    relpath_safe,
    resolve_path as _resolve_path_common,
    run_blender_script,
    wavelength_to_hex,
)
from optics_kb.paths import REPO_ROOT, is_within
from optics_kb.pipeline import annotate

BLENDER_EXE = find_blender()


# ============================================================ 规格加载与校验
def load_spec(path: str) -> tuple[dict, str]:
    abs_path = os.path.abspath(path)
    with open(abs_path, encoding="utf-8-sig") as f:
        spec = yaml.safe_load(f) or {}
    return spec, os.path.dirname(abs_path)


def validate_spec(spec: dict) -> list[str]:
    """轻量级 schema 校验（不依赖 jsonschema）。"""
    errs = []
    for k in ("id", "source", "scene", "output"):
        if k not in spec:
            errs.append(f"缺少必填字段: {k}")
    src = spec.get("source", {})
    if src.get("mode") not in ("topology", "stack", "golden_blend"):
        errs.append(f"source.mode 非法: {src.get('mode')}")
    scn = spec.get("scene", {})
    if scn.get("engine") not in ("BLENDER_EEVEE", "CYCLES"):
        errs.append(f"scene.engine 非法: {scn.get('engine')}")
    res = scn.get("resolution", [])
    if not (isinstance(res, list) and len(res) == 2 and all(isinstance(v, int) and v >= 64 for v in res)):
        errs.append(f"scene.resolution 非法: {res}")
    out = spec.get("output", {})
    if not out.get("dir") or not out.get("stem"):
        errs.append("output.dir 与 output.stem 必填")
    return errs


def apply_overrides(spec: dict, overrides: list[str]) -> dict:
    """支持 --set key.sub.0=val 覆盖 YAML 字段。"""
    if not overrides:
        return spec
    spec = copy.deepcopy(spec)
    for item in overrides:
        if "=" not in item:
            raise ValueError(f"--set 格式需为 key=val，收到: {item}")
        kpath, raw_v = item.split("=", 1)
        val = yaml.safe_load(raw_v)
        parts = kpath.split(".")
        cur = spec
        for p in parts[:-1]:
            cur = cur[int(p)] if isinstance(cur, list) else cur.setdefault(p, {})
        last = parts[-1]
        if isinstance(cur, list):
            cur[int(last)] = val
        else:
            cur[last] = val
    return spec


def _resolve_path(p: str | None, base_dir: str) -> str | None:
    return _resolve_path_common(p, base_dir, root_dir=REPO_ROOT)


def _work_dir(spec: dict, base_dir: str, out_override: str | None) -> str:
    if out_override:
        d = os.path.abspath(os.path.expandvars(os.path.expanduser(out_override)))
    else:
        raw = os.path.expandvars(os.path.expanduser(spec["output"]["dir"]))
        if os.path.isabs(raw):
            d = os.path.normpath(raw)
        elif is_within(base_dir, REPO_ROOT):
            # 外部目录试跑 Skill 内置示例且未传 --output-dir 时，落盘到调用方 CWD 而非污染 <SKILL_DIR>/out/
            cwd = os.getcwd()
            anchor = REPO_ROOT if is_within(cwd, REPO_ROOT) else cwd
            d = os.path.normpath(os.path.join(anchor, raw))
        else:
            d = os.path.normpath(os.path.join(base_dir, raw))
    os.makedirs(d, exist_ok=True)
    return d


def _beam_override_entries(spec: dict) -> list[dict]:
    """把 spec.beams 解析为 [{material, hex, emission_strength}]。"""
    entries = []
    for b in spec.get("beams") or []:
        mat_name = b.get("material")
        if not mat_name:
            continue
        hexcol = b.get("color_hex")
        if not hexcol and b.get("wavelength_nm") is not None:
            hexcol = wavelength_to_hex(float(b["wavelength_nm"]))
        if hexcol or b.get("emission_strength") is not None:
            entries.append({
                "name": b.get("name", mat_name),
                "material": mat_name,
                "hex": hexcol,
                "emission_strength": b.get("emission_strength"),
            })
    return entries


# ============================================================ Blender 脚本组装
def _render_snippet(spec: dict, render_png: str) -> str:
    scn_cfg = spec["scene"]
    engine = scn_cfg["engine"]
    w, h = int(scn_cfg["resolution"][0]), int(scn_cfg["resolution"][1])
    samples = int(scn_cfg.get("samples", 32))
    seed = int(scn_cfg.get("seed", 42))
    vt = scn_cfg.get("view_transform", "Standard")
    transp = bool(scn_cfg.get("transparent_bg", True))
    denoise = bool(scn_cfg.get("denoise", False))
    return f"""
scn = bpy.context.scene
scn.render.engine = {json.dumps(engine)}
scn.render.resolution_x = {w}
scn.render.resolution_y = {h}
scn.render.resolution_percentage = 100
scn.render.film_transparent = {transp}
scn.view_settings.view_transform = {json.dumps(vt)}
scn.render.image_settings.file_format = 'PNG'
scn.render.image_settings.color_mode = 'RGBA' if {transp} else 'RGB'
if {json.dumps(engine)} == 'CYCLES':
    scn.cycles.samples = {samples}
    scn.cycles.seed = {seed}
    scn.cycles.use_animated_seed = False
    scn.cycles.use_denoising = {denoise}
else:
    if hasattr(scn, 'eevee') and hasattr(scn.eevee, 'taa_render_samples'):
        scn.eevee.taa_render_samples = {samples}
scn.render.filepath = {json.dumps(render_png)}
bpy.ops.render.render(write_still=True)
print("RENDER_OK", {json.dumps(render_png)})
"""


def _prepare_build_script(spec: dict, base_dir: str, work_dir: str) -> tuple[dict, str, str | None]:
    """准备 build 脚本并返回 (build_info, script_code, blend_in)。"""
    src = spec["source"]
    mode = src["mode"]
    scene_blend = os.path.join(work_dir, "scene.blend")
    anchors_out = os.path.join(work_dir, "anchors.json")
    layout_out = os.path.join(work_dir, "layout.json")
    info = {"mode": mode, "scene_blend": scene_blend, "anchors": anchors_out}

    topo_ref = src.get("topology")
    tpl_name = src.get("template") or (spec.get("checks") or {}).get("layout_template")
    if topo_ref or tpl_name:
        if topo_ref:
            topo_path = _resolve_path(topo_ref, base_dir)
            if not topo_path or not os.path.isfile(topo_path):
                raise FileNotFoundError(f"找不到外部拓扑文件: {topo_ref}")
            raw_tpls = layout_solver.load_templates(topo_path)
            if isinstance(raw_tpls, dict) and "templates" in raw_tpls:
                items = raw_tpls["templates"]
                tpls = {t["id"]: t for t in items}
                tpl_obj = tpls[tpl_name] if tpl_name else items[0]
            elif isinstance(raw_tpls, dict) and "nodes" in raw_tpls:
                tpl_obj = raw_tpls
            else:
                raise ValueError(f"无法识别的拓扑 JSON 结构: {topo_path}")
        else:
            raw_tpls = layout_solver.load_templates()
            items = raw_tpls.get("templates", raw_tpls) if isinstance(raw_tpls, dict) else raw_tpls
            tpls = {t["id"]: t for t in items} if isinstance(items, list) else items
            if tpl_name not in tpls:
                raise KeyError(f"未知拓扑模板: {tpl_name}，可用: {sorted(tpls)}")
            tpl_obj = tpls[tpl_name]
        lay = layout_solver.solve_one(tpl_obj)
        for b_ov in spec.get("beams") or []:
            if b_ov.get("wavelength_nm") is None:
                continue
            target_band = str(b_ov.get("band") or "").upper()
            target_ids = set(b_ov.get("ids") or [])
            for b in lay.get("beams") or []:
                if (target_ids and b.get("id") in target_ids) or (
                    target_band and str(b.get("band", "")).upper() == target_band
                ):
                    b["wavelength_nm"] = b_ov["wavelength_nm"]
        with open(layout_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(lay, f, ensure_ascii=False, indent=2)
        info["layout"] = layout_out
        info["feasible"] = bool(lay.get("feasible", False))

    beam_ov = _beam_override_entries(spec)

    if mode == "golden_blend":
        blend_in = _resolve_path(src["blend"], base_dir)
        if not blend_in or not os.path.isfile(blend_in):
            raise FileNotFoundError(f"找不到金标场景: {src.get('blend')}")
        anch_src = _resolve_path(src.get("anchors"), base_dir)
        if anch_src and os.path.isfile(anch_src):
            shutil.copyfile(anch_src, anchors_out)

        script = f"""# -*- coding: utf-8 -*-
import bpy, json, sys
sys.path.insert(0, {json.dumps(REPO_ROOT)})
from optics_kb.core.utils import hex_to_linear

overrides = json.loads({json.dumps(json.dumps(beam_ov))})
for ov in overrides:
    m = bpy.data.materials.get(ov['material'])
    if m is None or not m.use_nodes:
        continue
    nt = m.node_tree
    b = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if b is None:
        continue
    if ov.get('hex'):
        col = hex_to_linear(ov['hex'])
        if 'Base Color' in b.inputs and not b.inputs['Base Color'].is_linked:
            cur = b.inputs['Base Color'].default_value
            if cur[0] + cur[1] + cur[2] > 1e-4:
                b.inputs['Base Color'].default_value = (*col, 1.0)
        if 'Emission Color' in b.inputs:
            if b.inputs['Emission Color'].is_linked:
                for lk in b.inputs['Emission Color'].links:
                    fn = lk.from_node
                    if fn.type == 'VECT_MATH' and fn.operation == 'SCALE':
                        fn.inputs[0].default_value = col
            else:
                b.inputs['Emission Color'].default_value = (*col, 1.0)
    if ov.get('emission_strength') is not None and 'Emission Strength' in b.inputs:
        b.inputs['Emission Strength'].default_value = float(ov['emission_strength'])

bpy.ops.wm.save_as_mainfile(filepath={json.dumps(scene_blend)})
print("BUILD_OK", {json.dumps(scene_blend)})
"""
        return info, script, blend_in

    if mode == "stack":
        layers = src.get("layers") or stacks.fig1_layers()
        exploded = float(src.get("exploded", 0.0))
        to_scale = bool(src.get("to_scale", False))
        footprint = tuple(src.get("footprint", [8.0, 8.0]))
        cap_en = stacks.generate_caption(layers, to_scale=to_scale, lang="en")
        cap_zh = stacks.generate_caption(layers, to_scale=to_scale, lang="zh")
        cap_path = os.path.join(work_dir, "caption.txt")
        with open(cap_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(cap_en + "\n\n" + cap_zh + "\n")
        info["caption"] = cap_path

        script = f"""# -*- coding: utf-8 -*-
import bpy, json, math, sys
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
sys.path.insert(0, {json.dumps(REPO_ROOT)})
from optics_kb.blender import stacks
from optics_kb.core.utils import clear_blender_scene

clear_blender_scene()
layers = json.loads({json.dumps(json.dumps(layers))})
bi = stacks.build_stack(layers, exploded={exploded}, to_scale={to_scale}, footprint={list(footprint)})
lx, ly, lz = bi['total_size']
span = max(lx, ly, lz, 1.0)
target = (0.0, 0.0, lz * 0.5)
stacks._setup_studio_for_stack(span, target)

scn = bpy.context.scene
cd = bpy.data.cameras.new('MainCam')
cd.type = 'PERSP'
cd.lens = 85.0
cd.clip_start = 0.1
cd.clip_end = max(10000.0, span * 50.0)
cam = bpy.data.objects.new('MainCam', cd)
scn.collection.objects.link(cam)
scn.camera = cam
az, el = math.radians(36.0), math.radians(18.0)
r = span * 4.8
C = Vector(target)
cam.location = C + Vector((r * math.sin(az), -r * math.cos(az), r * math.sin(el)))
cam.rotation_euler = (C - cam.location).to_track_quat('-Z', 'Y').to_euler()
bpy.context.view_layer.update()

anchors = {{}}
for k, p3 in bi['anchors_3d'].items():
    uv = world_to_camera_view(scn, cam, Vector(p3))
    anchors[k] = [round(float(uv.x), 5), round(float(uv.y), 5)]
with open({json.dumps(anchors_out)}, 'w', encoding='utf-8', newline='\\n') as f:
    json.dump(anchors, f, ensure_ascii=False, indent=2)
bpy.ops.wm.save_as_mainfile(filepath={json.dumps(scene_blend)})
print("BUILD_OK", {json.dumps(scene_blend)})
"""
        return info, script, None

    # mode == "topology"（统一复用 _common/scene_builder.py）
    cam_cfg = spec.get("camera") or {"preset": "B"}
    scn_cfg = spec["scene"]
    res_wh = [int(scn_cfg["resolution"][0]), int(scn_cfg["resolution"][1])]
    lod = str(src.get("lod", "schematic"))
    with_table = bool(src.get("table", True))
    with_posts = bool(src.get("posts", True))
    auto_fit = bool(cam_cfg.get("auto_fit", True))
    target_margin = float(cam_cfg.get("margin", 0.08))
    transp = bool(scn_cfg.get("transparent_bg", False))

    script = f"""# -*- coding: utf-8 -*-
import bpy, json, sys
sys.path.insert(0, {json.dumps(REPO_ROOT)})
from optics_kb.blender.scene_builder import build_scene_from_layout

with open({json.dumps(layout_out)}, encoding='utf-8') as f:
    lay = json.load(f)

cam_cfg = json.loads({json.dumps(json.dumps(cam_cfg))})
res = build_scene_from_layout(
    lay,
    cam_cfg=cam_cfg,
    lod={json.dumps(lod)},
    resolution=({res_wh[0]}, {res_wh[1]}),
    table={with_table},
    posts={with_posts},
    auto_fit={auto_fit},
    target_margin={target_margin},
    transparent_bg={transp},
)
with open({json.dumps(anchors_out)}, 'w', encoding='utf-8', newline='\\n') as f:
    json.dump(res['anchors'], f, ensure_ascii=False, indent=2)
bpy.ops.wm.save_as_mainfile(filepath={json.dumps(scene_blend)})
print("BUILD_OK", {json.dumps(scene_blend)}, json.dumps(res['camera']))
"""
    return info, script, None


# ============================================================ Stages
def stage_build(spec: dict, base_dir: str, work_dir: str) -> dict:
    info, script, blend_in = _prepare_build_script(spec, base_dir, work_dir)
    rc, out = run_blender_script(script, blend_in=blend_in)
    if rc != 0 or "BUILD_OK" not in out:
        raise RuntimeError(f"Blender build 失败 (rc={rc}):\n{out[-1500:]}")
    return info


def stage_render(spec: dict, base_dir: str, work_dir: str) -> dict:
    scene_blend = os.path.join(work_dir, "scene.blend")
    if not os.path.isfile(scene_blend):
        stage_build(spec, base_dir, work_dir)
    render_png = os.path.join(work_dir, "render.png")
    script = "# -*- coding: utf-8 -*-\nimport bpy\n" + _render_snippet(spec, render_png)
    rc, out = run_blender_script(script, blend_in=scene_blend)
    if rc != 0 or "RENDER_OK" not in out:
        raise RuntimeError(f"Blender render 失败 (rc={rc}):\n{out[-1500:]}")
    scn_cfg = spec["scene"]
    return {
        "render_png": render_png,
        "resolution": [int(scn_cfg["resolution"][0]), int(scn_cfg["resolution"][1])],
        "engine": scn_cfg["engine"],
        "samples": int(scn_cfg.get("samples", 32)),
    }


def stage_build_and_render(spec: dict, base_dir: str, work_dir: str) -> tuple[dict, dict]:
    """M2 优化：在单次 Blender 会话中串联 build + save + render，免除二次冷启动。"""
    info, build_script, blend_in = _prepare_build_script(spec, base_dir, work_dir)
    render_png = os.path.join(work_dir, "render.png")
    combined = build_script + "\n" + _render_snippet(spec, render_png)
    rc, out = run_blender_script(combined, blend_in=blend_in)
    if rc != 0 or "BUILD_OK" not in out or "RENDER_OK" not in out:
        raise RuntimeError(f"Blender build+render 失败 (rc={rc}):\n{out[-1500:]}")
    scn_cfg = spec["scene"]
    rend_info = {
        "render_png": render_png,
        "resolution": [int(scn_cfg["resolution"][0]), int(scn_cfg["resolution"][1])],
        "engine": scn_cfg["engine"],
        "samples": int(scn_cfg.get("samples", 32)),
        "single_session": True,
    }
    return info, rend_info


def stage_annotate(spec: dict, base_dir: str, work_dir: str) -> dict:
    render_png = os.path.join(work_dir, "render.png")
    if not os.path.isfile(render_png):
        raise FileNotFoundError(f"未找到渲染图: {render_png}（请先运行 render 或 all）")

    ann_cfg = spec.get("annotation")
    stem = os.path.join(work_dir, spec["output"]["stem"])
    if not ann_cfg or not ann_cfg.get("labels"):
        out_png = stem + ".png"
        shutil.copyfile(render_png, out_png)
        return {"png": out_png, "annotated": False}

    anchors_path = os.path.join(work_dir, "anchors.json")
    if not os.path.isfile(anchors_path):
        anchors_src = _resolve_path((spec.get("source") or {}).get("anchors"), base_dir)
        if anchors_src and os.path.isfile(anchors_src):
            shutil.copyfile(anchors_src, anchors_path)
    with open(anchors_path, encoding="utf-8") as f:
        anchors = {k: v for k, v in json.load(f).items()
                   if isinstance(v, list) and len(v) == 2}

    labels_path = _resolve_path(ann_cfg["labels"], base_dir)
    labels = annotate.load_labels(labels_path)
    default_aspect = "auto" if (spec.get("source") or {}).get("mode") == "topology" else "equal"
    rep = annotate.build(
        render_png,
        anchors,
        labels,
        stem,
        width_mm=float(ann_cfg.get("width_mm", 174.0)),
        font_pt=float(ann_cfg.get("font_pt", 6.2)),
        dpi=float(ann_cfg.get("dpi", 600)),
        height_mm=ann_cfg.get("height_mm"),
        aspect=str(ann_cfg.get("aspect", default_aspect)),
    )
    rep_path = os.path.join(work_dir, "annotate_report.json")
    rep_disk = dict(rep)
    for k in ("png", "pdf", "svg"):
        if rep_disk.get(k):
            rep_disk[k] = relpath_safe(rep_disk[k], work_dir)
    with open(rep_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep_disk, f, ensure_ascii=False, indent=2)
    rep["report_json"] = rep_path
    return rep


def stage_check(spec: dict, base_dir: str, work_dir: str, ann_rep: dict | None) -> dict:
    chk_cfg = spec.get("checks") or {}
    result = {"ok": True, "physics": None, "visual": None}

    layout_path = os.path.join(work_dir, "layout.json")
    if chk_cfg.get("physics", True) and os.path.isfile(layout_path):
        with open(layout_path, encoding="utf-8") as f:
            lay = json.load(f)
        phy = chk_phy.check_layout(lay)
        result["physics"] = phy
        if not phy["ok"]:
            result["ok"] = False

    if chk_cfg.get("visual", True):
        stem = os.path.join(work_dir, spec["output"]["stem"])
        png = (ann_rep or {}).get("png") or (stem + ".png")
        pdf = (ann_rep or {}).get("pdf") or (stem + ".pdf")
        rep_json = (ann_rep or {}).get("report_json") or os.path.join(work_dir, "annotate_report.json")
        ref_img = _resolve_path(chk_cfg.get("reference_image"), base_dir)
        vis = chk_vis.check_visual(
            png,
            pdf_path=pdf if os.path.isfile(pdf) else None,
            ref_image_path=ref_img if (ref_img and os.path.isfile(ref_img)) else None,
            report_path=rep_json if os.path.isfile(rep_json) else None,
            sample_points=chk_cfg.get("color_sample_points"),
        )
        result["visual"] = vis
        if not vis["ok"]:
            result["ok"] = False

    chk_path = os.path.join(work_dir, "check_report.json")
    with open(chk_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


# ============================================================ CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="A5 图规格 DSL 执行器")
    ap.add_argument("cmd", choices=["build", "render", "annotate", "all"])
    ap.add_argument("spec", help="figure YAML 路径")
    ap.add_argument("--out", "--output-dir", dest="out", help="覆盖输出目录")
    ap.add_argument("--check", action="store_true", help="运行 B1 物理 + B2 视觉检查")
    ap.add_argument("--set", action="append", default=[], help="覆盖 YAML 参数，如 beams.0.wavelength_nm=532")
    ap.add_argument("--report-out", help="将结构化执行结果写入指定 JSON 文件")
    args = ap.parse_args(argv)

    t0 = time.perf_counter()
    spec, base_dir = load_spec(args.spec)
    spec = apply_overrides(spec, args.set)
    errs = validate_spec(spec)
    if errs:
        payload = {"ok": False, "schema_errors": errs}
        if args.report_out:
            os.makedirs(os.path.dirname(os.path.abspath(args.report_out)), exist_ok=True)
            with open(args.report_out, "w", encoding="utf-8", newline="\n") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2

    work_dir = _work_dir(spec, base_dir, args.out)
    summary = {"id": spec["id"], "cmd": args.cmd, "work_dir": work_dir}

    ann_rep = None
    if args.cmd == "all":
        summary["build"], summary["render"] = stage_build_and_render(spec, base_dir, work_dir)
        ann_rep = stage_annotate(spec, base_dir, work_dir)
    else:
        if args.cmd == "build":
            summary["build"] = stage_build(spec, base_dir, work_dir)
        elif args.cmd == "render":
            summary["render"] = stage_render(spec, base_dir, work_dir)
        elif args.cmd == "annotate":
            ann_rep = stage_annotate(spec, base_dir, work_dir)

    if ann_rep is not None:
        summary["annotate"] = {
            k: ann_rep.get(k) for k in ("png", "pdf", "svg", "width_mm", "height_mm", "n_callouts", "n_legend", "max_iou", "out_of_bounds")
        }

    ok = True
    if args.check:
        chk = stage_check(spec, base_dir, work_dir, ann_rep)
        summary["check"] = chk
        ok = chk["ok"]

    summary["elapsed_s"] = round(time.perf_counter() - t0, 3)
    summary["ok"] = ok

    if args.report_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.report_out)), exist_ok=True)
        with open(args.report_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
