"""Every scoring endpoint must refuse true/false where a measurement belongs.

Pydantic reads false as 0 and true as 1 by default, which would score them as vital signs.
"""

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.test_provenance import BODIES

MEASUREMENTS = [
    (score, field)
    for score, body in BODIES.items()
    for field, value in body.items()
    if isinstance(value, (int, float)) and not isinstance(value, bool)
]


@pytest.mark.parametrize("bad", [True, False])
@pytest.mark.parametrize("score, field", MEASUREMENTS)
def test_boolean_is_not_a_measurement(monkeypatch, score, field, bad):
    monkeypatch.setattr(main, "API_KEY", None)
    client = TestClient(main.app)
    assert client.post(f"/api/{score}", json=BODIES[score]).status_code == 200
    response = client.post(f"/api/{score}", json={**BODIES[score], field: bad})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
