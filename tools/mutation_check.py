"""Would the tests notice a wrong score? Run from the repository root:

    python -m tools.mutation_check [score ...]

Makes one small error at a time in a scoring rule (a shifted cut-off, a changed point
value, `<` for `<=`, ...), runs the tests against each, and reports the share caught
per score. Exits 1 if any error goes unnoticed. The working tree is never modified: each
error is made in a temporary copy. Scope and limits: docs/mutation-testing.md.
"""

from __future__ import annotations

import argparse
import ast
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPIED = ("app", "docs", "evaluation", "tests", "tools", "pytest.ini", "README.md")
TIMEOUT_S = 300


@dataclass(frozen=True)
class Target:
    """The code that defines one score.

    `names` are functions, or prefixes of table names. `tests` are the files most likely to
    notice an error; they run first. `step` is the shift applied to cut-offs compared with an
    input that may be fractional; None means whole steps only.
    """

    path: str
    names: tuple[str, ...]
    tests: tuple[str, ...]
    step: float | None = None


TARGETS = {
    "news2": Target("app/scores.py", ("news2", "_NEWS2_", "_band_points", "_whole", "_tenths"), ("tests/test_news2.py",)),
    "curb65": Target("app/scores.py", ("curb65",), ("tests/test_reference_vectors.py",), step=0.1),
    "qsofa": Target("app/scores.py", ("qsofa",), ("tests/test_reference_vectors.py",), step=0.1),
    "bmi": Target("app/scores.py", ("bmi",), ("tests/test_reference_vectors.py",), step=0.01),
    "mews": Target(
        "app/mews.py",
        ("mews", "_SBP", "_PULSE", "_RESP_RATE", "_TEMP_TENTHS", "_AVPU", "_points", "_steps"),
        ("tests/test_mews.py",),
    ),
}

SWAPS = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.And: ast.Or,
    ast.Or: ast.And,
}


@dataclass(frozen=True)
class Mutant:
    line: int
    change: str
    source: str


def _is_number(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _defines(statement: ast.stmt, names: tuple[str, ...]) -> bool:
    if isinstance(statement, ast.FunctionDef):
        return statement.name in names
    if isinstance(statement, ast.Assign) and isinstance(statement.targets[0], ast.Name):
        return any(statement.targets[0].id.startswith(name) for name in names)
    return False


def _edits(node: ast.AST, step: float | None) -> Iterator[tuple[object, str, object]]:
    """Yield (object, attribute, new value) for each error to make at this node."""
    if _is_number(node):
        for delta in (-1, 1):
            yield node, "value", node.value + delta
    elif isinstance(node, ast.Compare):
        for i, op in enumerate(node.ops):
            if type(op) in SWAPS:
                yield node, "ops", [*node.ops[:i], SWAPS[type(op)](), *node.ops[i + 1 :]]
        # The total is a count of points, so only cut-offs for measurements take a finer step.
        if step and not (isinstance(node.left, ast.Name) and node.left.id == "score"):
            for limit in filter(_is_number, node.comparators):
                for delta in (-step, step):
                    yield limit, "value", round(limit.value + delta, 6)
    elif isinstance(node, ast.BoolOp):
        yield node, "op", SWAPS[type(node.op)]()


def mutants(source: str, target: Target) -> list[Mutant]:
    """Every single-error version of the target's code, as complete module sources."""
    tree = ast.parse(source)
    found = []
    for statement in tree.body:
        if not _defines(statement, target.names):
            continue
        before = ast.unparse(statement).splitlines()
        for node in ast.walk(statement):
            for owner, attribute, value in _edits(node, target.step):
                original = getattr(owner, attribute)
                setattr(owner, attribute, value)
                found.append(Mutant(node.lineno, _describe(before, statement), ast.unparse(tree)))
                setattr(owner, attribute, original)
            if isinstance(node, ast.IfExp):
                node.body, node.orelse = node.orelse, node.body
                found.append(Mutant(node.lineno, _describe(before, statement), ast.unparse(tree)))
                node.body, node.orelse = node.orelse, node.body
    return found


def _describe(before: list[str], statement: ast.stmt) -> str:
    old, new = next(pair for pair in zip(before, ast.unparse(statement).splitlines()) if pair[0] != pair[1])
    # Long lines differ in one place: show that place with some context.
    start = max(0, len(os.path.commonprefix([old, new])) - 40)
    tail = max(0, len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]])) - 20)
    return "  ->  ".join(text[start : len(text) - tail].strip() for text in (old, new))


def tests_pass(path: str, source: str, first: tuple[str, ...] = ()) -> bool:
    """Run the tests on a fresh copy of the repository with `path` replaced by `source`.

    The files in `first` run alone to begin with. If they fail, the error is caught and the
    rest is not needed; if they pass, the whole suite decides.
    A fresh copy each time also means no stale bytecode can hide a change.
    """
    with tempfile.TemporaryDirectory(prefix="mutation-") as folder:
        for name in COPIED:
            origin = ROOT / name
            if origin.is_dir():
                shutil.copytree(origin, Path(folder, name), ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy(origin, folder)
        Path(folder, path).write_text(source, encoding="utf-8")
        # This tool's own tests say nothing about the scores.
        return (not first or _pytest(folder, *first)) and _pytest(folder, "--ignore=tests/test_mutation_check.py")


def _pytest(folder: str, *arguments: str) -> bool:
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *arguments],
        cwd=folder,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
    )
    if run.returncode not in (0, 1):  # 1 is "a test failed"; anything else proves nothing
        raise RuntimeError(f"pytest did not run properly (exit {run.returncode}):\n{run.stdout[-2000:]}{run.stderr[-2000:]}")
    return run.returncode == 0


def check(
    names: list[str], passes: Callable[[str, str, tuple[str, ...]], bool] = tests_pass, jobs: int = 1
) -> dict[str, tuple[int, list[Mutant]]]:
    """Return {score: (errors made, errors no test noticed)}."""
    sources = {TARGETS[name].path: (ROOT / TARGETS[name].path).read_text(encoding="utf-8") for name in names}
    for path, source in sources.items():
        # Same rewriting as the mutants, no error: a failure here would count as "caught".
        if not passes(path, ast.unparse(ast.parse(source)), ()):
            raise RuntimeError("The tests already fail without any error added; fix that first")
    results = {}
    with ThreadPoolExecutor(jobs) as pool:
        for name in names:
            target = TARGETS[name]
            made = mutants(sources[target.path], target)
            if not made:
                raise RuntimeError(f"No code found for {name}; update TARGETS")
            passed = list(pool.map(lambda mutant: passes(target.path, mutant.source, target.tests), made))
            results[name] = (len(made), [mutant for mutant, ok in zip(made, passed) if ok])
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report which scoring errors the tests would miss.")
    parser.add_argument("scores", nargs="*", help=f"any of: {', '.join(TARGETS)} (default: all)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 1) - 2), help="parallel test runs")
    args = parser.parse_args(argv)
    unknown = set(args.scores) - set(TARGETS)
    if unknown:
        parser.error(f"unknown score: {', '.join(sorted(unknown))}")
    results = check(args.scores or list(TARGETS), jobs=max(1, args.jobs))
    for name, (made, missed) in results.items():
        print(f"{name:8} {made - len(missed)}/{made} caught")
        for mutant in missed:
            print(f"  MISSED {TARGETS[name].path}:{mutant.line}  {mutant.change}")
    return 1 if any(missed for _, missed in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
