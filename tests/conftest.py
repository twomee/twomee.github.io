import sys
from pathlib import Path

# Tests import the package from the repo root and the helpers beside them.
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
