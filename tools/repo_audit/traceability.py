"""Generate candidate traceability from actual pytest collection and execution."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from tools.repo_audit.evidence import (
    criterion_key,
    load_reviewed_evidence,
    subject_commit,
)
from tools.repo_audit.paths import candidate_paths
from tools.repo_audit.specifications import (
    REQUIREMENT_ID,
    is_specification,
    parse_specification,
)

STATE = pytest.StashKey[dict]()
ID_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")
TEST_METHODS = {"pytest", "gherkin"}


def is_feature(path):
    parts = path.parts
    return path.suffix == ".feature" and (
        parts[0] == "features"
        or (
            len(parts) >= 4
            and parts[0] in {"libs", "frameworks"}
            and parts[2] == "features"
        )
    )


def load_inventory(root, framework=None):
    """Use the same selected candidate paths as the repository checker."""
    requirements = {}
    criteria = defaultdict(list)
    features = {}
    for rel in sorted(candidate_paths(root)):
        if not (is_specification(rel) or is_feature(rel)):
            continue
        path = root / rel
        if path.is_dir() and not path.is_symlink():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f"unsafe verification path: {rel}")
        text = path.read_text(encoding="utf-8")
        if is_specification(rel):
            definitions, declared, errors = parse_specification(text)
            if errors:
                raise ValueError(f"{rel}: {errors}")
            for entry in definitions:
                ident = entry["id"]
                if ident in requirements:
                    raise ValueError(f"duplicate Requirement ID {ident}")
                requirements[ident] = {**entry, "path": rel.as_posix()}
            for entry in declared:
                criteria[entry["id"]].append({**entry, "path": rel.as_posix()})
        elif framework is None or rel.parts[:2] == ("frameworks", framework):
            from gherkin.parser import Parser

            features[rel.as_posix()] = Parser().parse(text)["feature"]
    for ident in criteria:
        validate_reference(ident, requirements)
    for ident, entry in requirements.items():
        if entry["mandatory"] and not criteria[ident]:
            raise ValueError(f"missing acceptance criterion for {ident}")
    return requirements, criteria, features


def validate_reference(ident, requirements):
    if not isinstance(ident, str) or not REQUIREMENT_ID.fullmatch(ident):
        raise ValueError(f"invalid Requirement reference {ident!r}")
    if ident not in requirements:
        raise ValueError(f"unknown Requirement ID {ident}")
    if requirements[ident]["retired"]:
        raise ValueError(f"retired Requirement ID {ident}")


def feature_cases(path, feature, requirements):
    """Expand AST scenarios to exact row contexts and effective Requirement tags."""
    cases = []
    names = set()
    example_marks = set()

    def tags(node):
        result = set()
        for tag in node.get("tags", []):
            name = tag["name"].removeprefix("@")
            if ID_LIKE.fullmatch(name):
                validate_reference(name, requirements)
                result.add(name)
        return result

    def walk(children, inherited):
        for child in children:
            if "rule" in child:
                rule = child["rule"]
                walk(rule["children"], inherited | tags(rule))
            elif "scenario" in child:
                scenario = child["scenario"]
                name = scenario["name"]
                if name in names:
                    raise ValueError(f"{path}: duplicate Scenario name {name}")
                names.add(name)
                effective = inherited | tags(scenario)
                examples = scenario.get("examples", [])
                rows = []
                if examples:
                    for example in examples:
                        extra = tags(example)
                        example_marks.update(extra)
                        header = example.get("tableHeader", {}).get("cells", [])
                        keys = [cell["value"] for cell in header]
                        for row in example.get("tableBody", []):
                            values = [cell["value"] for cell in row["cells"]]
                            if len(keys) != len(values) or len(set(keys)) != len(keys):
                                raise ValueError(f"{path}: invalid Examples row")
                            rows.append(
                                (
                                    dict(zip(keys, values, strict=True)),
                                    effective | extra,
                                )
                            )
                    if not rows:
                        raise ValueError(
                            f"{path}: Scenario Outline has no Examples rows"
                        )
                else:
                    rows.append(({}, effective))
                for context, ids in rows:
                    if not ids:
                        raise ValueError(f"{path}: untagged Scenario {name}")
                    key = case_key(path, scenario["location"]["line"], context, ids)
                    cases.append((key, name))

    walk(feature["children"], tags(feature))
    if not cases:
        raise ValueError(f"{path}: no Scenarios")
    return cases, example_marks


def case_key(path, line, context, ids):
    return (path, line, tuple(sorted(context.items())), tuple(sorted(ids)))


@pytest.hookimpl(optionalhook=True, tryfirst=True)
def pytest_bdd_apply_tag(tag, function):
    if REQUIREMENT_ID.fullmatch(tag):
        pytest.mark.requirement(tag)(function)
        return True
    return None


def pytest_addoption(parser):
    parser.addoption(
        "--verify-scenarios",
        "--verify-pilot-scenarios",
        action="store_true",
        dest="verify_scenarios",
        help="Require actual passing executions of every in-scope Scenario row.",
    )
    parser.addoption("--traceability-report", default=None)
    parser.addoption("--traceability-repository", default=None)
    parser.addoption("--traceability-framework", default=None)
    parser.addoption("--require-complete-traceability", action="store_true")
    parser.addoption("--non-test-evidence", default=None)
    parser.addoption("--reviewed-evidence-sha256", default=None)
    parser.addoption("--require-complete-verification", action="store_true")


def pytest_configure(config):
    if not any(
        config.getoption(option)
        for option in (
            "verify_scenarios",
            "traceability_report",
            "require_complete_traceability",
            "non_test_evidence",
            "reviewed_evidence_sha256",
            "require_complete_verification",
        )
    ):
        return
    framework = config.getoption("traceability_framework")
    repository = config.getoption("traceability_repository")
    root = Path(repository).resolve() if repository else config.rootpath.resolve()
    config.addinivalue_line(
        "markers", "requirement(*ids): formal Requirement references"
    )
    try:
        if framework is not None and (
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", framework)
            or not repository
            or config.rootpath.resolve() != root / "frameworks" / framework
        ):
            raise ValueError("invalid independent Framework verification scope")
        if repository and framework is None:
            raise ValueError("repository override requires Framework scope")
        requirements, criteria, features = load_inventory(root, framework)
        expected = Counter()
        labels = {}
        deferred = []
        for path, feature in features.items():
            cases, marks = feature_cases(path, feature, requirements)
            for mark in marks:
                config.addinivalue_line(
                    "markers", f"{mark}: Gherkin Examples Requirement"
                )
            if framework is None and path.startswith("frameworks/"):
                deferred.append(path)
                continue
            for key, name in cases:
                expected[key] += 1
                labels[key] = name
    except (OSError, ValueError, KeyError, ImportError) as exc:
        raise pytest.UsageError(f"cannot load traceability inventory: {exc}") from exc
    evidence_errors = []
    initial_commit = None
    if config.getoption("non_test_evidence") or config.getoption(
        "reviewed_evidence_sha256"
    ):
        try:
            if framework is not None:
                raise ValueError("non-test evidence import requires root environment")
            initial_commit = subject_commit(root)
        except (OSError, ValueError) as exc:
            evidence_errors.append(str(exc))
    config.stash[STATE] = {
        "root": root,
        "framework": framework,
        "requirements": requirements,
        "criteria": criteria,
        "expected": expected,
        "labels": labels,
        "deferred": deferred,
        "items": {},
        "started": {},
        "errors": evidence_errors,
        "initial_commit": initial_commit,
        "non_test_evidence": {},
    }


def item_ids(item, bdd=False):
    ids = set()
    for mark in item.iter_markers("requirement"):
        if not mark.args or mark.kwargs:
            raise ValueError(f"{item.nodeid}: invalid requirement marker")
        for ident in mark.args:
            if not isinstance(ident, str):
                raise TypeError(
                    f"{item.nodeid}: invalid Requirement reference {ident!r}"
                )
            ids.add(ident)
    if bdd:
        ids.update(
            mark.name
            for mark in item.iter_markers()
            if REQUIREMENT_ID.fullmatch(mark.name)
        )
    return ids


def relative_feature(config, filename):
    return Path(filename).resolve().relative_to(config.stash[STATE]["root"]).as_posix()


def item_case(item, template, ids):
    context = getattr(item, "callspec", None)
    context = context.params.get("_pytest_bdd_example", {}) if context else {}
    return case_key(
        relative_feature(item.config, template.feature.filename),
        template.line_number,
        context,
        ids,
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    state = config.stash.get(STATE, None)
    if state is None:
        return
    try:
        from pytest_bdd.scenario import scenario_wrapper_template_registry
    except ImportError:
        scenario_wrapper_template_registry = {}
        if state["expected"]:
            state["errors"].append(
                "Framework Feature requires compatible locked pytest-bdd"
            )
    for item in items:
        try:
            template = scenario_wrapper_template_registry.get(item.obj)
            ids = item_ids(item, bdd=template is not None)
            for ident in ids:
                validate_reference(ident, state["requirements"])
            key = item_case(item, template, ids) if template is not None else None
            if key is not None and key not in state["expected"]:
                raise ValueError(
                    f"{item.nodeid}: unexpected Scenario or Requirement mapping"
                )
            if ids or key is not None:
                state["items"][item.nodeid] = {
                    "ids": sorted(ids),
                    "method": "gherkin" if key is not None else "pytest",
                    "case": key,
                    "phases": {},
                }
        except (ValueError, AttributeError, TypeError) as exc:
            state["errors"].append(str(exc))


@pytest.hookimpl(optionalhook=True)
def pytest_bdd_before_scenario(request, feature, scenario):
    state = request.config.stash.get(STATE, None)
    if state is None:
        return
    item = request.node
    context = getattr(item, "callspec", None)
    context = context.params.get("_pytest_bdd_example", {}) if context else {}
    key = case_key(
        relative_feature(item.config, feature.filename),
        scenario.line_number,
        context,
        item_ids(item, bdd=True),
    )
    entry = state["items"].get(item.nodeid)
    if entry is None or entry["case"] != key or key not in state["expected"]:
        pytest.fail(
            f"unexpected Scenario execution or Requirement mapping: {item.nodeid}"
        )
    state["started"][item.nodeid] = key


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    state = item.config.stash.get(STATE, None)
    if state is not None and item.nodeid in state["items"]:
        outcome = "xfail" if hasattr(report, "wasxfail") else report.outcome
        state["items"][item.nodeid]["phases"][report.when] = outcome
    return report


def item_status(entry):
    phases = entry["phases"]
    if "xfail" in phases.values():
        return "UNVERIFIED"
    if phases.get("setup") == "failed":
        return "BLOCKED"
    if "failed" in phases.values():
        return "FAIL"
    if all(phases.get(phase) == "passed" for phase in ("setup", "call", "teardown")):
        return "PASS"
    return "NOT_RUN"


def ratio(numerator, denominator):
    return 100 * numerator / denominator if denominator else None


def lock_digest(directory):
    path = directory / "uv.lock"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def build_report(state):
    items = state["items"]
    for node, entry in items.items():
        entry["status"] = item_status(entry)
        entry["scenario_started"] = node in state["started"]
    expected = state["expected"]
    collected = Counter(
        entry["case"] for entry in items.values() if entry["case"] is not None
    )
    started = Counter(state["started"].values())
    passed = Counter(
        key for node, key in state["started"].items() if items[node]["status"] == "PASS"
    )
    missing = expected - passed
    excess = collected - expected
    counts = {"A": 0, "T": 0, "E": 0, "V": 0}
    report = {}
    excluded_not_applicable = []
    for ident, requirement in sorted(state["requirements"].items()):
        if requirement["retired"]:
            continue
        declared = state["criteria"].get(ident, [])
        methods = Counter(criterion["method"] for criterion in declared)
        results = []
        supporting = [node for node, entry in items.items() if ident in entry["ids"]]
        for criterion in declared:
            method = criterion["method"]
            matching = [node for node in supporting if items[node]["method"] == method]
            mapped = method not in TEST_METHODS or bool(
                matching and methods[method] == 1
            )
            status = "NOT_RUN"
            if method in TEST_METHODS and methods[method] > 1:
                status = "UNVERIFIED"
            elif mapped and method in TEST_METHODS:
                statuses = [items[node]["status"] for node in matching]
                incomplete = method == "gherkin" and any(
                    ident in key[3] for key in missing
                )
                if "FAIL" in statuses:
                    status = "FAIL"
                elif "BLOCKED" in statuses:
                    status = "BLOCKED"
                elif "UNVERIFIED" in statuses:
                    status = "UNVERIFIED"
                elif not incomplete and all(value == "PASS" for value in statuses):
                    status = "PASS"
            row = {**criterion, "mapped": mapped, "status": status, "nodes": matching}
            evidence = state["non_test_evidence"].get(criterion_key(criterion))
            if evidence is not None:
                row["status"] = evidence["status"]
                row["evidence"] = evidence
            results.append(row)
        applicable = [row for row in results if row["status"] != "NOT_APPLICABLE"]
        fully_inapplicable = bool(results) and not applicable
        report[ident] = {
            "definition": requirement,
            "criteria": results,
            "supporting_nodes": supporting,
            "applicable": not fully_inapplicable,
        }
        if requirement["mandatory"]:
            if fully_inapplicable:
                excluded_not_applicable.append(ident)
                continue
            counts["A"] += 1
            if applicable and all(row["mapped"] for row in applicable):
                counts["T"] += 1
                if all(row["status"] in {"PASS", "FAIL"} for row in applicable):
                    counts["E"] += 1
                    if all(row["status"] == "PASS" for row in applicable):
                        counts["V"] += 1
    return {
        "counts": counts,
        "excluded_not_applicable": excluded_not_applicable,
        "coverage_percent": {
            "traceability": ratio(counts["T"], counts["A"]),
            "execution": ratio(counts["E"], counts["A"]),
            "verified": ratio(counts["V"], counts["A"]),
            "pass_rate_executed": ratio(counts["V"], counts["E"]),
        },
        "requirements": report,
        "tests": items,
        "scenario_counts": {
            "expected": sum(expected.values()),
            "passed": sum((passed & expected).values()),
        },
        "scenarios": [
            {
                "case": key,
                "name": state["labels"][key],
                "expected": count,
                "collected": collected[key],
                "started": started[key],
                "passed": passed[key],
            }
            for key, count in sorted(expected.items())
        ],
        "deferred_framework_features": state["deferred"],
        "errors": state["errors"],
        "missing_scenarios": [state["labels"][key] for key in missing],
        "excess_scenarios": [state["labels"].get(key, str(key)) for key in excess],
    }


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    state = config.stash.get(STATE, None)
    if state is None:
        return
    path = config.getoption("non_test_evidence")
    pin = config.getoption("reviewed_evidence_sha256")
    evidence_imported = False
    if path or pin:
        try:
            if state["initial_commit"] is not None:
                if not path:
                    raise ValueError("non-test evidence manifest required")
                state["non_test_evidence"] = load_reviewed_evidence(
                    state["root"], path, pin, state["criteria"], state["initial_commit"]
                )
                evidence_imported = True
        except (OSError, ValueError) as exc:
            state["errors"].append(f"Non-test evidence rejected: {exc}")
    report = build_report(state)
    report["non_test_evidence"] = {
        "reviewed_manifest_sha256": pin if evidence_imported else None,
        "imported_records": len(state["non_test_evidence"]),
        "trust_boundary": "Explicit externally reviewed manifest digest; reviewer identity and semantic sufficiency are not authenticated by the tool.",
    }
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=config.rootpath,
        capture_output=True,
        text=True,
        check=False,
    )
    report["commit"] = commit.stdout.strip() if commit.returncode == 0 else None
    report["framework"] = state["framework"]
    report["run"] = os.environ.get("QF_VERIFICATION_RUN")
    report["lock_sha256"] = lock_digest(config.rootpath)
    report["scope"] = (
        f"candidate repository requirements; independent Framework {state['framework']}"
        if state["framework"]
        else "candidate repository requirements; root and Lib test environment"
    )
    report["command"] = sys.argv
    report["python"] = platform.python_version()
    report["pytest_exit_before_gate"] = int(exitstatus)
    report["limitations"] = [
        "Structural mapping only; semantic sufficiency requires review.",
        "Non-test criteria without accepted reviewed evidence remain NOT_RUN.",
        "An approved digest binds evidence bytes, not independent proof of reviewer identity or semantic sufficiency.",
        "Multiple criteria with the same method and ID require explicit review; no guessed mapping.",
        "Reports are environment-specific; other environments are not aggregated.",
        "Only exact-subject reviewed repository-candidate non-test inapplicability is excluded; pilot-specific limitations cannot waive platform obligations.",
    ]
    failures = list(report["errors"])
    if config.getoption("verify_scenarios"):
        if report["missing_scenarios"]:
            failures.append(
                "Scenarios without PASS: " + ", ".join(report["missing_scenarios"])
            )
        if report["excess_scenarios"]:
            failures.append(
                "Duplicate Scenario bindings: " + ", ".join(report["excess_scenarios"])
            )
        failures.extend(
            f"Required marked test without PASS: {node} ({entry['status']})"
            for node, entry in report["tests"].items()
            if entry["status"] != "PASS"
        )
    if config.getoption("require_complete_traceability") and (
        report["counts"]["T"] != report["counts"]["A"]
    ):
        failures.append("Incomplete mandatory traceability")
    failures.extend(
        f"Non-test verification FAIL: {entry['requirement']} ({entry['method']})"
        for entry in state["non_test_evidence"].values()
        if entry["status"] == "FAIL"
    )
    if config.getoption("require_complete_verification"):
        if not report["counts"]["A"]:
            failures.append("No applicable mandatory requirements; completeness is N/A")
        elif report["counts"]["V"] != report["counts"]["A"]:
            failures.append("Incomplete mandatory verification")
    report["gate_errors"] = failures
    terminal = config.pluginmanager.get_plugin("terminalreporter")
    if terminal:
        for row in report["scenarios"]:
            if row["started"] < row["expected"]:
                terminal.write_line(
                    f"Scenarios not collected or not started: {row['name']}"
                )
        for failure in failures:
            terminal.write_line(failure)
        sc = report["scenario_counts"]
        terminal.write_line(
            f"Scenario verification: {sc['passed']}/{sc['expected']} PASS"
        )
        terminal.write_line(f"Traceability counts: {report['counts']}")
    destination = config.getoption("traceability_report")
    if destination:
        Path(destination).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    if failures and exitstatus in (
        pytest.ExitCode.OK,
        pytest.ExitCode.NO_TESTS_COLLECTED,
    ):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
