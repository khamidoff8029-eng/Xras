"""Create a local release candidate, never publish or edit backend catalogs."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from distribution import release_entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--url", required=True, help="Public installer HTTPS URL, no credentials")
    parser.add_argument("--acceptance", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.acceptance.read_text(encoding="utf-8"))
    entry = release_entry(args.build, args.url, report)
    output = args.build / "release-candidate.json"
    # Exclusive creation prevents silently replacing previously reviewed evidence.
    with output.open("x", encoding="utf-8") as stream:
        json.dump({"protocol": 1, "releases": [entry]}, stream, indent=2)
    print("LOCAL candidate created; backend catalog and hosting unchanged")


if __name__ == "__main__":
    main()
