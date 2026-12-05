"""Format current Method authoring surfaces."""

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    "src/decision_layer/starters",
    "src/decision_layer/methods/formatting.py",
    "src/decision_layer/methods/function",
    "tests/support/methods",
    "scripts/format_methods.py",
    "examples/methods/project/methods/rank",
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    command = [sys.executable, "-m", "ruff", "format"]
    if args.check:
        command.append("--check")
    return subprocess.call([*command, *FILES], cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
