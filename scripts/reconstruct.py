#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Semi-automatic 2D optical schematic to 3D scene reconstruction pipeline (CWD-independent)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bootstrap import bootstrap

bootstrap()

from optics_kb.reconstruct.pipeline import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
