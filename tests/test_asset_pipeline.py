# -*- coding: utf-8 -*-
"""
tests/test_asset_pipeline.py — 光学素材增量入库与质检流水线综合测试。

覆盖 3 大模块：
  1. scripts/validate_assets.py：
     - 正样本：当前全库（32 元件 + 30 材质 + 5 模板 + 18 条语料 + SKILL.md 同步）零错误通过
     - 负样本 1：语料引用未注册且未标记 status='planned' 的元件 ID → 必须拦截
     - 正样本 2：语料显式标记 status='planned' 的待入库元件 → 合法放行
     - 负样本 3：端口方向向量未归一化（[2, 0, 0]） → 必须拦截
     - 负样本 4：双 LOD 预算超限（schematic > 2000 tris）与出处缺失 → 必须拦截
     - 负样本 5：语料必填出处字段（license / DOI）为空 → 必须拦截
  2. scripts/build_all.py 元件图鉴与孤立缩略图自动渲染（Blender 无头）：
     - 批量渲染含 ID、3D 端口箭头与 3D 包围盒的孤立缩略图，验证 PNG 与 manifest.json 合法性
  3. scripts/sync_skill_index.py & eval/run_all.py --assets-only：
     - 验证 SKILL.md 幂等同步与 --check 零漂移
     - 验证全部 32 元件 ID、30 标准材质 ID 与 5 模板 ID 均准确出现在 SKILL.md（防幻觉 ID）
     - 负样本：篡改临时 SKILL.md 删除元件 ID → --check 必须 exit 1 检出漂移
     - 验证 eval/run_all.py --assets-only 返回 exit 0

用法：
  python tests/test_asset_pipeline.py
  pytest tests/test_asset_pipeline.py -v
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS_DIR = ROOT / "scripts"
for p in (str(ROOT), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import sync_skill_index as ssi  # noqa: E402
import validate_assets as va    # noqa: E402
from optics_kb.core.utils import find_blender  # noqa: E402
from optics_kb.paths import (   # noqa: E402
    COMPONENTS_SPEC,
    CORPUS_DIR,
    MATERIALS_SPEC,
    TOPOLOGY_TEMPLATES,
)


def test_validate_assets_full_repo_pass():
    """1. 当前仓库全量素材质检通过（含 Blender 无头双 LOD 实测，如环境存在 Blender）。"""
    blender_mode = "require" if find_blender() else "skip"
    rep = va.run_asset_validation(blender_mode=blender_mode, verify_skill_sync=True)
    assert rep["ok"], f"validate_assets failed: {rep['errors']}"
    assert rep["counts"]["components"] == 32
    assert rep["counts"]["materials"] == 30
    assert rep["counts"]["templates"] == 5
    assert rep["counts"]["corpus_entries"] == 18
    if blender_mode == "require":
        assert rep["blender"]["ran"] is True
        assert rep["blender"]["max_schematic"] <= 2000
        assert rep["blender"]["max_hero"] <= 50000
        assert rep["blender"]["max_port_err_deg"] < 0.01


def test_validate_assets_negative_cases_and_planned_status():
    """2. 校验未注册元件拦截、status='planned' 放行、端口非归一化、LOD 超限与出处缺失拦截。"""
    with open(COMPONENTS_SPEC, encoding="utf-8") as f:
        base_comps = json.load(f)
    with open(MATERIALS_SPEC, encoding="utf-8") as f:
        base_mats = json.load(f)

    mat_ids = set(base_mats["materials"].keys())
    mat_aliases = dict(base_mats.get("aliases", {}))
    comp_ids = {c["id"] for c in base_comps["components"]}

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)

        # 2a) 端口向量未归一化 + LOD 预算超限 + provenance URL 缺失
        bad_comps = copy.deepcopy(base_comps)
        c0 = bad_comps["components"][-1]
        c0["ports"]["in"]["dir"] = [2.0, 0.0, 0.0]
        c0["lod_strategy"]["schematic"]["estimated_tris"] = 2500
        c0["provenance"]["reference_urls"] = []
        bad_comp_path = td_path / "bad_components.json"
        bad_comp_path.write_text(json.dumps(bad_comps, ensure_ascii=False, indent=2), encoding="utf-8")

        _, errs, _ = va.validate_components_spec(bad_comp_path, mat_ids, mat_aliases)
        joined = "\n".join(errs)
        assert "not unit-normalized" in joined, f"missed non-unit port dir: {errs}"
        assert "schematic estimated_tris 2500 > 2000" in joined, f"missed LOD budget: {errs}"
        assert "provenance.reference_urls" in joined, f"missed empty provenance url: {errs}"

        # 2b) 语料引用完整性：未声明 planned 且不在 gaps 的未知元件必须报错；标记 status='planned' 必须放行
        src_corpus = Path(CORPUS_DIR) / "structured"
        tmp_corpus = td_path / "structured"
        shutil.copytree(src_corpus, tmp_corpus)

        yf = tmp_corpus / "01_ultrafast_nonlinear.yaml"
        doc = yaml.safe_load(yf.read_text(encoding="utf-8"))
        # 注入一个未注册、未标 planned、也不在 gaps 的幽灵元件
        doc["entries"][0]["topology"]["nodes"].append({
            "id": "GHOST1",
            "component": "hallucinated_crystal_xyz",
            "in_library": False,
            "fallback_component": None,
            "role": "Test unregistered node",
        })
        # 同时将 OA 论文 DOI 清空触发出处校验失败
        doc["entries"][0]["provenance"]["doi"] = ""
        yf.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

        _, c_errs, _ = va.validate_corpus(tmp_corpus, comp_ids, mat_ids, mat_aliases)
        c_joined = "\n".join(c_errs)
        assert "hallucinated_crystal_xyz" in c_joined, f"missed hallucinated node: {c_errs}"
        assert "provenance.doi" in c_joined, f"missed empty DOI: {c_errs}"

        # 将该节点改为显式 status: planned 并恢复 DOI -> 必须合法通过
        doc["entries"][0]["topology"]["nodes"][-1]["status"] = "planned"
        doc["entries"][0]["provenance"]["doi"] = "10.1038/s41377-025-01789-y"
        yf.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

        summary, c_errs2, _ = va.validate_corpus(tmp_corpus, comp_ids, mat_ids, mat_aliases)
        assert not c_errs2, f"explicit status='planned' node should pass: {c_errs2}"
        assert "hallucinated_crystal_xyz" in summary["planned_or_gap_components"]


def test_sync_skill_index_idempotent_and_anti_hallucination():
    """3. SKILL.md 路由索引与三大单一事实源 100% 同步、幂等且覆盖全部 ID，漂移时 --check 必拦。"""
    skill_md = ROOT / "SKILL.md"
    changed, _, _ = ssi.sync_skill_markdown(skill_md, write=False)
    assert not changed, "SKILL.md is out of sync; run `python scripts/sync_skill_index.py`"

    txt = skill_md.read_text(encoding="utf-8")
    with open(COMPONENTS_SPEC, encoding="utf-8") as f:
        comp_ids = [c["id"] for c in json.load(f)["components"]]
    with open(MATERIALS_SPEC, encoding="utf-8") as f:
        mat_ids = list(json.load(f)["materials"].keys())
    with open(TOPOLOGY_TEMPLATES, encoding="utf-8") as f:
        tpl_ids = [t["id"] for t in json.load(f)["templates"]]

    for cid in comp_ids:
        assert f"`{cid}`" in txt, f"component `{cid}` missing from SKILL.md routing index"
    for mid in mat_ids:
        assert f"`{mid}`" in txt, f"material `{mid}` missing from SKILL.md routing index"
    for tid in tpl_ids:
        assert f"`{tid}`" in txt, f"template `{tid}` missing from SKILL.md routing index"

    # 负样本：篡改临时 SKILL.md 制造漂移 -> --check 必须返回非 0，执行同步后恢复幂等
    with tempfile.TemporaryDirectory() as td:
        tmp_md = Path(td) / "SKILL.md"
        drifted = txt.replace("`optical_isolator`", "`stale_component_id`", 1)
        tmp_md.write_text(drifted, encoding="utf-8")
        proc_chk = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "sync_skill_index.py"), "--check", "--skill-md", str(tmp_md)],
            cwd=str(ROOT), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        )
        assert proc_chk.returncode == 1, "drift check should fail on modified SKILL.md"

        proc_fix = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "sync_skill_index.py"), "--skill-md", str(tmp_md)],
            cwd=str(ROOT), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        )
        assert proc_fix.returncode == 0
        assert tmp_md.read_text(encoding="utf-8") == txt


def test_eval_assets_only_gate():
    """4. eval/run_all.py --assets-only 增量入库门禁正常执行并退出 0。"""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "eval" / "run_all.py"), "--assets-only"],
        cwd=str(ROOT), stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"eval --assets-only failed:\n{proc.stdout}\n{proc.stderr}"
    assert "ASSETS QA PASS" in proc.stdout


def test_build_all_isolated_thumbnails_with_ports_and_bbox():
    """5. build_all.py 批量孤立缩略图渲染（含 ID / 3D 端口箭头 / 3D 包围盒 / manifest.json）。"""
    blender = find_blender()
    if not blender:
        print("  skip Blender executable not found (CI host without Blender)")
        return

    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [
                blender, "-b", "--python-exit-code", "1",
                "-P", str(SCRIPTS_DIR / "build_all.py"),
                "--",
                "--only", "optical_isolator,fiber_collimator",
                "--thumbnails", "--show-ports", "--show-bbox",
                "--lod", "schematic",
                "--thumb-res", "640", "480",
                "--out", td,
            ],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        assert proc.returncode == 0, f"thumbnail render failed:\n{proc.stdout}\n{proc.stderr}"
        man_path = Path(td) / "thumbnails" / "manifest.json"
        assert man_path.is_file(), "missing thumbnails/manifest.json"
        man = json.loads(man_path.read_text(encoding="utf-8"))
        assert man["count"] == 2
        assert man["show_ports"] is True
        assert man["show_bbox"] is True
        for item in man["items"]:
            img = Path(item["image"])
            assert img.is_file() and img.stat().st_size > 2000, f"invalid thumbnail {img}"
            assert "in" in item["ports"] and "out" in item["ports"]
            assert all(x > 0 for x in item["bbox_size_mm"])


def test_missing_blender_graceful_fallback_and_require_error():
    """6. 模拟无 Blender 宿主（如 CI 容器）：find_blender() 返回 None、auto 优雅跳过、require 给出清晰修复指引。"""
    from optics_kb.core import utils as kb_utils

    orig_which = kb_utils.shutil.which
    orig_isfile = kb_utils.os.path.isfile
    orig_env = os.environ.get("BLENDER_EXE")
    orig_cache = kb_utils._BLENDER_VER_CACHE
    try:
        os.environ.pop("BLENDER_EXE", None)
        kb_utils._BLENDER_VER_CACHE = None
        kb_utils.shutil.which = lambda _name: None
        kb_utils.os.path.isfile = lambda _p: False

        assert kb_utils.find_blender() is None, "find_blender() must return None when absent"
        assert kb_utils.get_blender_version() == "not_installed"

        try:
            kb_utils.require_blender((5, 0))
            raise AssertionError("require_blender() should raise RuntimeError when Blender is absent")
        except RuntimeError as exc:
            msg = str(exc)
            assert "BLENDER_EXE" in msg and "blender.org" in msg, f"unclear error message: {msg}"

        # 恢复 os.path.isfile 供 validate_assets 读取 JSON/YAML，同时仅模拟 find_blender -> None
        kb_utils.os.path.isfile = orig_isfile
        orig_va_fb = va.find_blender
        try:
            va.find_blender = lambda: None
            rep = va.run_asset_validation(blender_mode="auto", verify_skill_sync=True)
            assert rep["ok"], f"validate_assets --blender auto should gracefully skip without Blender: {rep['errors']}"
            assert rep["blender"]["ran"] is False
            assert rep["blender"]["reason"] == "blender_not_found"
        finally:
            va.find_blender = orig_va_fb
    finally:
        kb_utils.shutil.which = orig_which
        kb_utils.os.path.isfile = orig_isfile
        kb_utils._BLENDER_VER_CACHE = orig_cache
        if orig_env is not None:
            os.environ["BLENDER_EXE"] = orig_env


def test_figure_external_cwd_output_isolation():
    """7. 从仓库外部 CWD 运行内置 YAML 且未传 --output-dir 时，输出锚定在调用方 CWD 而非污染 <SKILL_DIR>/out/。"""
    from optics_kb.pipeline import figure as fig_mod

    spec = {"output": {"dir": "out/demo_iso", "stem": "demo"}}
    builtin_base = str(ROOT / "specs")
    orig_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        try:
            os.chdir(td)
            wd = fig_mod._work_dir(spec, builtin_base, out_override=None)
            assert Path(wd).resolve().is_relative_to(Path(td).resolve()), (
                f"external CWD output leaked outside caller dir: {wd}"
            )
        finally:
            os.chdir(orig_cwd)


def test_cp1252_console_selftest_no_unicode_encode_error():
    """8. 模拟英文 Windows cp1252 控制台（无 PYTHONUTF8）：physics/visual 自检零 UnicodeEncodeError。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "cp1252"
    env["PYTHONUTF8"] = "0"
    for mod in ("optics_kb.checks.physics", "optics_kb.checks.visual"):
        proc = subprocess.run(
            [sys.executable, "-m", mod, "--selftest"],
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=60,
            check=False,
        )
        stderr_txt = (proc.stderr or b"").decode("utf-8", errors="replace")
        stdout_txt = (proc.stdout or b"").decode("utf-8", errors="replace")
        assert proc.returncode == 0, f"{mod} --selftest failed under cp1252:\n{stdout_txt}\n{stderr_txt}"
        assert "UnicodeEncodeError" not in stderr_txt, f"UnicodeEncodeError under cp1252 in {mod}:\n{stderr_txt}"


def test_visual_pdf_inspection_dejavu_sans_and_hollow_block_invariance():
    """9. 强制 DejaVu Sans（模拟 Ubuntu Linux）：THz-TDS 通过、中空对角编号与多行标签零误报、真实压字仍报警。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from optics_kb.checks import visual

    orig_sans = list(matplotlib.rcParams["font.sans-serif"])
    try:
        matplotlib.rcParams["font.sans-serif"] = ["DejaVu Sans"]
        matplotlib.rcParams["pdf.fonttype"] = 42

        assert visual.selftest() == 0, "visual.selftest() failed under forced DejaVu Sans"

        with tempfile.TemporaryDirectory() as td:
            # 1) 模拟 PyMuPDF 2.x 易聚合成中空块的对角分散编号 + 中心独立编号
            diag_pdf = Path(td) / "diag_callouts.pdf"
            fig = plt.figure(figsize=(100 / 25.4, 60 / 25.4), dpi=150)
            for txt, x, y in [("6", 0.30, 0.40), ("7", 0.48, 0.50), ("8", 0.56, 0.56), ("9", 0.64, 0.62), ("3", 0.38, 0.42)]:
                fig.text(x, y, txt, fontsize=6.2)
            fig.text(0.10, 0.80, "Ti:sapphire laser\n800 nm / 40 fs", fontsize=6.5, linespacing=1.0)
            fig.savefig(str(diag_pdf))
            plt.close(fig)
            res_diag = visual._inspect_pdf(str(diag_pdf))
            assert res_diag["available"] and res_diag["max_iou"] == 0.0, (
                f"unexpected false-positive overlap on scattered callouts / multiline label: {res_diag}"
            )

            # 2) 真实压字重叠必须仍能被检出（不放宽 max_label_iou = 0.01）
            ov_pdf = Path(td) / "real_overlap.pdf"
            visual._make_pdf_sample(str(ov_pdf), overlap=True, font_pt=7.0)
            res_ov = visual._inspect_pdf(str(ov_pdf))
            assert res_ov["max_iou"] > 0.01, f"real overlap missed under DejaVu Sans: {res_ov}"
    finally:
        matplotlib.rcParams["font.sans-serif"] = orig_sans


def main() -> int:
    tests = [
        test_validate_assets_full_repo_pass,
        test_validate_assets_negative_cases_and_planned_status,
        test_sync_skill_index_idempotent_and_anti_hallucination,
        test_eval_assets_only_gate,
        test_build_all_isolated_thumbnails_with_ports_and_bbox,
        test_missing_blender_graceful_fallback_and_require_error,
        test_figure_external_cwd_output_isolation,
        test_cp1252_console_selftest_no_unicode_encode_error,
        test_visual_pdf_inspection_dejavu_sans_and_hollow_block_invariance,
    ]
    for fn in tests:
        fn()
        print(f"  ok   {fn.__name__}")
    print(f"\nALL {len(tests)} ASSET PIPELINE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
