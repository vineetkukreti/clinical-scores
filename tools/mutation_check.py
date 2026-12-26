"""Would the tests notice a wrong score? Run from the repository root:

    python -m tools.mutation_check [target ...]

Makes one small error at a time in a scoring rule or in the code that feeds it (a shifted
cut-off, a changed point value, `<` for `<=`, a skipped check, a wrong unit factor, ...),
runs the tests against each, and reports the share caught per target. Exits 1 if any error goes unnoticed. The working tree is never modified: each
error is made in a temporary copy. Scope and limits: docs/mutation-testing.md.
"""

from __future__ import annotations

import argparse
import ast
import multiprocessing
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPIED = ("app", "docs", "evaluation", "tests", "tools", "pytest.ini", "README.md")
TIMEOUT_S = 300
# Only third-party modules: the code under test must be imported from each copy.
_PROCESSES = multiprocessing.get_context("spawn" if sys.platform == "win32" else "forkserver")
if sys.platform != "win32":
    _PROCESSES.set_forkserver_preload(["pytest", "fastapi.testclient"])


@dataclass(frozen=True)
class Target:
    """The code that defines one score, or a module that supplies or combines score inputs.

    `names` are functions, or prefixes of table names; empty means the whole module, so code
    added to it later is covered too. `tests` are the files most likely to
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
    "inputs": Target("app/inputs.py", (), ("tests/test_inputs.py",)),
    "fhir": Target("app/fhir.py", (), ("tests/test_fhir.py", "tests/test_fhir_news2.py")),
    "ranges": Target("app/ranges.py", (), ("tests/test_ranges.py",)),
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
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
}


@dataclass(frozen=True)
class Mutant:
    line: int
    change: str
    source: str


def _is_number(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _defines(statement: ast.stmt, names: tuple[str, ...]) -> bool:
    if not names:
        return isinstance(statement, (ast.FunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign))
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
        if not float(node.value).is_integer():  # a slip in the last digit of a unit factor
            places = -Decimal(str(node.value)).as_tuple().exponent
            for sign in (-1, 1):
                yield node, "value", round(node.value + sign * 10**-places, places)
    elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
        yield node, "value", not node.value
    elif isinstance(node, ast.If):
        yield node, "test", ast.Constant(False)
    elif isinstance(node, ast.comprehension):
        for i in range(len(node.ifs)):
            yield node, "ifs", node.ifs[:i] + node.ifs[i + 1 :]
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield node, "operand", ast.UnaryOp(ast.Not(), node.operand)
    elif isinstance(node, ast.BinOp) and type(node.op) in SWAPS:
        yield node, "op", SWAPS[type(node.op)]()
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
        for i in range(len(node.values)):
            yield node, "values", node.values[:i] + node.values[i + 1 :]


def _table_text(statement: ast.stmt) -> Iterator[tuple[object, str, object]]:
    """Alter each text in a table (codes, units, names). Messages inside functions are left alone."""
    if isinstance(statement, (ast.Assign, ast.AnnAssign)):
        for node in ast.walk(statement.value):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node, "value", node.value + "0"


def _code(statement: ast.stmt) -> Iterator[ast.AST]:
    """Every node that can change behaviour: not decorators or type annotations."""
    pending = [statement]
    while pending:
        node = pending.pop(0)
        yield node
        for field, value in ast.iter_fields(node):
            if field not in ("decorator_list", "annotation", "returns"):
                pending += [n for n in (value if isinstance(value, list) else [value]) if isinstance(n, ast.AST)]


def mutants(source: str, target: Target) -> list[Mutant]:
    """Every single-error version of the target's code, as complete module sources."""
    tree = ast.parse(source)
    found = []
    for statement in tree.body:
        if not _defines(statement, target.names):
            continue
        before = ast.unparse(statement).splitlines()
        text = list(_table_text(statement)) if not target.names else []
        for node in list(_code(statement)):
            edits = [*_edits(node, target.step), *(edit for edit in text if edit[0] is node)]
            line = node.target.lineno if isinstance(node, ast.comprehension) else getattr(node, "lineno", 0)
            for owner, attribute, value in edits:
                original = getattr(owner, attribute)
                setattr(owner, attribute, value)
                found.append(Mutant(line, _describe(before, statement), ast.unparse(tree)))
                setattr(owner, attribute, original)
            if isinstance(node, ast.IfExp):
                node.body, node.orelse = node.orelse, node.body
                found.append(Mutant(line, _describe(before, statement), ast.unparse(tree)))
                node.body, node.orelse = node.orelse, node.body
    # Two kinds of error can give the same code, e.g. a shift by 0.1 and by the last digit.
    return list({mutant.source: mutant for mutant in reversed(found)}.values())[::-1]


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


def _run_pytest(folder: str, arguments: tuple[str, ...]) -> None:
    """Run pytest in this process, seeing only the copy in `folder`. Its exit code goes to a file."""
    os.chdir(folder)
    sys.dont_write_bytecode = True
    sys.path[:] = [folder, *(p for p in sys.path if p and Path(p).resolve() != ROOT)]
    with open("pytest-output.txt", "w", encoding="utf-8") as output:
        os.dup2(output.fileno(), 1)
        os.dup2(output.fileno(), 2)
    if any(name.split(".")[0] in ("app", "evaluation", "tests") for name in sys.modules):
        raise RuntimeError("the original code is already loaded, so the copy would not be tested")
    import pytest

    code = int(pytest.main(["-q", "-x", "-p", "no:cacheprovider", *arguments]))
    Path(folder, "pytest-exit-code.txt").write_text(str(code), encoding="utf-8")


def _pytest(folder: str, *arguments: str) -> bool:
    # A new process each time, but forked from one that has already imported the slow libraries.
    # The result comes back in a file: starting processes from several threads can lose an exit
    # status, and a crash, which leaves no file, must not look like a failed test.
    result = Path(folder, "pytest-exit-code.txt")
    result.unlink(missing_ok=True)
    run = _PROCESSES.Process(target=_run_pytest, args=(folder, arguments))
    run.start()
    run.join(TIMEOUT_S)
    if run.exitcode is None:
        run.terminate()
        run.join()
        raise RuntimeError(f"pytest did not finish within {TIMEOUT_S} s")
    # 0 is "all passed" and 1 "a test failed"; anything else, such as a crash, proves nothing.
    code = int(result.read_text(encoding="utf-8")) if result.exists() else None
    if code not in (0, 1):
        output = Path(folder, "pytest-output.txt")
        text = output.read_text(encoding="utf-8") if output.exists() else ""
        raise RuntimeError(f"pytest did not run properly (exit {code}):\n{text[-4000:]}")
    return code == 0


def check(
    names: list[str], passes: Callable[[str, str, tuple[str, ...]], bool] = tests_pass, jobs: int = 1
) -> dict[str, tuple[int, list[Mutant]]]:
    """Return {score: (errors made, errors no test noticed)}."""
    sources = {TARGETS[name].path: (ROOT / TARGETS[name].path).read_text(encoding="utf-8") for name in names}
    results = {}
    with ThreadPoolExecutor(jobs) as pool:
        # Same rewriting as the mutants, no error: a failure here would count as "caught".
        unchanged = [(path, ast.unparse(ast.parse(source)), ()) for path, source in sources.items()]
        if not all(pool.map(lambda case: passes(*case), unchanged)):
            raise RuntimeError("The tests already fail without any error added; fix that first")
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
