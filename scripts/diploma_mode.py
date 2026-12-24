#!/usr/bin/env python3
"""Prepare/launch the separate MCP-only OpenCode diploma profile."""

import argparse
from contextlib import contextmanager
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "profiles/diploma"
DIPLOMA_SKILLS = {"diploma-requirement-review", "diploma-task-design",
                  "diploma-test-design", "diploma-natural-writing"}
sys.path.insert(0, str(ROOT))

from diploma.contracts import load_json
from diploma.mocks import MockServices


def mode_environment(run_id):
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", run_id) is None:
        raise ValueError("invalid run_id")
    service = MockServices(ROOT / "artifacts/runs" / run_id)
    with service._connection() as db:
        if not service._get(db, "settings").get("managed"):
            raise ValueError("diploma mode requires a new managed run")
    environment = dict(os.environ)
    environment.update(QA_DIPLOMA_ROOT=str(ROOT), QA_DIPLOMA_RUN_DIR=str(service.run_dir),
                       QA_DIPLOMA_PYTHON=sys.executable)
    return environment


@contextmanager
def connected_server(environment):
    """Wait for real MCP connections before exposing a session to a model."""
    environment = dict(environment)
    environment["OPENCODE_PASSWORD"] = secrets.token_urlsafe(32)
    with tempfile.TemporaryFile(mode="w+") as errors:
        process = subprocess.Popen(["opencode", "serve", "--hostname", "127.0.0.1", "--port", "0"],
                                   cwd=PROFILE, env=environment, stdout=subprocess.PIPE,
                                   stderr=errors, text=True)
        try:
            address = None
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if selector.select(0.2):
                        line = process.stdout.readline()
                        found = re.search(r"http://127\.0\.0\.1:\d+", line)
                        if found:
                            address = found.group()
                            break
                    if process.poll() is not None:
                        break
            if not address:
                raise ValueError("OpenCode loopback server did not become ready")
            expected = {f"diploma_{role}" for role in ("orchestrator", "reviewer", "tasks", "tests")}
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                result = subprocess.run(
                    ["opencode", "api", "mcp.list", "--param", f"location[directory]={PROFILE}", "--server", address],
                    cwd=PROFILE, env=environment, text=True, capture_output=True, timeout=10)
                if result.returncode:
                    raise ValueError("OpenCode MCP status request failed")
                response = json.loads(result.stdout)
                servers = response["data"]
                if {entry["name"] for entry in servers} == expected and all(
                        entry["status"]["status"] == "connected" for entry in servers):
                    yield address, environment, servers
                    return
                time.sleep(0.25)
            raise ValueError("not all four diploma MCP servers connected; session was not started")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    initialize = commands.add_parser("init")
    initialize.add_argument("run_id")
    initialize.add_argument("--page", type=Path, action="append", required=True)
    initialize.add_argument("--faults", type=Path)
    recover = commands.add_parser("recover")
    recover.add_argument("run_id")
    recover.add_argument("--from-run", required=True)
    diagnose = commands.add_parser("diagnose")
    diagnose.add_argument("run_id")
    launch = commands.add_parser("launch")
    launch.add_argument("run_id")
    launch.add_argument("opencode_args", nargs=argparse.REMAINDER,
                        help="optional OpenCode arguments after --")
    args = parser.parse_args()
    if args.command == "recover":
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", args.from_run) is None:
            raise ValueError("invalid parent run ID")
        service = MockServices.recover(ROOT / "artifacts/runs" / args.from_run, ROOT / "artifacts/runs", args.run_id)
        with (service.run_dir / "manifest.json").open("x", encoding="utf-8") as output:
            json.dump({"mode":"mock", "managed":True, "run_id":args.run_id, "recovery_from":args.from_run,
                       "provenance":"server-owned approved design and confirmed entities imported, not new agent output",
                       "agent_execution":"not_yet_verified", "judge_execution":False}, output, ensure_ascii=False, indent=2)
        print(json.dumps({"run_dir":str(service.run_dir), "recovery_from":args.from_run}))
        return 0
    if args.command == "init":
        pages = [load_json(path) for path in args.page]
        service = MockServices.create(ROOT / "artifacts/runs", args.run_id, pages,
                                      faults=load_json(args.faults) if args.faults else None, managed=True)
        with (service.run_dir / "manifest.json").open("x", encoding="utf-8") as output:
            json.dump({"schema_version": "1.0", "mode": "mock", "managed": True,
                       "run_id": args.run_id, "profile": "profiles/diploma",
                       "fixtures": [str(path) for path in args.page],
                       "agent_execution": "not_yet_verified", "judge_execution": False,
                       "real_integrations": False}, output, ensure_ascii=False, indent=2)
            output.write("\n")
        print(json.dumps({"mock": True, "run_dir": str(service.run_dir),
                          "task": f"Обработай mock-страницу {pages[0]['source_id']}, версия {pages[0]['source_version']}, через дипломный MCP workflow."}, ensure_ascii=False))
        return 0
    environment = mode_environment(args.run_id)
    if args.command == "diagnose":
        with connected_server(environment) as (address, environment, servers):
            result = subprocess.run(["opencode", "api", "agent.list", "--param", f"location[directory]={PROFILE}",
                                     "--server", address], cwd=PROFILE, env=environment,
                                    text=True, capture_output=True, timeout=15)
            if result.returncode:
                return result.returncode
            response = json.loads(result.stdout)
            agents = response["data"]
            expected_agents = {"diploma-orchestrator", "diploma-requirement-reviewer",
                               "diploma-task-designer", "diploma-test-designer"}
            if {agent["id"] for agent in agents if agent["id"].startswith("diploma-")} != expected_agents:
                raise ValueError("diploma agent catalog does not match the profile")
            protection_checks = []
            for agent in agents:
                if agent["id"] not in expected_agents:
                    continue
                for action in ("edit", "read", "shell", "execute", "glob", "grep", "webfetch"):
                    decision = "ask"
                    for rule in agent["permissions"]:
                        if fnmatchcase(action, rule["action"]) and fnmatchcase("artifacts/runs/x/mock_store.sqlite3", rule["resource"]):
                            decision = rule["effect"]
                    if decision != "deny":
                        raise ValueError(f"live agent {agent['id']} does not deny {action}")
                    protection_checks.append({"agent": agent["id"], "action": action, "decision": decision})
            skills_result = subprocess.run(["opencode", "api", "skill.list", "--param", f"location[directory]={PROFILE}",
                                            "--server", address], cwd=PROFILE, env=environment,
                                           text=True, capture_output=True, timeout=15)
            if skills_result.returncode:
                raise ValueError("OpenCode skill catalog request failed")
            skills = json.loads(skills_result.stdout)["data"]
            if {skill["id"] for skill in skills} != DIPLOMA_SKILLS:
                raise ValueError("diploma skill catalog does not match the profile")
            report = {"mock": True, "agent_execution": False, "judge_execution": False,
                      "servers": servers, "agents": agents, "skills": skills,
                      "protection_checks": protection_checks}
            # Keep a new diagnostic file for every invocation; never overwrite.
            run_dir = Path(environment["QA_DIPLOMA_RUN_DIR"])
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="opencode-diagnostics-",
                                             suffix=".json", dir=run_dir, delete=False) as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
                report_path = output.name
            print(json.dumps({"servers": servers, "agents": [a["id"] for a in agents], "skills": [s["id"] for s in skills],
                              "diagnostics": report_path}, ensure_ascii=False))
        return 0
    arguments = args.opencode_args
    if arguments and arguments[0] == "--":
        arguments = arguments[1:]
    if arguments and arguments[0] != "run":
        raise ValueError("launch accepts no arguments (interactive UI) or the run subcommand")
    if any(a in {"--server", "--standalone", "--continue", "-c", "--session", "-s", "--agent", "--fork", "--worktree", "-w"} or
           a.startswith(("--server=", "--session=", "--agent=", "--worktree=")) for a in arguments):
        raise ValueError("do not override server/session/agent: each diploma launch must use its own profile")
    with connected_server(environment) as (address, environment, _):
        # Keep the connected server alive for UI/run, with no cached background
        # server from another run. The default agent comes from the profile.
        return subprocess.run(["opencode", *arguments, "--server", address], cwd=PROFILE, env=environment).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Diploma mode failed: {exc}", file=sys.stderr)
        sys.exit(2)
