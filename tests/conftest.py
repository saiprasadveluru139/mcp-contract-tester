import sys
from pathlib import Path

# Allow running the suite straight from a checkout, without installing first.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
