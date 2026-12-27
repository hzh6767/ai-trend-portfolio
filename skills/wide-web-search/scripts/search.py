#!/usr/bin/env python3
"""Run the bundled agent skill without building or installing a package."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from wide_web_search.cli import main

    raise SystemExit(main())
