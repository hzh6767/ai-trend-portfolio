"""Run the complete offline suite against this checkout on all supported platforms."""

import sys
import unittest
from pathlib import Path

if __name__ == "__main__":
    home = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(home / "src"))
    suite = unittest.defaultTestLoader.discover(str(home / "tests"), top_level_dir=str(home))
    ok = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
    raise SystemExit(0 if ok else 1)
