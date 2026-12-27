"""Synthetic adult BMI vectors using the WHO cutoffs cited in README.md."""

import pytest
from fastapi.testclient import TestClient

from app import main, scores


@pytest.mark.parametrize(
    "weight, displayed, category",
    [
        # At 155 cm, multiply each cutoff by 2.4025 m² for the exact weight.
        (44.44624, 18.5, "underweight"),
        (44.44625, 18.5, "normal"),
        (44.44626, 18.5, "normal"),
        (60.06249, 25.0, "normal"),
        (60.06250, 25.0, "overweight"),
        (60.06251, 25.0, "overweight"),
        (72.07499, 30.0, "overweight"),
        (72.07500, 30.0, "obese"),
        (72.07501, 30.0, "obese"),
    ],
)
def test_category_before_display_rounding(weight, displayed, category, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    body = {"weight_kg": weight, "height_cm": 155}
    expected = {"bmi": displayed, "category": category}
    assert scores.bmi(**body) == expected
    response = TestClient(main.app).post("/api/bmi", json=body)
    assert response.status_code == 200
    assert expected.items() <= response.json().items()
