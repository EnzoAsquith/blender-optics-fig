#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Record full figure provenance and verify bit-exact reproducibility (CWD-independent)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bootstrap import bootstrap

bootstrap()

from optics_kb.pipeline.provenance import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
