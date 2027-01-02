"""Run pytest and say whether the tests passed, failed, or did not run.

    python scripts/run_tests.py [--baseline REF] [pytest arguments]

The last line printed is the verdict, and the exit code repeats it:

    0  passed       at least one test ran and nothing failed
    1  failed       a test ran and failed
    2  did not run  the run never started, broke off, or executed no test

pytest's own exit code is not enough. `python -m pytest` exits with 1 when
pytest is not installed, and `pytest -x` does so when a test file can't be
loaded: the same code as a failed test. It exits with 0 when every test was
skipped. So the verdict also needs the JUnit report that pytest writes at the
end of a run.

Uses only the standard library, so it still works when packages are missing.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

PASSED, FAILED, DID_NOT_RUN = "passed", "failed", "did not run"
EXIT_CODES = {PASSED: 0, FAILED: 1, DID_NOT_RUN: 2}

_EXCEPTION = re.compile(r"^[\w.]*(Error|Exception|Exit|Interrupt)\b")


def first_error(text: str) -> str:
    """The most useful single line in pytest output, or an empty string."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    marked = [line[1:].strip() for line in lines if re.match(r"E\s", line)]
    for line in marked:
        if _EXCEPTION.match(line):
            return line
    if marked:
        return marked[0]
    for line in lines:
        if re.search(r"\berror: |^ERROR: (?!usage:)|No module named", line):
            return line
    return ""


def classify(exit_code: int, report: ET.Element | None, output: str) -> tuple[str, str]:
    """Turn one pytest run into (verdict, detail)."""
    if report is None:
        return DID_NOT_RUN, first_error(output) or f"pytest exited with {exit_code} and wrote no report"

    executed = 0
    failures: list[str] = []
    not_loaded: list[str] = []
    for case in report.iter("testcase"):
        name = "::".join(part for part in (case.get("classname"), case.get("name")) if part)
        skipped = case.find("skipped")
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            reason = first_error(problem.text or "") or problem.get("message") or "no reason given"
            entry = f"{name}: {reason.splitlines()[0]}"
            if problem.get("message") == "collection failure":
                not_loaded.append(entry)
                continue
            failures.append(entry)
        # An expected failure (xfail) is reported as skipped, but it did run.
        elif skipped is not None and skipped.get("type") != "pytest.xfail":
            continue
        executed += 1

    if exit_code == 1 and failures:
        return FAILED, failures[0]
    if not_loaded:
        return DID_NOT_RUN, not_loaded[0]
    if exit_code == 0 and executed:
        return PASSED, f"tests run: {executed}"
    if exit_code in (0, 5):
        return DID_NOT_RUN, "no test was executed"
    return DID_NOT_RUN, first_error(output) or f"pytest stopped early with exit code {exit_code}"


def run_pytest(directory: Path, arguments: list[str]) -> tuple[str, str]:
    """Run pytest in `directory` with this interpreter and echo its output."""
    with tempfile.TemporaryDirectory() as temp:
        report_path = Path(temp) / "report.xml"
        # Ours goes last, so nothing before it can redirect the report.
        command = [sys.executable, "-m", "pytest", *arguments, f"--junitxml={report_path}"]
        run = subprocess.run(
            command, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace"
        )
        # A process that dies can leave half a line, and the verdict needs its own.
        print(run.stdout, end="" if run.stdout.endswith("\n") else "\n", flush=True)
        try:
            report = ET.parse(report_path).getroot()
        except (OSError, ET.ParseError):
            report = None
    return classify(run.returncode, report, run.stdout)


def check_baseline(ref: str) -> tuple[str, str]:
    """Run the whole suite of a git ref in a temporary copy of its files."""
    try:
        root = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
        commit = subprocess.run(
            ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
            cwd=root, capture_output=True, text=True, check=True,
        ).stdout.strip()
        archive = subprocess.run(
            ["git", "archive", "--format=tar", commit], cwd=root, capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return DID_NOT_RUN, f"git could not read {ref!r}"
    with tempfile.TemporaryDirectory() as temp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(temp, filter="data")
        # The caller's pytest arguments may name files the baseline doesn't have.
        return run_pytest(Path(temp), ["-q"])


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run pytest and report: passed (0), failed (1) or did not run (2).",
        epilog="Every other argument is passed on to pytest.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--baseline", metavar="REF", help="first run the suite of this git ref, and stop if it does not run"
    )
    options, arguments = parser.parse_known_args()
    if any(argument.startswith(("--junitxml", "--junit-xml")) for argument in arguments):
        parser.error("--junitxml is used by this script and can't be set")

    if options.baseline:
        verdict, detail = check_baseline(options.baseline)
        print(f"baseline {options.baseline}: {verdict}: {detail}", flush=True)
        if verdict == DID_NOT_RUN:
            print(f"{DID_NOT_RUN}: the baseline does not run either, so check the environment first")
            return EXIT_CODES[DID_NOT_RUN]

    verdict, detail = run_pytest(Path.cwd(), arguments)
    print(f"{verdict}: {detail}")
    return EXIT_CODES[verdict]


if __name__ == "__main__":
    sys.exit(main())
