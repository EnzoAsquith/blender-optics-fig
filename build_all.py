# -*- coding: utf-8 -*-
"""Backward-compatible root entrypoint forwarding to scripts/build_all.py."""
from __future__ import annotations

import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).resolve().parent / "scripts" / "build_all.py"), run_name="__main__")
