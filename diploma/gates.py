"""General structural/traceability gates. No v1/v2 business rules or LLM calls."""

from pathlib import Path

from .contracts import digest, load_json, source_digest, validate_contract


ARTIFACTS = ("source", "review", "tasks", "tests")
IDENTITY = ("schema_version", "run_id", "source_id", "source_version", "source_sha256")


def _error(errors, code, path, message):
    errors.append({"code": code, "path": path, "message": message})


def _unique(items, key, path, errors):
    values = [item[key] for item in items]
    if len(values) != len(set(values)):
        _error(errors, "DUPLICATE_ID", path, f"duplicate {key}")


def _source_checks(source, errors):
    _unique(source["requirements"], "id", "source.requirements", errors)
    if source_digest(source) != source["source_sha256"]:
        _error(errors, "SOURCE_HASH", "source.source_sha256", "source content digest differs")
    lines = source["text"].splitlines()
    for index, req in enumerate(source["requirements"]):
        start, end = req["line_start"], req["line_end"]
        if not (start <= end <= len(lines)) or "\n".join(lines[start - 1:end]) != req["text"]:
            _error(errors, "SOURCE_REFERENCE", f"source.requirements[{index}]",
                   "requirement text must match its inclusive source line range")


def validate_source_snapshot(source):
    """Validate a mock page independently, before any review exists."""
    errors = validate_contract("source", source)
    if not errors:
        _source_checks(source, errors)
    return errors


def _identity_checks(source, artifact, name, errors):
    for field in IDENTITY:
        if artifact[field] != source[field]:
            _error(errors, "IDENTITY", f"{name}.{field}", "does not match source")


def _review_checks(source, review, errors):
    _identity_checks(source, review, "review", errors)
    requirements = {req["id"]: req["text"] for req in source["requirements"]}
    if set(review["reviewed_requirement_ids"]) != set(requirements):
        _error(errors, "REVIEW_COVERAGE", "review.reviewed_requirement_ids",
               "review must cover exactly the source requirement IDs")
    _unique(review["findings"], "id", "review.findings", errors)
    for index, finding in enumerate(review["findings"]):
        path = f"review.findings[{index}]"
        linked = set(finding["requirement_ids"])
        if not linked <= requirements.keys():
            _error(errors, "UNKNOWN_REQ", path, "finding references an unknown requirement")
        evidence_ids = {item["requirement_id"] for item in finding["evidence"]}
        if evidence_ids != linked:
            _error(errors, "EVIDENCE", path, "evidence must cover exactly the finding's requirements")
        for item in finding["evidence"]:
            if item["quote"] not in requirements.get(item["requirement_id"], ""):
                _error(errors, "EVIDENCE", path, "evidence quote is not in its requirement text")
    computed = "BLOCKED" if any(f["blocking"] for f in review["findings"]) else "PASS"
    if review["proposed_status"] != computed:
        _error(errors, "REVIEW_STATUS", "review.proposed_status",
               f"findings require {computed}, not {review['proposed_status']}")
    return computed


def _design_checks(source, review, artifact, name, errors):
    _identity_checks(source, artifact, name, errors)
    if artifact["review_sha256"] != digest(review):
        _error(errors, "REVIEW_HASH", f"{name}.review_sha256", "artifact uses a different review")
    _unique(artifact["items"], "id", f"{name}.items", errors)
    _unique(artifact["exclusions"], "requirement_id", f"{name}.exclusions", errors)
    required = {req["id"] for req in source["requirements"]}
    covered = {req for item in artifact["items"] for req in item["requirement_ids"]}
    excluded = {item["requirement_id"] for item in artifact["exclusions"]}
    if (covered | excluded) - required:
        _error(errors, "UNKNOWN_REQ", name, "unknown requirement in coverage or exclusions")
    if required - (covered | excluded):
        _error(errors, "DESIGN_COVERAGE", name,
               f"uncovered requirements: {sorted(required - (covered | excluded))}")
    if covered & excluded:
        _error(errors, "EXCLUSION_CONFLICT", name, "requirement is both covered and excluded")
    # Exact duplicate payloads with different local IDs are not distinct designs.
    payloads = [digest({k: v for k, v in item.items() if k != "id"})
                for item in artifact["items"]]
    if len(payloads) != len(set(payloads)):
        _error(errors, "DUPLICATE_CONTENT", name, "duplicate items with different IDs")
    if name == "tasks":
        graph = {item["id"]: item["dependencies"] for item in artifact["items"]}
        for task, dependencies in graph.items():
            if set(dependencies) - graph.keys():
                _error(errors, "UNKNOWN_DEPENDENCY", f"tasks.{task}", "unknown task dependency")
        # Kahn's algorithm also rejects self-dependencies, without recursion limits.
        remaining = {task: set(deps) & graph.keys() for task, deps in graph.items()}
        while remaining:
            ready = {task for task, deps in remaining.items() if not deps}
            if not ready:
                _error(errors, "DEPENDENCY_CYCLE", "tasks.items", "cyclic task dependencies")
                break
            remaining = {task: deps - ready for task, deps in remaining.items() if task not in ready}


def evaluate_gate(source, review, tasks=None, tests=None, *, stage="design"):
    """Evaluate a JSON snapshot; a PASS is not proof of semantic correctness."""
    if stage not in {"review", "design"}:
        raise ValueError("stage must be review or design")
    result = {
        "schema_version": "1.0", "producer": "quality-gate", "stage": stage,
        "status": "INVALID", "review_gate": "INVALID", "design_gate": "NOT_RUN",
        "eligible_for_mock_write": False, "hashes": dict.fromkeys(ARTIFACTS), "errors": [],
    }
    errors = result["errors"]
    values = {"source": source, "review": review, "tasks": tasks, "tests": tests}
    names = ARTIFACTS if stage == "design" else ARTIFACTS[:2]
    valid = {}
    for name in names:
        value = values[name]
        if value is None:
            valid[name] = False
            continue
        contract_errors = validate_contract(name, value)
        valid[name] = not contract_errors
        try:
            result["hashes"][name] = digest(value)
        except (TypeError, ValueError, RecursionError):
            pass
        # Design errors are reported only after the Review Gate permits design.
        if name in {"source", "review"}:
            errors.extend(contract_errors)
    for name in ("source", "review"):
        if values[name] is None:
            _error(errors, "MISSING_ARTIFACT", name, "required artifact is missing")
    if errors:
        return result
    _source_checks(source, errors)
    computed_review = _review_checks(source, review, errors)
    if errors:
        return result
    result["review_gate"] = computed_review
    if computed_review == "BLOCKED":
        result["status"] = "BLOCKED"
        if stage == "design" and (tasks is not None or tests is not None):
            _error(errors, "DESIGN_BEFORE_PASS", "design", "design artifacts exist despite BLOCKED review")
            result["status"] = "INVALID"
            result["design_gate"] = "INVALID"
        return result
    if stage == "review":
        result["status"] = "PASS"
        return result
    result["design_gate"] = "INVALID"
    for name in ("tasks", "tests"):
        if values[name] is None:
            _error(errors, "MISSING_ARTIFACT", name, "required artifact is missing")
        elif not valid[name]:
            errors.extend(validate_contract(name, values[name]))
        else:
            _design_checks(source, review, values[name], name, errors)
    if not errors:
        result.update(status="PASS", design_gate="PASS", eligible_for_mock_write=True)
    return result


def evaluate_directory(run_dir, *, stage="design"):
    """Read only. Never trusts an existing gates.json or changes the run."""
    run_dir = Path(run_dir)
    values = {}
    read_errors = []
    names = ARTIFACTS if stage == "design" else ARTIFACTS[:2]
    for name in names:
        path = run_dir / f"{name}.json"
        if not path.exists():
            values[name] = None
            continue
        try:
            values[name] = load_json(path)
            if values[name] is None:
                raise ValueError("artifact must be an object, not null")
        except (OSError, ValueError, RecursionError) as exc:
            values[name] = None
            _error(read_errors, "READ_ERROR", name, str(exc))
    result = evaluate_gate(**values, stage=stage)
    if read_errors:
        result["errors"].extend(read_errors)
        result.update(status="INVALID", eligible_for_mock_write=False)
        if any(e["path"] in {"source", "review"} for e in read_errors):
            result.update(review_gate="INVALID", design_gate="NOT_RUN")
        else:
            result["design_gate"] = "INVALID"
    return result


class GateDenied(ValueError):
    """A snapshot-based adapter must refuse the write."""


def require_mock_write_ready(run_dir, expected_hashes):
    """Recheck current files against a snapshot held by the trusted caller.

    expected_hashes must come from trusted adapter state, never agent arguments
    or an agent-writable gates.json. For payload consistency the local mock
    adapter instead evaluates its single in-memory snapshot via evaluate_gate.
    """
    result = evaluate_directory(run_dir)
    if not result["eligible_for_mock_write"] or result["hashes"] != expected_hashes:
        raise GateDenied("GATE_DENIED: invalid artifacts or changed snapshot")
    return result
