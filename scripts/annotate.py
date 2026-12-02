#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content-aware zero-overlap vector PDF/SVG/PNG annotator (CWD-independent)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bootstrap import bootstrap

bootstrap()

from optics_kb.pipeline.annotate import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
