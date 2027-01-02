"""scripts/run_tests.py must never call a run that did not happen a failure or a pass."""

import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_tests.py"
PASSING = "def test_ok():\n    assert True\n"
FAILING = "def test_bad():\n    assert 1 == 2\n"
MISSING_PACKAGE = "import package_that_does_not_exist\n" + PASSING


def run(directory, *arguments, python=sys.executable):
    # Settings of the outer pytest run must not reach the inner one.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "GIT_"))}
    result = subprocess.run(
        [str(python), str(SCRIPT), *arguments], cwd=directory, env=env, capture_output=True, text=True
    )
    assert result.stdout, result.stderr
    return result.returncode, result.stdout.splitlines()[-1]


@pytest.mark.parametrize(
    "source, code, verdict",
    [
        pytest.param(PASSING, 0, "passed: tests run: 1", id="clean run"),
        pytest.param(FAILING, 1, "failed: test_it::test_bad: assert 1 == 2", id="failing test"),
        pytest.param(
            "import pytest\n@pytest.fixture\ndef f():\n    raise ValueError('boom')\ndef test_f(f):\n    pass\n",
            1, "failed: test_it::test_f: ValueError: boom", id="broken fixture",
        ),
        pytest.param(
            MISSING_PACKAGE, 2,
            "did not run: test_it: ModuleNotFoundError: No module named 'package_that_does_not_exist'",
            id="missing package",
        ),
        pytest.param("def (:\n", 2, "did not run: test_it: SyntaxError: invalid syntax", id="syntax error"),
        pytest.param("", 2, "did not run: no test was executed", id="empty file"),
        pytest.param(
            "import pytest\n@pytest.mark.skip\ndef test_s():\n    pass\n",
            2, "did not run: no test was executed", id="everything skipped",
        ),
        pytest.param(
            "import pytest\n@pytest.mark.xfail\ndef test_x():\n    assert False\n",
            0, "passed: tests run: 1", id="expected failure did run",
        ),
        pytest.param(
            PASSING + "def test_exit():\n    import os\n    os._exit(0)\n",
            2, "did not run: pytest exited with 0 and wrote no report", id="process dies with exit code 0",
        ),
    ],
)
def test_verdict(tmp_path, source, code, verdict):
    (tmp_path / "test_it.py").write_text(source)
    assert run(tmp_path, "-q", "-x") == (code, verdict)


def test_empty_folder(tmp_path):
    assert run(tmp_path) == (2, "did not run: no test was executed")


def test_broken_conftest(tmp_path):
    (tmp_path / "conftest.py").write_text("import package_that_does_not_exist\n")
    (tmp_path / "test_it.py").write_text(PASSING)
    code, verdict = run(tmp_path)
    assert code == 2
    assert verdict == "did not run: ModuleNotFoundError: No module named 'package_that_does_not_exist'"


def test_unknown_pytest_argument(tmp_path):
    (tmp_path / "test_it.py").write_text(PASSING)
    code, verdict = run(tmp_path, "--no-such-option")
    assert code == 2
    assert "unrecognized arguments: --no-such-option" in verdict


def test_pytest_not_installed(tmp_path):
    """Here `python -m pytest` exits with 1, the same code as a failed test."""
    venv.create(tmp_path / "env", with_pip=False, symlinks=os.name != "nt")
    python = tmp_path / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    code, verdict = run(tmp_path, python=python)
    assert code == 2
    assert verdict.startswith("did not run: ") and verdict.endswith("No module named pytest")


def test_one_module_that_does_not_load_is_not_a_pass(tmp_path):
    (tmp_path / "test_a.py").write_text(PASSING)
    (tmp_path / "test_b.py").write_text(MISSING_PACKAGE)
    code, verdict = run(tmp_path, "--continue-on-collection-errors")
    assert code == 2 and verdict.startswith("did not run: test_b: ModuleNotFoundError")


def git(directory, *arguments):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", *identity, *arguments], cwd=directory, env=env, check=True, capture_output=True)


@pytest.mark.parametrize(
    "baseline, branch, code, verdict",
    [
        (MISSING_PACKAGE, PASSING, 2, "did not run: the baseline does not run either"),
        (PASSING, FAILING, 1, "failed: test_it::test_bad"),
        (PASSING, MISSING_PACKAGE, 2, "did not run: test_it: ModuleNotFoundError"),
        (FAILING, PASSING, 0, "passed: tests run: 1"),
    ],
)
def test_baseline(tmp_path, baseline, branch, code, verdict):
    test_file = tmp_path / "test_it.py"
    git(tmp_path, "init", "-q")
    test_file.write_text(baseline)
    git(tmp_path, "add", "test_it.py")
    git(tmp_path, "commit", "-q", "--no-verify", "-m", "baseline")
    test_file.write_text(branch)
    result = run(tmp_path, "--baseline", "HEAD", "-q")
    assert result[0] == code and result[1].startswith(verdict)
    assert test_file.read_text() == branch  # the working copy is left alone


def test_unknown_baseline(tmp_path):
    git(tmp_path, "init", "-q")
    assert run(tmp_path, "--baseline", "no-such-ref")[0] == 2
