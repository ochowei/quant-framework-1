"""Pilot-scoped Requirement tag mapping and execution guard."""

import re
from pathlib import Path

import pytest
from gherkin.parser import Parser

PILOT_PATH = Path("features/repository/snapshot-immutability.feature")
REQUIREMENT_ID = re.compile(r"[A-Z][A-Z0-9]*-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})")
PILOT_STATE = pytest.StashKey[dict]()


def pytest_bdd_apply_tag(tag, function):
    """Convert Requirement tags to the common pytest marker."""
    if REQUIREMENT_ID.fullmatch(tag):
        pytest.mark.requirement(tag)(function)
        return True
    return None


def pytest_addoption(parser):
    parser.addoption(
        "--verify-pilot-scenarios",
        action="store_true",
        help="Require each declared Snapshot pilot Scenario to execute and pass.",
    )


def scenario_expectations(feature):
    """Resolve Feature/Rule/Scenario tags from the Gherkin AST for this pilot."""
    expected = {}

    def walk(children, inherited):
        for child in children:
            if "rule" in child:
                rule = child["rule"]
                walk(rule["children"], inherited | requirement_tags(rule))
            elif "scenario" in child:
                scenario = child["scenario"]
                name = scenario["name"]
                if name in expected or scenario.get("examples"):
                    raise ValueError("pilot requires distinct, non-outline Scenarios")
                expected[name] = inherited | requirement_tags(scenario)

    def requirement_tags(node):
        return {
            tag["name"].removeprefix("@")
            for tag in node.get("tags", [])
            if REQUIREMENT_ID.fullmatch(tag["name"].removeprefix("@"))
        }

    walk(feature["children"], requirement_tags(feature))
    if not expected or any(not tags for tags in expected.values()):
        raise ValueError("pilot requires tagged Scenarios")
    return expected


def pytest_configure(config):
    if config.getoption("--verify-pilot-scenarios"):
        path = (config.rootpath / PILOT_PATH).resolve()
        try:
            feature = Parser().parse(path.read_text(encoding="utf-8"))["feature"]
            expected = scenario_expectations(feature)
        except (OSError, ValueError, KeyError) as exc:
            raise pytest.UsageError(f"cannot load pilot feature: {exc}") from exc
        config.stash[PILOT_STATE] = {
            "path": path,
            "expected": expected,
            "started": {},
            "passed": set(),
        }


def pytest_bdd_before_scenario(request, feature, scenario):
    state = request.config.stash.get(PILOT_STATE, None)
    if state is None or Path(feature.filename).resolve() != state["path"]:
        return
    name = scenario.name
    expected = state["expected"]
    actual = {
        ident
        for mark in request.node.iter_markers("requirement")
        for ident in mark.args
    }
    assert name in expected, f"unexpected pilot Scenario: {name}"
    assert actual == expected[name], f"Requirement mapping mismatch: {name}"
    assert name not in state["started"].values(), f"duplicate pilot Scenario: {name}"
    state["started"][request.node.nodeid] = name


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    state = item.config.stash.get(PILOT_STATE, None)
    if state is not None and report.when == "call" and report.passed:
        name = state["started"].get(item.nodeid)
        if name is not None:
            state["passed"].add(name)
    return report


def pytest_sessionfinish(session, exitstatus):
    state = session.config.stash.get(PILOT_STATE, None)
    if state is None:
        return
    expected = set(state["expected"])
    missing = expected - set(state["started"].values())
    not_passed = expected - state["passed"]
    terminal = session.config.pluginmanager.get_plugin("terminalreporter")
    if terminal is not None:
        if missing:
            terminal.write_line(
                "Pilot Scenarios not collected or not started: "
                + ", ".join(sorted(missing))
            )
        if not_passed:
            terminal.write_line(
                "Pilot Scenarios without PASS: " + ", ".join(sorted(not_passed))
            )
        else:
            terminal.write_line(
                f"Pilot Scenario verification: {len(expected)}/{len(expected)} PASS"
            )
    if not_passed and exitstatus in (
        pytest.ExitCode.OK,
        pytest.ExitCode.NO_TESTS_COLLECTED,
    ):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
