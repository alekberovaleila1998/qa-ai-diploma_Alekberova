#!/usr/bin/env python3
"""Local-only mock service CLI; never connects to Confluence, Jira or Qase."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from diploma.contracts import load_json, parse_json
from diploma.mocks import MockServices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser("init", help="create a new, unused run directory")
    initialize.add_argument("run_id")
    initialize.add_argument("--page", type=Path, action="append", required=True,
                            help="trusted source.json fixture; repeat for multiple pages")
    initialize.add_argument("--runs-root", type=Path, default=ROOT / "artifacts/runs")
    initialize.add_argument("--jira-project", default="MOCK-JIRA-PROJECT")
    initialize.add_argument("--qase-project", default="MOCK-QASE-PROJECT")
    initialize.add_argument("--faults", type=Path, help="trusted fault schedule JSON")
    call = commands.add_parser("call", help="one audited tool attempt")
    call.add_argument("run_dir", type=Path)
    call.add_argument("tool")
    call.add_argument("--args", default="{}", help="strict JSON object")
    for command in ("state", "export"):
        sub = commands.add_parser(command)
        sub.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "init":
            service = MockServices.create(
                args.runs_root, args.run_id, [load_json(p) for p in args.page],
                jira_project=args.jira_project, qase_project=args.qase_project,
                faults=load_json(args.faults) if args.faults else None)
            response = {"mock": True, "ok": True, "result": {"run_dir": str(service.run_dir)}}
        else:
            service = MockServices(args.run_dir)
            if args.command == "call":
                response = service.call(args.tool, parse_json(args.args))
            elif args.command == "state":
                response = {"mock": True, "ok": True, "result": service.state()}
            else:
                service.export()
                response = {"mock": True, "ok": True, "result": "exported"}
    except (OSError, ValueError, sqlite3.Error, RecursionError) as exc:
        # Parse/setup/database failures happen outside tool dispatch. Do not claim
        # they were audited if a transaction could not be opened or committed.
        response = {"mock": True, "ok": False, "error": {
            "code": "LOCAL_ERROR", "message": str(exc), "retryable": False}}
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0 if response["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
