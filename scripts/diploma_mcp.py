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
    parser.add_argument('--delegate-model')
    parser.add_argument('--delegate-dir', type=Path)
    parser.add_argument('--delegate-timeout', type=int, default=300)
    args = parser.parse_args()
    if bool(args.delegate_model) != bool(args.delegate_dir) or args.delegate_timeout < 1:
        parser.error('delegation requires model, directory and positive timeout')
    if args.delegate_model and args.role != 'orchestrator':
        parser.error('only orchestrator may delegate')
    try:
        server = DiplomaMCP(args.run_dir, args.role)
        if args.delegate_model:
            from diploma.delegation import SpecialistDispatcher
            server = DiplomaMCP(args.run_dir, args.role, delegate=SpecialistDispatcher(
                server.service, args.delegate_dir, args.delegate_model, args.delegate_timeout))
        server.serve()
    except Exception as exc:
        print(f"MCP startup failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
