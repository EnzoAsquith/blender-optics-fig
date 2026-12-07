# -*- coding: utf-8 -*-
"""Shared bootstrapper so every script in scripts/ works from any CWD without pip install."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent


def bootstrap() -> Path:
    root_str = str(SKILL_ROOT)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    cur = os.environ.get("PYTHONPATH", "")
    parts = cur.split(os.pathsep) if cur else []
    if root_str not in parts:
        os.environ["PYTHONPATH"] = root_str + (os.pathsep + cur if cur else "")
    from optics_kb.core.utils import configure_utf8_stdio  # noqa: PLC0415

    configure_utf8_stdio()
    return SKILL_ROOT
