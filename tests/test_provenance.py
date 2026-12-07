# -*- coding: utf-8 -*-
"""
tests/test_provenance.py — E1 溯源与确定性复现验收测试。

验收标准（PROMPT_ROADMAP §E1）：
  1. provenance.py record 记录 spec/脚本哈希、Blender 版本、字体、色板、产物 sha256
  2. 同机两次运行 PNG sha256 完全相同，`provenance.py --reproduce` 返回 exit 0
  3. 负样本：篡改 provenance.json 中的 final_png_sha256，`--reproduce` 返回 exit 1
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from optics_kb.core.utils import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

fails = []


def chk(cond: bool, msg: str):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run_prov(args: list[str]) -> tuple[int, dict]:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        rep_path = tf.name
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "optics_kb.pipeline.provenance"] + args + ["--report-out", rep_path],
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


def main() -> int:
    out_dir = os.path.join(ROOT, "out", "_tests", "prov_fig1")
    print("[1] record: 生成图并记录完整溯源清单")
    rc, rec = run_prov(["record", "specs/fig1_device.yaml", "--out", out_dir])
    chk(rc == 0, f"record 退出码 = {rc}")
    for k in ("spec_sha256", "script_hashes", "blender_version", "fonts", "palette", "artifacts"):
        chk(bool(rec.get(k)), f"provenance.json 含字段 {k}")
    chk(len((rec.get("fonts") or {}).get("pdf_embedded") or []) >= 1,
        f"PDF 嵌入字体记录: {(rec.get('fonts') or {}).get('pdf_embedded')}")
    prov_json = rec.get("provenance_path") or os.path.join(out_dir, "provenance.json")

    print("[2] --reproduce: 同机重跑并校验 PNG sha256 逐字节一致")
    rc2, rep = run_prov(["--reproduce", prov_json])
    chk(rc2 == 0 and rep.get("ok"),
        f"--reproduce 退出码={rc2}, render={rep.get('repro_render_sha256','')[:12]}, "
        f"final={rep.get('repro_final_sha256','')[:12]} (mismatches={rep.get('mismatches')})")

    print("[3] 负样本: 篡改 final_png_sha256 → --reproduce 必须 exit 1")
    with tempfile.TemporaryDirectory() as td:
        bad_p = os.path.join(td, "bad_prov.json")
        bad = json.loads(open(prov_json, encoding="utf-8").read())
        bad["artifacts"]["final_png_sha256"] = "0" * 64
        with open(bad_p, "w", encoding="utf-8", newline="\n") as f:
            json.dump(bad, f, ensure_ascii=False, indent=2)
        rc3, rep3 = run_prov(["--reproduce", bad_p])
        chk(rc3 == 1 and not rep3.get("ok"), f"篡改哈希拦截 exit={rc3}, mismatches={rep3.get('mismatches')}")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
