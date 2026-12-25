"""The mutation checker itself, on small made-up rules. It does not run the real check."""

import ast

import pytest

from tools import mutation_check
from tools.mutation_check import TARGETS, Target, check, mutants

RULE = """
_BANDS = ((8, 3), (None, 0))

def rule(value, on_oxygen):
    score = 2 if on_oxygen else 0
    return value >= 22 or score > 1

def other(value):
    return value < 5
"""


def changes(target, source=RULE):
    return {mutant.change for mutant in mutants(source, target)}


def test_makes_each_kind_of_error_in_the_named_code_only():
    made = mutants(RULE, Target("", ("rule", "_BANDS"), (), step=0.1))
    sources = "\n".join(mutant.source for mutant in made)
    for expected in (
        "((9, 3), (None, 0))",  # shifted band edge
        "((8, 2), (None, 0))",  # changed points
        "value > 22",  # >= became >
        "value >= 21.9",  # fine shift of a measurement cut-off
        "value >= 23",
        "and score > 1",  # or became and
        "0 if on_oxygen else 2",  # branches swapped
    ):
        assert expected in sources, expected
    assert "score > 0.9" not in sources  # totals are whole numbers
    assert all("value < 5" in mutant.source for mutant in made)


MODULE = """
RATE = 10 / 28.014
UNITS: dict = {"kg": True}

@dataclass(frozen=True)
class Chart:
    def read(self, value: int = 0):
        if value is None or not self.ok:
            raise ValueError("no value")
        return [v for v in value if v in UNITS]
"""


def test_whole_module_target_covers_tables_checks_and_methods():
    made = mutants(MODULE, Target("", (), ()))
    sources = [mutant.source for mutant in made]
    for expected in (
        "10 / 28.013",  # last digit of a unit factor
        "10 * 28.014",
        "'kg0'",  # altered unit or code
        "{'kg': False}",
        "if False:",  # check skipped
        "if value is None:",  # half of a condition dropped
        "if not self.ok:",
        "value is not None or",
        "not not self.ok",
        "[v for v in value]",  # filter dropped
        "v not in UNITS",
    ):
        assert any(expected in source for source in sources), expected
    assert all("frozen=True" in source and "'no value'" in source for source in sources)
    assert all(mutant.line for mutant in made)


def test_each_mutant_differs_from_the_original_and_from_the_others():
    original = ast.unparse(ast.parse(RULE))
    sources = [mutant.source for mutant in mutants(RULE, Target("", ("rule", "_BANDS"), (), step=0.1))]
    assert original not in sources
    assert len(set(sources)) == len(sources)


def test_description_shows_the_change_and_its_line():
    (first, *_) = mutants(RULE, Target("", ("other",), ()))
    assert first.line == 9
    assert first.change == "return value < 5  ->  return value <= 5"


@pytest.mark.parametrize("name", TARGETS)
def test_every_target_still_names_existing_code(name):
    target = TARGETS[name]
    module = ast.parse((mutation_check.ROOT / target.path).read_text(encoding="utf-8"))
    for name in target.names:
        assert any(mutation_check._defines(statement, (name,)) for statement in module.body), name
    assert all((mutation_check.ROOT / path).is_file() for path in target.tests)


def test_every_score_and_every_module_that_feeds_it_has_a_target():
    from app.provenance import PROVENANCE

    assert set(TARGETS) == {*PROVENANCE, "inputs", "fhir", "ranges"}


def test_unnoticed_errors_are_reported_and_fail_the_run(monkeypatch, capsys):
    def misses_swapped_or(path, source, first):
        # Passes for the untouched rule and for exactly one kind of error.
        return "sbp < 90 and dbp <= 60" in source or first == ()

    made, missed = check(["curb65"], misses_swapped_or)["curb65"]
    assert made > 1 and ["and" in mutant.change for mutant in missed] == [True]

    monkeypatch.setattr(mutation_check, "check", lambda names, jobs: {"curb65": (made, missed)})
    assert mutation_check.main(["curb65"]) == 1
    assert f"{made - 1}/{made} caught" in (out := capsys.readouterr().out) and "MISSED app/scores.py:" in out
    monkeypatch.setattr(mutation_check, "check", lambda names, jobs: {"curb65": (made, [])})
    assert mutation_check.main(["curb65"]) == 0


def test_refuses_to_run_when_the_tests_already_fail():
    with pytest.raises(RuntimeError, match="already fail"):
        check(["qsofa"], lambda path, source, first: False)


def test_a_run_tests_the_copy_and_reports_its_result(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "scores.py").write_text("ONLY_IN_THE_COPY = 1")
    (tmp_path / "test_good.py").write_text("from app.scores import ONLY_IN_THE_COPY\ndef test(): pass")
    (tmp_path / "test_bad.py").write_text("def test(): assert False")
    (tmp_path / "test_crash.py").write_text("import os\ndef test(): os._exit(1)")
    assert mutation_check._pytest(str(tmp_path), "test_good.py") is True
    assert mutation_check._pytest(str(tmp_path), "test_bad.py") is False
    with pytest.raises(RuntimeError, match="did not run properly"):  # exit 1, but not from a failed test
        mutation_check._pytest(str(tmp_path), "test_crash.py")


def test_a_test_run_that_breaks_is_not_counted_as_caught(tmp_path):
    with pytest.raises(RuntimeError, match="did not run properly"):
        mutation_check._pytest(str(tmp_path), "no_such_test.py")
