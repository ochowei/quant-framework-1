"""Rebuild repository coverage from the current run's independent test reports."""

import json
from collections import Counter
from pathlib import Path

from .evidence import criterion_key, strict_object, subject_commit
from .traceability import (
    TEST_METHODS,
    build_report,
    case_key,
    feature_cases,
    load_inventory,
    lock_digest,
    validate_reference,
)


def environment_items(report, expected, requirements):
    """Resolve serialized scenario identities against this environment's inventory."""
    items, started = {}, {}
    for node, entry in report["tests"].items():
        ids = entry["ids"]
        if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
            raise ValueError(f"invalid test references in {node}")
        for ident in ids:
            validate_reference(ident, requirements)
        phases = entry["phases"]
        if phases.keys() - {"setup", "call", "teardown"} or any(
            value not in {"passed", "failed", "skipped", "xfail"}
            for value in phases.values()
        ):
            raise ValueError(f"invalid test phases in {node}")
        key = entry["case"]
        if entry["method"] == "gherkin":
            path, line, pairs, tags = key
            key = case_key(path, line, dict(pairs), tags)
            if key not in expected or set(tags) != set(ids):
                raise ValueError(f"unexpected Scenario in {node}")
        elif entry["method"] != "pytest" or key is not None:
            raise ValueError(f"invalid test method in {node}")
        if entry.get("scenario_started"):
            if key is None:
                raise ValueError(f"invalid Scenario execution in {node}")
            started[node] = key
        items[node] = {**entry, "case": key}
    return items, started


def read_report(path, scope, commit, run, directory, requirements, criteria):
    if path.is_symlink():
        raise ValueError("evidence report must be a regular file")
    report = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=strict_object
    )
    pinned = lock_digest(directory)
    if not pinned or (
        report["framework"],
        report["commit"],
        report["run"],
        report["lock_sha256"],
    ) != (scope, commit, run, pinned):
        raise ValueError("report scope, candidate, run, or lock does not match")
    active = {key: value for key, value in requirements.items() if not value["retired"]}
    if report["requirements"].keys() != active.keys():
        raise ValueError("report Requirement inventory does not match candidate")
    for ident, definition in active.items():
        row = report["requirements"][ident]
        if row["definition"] != definition or [
            criterion_key(c) for c in row["criteria"]
        ] != [criterion_key(c) for c in criteria[ident]]:
            raise ValueError(f"report definition or criteria do not match {ident}")
    if type(report["pytest_exit_before_gate"]) is not int or not isinstance(
        report["gate_errors"], list
    ):
        raise ValueError("invalid pytest outcome")
    return report


def combine(root, root_report, output, frameworks, run):
    commit = subject_commit(root)
    if not run:
        raise ValueError("verification run identity is required")
    requirements, criteria, features = load_inventory(root)
    state = {
        "requirements": requirements,
        "criteria": criteria,
        "expected": Counter(),
        "labels": {},
        "deferred": [],
        "items": {},
        "started": {},
        "errors": [],
        "non_test_evidence": {},
    }
    frames = {
        path.parts[1] for path in map(Path, features) if path.parts[0] == "frameworks"
    }
    if frames - frameworks.keys():
        state["errors"].append("Scenario inventory includes an unregistered Framework")
    sources = [(None, root, root_report, "PASS")]
    sources.extend(
        (name, root / "frameworks" / name, output / f"{name}.json", status)
        for name, status in frameworks.items()
    )
    for scope, directory, path, runner_status in sources:
        name = scope or "root"
        labels = [
            (key, label)
            for feature, tree in features.items()
            if (feature.split("/")[1] if feature.startswith("frameworks/") else None)
            == scope
            for key, label in feature_cases(feature, tree, requirements)[0]
        ]
        expected = Counter(key for key, _ in labels)
        state["expected"].update(expected)
        state["labels"].update(labels)
        try:
            report = read_report(
                path, scope, commit, run, directory, requirements, criteria
            )
            items, started = environment_items(report, expected, requirements)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            state["errors"].append(f"{name}: invalid or unavailable report ({exc})")
            continue
        state["items"].update(
            {
                f"{Path(directory).relative_to(root)}/{node}": v
                for node, v in items.items()
            }
        )
        state["started"].update(
            {
                f"{Path(directory).relative_to(root)}/{node}": k
                for node, k in started.items()
            }
        )
        if (
            report["pytest_exit_before_gate"]
            or report["gate_errors"]
            or runner_status != "PASS"
        ):
            state["errors"].append(f"{name}: required verification did not pass")
        if scope is None:
            state["non_test_evidence"].update(
                (criterion_key(row), row["evidence"])
                for value in report["requirements"].values()
                for row in value["criteria"]
                if row["method"] not in TEST_METHODS and "evidence" in row
            )
    report = build_report(state)
    report["commit"] = commit
    report["run"] = run
    report["scope"] = (
        "candidate repository requirements across root and Framework environments"
    )
    failures = list(report["errors"])
    if report["counts"]["T"] != report["counts"]["A"]:
        failures.append("Incomplete mandatory traceability")
    if report["missing_scenarios"] or report["excess_scenarios"]:
        failures.append("Incomplete or duplicate Scenario evidence")
    failures.extend(
        f"Required marked test without PASS: {node} ({entry['status']})"
        for node, entry in report["tests"].items()
        if entry["status"] != "PASS"
    )
    report["gate_errors"] = failures
    return report
