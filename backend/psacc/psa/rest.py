import logging
import time

import requests

from psacc.psa.models import VehicleRef, VehicleStatus
from psacc.psa.session import Http, Session

logger = logging.getLogger(__name__)

BASE_URL = "https://api.groupe-psa.com/connectedcar/v4"
TIMEOUT_S = 20


class PsaRest:
    """Read-only REST client; the bearer token comes from the session."""

    def __init__(self, session: Session, http: Http, base_url: str = BASE_URL):
        self.session = session
        self.http = http
        self.base_url = base_url

    def _request(self, path: str, params: dict) -> requests.Response:
        return self.http("GET", self.base_url + path, params={"client_id": self.session.data.client_id, **params},
                         headers={"x-introspect-realm": self.session.data.realm,
                                  "Authorization": "Bearer " + self.session.access_token(),
                                  "Accept": "application/hal+json"},
                         timeout=TIMEOUT_S)

    def get(self, path: str, **params) -> dict:
        response = self._request(path, params)
        if response.status_code == requests.codes.unauthorized:
            self.session.invalidate_access()
            response = self._request(path, params)
        elif response.status_code in (500, 502, 503, 504):
            time.sleep(1)
            response = self._request(path, params)
        response.raise_for_status()
        return response.json()

    def vehicles(self) -> list[VehicleRef]:
        data = self.get("/user/vehicles")
        return [VehicleRef.model_validate(vehicle) for vehicle in data.get("_embedded", {}).get("vehicles", [])]

    def status(self, vehicle_id: str) -> VehicleStatus:
        return VehicleStatus.model_validate(self.get(f"/user/vehicles/{vehicle_id}/status"))
