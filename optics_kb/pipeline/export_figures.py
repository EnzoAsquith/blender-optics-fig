# -*- coding: utf-8 -*-
"""
export_figures.py — E3 论文插图与中英文图注同步流水线。

功能：
  1. 读取 specs/paper_figures.yaml（图号、中英文图注、源 PDF/PNG 路径）。
  2. 强校验：
     - 所有引用的源文件必须存在，缺失任一文件立即返回 exit 1；
     - 英文图注词数 <= 120 词（PROMPT_ROADMAP §E3），超限返回 exit 1；
     - 中文图注非空，自动同时生成中英文双语图注与索引。
  3. 同步导出到目标目录（通过 `--target`、环境变量 `THESIS_EXPORT_DIR` 或 YAML `default_target` 指定，不覆盖已有正文稿）：
     - assets/                   复制全部 PDF/PNG 资产并记录 sha256
     - figures_captions_en.md    英文投稿图注集
     - figures_captions_zh.md    中文学位论文图注集
     - figures_index.md          含相对路径图片引用与 LaTeX 片段的总索引
     - figures_manifest.json     机器可读清单（含词数、哈希、同步时间）

用法：
  python export_figures.py [--config specs/paper_figures.yaml] [--target <dir>]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys

import yaml

from optics_kb.core.utils import resolve_path, sha256_file
from optics_kb.paths import PAPER_FIGURES_EXAMPLE, REPO_ROOT, is_within

DEFAULT_CONFIG = PAPER_FIGURES_EXAMPLE
MAX_EN_WORDS = 120


def count_en_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", text or ""))


def export_all(config_path: str, target_override: str | None = None, dry_run: bool = False) -> dict:
    abs_cfg = os.path.abspath(config_path)
    base_dir = os.path.dirname(abs_cfg)
    with open(abs_cfg, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    env_target = os.environ.get("THESIS_EXPORT_DIR")
    fallback_root = REPO_ROOT if is_within(base_dir, REPO_ROOT) else None
    target_dir = (
        os.path.abspath(os.path.expandvars(os.path.expanduser(target_override))) if target_override
        else (os.path.abspath(os.path.expandvars(os.path.expanduser(env_target))) if env_target else resolve_path(
            cfg.get("default_target", "./out/paper_exported"), base_dir, root_dir=fallback_root
        ))
    )

    errors: list[str] = []
    manifest_figs: list[dict] = []

    for fig in cfg.get("figures") or []:
        fid = fig.get("id", "unknown")
        fnum = fig.get("number", fid)
        cap_en = " ".join((fig.get("caption_en") or "").split())
        cap_zh = " ".join((fig.get("caption_zh") or "").split())

        en_words = count_en_words(cap_en)
        if not cap_en:
            errors.append(f"{fnum} ({fid}): 缺少英文图注 caption_en")
        elif en_words > MAX_EN_WORDS:
            errors.append(f"{fnum} ({fid}): 英文图注 {en_words} 词超过上限 {MAX_EN_WORDS} 词")
        if not cap_zh:
            errors.append(f"{fnum} ({fid}): 缺少中文图注 caption_zh")

        files_resolved = {}
        for variant, rel_path in (fig.get("files") or {}).items():
            src = resolve_path(rel_path, base_dir, root_dir=REPO_ROOT)
            if not os.path.isfile(src):
                errors.append(f"{fnum} ({fid}) [{variant}]: 引用文件缺失 -> {src}")
            else:
                files_resolved[variant] = {
                    "src": src,
                    "filename": os.path.basename(src),
                    "sha256": sha256_file(src),
                    "bytes": os.path.getsize(src),
                }

        manifest_figs.append({
            "number": fnum,
            "id": fid,
            "title_en": fig.get("title_en", ""),
            "title_zh": fig.get("title_zh", ""),
            "caption_en": cap_en,
            "caption_en_words": en_words,
            "caption_zh": cap_zh,
            "files": files_resolved,
        })

    if errors:
        return {"ok": False, "target_dir": target_dir, "errors": errors, "figures": manifest_figs}

    if dry_run:
        return {"ok": True, "dry_run": True, "target_dir": target_dir, "errors": [], "figures": manifest_figs}

    assets_dir = os.path.join(target_dir, "assets")
    os.makedirs(assets_dir, exist_ok=True)

    en_lines = ["# Figure Captions (English)", ""]
    zh_lines = ["# 论文插图图注（中文）", ""]
    idx_lines = [
        "# 论文插图同步索引（自动生成）",
        "",
        f"> 同步时间：{datetime.datetime.now().isoformat(timespec='seconds')}",
        f"> 来源配置：`{abs_cfg}`",
        "",
        "| 图号 | ID | 英文词数 | 同步文件 |",
        "|---|---|---:|---|",
    ]

    for mf in manifest_figs:
        copied_names = []
        for variant, info in mf["files"].items():
            dst = os.path.join(assets_dir, info["filename"])
            shutil.copy2(info["src"], dst)
            info["exported_rel"] = f"assets/{info['filename']}"
            copied_names.append(f"`assets/{info['filename']}`")

        en_lines.extend([
            f"## {mf['number']}. {mf['title_en']}",
            "",
            f"**{mf['number']}. {mf['title_en']}.** {mf['caption_en']}",
            "",
            f"*(Word count: {mf['caption_en_words']} <= {MAX_EN_WORDS})*",
            "",
        ])
        zh_lines.extend([
            f"## {mf['number']} {mf['title_zh']}",
            "",
            f"**{mf['number']} {mf['title_zh']}。** {mf['caption_zh']}",
            "",
        ])
        idx_lines.append(
            f"| {mf['number']} | `{mf['id']}` | {mf['caption_en_words']} | {', '.join(copied_names)} |"
        )

    idx_lines.extend(["", "## 预览与引用", ""])
    for mf in manifest_figs:
        # 挑第一张 PNG 作为 Markdown 预览
        png_rel = next((v["exported_rel"] for v in mf["files"].values() if v["filename"].endswith(".png")), "")
        pdf_rel = next((v["exported_rel"] for v in mf["files"].values() if v["filename"].endswith(".pdf")), "")
        idx_lines.append(f"### {mf['number']} — {mf['title_zh']}")
        if png_rel:
            idx_lines.append(f"![{mf['number']}]({png_rel})")
        if pdf_rel:
            idx_lines.append(f"- LaTeX: `\\includegraphics[width=\\linewidth]{{{pdf_rel}}}`")
        idx_lines.append(f"- 中文图注：{mf['caption_zh']}")
        idx_lines.append(f"- English: {mf['caption_en']}")
        idx_lines.append("")

    cap_en_path = os.path.join(target_dir, "figures_captions_en.md")
    cap_zh_path = os.path.join(target_dir, "figures_captions_zh.md")
    idx_path = os.path.join(target_dir, "figures_index.md")
    man_path = os.path.join(target_dir, "figures_manifest.json")

    for p, content in (
        (cap_en_path, "\n".join(en_lines)),
        (cap_zh_path, "\n".join(zh_lines)),
        (idx_path, "\n".join(idx_lines)),
    ):
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)

    manifest = {
        "ok": True,
        "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "source_config": abs_cfg,
        "target_dir": target_dir,
        "max_en_words": MAX_EN_WORDS,
        "figures": manifest_figs,
        "generated_docs": [cap_en_path, cap_zh_path, idx_path],
    }
    with open(man_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="E3 论文插图与中英文图注同步脚本")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="paper_figures.yaml 路径")
    ap.add_argument("--target", "--output-dir", dest="target", help="覆盖同步目标目录")
    ap.add_argument("--dry-run", action="store_true", help="只做校验不写文件")
    ap.add_argument("--report-out", help="将结构化结果写入指定 JSON 文件")
    args = ap.parse_args(argv)

    res = export_all(args.config, target_override=args.target, dry_run=args.dry_run)
    if args.report_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.report_out)), exist_ok=True)
        with open(args.report_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
