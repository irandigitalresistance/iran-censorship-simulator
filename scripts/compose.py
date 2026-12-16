"""Generate the checked-in Compose file from the default lab roster."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lab.compose import render
from lab.topology import DEFAULT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "compose.yaml")
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    output = render(DEFAULT)
    if options.check:
        if options.output.read_text() != output:
            raise SystemExit("Compose differs from the default layout. Run python3 scripts/compose.py.")
    else:
        options.output.write_text(output)


if __name__ == "__main__":
    main()
