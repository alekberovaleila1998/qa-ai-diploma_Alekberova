#!/usr/bin/env python3
"""Read a diploma run, print a JSON gate decision, never write artifacts."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diploma.gates import evaluate_directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--stage", choices=("review", "design"), default="design")
    args = parser.parse_args()
    result = evaluate_directory(args.run_dir, stage=args.stage)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"PASS": 0, "BLOCKED": 1, "INVALID": 2}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
