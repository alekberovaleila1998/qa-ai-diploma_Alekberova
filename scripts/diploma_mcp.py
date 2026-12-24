#!/usr/bin/env python3
"""Start a role-scoped, local-only MCP stdio server."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diploma.mcp_server import DiplomaMCP, ROLES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--role", choices=ROLES, required=True)
    args = parser.parse_args()
    try:
        DiplomaMCP(args.run_dir, args.role).serve()
    except Exception as exc:
        print(f"MCP startup failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
