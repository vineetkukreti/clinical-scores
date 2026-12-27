"""Urea can be given in three units; the one used must be explicit and converted correctly."""

from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from app import main
from app.units import UREA_INPUTS, resolve_urea

# A 70-year-old with no criterion other than age, so urea decides between low and moderate.
PATIENT = {"confusion": False, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 70}


@pytest.fixture
def post(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    client = TestClient(main.app)
    return lambda **urea: client.post("/api/curb65", json={**PATIENT, **urea})


# Expected values worked out by hand from the molar masses 60.056 and 28.014 g/mol.
@pytest.mark.parametrize(
    "name, value, mmol_l",
    [
        ("urea_mmol_l", 5.3, 5.3),
        ("urea_mg_dl", 60.056, 10.0),
        ("urea_mg_dl", 30, 4.99534),
        ("bun_mg_dl", 28.014, 10.0),
        ("bun_mg_dl", 14, 4.99750),
        ("bun_mg_dl", 30, 10.70893),
        ("bun_mg_dl", 0, 0.0),
    ],
)
def test_conversion_reference_values(name, value, mmol_l):
    out = resolve_urea(**{name: value})
    assert out["used_mmol_l"] == pytest.approx(mmol_l, abs=5e-6)
    assert (out["input"], out["value"]) == (name, value)


@pytest.mark.parametrize(
    "name, on_cutoff, above",
    [("urea_mmol_l", 7, 7.01), ("urea_mg_dl", 42.0392, 42.0393), ("bun_mg_dl", 19.6098, 19.6099)],
)
def test_seven_mmol_l_does_not_score_in_any_unit(post, name, on_cutoff, above):
    assert resolve_urea(**{name: on_cutoff})["used_mmol_l"] == 7
    assert post(**{name: on_cutoff}).json()["criteria"]["urea_over_7"] is False
    assert post(**{name: above}).json()["criteria"]["urea_over_7"] is True


def test_same_number_scores_differently_by_unit_and_the_response_says_which(post):
    bun, urea = post(bun_mg_dl=14).json(), post(urea_mmol_l=14).json()
    assert (bun["score"], bun["tier"]) == (1, "low")
    assert (urea["score"], urea["tier"]) == (2, "moderate")
    assert bun["urea"] == {
        "input": "bun_mg_dl",
        "analyte": "urea nitrogen (BUN)",
        "value": 14,
        "unit": "mg/dL",
        "used_mmol_l": pytest.approx(4.9975, abs=1e-4),
    }
    assert (urea["urea"]["unit"], urea["urea"]["used_mmol_l"]) == ("mmol/L", 14)


def test_urea_and_bun_in_mg_dl_are_not_interchangeable(post):
    assert post(urea_mg_dl=30).json()["score"] == 1
    assert post(bun_mg_dl=30).json()["score"] == 2


@pytest.mark.parametrize(
    "urea",
    [
        {},
        {"bun_mg_dl": None},
        {"urea_mmol_l": 5, "bun_mg_dl": 14},
        {"urea_mmol_l": 10, "bun_mg_dl": 28.014},  # equal amounts are refused too
        {"urea_mg_dl": 30, "bun_mg_dl": 14},
    ],
)
def test_api_refuses_none_or_several(post, urea):
    r = post(**urea)
    assert r.status_code == 422
    assert "exactly one of urea_mmol_l, urea_mg_dl, bun_mg_dl" in r.json()["detail"][0]["msg"]


def test_null_counts_as_not_given(post):
    assert post(urea_mmol_l=None, bun_mg_dl=14).json()["score"] == 1


@pytest.mark.parametrize("name", ["urea_mg_dl", "bun_mg_dl"])
@pytest.mark.parametrize("value", [-1, 601, True, "14"])
def test_api_refuses_unusable_mg_dl_values(post, name, value):
    assert post(**{name: value}).status_code == 422


@pytest.mark.parametrize("name", UREA_INPUTS)
@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), True])
def test_library_refuses_unusable_values(name, value):
    with pytest.raises(ValueError):
        resolve_urea(**{name: value})


def test_page_offers_every_unit_and_preselects_none():
    class Options(HTMLParser):
        inside = False
        found = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "select":
                self.inside = attrs.get("id") == "c_urea_unit"
            elif tag == "option" and self.inside:
                self.found = [*self.found, attrs]

    page = Options()
    page.feed((main.STATIC_DIR / "index.html").read_text(encoding="utf-8"))
    assert [o["value"] for o in page.found] == ["", *UREA_INPUTS]
    assert not any("selected" in o for o in page.found)
