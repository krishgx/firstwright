#!/usr/bin/env python3
"""Claude Code puts this folder on the PATH, so that the script of the same name in ../scripts is found by its bare name."""

import runpy
import sys
from pathlib import Path

script = Path(__file__).resolve().parent.parent / "scripts" / Path(__file__).name
sys.path[0] = str(script.parent)
runpy.run_path(str(script), run_name="__main__")
