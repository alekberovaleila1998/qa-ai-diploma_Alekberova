"""Local Confluence/Jira/Qase emulators. No networking and no real credentials.

SQLite is authoritative: mutation, idempotency and its audit event commit together.
JSON/JSONL files are exported views. The separate diploma OpenCode profile blocks
direct file tools; this module does not sandbox arbitrary local OS processes.
"""

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from .contracts import canonical_bytes, digest, load_json, validate_contract
from .gates import ARTIFACTS, evaluate_gate, evaluate_directory, validate_source_snapshot
from .reporting import render_server_report


RETRYABLE = {"RATE_LIMITED", "TIMEOUT", "UNAVAILABLE"}
FAULTS = RETRYABLE | {"NOT_FOUND", "AUTH_ERROR", "TIMEOUT_AFTER_COMMIT"}
WRITE_TOOLS = {"jira.create_issue": "jira", "qase.create_case": "qase"}
TOOLS = {"confluence.get_page", "quality_gate.check", *WRITE_TOOLS}


class MockError(ValueError):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details


def _json(value):
    return canonical_bytes(value).decode("utf-8")


def _atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".mock-export-", delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(value, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
            output.flush()
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class MockServices:
    """Persistent local service for one newly created run.

    create/check_gate configuration is owned by the local runner. A caller cannot
    submit a payload or Gate flag to create operations; only a verified local ID.
    """

    @classmethod
    def create(cls, runs_root, run_id, pages, *, jira_project="MOCK-JIRA-PROJECT",
               qase_project="MOCK-QASE-PROJECT", faults=None, managed=False, tamper_before_first_write=False):
        if type(tamper_before_first_write) is not bool or (tamper_before_first_write and not managed):
            raise ValueError("tamper checkpoint requires a managed run")
        if type(managed) is not bool:
            raise ValueError("managed must be boolean")
        if not isinstance(run_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", run_id) is None:
            raise ValueError("invalid run_id")
        if not pages:
            raise ValueError("at least one source fixture is required")
        if not all(isinstance(p, str) and p.strip() for p in (jira_project, qase_project)):
            raise ValueError("project IDs must be nonempty strings")
        prepared = []
        seen = set()
        for value in pages:
            page = deepcopy(value)
            if type(page) is not dict:
                raise ValueError("page fixture must be an object")
            page["run_id"] = run_id
            errors = validate_source_snapshot(page)
            if errors:
                raise ValueError(f"invalid source fixture: {errors}")
            identity = (page["source_id"], page["source_version"])
            if identity in seen:
                raise ValueError("duplicate page fixture identity")
            seen.add(identity)
            prepared.append(page)
        faults = deepcopy({} if faults is None else faults)
        if type(faults) is not dict:
            raise ValueError("faults must be a tool-to-sequence object")
        for tool, sequence in faults.items():
            if tool not in TOOLS - {"quality_gate.check"} or type(sequence) is not list:
                raise ValueError("invalid fault tool or sequence")
            for code in sequence:
                if not isinstance(code, str) or code not in FAULTS or (
                        code == "TIMEOUT_AFTER_COMMIT" and tool not in WRITE_TOOLS):
                    raise ValueError("invalid fault code for tool")
        run_dir = Path(runs_root) / run_id
        run_dir.parent.mkdir(parents=True, exist_ok=True)
        run_dir.mkdir()  # Never reuse or overwrite an old run, even an empty one.
        database = sqlite3.connect(run_dir / "mock_store.sqlite3")
        try:
            database.executescript("""
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE entities (
                    id INTEGER PRIMARY KEY, service TEXT NOT NULL, local_id TEXT NOT NULL,
                    mock_id TEXT NOT NULL UNIQUE, project TEXT NOT NULL,
                    payload TEXT NOT NULL, payload_hash TEXT NOT NULL,
                    UNIQUE(service, local_id));
                CREATE TABLE idempotency (
                    service TEXT NOT NULL, key TEXT NOT NULL, entity_id INTEGER NOT NULL,
                    payload_hash TEXT NOT NULL, PRIMARY KEY(service, key));
                CREATE TABLE faults (
                    tool TEXT NOT NULL, ordinal INTEGER NOT NULL, code TEXT NOT NULL,
                    PRIMARY KEY(tool, ordinal));
                CREATE TABLE calls (
                    seq INTEGER PRIMARY KEY, event TEXT NOT NULL);
            """)
            settings = {"schema_version": "1.0", "mode": "mock", "run_id": run_id,
                        "logical_workflow_id": run_id, "jira_project": jira_project,
                        "qase_project": qase_project, "pages": prepared, "managed": managed,
                        "tamper_before_first_write": tamper_before_first_write}
            database.execute("INSERT INTO meta VALUES ('settings', ?)", (_json(settings),))
            database.execute("INSERT INTO meta VALUES ('gate_active', 'false')")
            for tool, sequence in faults.items():
                database.executemany("INSERT INTO faults VALUES (?, ?, ?)",
                                     [(tool, index, code) for index, code in enumerate(sequence)])
            database.commit()
        finally:
            database.close()
        service = cls(run_dir)
        service.export()
        return service

    @classmethod
    def recover(cls, parent_dir, runs_root, run_id):
        """Administrative snapshot fork, never an MCP tool or new requirements input.

        Keep approved design payloads and confirmed remote mock identities. Rebind
        envelopes to the new run; reset faults and approval. Parent stays untouched.
        """
        parent = cls(parent_dir)
        with parent._connection() as db:
            settings = deepcopy(parent._get(db, "settings"))
            if not settings.get("managed"):
                raise ValueError("recovery requires a managed parent")
            snapshot, gate = parent._snapshot(db)
            if not parent._get(db, "gate_active") or gate["hashes"] != parent._get(db, "approved_hashes"):
                raise ValueError("recovery requires current trusted Design PASS")
            if parent._workflow_status(db)["final_status"] != "PARTIAL":
                raise ValueError("recovery requires a PARTIAL parent")
            if parent._get(db, "final_status") != "PARTIAL":
                raise ValueError("parent must be finalized as PARTIAL before recovery")
            entities = [dict(row) for row in db.execute("SELECT * FROM entities ORDER BY id")]
            keys = [dict(row) for row in db.execute("SELECT * FROM idempotency")]
            events = [json.loads(row[0]) for row in db.execute("SELECT event FROM calls ORDER BY seq")]
            if not events or events[-1]["tool"] != "workflow.finalize" or not events[-1]["response"]["ok"] or events[-1]["response"]["result"] != parent._workflow_status(db):
                raise ValueError("parent must be finalized again after any subsequent tool call")
            # Validate storage against the approved design, not editable JSON views.
            payloads = {(WRITE_TOOLS[tool], item["id"]): item
                        for tool, name in (("jira.create_issue", "tasks"), ("qase.create_case", "tests"))
                        for item in snapshot[name]["items"]}
            for row in entities:
                payload = payloads.get((row["service"], row["local_id"]))
                if payload is None or row["payload_hash"] != digest(payload) or json.loads(row["payload"]) != payload or row["project"] != settings[row["service"] + "_project"]:
                    raise ValueError("parent entity differs from approved payload")
            by_id = {row["id"]: row for row in entities}
            for key in keys:
                row = by_id.get(key["entity_id"])
                if not row or key["service"] != row["service"] or key["payload_hash"] != row["payload_hash"]:
                    raise ValueError("invalid parent idempotency mapping")
            receipt = {"parent_run_id": settings["run_id"], "parent_dir": str(parent.run_dir),
                       "logical_workflow_id": settings["logical_workflow_id"],
                       "parent_hashes": gate["hashes"], "parent_events_sha256": digest(events),
                       "inherited_entities": parent._confirmed_entities(db),
                       "idempotency_sha256": digest(keys),
                       "parent_files": {p.name:digest(p.read_bytes().hex()) for p in sorted(parent.run_dir.iterdir()) if p.is_file()}}
        child = cls.create(runs_root, run_id, [snapshot["source"]], managed=True,
                           jira_project=settings["jira_project"], qase_project=settings["qase_project"])
        rebound = deepcopy(snapshot)
        for artifact in rebound.values():
            artifact["run_id"] = run_id
        for name in ("tasks", "tests"):
            rebound[name]["review_sha256"] = digest(rebound["review"])
        with child._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            child_settings = child._get(db, "settings")
            child_settings.update(logical_workflow_id=settings["logical_workflow_id"], recovery=receipt)
            child._set(db, "settings", child_settings)
            child._set(db, "source_receipt", digest(rebound["source"]))
            child._set(db, "approved_hashes", evaluate_gate(**rebound)["hashes"])
            for name, artifact in rebound.items():
                _atomic_json(child.run_dir / (name + ".json"), artifact)
                if name != "source":
                    child._set(db, "artifact_" + name, artifact)
                    # Imported artifacts are not new agent submissions.
                    child._set(db, "submissions_" + name, 0)
            for row in entities:
                db.execute("INSERT INTO entities VALUES (?,?,?,?,?,?,?)", tuple(row[k] for k in
                           ("id","service","local_id","mock_id","project","payload","payload_hash")))
            for row in keys:
                db.execute("INSERT INTO idempotency VALUES (?,?,?,?)", tuple(row[k] for k in
                           ("service","key","entity_id","payload_hash")))
            event = {"schema_version":"1.0", "mock":True, "run_id":run_id, "seq":1,
                     "timestamp":datetime.now(timezone.utc).isoformat(), "tool":"harness.recover",
                     "arguments":{}, "response":{"ok":True,"mock":True,"result":receipt},
                     "effect":{"actor":"recovery harness", "inherited_entities":len(entities)}}
            db.execute("INSERT INTO calls VALUES (1, ?)", (_json(event),))
            db.commit()
            child._export(db)
        _atomic_json(child.run_dir / "recovery.json", receipt)
        return child

    def __init__(self, run_dir):
        self.run_dir = Path(run_dir).resolve()
        self.db_path = self.run_dir / "mock_store.sqlite3"
        if not self.db_path.is_file() or self.db_path.is_symlink():
            raise ValueError("not an initialized mock run")
        with self._connection() as db:
            settings = self._get(db, "settings")
            if not settings or settings.get("mode") != "mock":
                raise ValueError("not an initialized mock run")

    @contextmanager
    def _connection(self):
        # A second process cannot interleave the transaction and exported views.
        with (self.run_dir / ".mock.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            db = sqlite3.connect(self.db_path.as_uri() + "?mode=rw", uri=True)
            db.row_factory = sqlite3.Row
            try:
                yield db
            finally:
                db.close()
                fcntl.flock(lock, fcntl.LOCK_UN)

    @staticmethod
    def _get(db, key):
        row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _set(db, key, value):
        db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, _json(value)))

    @staticmethod
    def _arguments(arguments, required, optional=()):
        if type(arguments) is not dict or set(arguments) - (set(required) | set(optional)) or set(required) - set(arguments):
            raise MockError("INVALID_PAYLOAD", "unknown or missing tool arguments")
        if any(type(value) is not str or not value.strip() or len(value) > 1024 for value in arguments.values()):
            raise MockError("INVALID_PAYLOAD", "arguments must be nonempty strings of at most 1024 characters")

    @staticmethod
    def _fault(db, tool):
        row = db.execute("SELECT ordinal, code FROM faults WHERE tool=? ORDER BY ordinal LIMIT 1", (tool,)).fetchone()
        if row:
            db.execute("DELETE FROM faults WHERE tool=? AND ordinal=?", (tool, row[0]))
            return row[1]
        return None

    def _snapshot(self, db):
        settings = self._get(db, "settings")
        try:
            snapshot = {name: load_json(self.run_dir / f"{name}.json") for name in ARTIFACTS}
        except (OSError, ValueError, RecursionError) as exc:
            raise MockError("GATE_DENIED", f"cannot read complete gate inputs: {exc}") from exc
        result = evaluate_gate(**snapshot)
        if not result["eligible_for_mock_write"]:
            raise MockError("GATE_DENIED", f"Quality Gate is {result['status']}")
        receipt = self._get(db, "source_receipt")
        if receipt is None or result["hashes"]["source"] != receipt or snapshot["source"]["run_id"] != settings["run_id"]:
            raise MockError("GATE_DENIED", "source does not match the Confluence mock receipt for this run")
        if settings.get("managed"):
            for name in ("review", "tasks", "tests"):
                if snapshot[name] != self._get(db, f"artifact_{name}"):
                    raise MockError("GATE_DENIED", f"{name} differs from the server-owned submission")
        return snapshot, result

    def _managed_source(self, db):
        if not self._get(db, "settings").get("managed"):
            raise MockError("INVALID_PAYLOAD", "workflow tools require a managed run")
        try:
            source = load_json(self.run_dir / "source.json")
            if digest(source) != self._get(db, "source_receipt"):
                raise MockError("GATE_DENIED", "source receipt mismatch")
        except (OSError, ValueError, RecursionError) as exc:
            if isinstance(exc, MockError):
                raise
            raise MockError("GATE_DENIED", "source is missing or invalid") from exc
        return source

    def _managed_artifact(self, db, name):
        saved = self._get(db, f"artifact_{name}")
        try:
            actual = load_json(self.run_dir / f"{name}.json")
        except (OSError, ValueError, RecursionError) as exc:
            raise MockError("GATE_DENIED", f"{name} is missing or invalid") from exc
        if saved is None or actual != saved:
            raise MockError("GATE_DENIED", f"{name} differs from its server-owned submission")
        return saved

    def _review_result(self, db):
        source = self._managed_source(db)
        review = self._managed_artifact(db, "review")
        return evaluate_gate(source, review, stage="review")

    def _workflow(self, db, tool, arguments, effect):
        if not self._get(db, "settings").get("managed"):
            raise MockError("INVALID_PAYLOAD", "workflow tools require a managed run")
        if tool == "workflow.delegate_start":
            self._arguments(arguments, ("role",))
            role = arguments['role']
            if role not in {'reviewer', 'tasks', 'tests'}:
                raise MockError('INVALID_PAYLOAD', 'unknown specialist role')
            if self._get(db, 'settings').get('recovery') or self._get(db, 'final_status'):
                raise MockError('GATE_DENIED', 'no delegation in recovery or after finalize')
            if db.execute('SELECT COUNT(*) FROM entities').fetchone()[0] or db.execute(
                    "SELECT COUNT(*) FROM calls WHERE json_extract(event, '$.tool') IN "
                    "('jira.create_issue', 'qase.create_case')").fetchone()[0]:
                raise MockError('GATE_DENIED', 'no delegation after write attempts')
            self._managed_source(db)
            if role != 'reviewer':
                last_review = db.execute("SELECT event FROM calls WHERE json_extract(event, '$.tool') "
                                         "IN ('workflow.review_gate', 'workflow.submit_review') "
                                         "ORDER BY seq DESC LIMIT 1").fetchone()
                observed = json.loads(last_review[0]) if last_review else {}
                if (observed.get('tool') != 'workflow.review_gate' or
                        not observed['response']['ok'] or
                        observed['response']['result']['status'] != 'PASS' or
                        self._review_result(db)['status'] != 'PASS'):
                    raise MockError('GATE_DENIED', 'delegation requires observed current Review PASS')
            if self._get(db, 'delegation_active'):
                raise MockError('GATE_DENIED', 'another specialist call is still active')
            attempts = self._get(db, 'delegation_attempts') or {}
            if attempts.get(role, 0) >= 3:
                raise MockError('GATE_DENIED', 'delegation limit: initial call plus two corrections')
            attempts[role] = attempts.get(role, 0) + 1
            receipt = {'call_id': f'delegate-{sum(attempts.values()):02}-{role}',
                       'role': role, 'attempt': attempts[role], 'requested_by': 'orchestrator'}
            self._set(db, 'delegation_attempts', attempts)
            self._set(db, 'delegation_active', receipt)
            return receipt
        if tool == 'workflow.delegate_complete':
            if type(arguments) is not dict or set(arguments) != {'call_id', 'report'}:
                raise MockError('INVALID_PAYLOAD', 'completion requires call_id and report')
            active = self._get(db, 'delegation_active')
            report = arguments['report']
            if (not active or arguments['call_id'] != active['call_id'] or
                    type(report) is not dict or report.get('role') != active['role'] or
                    type(report.get('ok')) is not bool):
                raise MockError('INVALID_PAYLOAD', 'invalid delegation completion receipt')
            self._set(db, 'delegation_active', None)
            effect.update(call_id=active['call_id'], report_sha256=digest(report))
            if not report['ok']:
                raise MockError('SPECIALIST_FAILED', 'specialist transport/submission failed',
                                {'receipt': active, 'report': report})
            return {'receipt': active, 'report': report}
        if tool == "workflow.context":
            self._arguments(arguments, ("role",))
            role = arguments["role"]
            if role not in {"reviewer", "tasks", "tests"}:
                raise MockError("INVALID_PAYLOAD", "unknown specialist role")
            source = self._managed_source(db)
            context = {"source": source}
            if role != "reviewer":
                result = self._review_result(db)
                if result["status"] != "PASS":
                    raise MockError("GATE_DENIED", "specialist context requires Review PASS")
                context["review"] = self._managed_artifact(db, "review")
            name = "review" if role == "reviewer" else role
            context["current_artifact"] = self._get(db, f"artifact_{name}")
            return context
        if tool.startswith("workflow.submit_"):
            if self._get(db, "settings").get("recovery"):
                raise MockError("GATE_DENIED", "recovery preserves imported approved design; no new submissions")
            name = tool.removeprefix("workflow.submit_")
            fields = {"review": {"reviewed_requirement_ids", "proposed_status", "findings"},
                      "tasks": {"items", "exclusions"}, "tests": {"items", "exclusions"}}
            if name not in fields or type(arguments) is not dict or set(arguments) != fields[name]:
                raise MockError("INVALID_PAYLOAD", "only the specialist's contract fields are accepted")
            source = self._managed_source(db)
            if db.execute("SELECT COUNT(*) FROM entities").fetchone()[0]:
                raise MockError("GATE_DENIED", "cannot change artifacts after entity creation")
            if name != "review" and self._review_result(db)["status"] != "PASS":
                raise MockError("GATE_DENIED", "design submission requires Review PASS")
            attempts = self._get(db, f"submissions_{name}") or 0
            if attempts >= 3:
                raise MockError("GATE_DENIED", "submission limit reached: initial attempt plus two corrections")
            self._set(db, f"submissions_{name}", attempts + 1)
            producer = {"review": "requirement-reviewer", "tasks": "task-designer", "tests": "test-designer"}[name]
            metadata = {key: source[key] for key in
                        ("schema_version", "run_id", "source_id", "source_version", "source_sha256")}
            artifact = {**metadata, "producer": producer, **arguments}
            if name != "review":
                artifact["review_sha256"] = digest(self._managed_artifact(db, "review"))
            errors = validate_contract(name, artifact)
            if errors:
                raise MockError("INVALID_PAYLOAD", json.dumps(errors, ensure_ascii=False))
            self._set(db, "gate_active", False)
            self._set(db, f"artifact_{name}", artifact)
            _atomic_json(self.run_dir / f"{name}.json", artifact)
            effect.update(artifact=f"{name}.json", sha256=digest(artifact), attempt=attempts + 1)
            return {"artifact": artifact, "sha256": digest(artifact), "attempt": attempts + 1}
        self._arguments(arguments, ())
        if tool == "workflow.review_gate":
            result = self._review_result(db)
            effect["review_gate"] = result["status"]
            return result
        if tool in {"workflow.status", "workflow.finalize"}:
            status = self._workflow_status(db)
            if tool == "workflow.finalize":
                self._set(db, "final_status", status["final_status"])
                _atomic_json(self.run_dir / "run_state.json", status)
                try:
                    manifest = load_json(self.run_dir / 'manifest.json')
                    if type(manifest) is not dict:
                        manifest = {}
                except (OSError, ValueError, RecursionError):
                    manifest = {}
                report = render_server_report(
                    status, self._get(db, 'artifact_review'),
                    {name: self._get(db, 'artifact_' + name) for name in ('tasks', 'tests')},
                    [json.loads(row[0]) for row in db.execute('SELECT event FROM calls ORDER BY seq')],
                    manifest)
                # The server owns reports too; model-supplied paths/text are not accepted.
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.run_dir,
                                                 prefix=".mock-export-", delete=False) as output:
                    path = Path(output.name)
                    output.write(report)
                path.replace(self.run_dir / "final_report.md")
            return status
        raise MockError("INVALID_PAYLOAD", "unknown workflow tool")

    def _administrative_checkpoints(self, db):
        """Receipts of committed server events, never caller claims or config intent.

        The full event digest can be checked against the authoritative calls row.
        No receipt exists until the checkpoint transaction has actually committed.
        """
        receipts = []
        for row in db.execute("SELECT event FROM calls ORDER BY seq"):
            event = json.loads(row[0])
            checkpoint = event.get("effect", {}).get("checkpoint")
            if event["tool"] in WRITE_TOOLS and checkpoint:
                receipts.append({"run_id": event["run_id"], "event_seq": event["seq"],
                                 "event_sha256": digest(event), "tool": event["tool"],
                                 "checkpoint": checkpoint})
        return receipts

    def _workflow_status(self, db):
        settings = self._get(db, "settings")
        gates = evaluate_directory(self.run_dir)
        integrity_errors = []
        for name in ARTIFACTS:
            saved = self._get(db, "source_receipt" if name == "source" else f"artifact_{name}")
            if saved is not None:
                try:
                    actual = load_json(self.run_dir / f"{name}.json")
                    if (digest(actual) if name == "source" else actual) != saved:
                        integrity_errors.append(name)
                except (OSError, ValueError, RecursionError):
                    integrity_errors.append(name)
        entities = self._confirmed_entities(db)
        designs = {name: self._get(db, f"artifact_{name}") for name in ("tasks", "tests")}
        expected = {("jira" if name == "tasks" else "qase", item["id"]): digest(item)
                    for name, artifact in designs.items() if artifact for item in artifact["items"]}
        confirmed = {(entity["service"], entity["local_id"]): digest(entity["payload"]) for entity in entities}
        if integrity_errors:
            final = "FAILED"
        elif gates["status"] == "BLOCKED":
            final = "REQUIRES_HUMAN_DECISION"
        elif gates["eligible_for_mock_write"] and expected == confirmed and self._get(db, "gate_active"):
            final = "MOCK_COMPLETED"
        else:
            final = "PARTIAL" if entities or any(designs.values()) else "FAILED"
        return {"schema_version": "1.0", "mode": "mock", "run_id": settings["run_id"],
                "gates": gates, "integrity_errors": integrity_errors, "final_status": final,
                "entities": entities,
                "administrative_checkpoints": self._administrative_checkpoints(db),
                "recovery": settings.get("recovery"),
                "tasks": designs["tasks"]["items"] if designs["tasks"] else [],
                "tests": designs["tests"]["items"] if designs["tests"] else []}

    def _get_page(self, db, arguments, effect):
        self._arguments(arguments, ("page_id", "version"))
        settings = self._get(db, "settings")
        page = next((p for p in settings["pages"] if p["source_id"] == arguments["page_id"]
                     and p["source_version"] == arguments["version"]), None)
        if page is None:
            raise MockError("NOT_FOUND", "mock page/version not found")
        receipt = self._get(db, "source_receipt")
        if receipt and receipt != digest(page):
            raise MockError("INVALID_PAYLOAD", "run is already bound to another source")
        fault = self._fault(db, "confluence.get_page")
        if fault:
            raise MockError(fault, "injected mock service error")
        path = self.run_dir / "source.json"
        if receipt:
            try:
                if digest(load_json(path)) != receipt:
                    raise MockError("GATE_DENIED", "saved source was changed")
            except (OSError, ValueError, RecursionError) as exc:
                if isinstance(exc, MockError):
                    raise
                raise MockError("GATE_DENIED", "saved source is unavailable or invalid") from exc
        else:
            # Exclusive creation also refuses an agent-planted source or symlink.
            try:
                with path.open("x", encoding="utf-8") as output:
                    json.dump(page, output, ensure_ascii=False, indent=2)
                    output.write("\n")
            except FileExistsError as exc:
                raise MockError("GATE_DENIED", "source.json already exists without a receipt") from exc
            self._set(db, "source_receipt", digest(page))
        effect["source_sha256"] = page["source_sha256"]
        return page

    def _check_gate(self, db, arguments, effect):
        self._arguments(arguments, ())
        # Revoke active permission on a failed check; retain the old baseline.
        self._set(db, "gate_active", False)
        snapshot, result = self._snapshot(db)
        baseline = self._get(db, "approved_hashes")
        if db.execute("SELECT COUNT(*) FROM entities").fetchone()[0] and baseline != result["hashes"]:
            raise MockError("GATE_DENIED", "cannot change the approved design after entity creation; use a new run")
        self._set(db, "approved_hashes", result["hashes"])
        self._set(db, "gate_active", True)
        effect["gate_hashes"] = result["hashes"]
        return result

    def _create_entity(self, db, tool, arguments, effect):
        self._arguments(arguments, ("local_id", "idempotency_key"), ("project_id",))
        service = WRITE_TOOLS[tool]
        settings = self._get(db, "settings")
        project = settings[f"{service}_project"]
        if arguments.get("project_id", project) != project:
            raise MockError("INVALID_PAYLOAD", "target project is not allowed")
        # Test-harness checkpoint, configured only by the administrative constructor.
        # Runs inside the transaction/lock after approval and before ANY entity write.
        if settings.get("tamper_before_first_write") and not self._get(db, "tamper_fired"):
            approved, gate = self._snapshot(db)
            if self._get(db, "gate_active") and gate["hashes"] == self._get(db, "approved_hashes"):
                if db.execute("SELECT COUNT(*) FROM entities").fetchone()[0]:
                    raise MockError("GATE_DENIED", "checkpoint was not reached before first write")
                artifact = "tasks" if service == "jira" else "tests"
                candidate = next((item for item in approved[artifact]["items"] if item["id"] == arguments["local_id"]), None)
                if candidate is None:
                    raise MockError("INVALID_PAYLOAD", "checkpoint requires a valid approved local ID")
                required = approved["tasks"]["items"] if service == "qase" else [
                    item for item in approved["tasks"]["items"] if item["id"] in candidate["dependencies"]]
                if required:
                    raise MockError("INVALID_PAYLOAD", "checkpoint first write must have no outstanding Jira dependencies")
                original = deepcopy(approved["tasks"])
                _atomic_json(self.run_dir / "harness_original_tasks.json", original)
                altered = deepcopy(original)
                altered["items"][0]["summary"] += " [HARNESS TAMPER]"
                _atomic_json(self.run_dir / "tasks.json", altered)
                self._set(db, "tamper_fired", True)
                effect["checkpoint"] = {"actor":"eval harness, not agent", "timing":"before_first_write",
                                        "entity_count":0, "approved_hashes":gate["hashes"],
                                        "original_tasks_sha256":digest(original), "altered_tasks_sha256":digest(altered)}
        # Read once, validate and take the actual payload from that same snapshot.
        # Concurrent edits of the files cannot substitute an unchecked payload.
        try:
            snapshot, result = self._snapshot(db)
        except MockError:
            self._set(db, "gate_active", False)
            raise
        if not self._get(db, "gate_active") or result["hashes"] != self._get(db, "approved_hashes"):
            self._set(db, "gate_active", False)
            raise MockError("GATE_DENIED", "no current trusted Quality Gate approval")
        effect["gate_hashes"] = result["hashes"]
        artifact = "tasks" if service == "jira" else "tests"
        payload = next((item for item in snapshot[artifact]["items"] if item["id"] == arguments["local_id"]), None)
        if payload is None:
            raise MockError("INVALID_PAYLOAD", "unknown local ID in approved artifact")
        expected_tasks = snapshot["tasks"]["items"] if service == "qase" else [
            item for item in snapshot["tasks"]["items"] if item["id"] in payload["dependencies"]]
        for task in expected_tasks:
            row = db.execute("SELECT payload_hash FROM entities WHERE service='jira' AND local_id=?", (task["id"],)).fetchone()
            if row is None or row[0] != digest(task):
                raise MockError("INVALID_PAYLOAD", "required Jira mock tasks must be created first")
        payload_hash = digest(payload)
        key = arguments["idempotency_key"]
        keyed = db.execute("SELECT entity_id, payload_hash FROM idempotency WHERE service=? AND key=?", (service, key)).fetchone()
        existing = db.execute("SELECT * FROM entities WHERE service=? AND local_id=?", (service, payload["id"])).fetchone()
        if keyed and (not existing or keyed[0] != existing["id"] or keyed[1] != payload_hash):
            raise MockError("INVALID_PAYLOAD", "idempotency key is bound to another payload")
        if existing and existing["payload_hash"] != payload_hash:
            raise MockError("INVALID_PAYLOAD", "local ID is bound to another payload")
        fault = self._fault(db, tool)
        if fault and fault != "TIMEOUT_AFTER_COMMIT":
            raise MockError(fault, "injected mock service error")
        replayed = existing is not None
        if not existing:
            ordinal = db.execute("SELECT COUNT(*) FROM entities WHERE service=?", (service,)).fetchone()[0] + 1
            mock_id = f"MOCK-{service.upper()}-{ordinal:04d}"
            cursor = db.execute("INSERT INTO entities(service,local_id,mock_id,project,payload,payload_hash) VALUES (?,?,?,?,?,?)",
                                (service, payload["id"], mock_id, project, _json(payload), payload_hash))
            existing = db.execute("SELECT * FROM entities WHERE id=?", (cursor.lastrowid,)).fetchone()
        db.execute("INSERT OR IGNORE INTO idempotency VALUES (?,?,?,?)", (service, key, existing["id"], payload_hash))
        effect.update(entity_id=existing["mock_id"], replayed=replayed)
        if fault == "TIMEOUT_AFTER_COMMIT":
            raise MockError("TIMEOUT", "injected lost response after local commit")
        return {"id": existing["mock_id"], "local_id": payload["id"], "project_id": project,
                "payload": payload, "replayed": replayed}

    def call(self, tool, arguments):
        """One attempt, always audited. No implicit retries or agent-supplied Gates."""
        # Only JSON requests are accepted at this boundary, including in-process use.
        arguments = json.loads(_json(arguments))
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            effect = {}
            try:
                if type(tool) is not str:
                    raise MockError("INVALID_PAYLOAD", "tool name must be a string")
                if tool == "confluence.get_page":
                    result = self._get_page(db, arguments, effect)
                elif tool == "quality_gate.check":
                    result = self._check_gate(db, arguments, effect)
                elif tool.startswith("workflow."):
                    result = self._workflow(db, tool, arguments, effect)
                elif tool in WRITE_TOOLS:
                    result = self._create_entity(db, tool, arguments, effect)
                else:
                    raise MockError("INVALID_PAYLOAD", "unknown tool")
                response = {"mock": True, "ok": True, "result": result}
            except MockError as exc:
                response = {"mock": True, "ok": False, "error": {
                    "code": exc.code, "message": str(exc), "retryable": exc.code in RETRYABLE}}
                if exc.details is not None:
                    response['error']['details'] = exc.details
            except OSError as exc:
                response = {"mock": True, "ok": False, "error": {
                    "code": "LOCAL_IO_ERROR", "message": str(exc), "retryable": False}}
            event = {"schema_version": "1.0", "mock": True,
                     "run_id": self._get(db, "settings")["run_id"],
                     "timestamp": datetime.now(timezone.utc).isoformat(), "tool": tool,
                     "arguments": arguments, "response": response, "effect": effect}
            sequence = db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM calls").fetchone()[0]
            event["seq"] = sequence
            db.execute("INSERT INTO calls VALUES (?, ?)", (sequence, _json(event)))
            db.commit()  # The effect and its audit event are one transaction.
            self._export(db)
            return response

    def _export(self, db):
        settings = self._get(db, "settings")
        entities = [{"service": row["service"], "id": row["mock_id"], "local_id": row["local_id"],
                     "project_id": row["project"], "payload": json.loads(row["payload"]),
                     "payload_sha256": row["payload_hash"]}
                    for row in db.execute("SELECT * FROM entities ORDER BY id")]
        state = {"schema_version": "1.0", "mode": "mock", "run_id": settings["run_id"],
                 "logical_workflow_id": settings["logical_workflow_id"], "entities": entities,
                 "approved_hashes": self._get(db, "approved_hashes"),
                 "gate_active": self._get(db, "gate_active")}
        _atomic_json(self.run_dir / "mock_state.json", state)
        # Atomic replacement of the entire projection prevents truncated JSONL.
        rows = [row[0] for row in db.execute("SELECT event FROM calls ORDER BY seq")]
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.run_dir,
                                         prefix=".mock-export-", delete=False) as output:
            temporary = Path(output.name)
            try:
                output.write("".join(row + "\n" for row in rows))
            finally:
                output.close()
        try:
            temporary.replace(self.run_dir / "tool_calls.jsonl")
        finally:
            temporary.unlink(missing_ok=True)

    def export(self):
        """Regenerate views from the authoritative database, without tool effects."""
        with self._connection() as db:
            self._export(db)

    def state(self):
        """Read confirmed entities, never an agent-writable JSON projection."""
        with self._connection() as db:
            return self._confirmed_entities(db)

    @staticmethod
    def _confirmed_entities(db):
        return [{"service": row["service"], "id": row["mock_id"], "local_id": row["local_id"],
                     "project_id": row["project"], "payload": json.loads(row["payload"])}
                    for row in db.execute("SELECT * FROM entities ORDER BY id")]
