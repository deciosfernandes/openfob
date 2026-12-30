import pytest

from tests.test_api import PASSWORD, data_dir, make_client  # noqa: F401  (data_dir: autouse tmp data dir)


@pytest.fixture
def logged():
    with make_client() as c:
        assert c.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        yield c


LG = [{"i": "battery", "x": 0, "y": 0, "w": 8, "h": 5}, {"i": "map", "x": 8, "y": 0, "w": 4, "h": 8}]


def test_ui_defaults_then_partial_updates_are_kept(logged):
    assert logged.get("/api/ui").json() == {"theme": "system", "selected_vin": None, "dashboard": {}}
    assert logged.put("/api/ui", json={"theme": "dark"}).json()["theme"] == "dark"
    res = logged.put("/api/ui", json={"dashboard": {"lg": LG}})
    assert res.status_code == 200 and res.json() == {"theme": "dark", "selected_vin": None, "dashboard": {"lg": LG}}
    # another screen size is added without losing the first; an empty list is a valid (all hidden) layout
    logged.put("/api/ui", json={"dashboard": {"sm": []}})
    assert logged.get("/api/ui").json()["dashboard"] == {"lg": LG, "sm": []}
    # null drops a size (back to the derived layout); "dashboard": null resets all of them
    assert logged.put("/api/ui", json={"dashboard": {"sm": None}}).json()["dashboard"] == {"lg": LG}
    assert logged.put("/api/ui", json={"dashboard": None}).json()["dashboard"] == {}
    assert logged.get("/api/ui").json()["theme"] == "dark"


def test_the_theme_is_public_for_the_login_screen(logged):
    logged.put("/api/ui", json={"theme": "light"})
    with make_client() as anonymous:
        assert anonymous.get("/api/auth/state").json()["theme"] == "light"
        assert anonymous.get("/api/ui").status_code == 401
        assert anonymous.put("/api/ui", json={"theme": "dark"}).status_code in (401, 403)


@pytest.mark.parametrize("body", [
    {"theme": "pink"},
    {"unknown": 1},
    {"dashboard": {"xl": []}},
    {"dashboard": {"lg": [{"i": "a", "x": 0, "y": 0, "w": 0, "h": 1}]}},
    {"dashboard": {"lg": [{"i": "a", "x": -1, "y": 0, "w": 1, "h": 1}]}},
    {"dashboard": {"lg": [{"i": "a b", "x": 0, "y": 0, "w": 1, "h": 1}]}},
    {"dashboard": {"lg": [{"i": "a", "x": 0, "y": 0, "w": 1, "h": 1, "extra": 1}]}},
    {"dashboard": {"lg": [{"i": "a", "x": 0, "y": 0, "w": 1, "h": 1}] * 2}},
    {"dashboard": {"lg": [{"i": f"w{n}", "x": 0, "y": n, "w": 1, "h": 1} for n in range(41)]}},
])
def test_ui_rejects_bad_values_and_keeps_what_was_stored(logged, body):
    assert logged.put("/api/ui", json=body).status_code == 422
    assert logged.get("/api/ui").json() == {"theme": "system", "selected_vin": None, "dashboard": {}}
