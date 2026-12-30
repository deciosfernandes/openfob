import pytest
import requests

from psacc.psa.rest import PsaRest
from tests.psa_fakes import FakeHttp, make_session_data, resp


class StubSession:
    """Only what PsaRest uses of Session: tokens a1, a2, ... in order, plus the session data."""

    def __init__(self, **data_over):
        self.data = make_session_data(**data_over)
        self.issued = 0
        self.invalidated = 0

    def access_token(self) -> str:
        self.issued += 1
        return f"a{self.issued}"

    def invalidate_access(self) -> None:
        self.invalidated += 1


def make_rest(*responses, **data_over):
    session = StubSession(**data_over)
    http = FakeHttp(list(responses))
    return PsaRest(session, http), session, http


def test_get_sends_url_params_headers_and_timeout():
    rest, _, http = make_rest(resp(200, {"ok": 1}))
    assert rest.get("/user/vehicles", x="y") == {"ok": 1}
    [(method, url, kwargs)] = http.calls
    assert (method, url) == ("GET", "https://api.groupe-psa.com/connectedcar/v4/user/vehicles")
    assert kwargs["params"] == {"client_id": "cid", "x": "y"}
    assert kwargs["headers"] == {"x-introspect-realm": "clientsB2CPeugeot", "Authorization": "Bearer a1",
                                 "Accept": "application/hal+json"}
    assert kwargs["timeout"] == 20


def test_401_invalidates_and_retries_once():
    rest, session, http = make_rest(resp(401), resp(200, {"energies": []}))
    assert rest.status("id1") is not None
    assert [c[2]["headers"]["Authorization"] for c in http.calls] == ["Bearer a1", "Bearer a2"]
    assert session.invalidated == 1


def test_second_401_raises_http_error_without_third_call():
    rest, session, http = make_rest(resp(401), resp(401))
    with pytest.raises(requests.HTTPError):
        rest.get("/x")
    assert len(http.calls) == 2
    assert session.invalidated == 1


def test_5xx_retried_once(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    rest, session, http = make_rest(resp(500), resp(200, {"ok": 2}))
    assert rest.get("/status") == {"ok": 2}
    assert len(http.calls) == 2
    assert session.invalidated == 0


def test_second_5xx_raises_http_error_without_third_call(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    rest, _, http = make_rest(resp(503), resp(503))
    with pytest.raises(requests.HTTPError):
        rest.get("/status")
    assert len(http.calls) == 2


def test_client_id_and_realm_come_from_session_data():
    rest, _, http = make_rest(resp(200, {}), client_id="other-id", realm="clientsB2CCitroen")
    rest.get("/x")
    kwargs = http.calls[0][2]
    assert kwargs["params"]["client_id"] == "other-id"
    assert kwargs["headers"]["x-introspect-realm"] == "clientsB2CCitroen"


def test_vehicles_and_status():
    rest, _, _ = make_rest(
        resp(200, {"_embedded": {"vehicles": [{"id": "vid", "vin": "VIN", "brand": "Peugeot", "label": "e-208",
                                               "extra": 1}]}}),
        resp(200, {"energies": [{"type": "Electric", "level": 40}]}))
    ref = rest.vehicles()[0]
    assert (ref.id, ref.vin, ref.brand, ref.label) == ("vid", "VIN", "Peugeot", "e-208")
    assert rest.status("vid").electric().level == 40
