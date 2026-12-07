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

def _discover_references_dir() -> Path:
    """Resolve `references/` with priority:
    1. Explicit `OPTICS_KB_ROOT/references`
    2. Source repository / editable install / Skill checkout (`SKILL_ROOT_PATH/references`)
    3. Non-editable wheel bundled assets (`optics_kb/_bundled_references`)
    """
    candidates = [
        SKILL_ROOT_PATH / "references",
        PKG_ROOT_PATH / "_bundled_references",
    ]
    for cand in candidates:
        if (cand / "components_spec.json").is_file():
            return cand
    searched = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(
        "Could not locate optics_kb reference assets (components_spec.json).\n"
        f"Searched: {searched}\n"
        "Fix: set OPTICS_KB_ROOT to your blender-optics-fig directory, or reinstall "
        "via `pip install .` / `pip install -e .`."
    )


REFERENCES_PATH = _discover_references_dir()
REFERENCES_DIR = str(REFERENCES_PATH)
SCHEMAS_DIR = str(REFERENCES_PATH / "schemas")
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

COMPONENTS_SPEC = str(REFERENCES_PATH / "components_spec.json")
MATERIALS_SPEC = str(REFERENCES_PATH / "materials_spec.json")
TOPOLOGY_TEMPLATES = str(REFERENCES_PATH / "topology_templates.json")
STYLE_GUIDE = str(REFERENCES_PATH / "style_guide.md")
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
