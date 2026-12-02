# -*- coding: utf-8 -*-
"""
optics_kb/paths.py — Single source of truth for Skill/repository resource paths.

All internal resources are anchored to `Path(__file__).resolve()` so the package and
`scripts/` entrypoints work identically from any working directory (including symlinked
Agent Skill installations).

Optional environment overrides:
  - OPTICS_KB_ROOT: override repository / Skill root discovery
  - OPTICS_KB_OUT_DIR: override default output directory
"""
from __future__ import annotations

import os
from pathlib import Path

PKG_ROOT_PATH = Path(__file__).resolve().parent
SKILL_ROOT_PATH = (
    Path(os.path.expandvars(os.path.expanduser(os.environ["OPTICS_KB_ROOT"]))).resolve()
    if os.environ.get("OPTICS_KB_ROOT")
    else PKG_ROOT_PATH.parent
)

PKG_ROOT = str(PKG_ROOT_PATH)
SKILL_ROOT = str(SKILL_ROOT_PATH)
REPO_ROOT = SKILL_ROOT  # backward-compatible alias

REFERENCES_DIR = str(SKILL_ROOT_PATH / "references")
SCHEMAS_DIR = str(SKILL_ROOT_PATH / "references" / "schemas")
DATA_DIR = REFERENCES_DIR  # backward-compatible alias
SCRIPTS_DIR = str(SKILL_ROOT_PATH / "scripts")
SPECS_DIR = str(SKILL_ROOT_PATH / "specs")
DOCS_DIR = str(SKILL_ROOT_PATH / "docs")
EVAL_DIR = str(SKILL_ROOT_PATH / "eval")
CORPUS_DIR = str(SKILL_ROOT_PATH / "corpus")
OUT_DIR = (
    str(Path(os.path.expandvars(os.path.expanduser(os.environ["OPTICS_KB_OUT_DIR"]))).resolve())
    if os.environ.get("OPTICS_KB_OUT_DIR")
    else str(SKILL_ROOT_PATH / "out")
)

COMPONENTS_SPEC = str(SKILL_ROOT_PATH / "references" / "components_spec.json")
TOPOLOGY_TEMPLATES = str(SKILL_ROOT_PATH / "references" / "topology_templates.json")
STYLE_GUIDE = str(SKILL_ROOT_PATH / "references" / "style_guide.md")
THRESHOLDS_JSON = str(PKG_ROOT_PATH / "checks" / "thresholds.json")
GROUND_TRUTH_THZ = str(PKG_ROOT_PATH / "reconstruct" / "ground_truth_thz_tds.json")
PAPER_FIGURES_EXAMPLE = str(SKILL_ROOT_PATH / "specs" / "paper_figures.example.yaml")
RECONSTRUCT_REPORT = str(SKILL_ROOT_PATH / "docs" / "reconstruct_report.md")


def is_within(path: str | Path, parent: str | Path) -> bool:
    """Return True if resolved `path` is inside `parent`."""
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False
