# -*- coding: utf-8 -*-
"""
tests/test_export.py — E3 论文插图同步流水线验收测试（仓内自包含）。

验收标准：
  1. 正常导出：同步图号、PDF/PNG 文件、中英文图注到指定目标目录
  2. 英文图注 <= 120 词；中文图注同时生成且非空
  3. 负样本 1：引用文件缺失时必须 exit 1
  4. 负样本 2：英文图注超 120 词时必须 exit 1
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from optics_kb.core.utils import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()
CFG_TEMPLATE = os.path.join(ROOT, "specs", "paper_figures.example.yaml")

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run_exp(args: list[str]) -> tuple[int, dict]:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        rep_path = tf.name
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "optics_kb.pipeline.export_figures"] + args + ["--report-out", rep_path],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if os.path.isfile(rep_path) and os.path.getsize(rep_path) > 0:
            with open(rep_path, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {"stderr": (proc.stderr or "")[-500:]}
        return proc.returncode, data
    finally:
        if os.path.exists(rep_path):
            os.remove(rep_path)


def _materialize_temp_config(td: str) -> tuple[str, dict]:
    """Build a self-contained copy of paper_figures.example.yaml with dummy source files."""
    with open(CFG_TEMPLATE, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    src_dir = os.path.join(td, "src_figs")
    os.makedirs(src_dir, exist_ok=True)
    for fig in cfg["figures"]:
        for k, rel in list(fig["files"].items()):
            fn = os.path.basename(rel)
            p = os.path.join(src_dir, fn)
            with open(p, "wb") as out_f:
                out_f.write(b"%PDF-1.4\n" if fn.endswith(".pdf") else b"\x89PNG\r\n\x1a\n")
            fig["files"][k] = p
    cfg["default_target"] = os.path.join(td, "exported")
    cfg_path = os.path.join(td, "paper_figures.yaml")
    with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True)
    return cfg_path, cfg


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        cfg_path, cfg = _materialize_temp_config(td)

        print("[1] 正常同步导出到临时目标目录")
        rc, res = run_exp(["--config", cfg_path])
        chk(rc == 0 and res.get("ok"), f"export_figures 退出码={rc}, target={res.get('target_dir')}")
        for fig in res.get("figures") or []:
            w = fig["caption_en_words"]
            chk(w <= 120, f"{fig['number']} 英文图注 {w} 词 <= 120")
            chk(bool(fig["caption_zh"]), f"{fig['number']} 中文图注已生成（{len(fig['caption_zh'])} 字）")
        tdir = res.get("target_dir", "")
        for fn in ("figures_captions_en.md", "figures_captions_zh.md", "figures_index.md", "figures_manifest.json"):
            chk(os.path.isfile(os.path.join(tdir, fn)), f"已生成 {fn}")

        print("[2] 负样本 1：引用文件缺失 → 必须 exit 1")
        bad = copy.deepcopy(cfg)
        first_key = next(iter(bad["figures"][0]["files"]))
        bad["figures"][0]["files"][first_key] = "non_existent_file_999.pdf"
        bad_cfg = os.path.join(td, "bad_missing.yaml")
        with open(bad_cfg, "w", encoding="utf-8", newline="\n") as f:
            yaml.safe_dump(bad, f, allow_unicode=True)
        rc2, r2 = run_exp(["--config", bad_cfg, "--target", os.path.join(td, "out_bad1")])
        chk(rc2 == 1 and not r2.get("ok"), f"缺文件拦截 exit={rc2}, errors={r2.get('errors')}")

        print("[3] 负样本 2：英文图注 > 120 词 → 必须 exit 1")
        bad2 = copy.deepcopy(cfg)
        bad2["figures"][0]["caption_en"] = " ".join(["optics"] * 135) + "."
        bad_cfg2 = os.path.join(td, "bad_words.yaml")
        with open(bad_cfg2, "w", encoding="utf-8", newline="\n") as f:
            yaml.safe_dump(bad2, f, allow_unicode=True)
        rc3, r3 = run_exp(["--config", bad_cfg2, "--target", os.path.join(td, "out_bad2")])
        chk(rc3 == 1 and not r3.get("ok"), f"超词数拦截 exit={rc3}, errors={r3.get('errors')}")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
