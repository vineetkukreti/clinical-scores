"""The promises every scoring route makes, whatever the score.

Each route needs the API key, returns the disclaimer, and accepts each number up
to its limit but not beyond. Routes are read from the app, so a new score fails
here until it is added to ROUTES.

The limits are this API's own plausibility checks, not published clinical
cut-offs. They are written out again below on purpose: reading them from the
request models would make a mistyped limit agree with itself. All values are
synthetic.
"""

import math

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app import main

KEY = "test-key"
ABOVE_ZERO = math.nextafter(0, 1)  # lowest accepted value when zero itself is refused

# path: (a valid body, {numeric field: (lowest accepted, highest accepted)})
ROUTES = {
    "/api/curb65": (
        {"confusion": False, "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40},
        {"urea_mmol_l": (0, 100), "resp_rate": (0, 100), "sbp": (30, 300), "dbp": (10, 200), "age": (0, 130)},
    ),
    "/api/qsofa": (
        {"resp_rate": 18, "altered_mentation": False, "sbp": 120},
        {"resp_rate": (0, 100), "sbp": (30, 300)},
    ),
    "/api/bmi": (
        {"weight_kg": 70, "height_cm": 170},
        {"weight_kg": (ABOVE_ZERO, 500), "height_cm": (30, 250)},
    ),
}


def scoring_paths():
    # app.routes alone would miss routes added through include_router.
    return sorted(
        route.path
        for route in iter_route_contexts(main.app.routes)
        if (route.path or "").startswith("/api/") and "POST" in (route.methods or ())
    )


LIMITS = [
    pytest.param(path, field, limit, math.nextafter(limit, beyond), id=f"{path[5:]}-{field}-{side}")
    for path, (_, limits) in ROUTES.items()
    for field, (low, high) in limits.items()
    for side, limit, beyond in (("low", low, -math.inf), ("high", high, math.inf))
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", KEY)
    return TestClient(main.app)


def test_every_scoring_route_is_listed():
    assert scoring_paths() == sorted(ROUTES), "add the new route, a valid body and its limits to ROUTES"


@pytest.mark.parametrize("path", ROUTES)
def test_every_number_has_its_limits_listed(path):
    body, limits = ROUTES[path]
    assert set(limits) == {name for name, value in body.items() if not isinstance(value, bool)}


# Parametrized from the app, not ROUTES, so that an unlisted route is checked too.
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}], ids=["no-key", "wrong-key"])
@pytest.mark.parametrize("path", scoring_paths())
def test_refused_without_the_key(client, path, headers):
    body = ROUTES[path][0] if path in ROUTES else {}
    assert client.post(path, json=body, headers=headers).status_code == 401


@pytest.mark.parametrize("path", ROUTES)
def test_reply_has_the_disclaimer(client, path):
    response = client.post(path, json=ROUTES[path][0], headers={"X-API-Key": KEY})
    assert response.status_code == 200
    assert response.json()["disclaimer"] == main.DISCLAIMER
    assert "Not a medical device" in main.DISCLAIMER


@pytest.mark.parametrize(("path", "field", "limit", "beyond"), LIMITS)
def test_number_accepted_at_its_limit_and_refused_just_beyond(client, path, field, limit, beyond):
    def post(value):
        return client.post(path, json={**ROUTES[path][0], field: value}, headers={"X-API-Key": KEY})

    assert post(limit).status_code == 200
    refused = post(beyond)
    assert refused.status_code == 422
    assert [error["loc"] for error in refused.json()["detail"]] == [["body", field]]
