"""Run all registered Framework tests in their own locked environments."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .combined_traceability import combine
from .paths import candidate_paths


def framework_paths(root):
    """Use the candidate index, not an arbitrary local project."""
    return sorted(
        root / path.parent
        for path in candidate_paths(root)
        if len(path.parts) == 3
        and path.parts[0] == "frameworks"
        and path.name == "framework.yaml"
    )


def verify_frameworks(root, output):
    output.mkdir(parents=True, exist_ok=False)
    result = []
    for framework in framework_paths(root):
        name = framework.name
        environment = framework / ".venv"
        report = output / f"{name}.json"
        env = os.environ.copy()
        for key in (
            "VIRTUAL_ENV",
            "PYTHONHOME",
            "UV_PROJECT_ENVIRONMENT",
            "UV_WORKING_DIR",
            "UV_PROJECT",
        ):
            env.pop(key, None)
        env["UV_PROJECT_ENVIRONMENT"] = str(environment)
        env["PYTHONPATH"] = str(root)
        commands = [
            ["uv", "sync", "--locked"],
            [
                "uv",
                "run",
                "--locked",
                "python",
                "-c",
                (
                    "import sys; from pathlib import Path; "
                    "assert Path(sys.prefix).resolve() == Path(sys.argv[1]).resolve(); "
                    "print(sys.version, sys.prefix)"
                ),
                str(environment),
            ],
            [
                "uv",
                "run",
                "--locked",
                "python",
                "-m",
                "pytest",
                "-p",
                "tools.repo_audit.traceability",
                "--strict-markers",
                "--verify-scenarios",
                f"--traceability-repository={root}",
                f"--traceability-framework={name}",
                f"--traceability-report={report}",
                f"--rootdir={framework}",
                "tests",
            ],
        ]
        status = "PASS"
        for index, command in enumerate(commands):
            print(f"Framework {name}: {command}", flush=True)
            code = subprocess.run(
                command, cwd=framework, env=env, check=False
            ).returncode
            if code:
                status = "BLOCKED" if index < 2 else "FAIL"
                break
        if status == "PASS" and not report.is_file():
            status = "UNVERIFIED"
        result.append({"framework": name, "status": status})
    summary = {"scope": "all registered candidate Frameworks", "frameworks": result}
    if not result:
        summary["status"] = "NOT_APPLICABLE"
        summary["reason"] = "No registered Frameworks in the candidate index."
    else:
        summary["status"] = (
            "PASS" if all(row["status"] == "PASS" for row in result) else "FAIL"
        )
    (output / "framework-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary), flush=True)
    root_report = os.environ.get("QF_ROOT_TRACEABILITY_REPORT")
    if root_report:
        try:
            combined = combine(
                root,
                Path(root_report),
                output,
                {row["framework"]: row["status"] for row in result},
                os.environ.get("QF_VERIFICATION_RUN"),
            )
        except (OSError, ValueError) as exc:
            print(f"Combined traceability failed: {exc}", file=sys.stderr)
            return 1
        (output / "combined-traceability.json").write_text(
            json.dumps(combined, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Combined traceability counts: {combined['counts']}", flush=True)
        for error in combined["gate_errors"]:
            print(error, file=sys.stderr)
        if combined["gate_errors"]:
            return 1
    return 0 if summary["status"] in {"PASS", "NOT_APPLICABLE"} else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    return verify_frameworks(Path.cwd().resolve(), args.output.resolve())


if __name__ == "__main__":
    sys.exit(main())
