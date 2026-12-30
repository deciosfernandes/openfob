import dataclasses
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from psacc.gateway import HORN_COUNT, LIGHTS_DURATION_S, PsaGateway, merge_mqtt_event, snapshot_from_status
from psacc.psa import commands
from psacc.psa.account import AccountBusy
from psacc.psa.models import VehicleStatus
from tests.fakes import FakeGateway

DATA = Path(__file__).parent / "data"


def load(name: str) -> VehicleStatus:
    return VehicleStatus.model_validate(json.loads((DATA / name).read_text(encoding="utf-8")))


def test_snapshot_from_energies():
    snap = snapshot_from_status("VIN", load("status_v4_17.json"))
    assert snap.soc == 61.5
    assert snap.range_km == 131
    assert snap.plugged is True
    assert snap.charge_status == "InProgress"
    assert snap.charging is True
    assert snap.charge_rate_kmh == 20
    assert snap.next_delayed_time == "PT22H30M"
    assert (snap.latitude, snap.longitude) == (37.7412, -25.6687)
    assert snap.locked is True
    assert snap.precond_on is False
    assert snap.at == datetime(2024, 8, 1, 10, 15, 30, tzinfo=timezone.utc)


def test_snapshot_falls_back_to_legacy_energy():
    snap = snapshot_from_status("VIN", load("status_legacy.json"))
    assert snap.soc == 59
    assert snap.range_km == 122
    assert snap.plugged is False
    assert snap.charge_status == "Disconnected"
    assert snap.charging is False
    assert snap.next_delayed_time == "PT22H31M"
    assert snap.precond_on is False


def test_snapshot_from_status_tolerates_missing_fields():
    for raw in ({}, {"energies": []}, {"energies": [{"type": "Fuel", "level": 10}], "doorsState": {}}):
        snap = snapshot_from_status("VIN", VehicleStatus.model_validate(raw))
        assert snap.soc is None and snap.charging is None and snap.locked is None


def test_unknown_enum_kept():
    status = load("status_v4_17.json")
    raw = {"energies": [{"type": "Electric", "extension": {"electric": {"charging": {
        "chargingPowerLevel": "Level9", "status": "SomethingNew"}}}}]}
    charging = VehicleStatus.model_validate(raw).electric().charging_info()
    assert charging.charging_power_level == "Level9"
    assert snapshot_from_status("VIN", status).charge_status == "InProgress"
    assert snapshot_from_status("VIN", VehicleStatus.model_validate(raw)).charge_status == "SomethingNew"


class StubAccount:
    """Records what the gateway asks of the account owner."""

    def __init__(self, snap=None, state="ok", vehicle=None):
        self.snap = snap
        self._state = state
        self._vehicle = vehicle
        self.reads: list[tuple[str, bool]] = []
        self.sent: list[commands.Command] = []
        self.subscribed: list[tuple[str, object]] = []
        self.busy = False
        self.mqtt_up = True

    def read(self, vin, wake=False):
        self.reads.append((vin, wake))
        if self.busy:
            raise AccountBusy("PSA account busy")
        return self.snap

    def send(self, cmd):
        if self.busy:
            return False  # as Account.send: never raises, AccountBusy is logged and answered False
        self.sent.append(cmd)
        return True

    def state(self):
        return self._state

    def mqtt_connected(self):
        return self.mqtt_up

    def vehicle(self, vin):
        return self._vehicle

    def subscribe(self, vin, cb):
        self.subscribed.append((vin, cb))


def test_commands_map_to_builders():
    account = StubAccount()
    gateway = PsaGateway(account, "VIN1")
    assert gateway.set_charge_mode("defer", (0, 10)) is True
    assert gateway.set_charge_mode("charge", (6, 50)) is True
    assert gateway.precondition(True) is True
    assert gateway.lock(False) is True
    assert gateway.horn() is True
    assert gateway.lights() is True
    assert account.sent == [
        commands.charge("VIN1", 0, 10, "defer"),
        commands.charge("VIN1", 6, 50, "charge"),
        commands.precondition("VIN1", True, None),
        commands.lock("VIN1", False),
        commands.horn("VIN1", HORN_COUNT),
        commands.lights("VIN1", LIGHTS_DURATION_S),
    ]


def test_snapshot_delegates_to_account_read():
    snap = snapshot_from_status("VIN", load("status_v4_17.json"))
    account = StubAccount(snap)
    gateway = PsaGateway(account, "VIN")
    assert gateway.snapshot() is snap
    assert gateway.snapshot(refresh=True) is snap
    assert account.reads == [("VIN", False), ("VIN", True)]


def test_account_busy_makes_commands_false_and_snapshot_unavailable():
    account = StubAccount()
    account.busy = True
    gateway = PsaGateway(account, "VIN")
    assert gateway.set_charge_mode("charge", (1, 0)) is False
    assert gateway.precondition(False) is False
    assert gateway.lock(True) is False
    assert gateway.horn() is False
    assert gateway.lights() is False
    with pytest.raises(RuntimeError, match="PSA status unavailable") as info:
        gateway.snapshot()
    assert type(info.value) is RuntimeError  # not the AccountBusy itself


@pytest.mark.parametrize("state, ok", [("ok", True), ("degraded", True), ("login_required", False),
                                       ("otp_required", False)])
def test_auth_ok_true_for_ok_and_degraded_false_otherwise(state, ok):
    gateway = PsaGateway(StubAccount(state=state), "VIN")
    assert gateway.auth_ok() is ok
    assert gateway.psa_state() == state


def test_name_mqtt_and_subscribe_come_from_the_account():
    account = StubAccount(vehicle={"vin": "VIN", "id": "x", "brand": "PEUGEOT", "label": " e-208 "})
    gateway = PsaGateway(account, "VIN")
    assert gateway.name() == "Peugeot e-208"
    assert PsaGateway(StubAccount(vehicle=None), "VIN").name() is None
    assert PsaGateway(StubAccount(vehicle={"vin": "VIN"}), "VIN").name() is None
    assert gateway.mqtt_connected() is True
    account.mqtt_up = False
    assert gateway.mqtt_connected() is False
    cb = object()
    gateway.subscribe(cb)
    assert account.subscribed == [("VIN", cb)]
    assert gateway.account is account


def test_fake_gateway_effect_and_failures():
    fake = FakeGateway(apply_effect=True)
    received = []
    fake.subscribe(received.append)
    fake.fail_next = 1
    assert fake.set_charge_mode("charge", (1, 0)) is False
    assert fake.snapshot().charging is False
    assert fake.set_charge_mode("charge", (1, 0)) is True
    assert fake.snapshot().charging is True
    assert fake.calls == [("set_charge_mode", "charge", (1, 0))] * 2
    fake.emit(dataclasses.replace(fake.snap, soc=80.0))
    assert received[0].soc == 80.0 and fake.snapshot().soc == 80.0
    assert fake.psa_state() == "ok"


def test_mqtt_event_merges_into_last_snapshot():
    rest = snapshot_from_status("VIN", load("status_v4_17.json"))  # 61.5 %, plugged, InProgress at 10:15:30
    assert merge_mqtt_event(rest, {"vin": "VIN", "date": "2024-08-01T10:00:00Z",
                                   "charging_state": {"soc_batt": 70}}) is None  # older than REST
    assert merge_mqtt_event(rest, {"vin": "VIN", "date": "2024-08-01T11:00:00Z",
                                   "charging_state": {"rate": 0}}) is None  # nothing usable
    merged = merge_mqtt_event(rest, {"vin": "VIN", "date": "2024-08-01T11:00:00Z",
                                     "charging_state": {"soc_batt": 70, "autonomy_zev": 150}})
    assert merged == dataclasses.replace(rest, at=datetime(2024, 8, 1, 11, tzinfo=timezone.utc), soc=70.0,
                                         range_km=150)
    assert merge_mqtt_event(merged, {"vin": "VIN", "date": "2024-08-01T11:05:00Z",
                                     "charging_state": {"cable_detected": 0}}) is None  # not a plug indicator


def test_real_mqtt_event_keeps_rest_plugged_and_charging():
    """Owner run: the car WAS plugged in, yet MQTT said cable_detected=0 (rate=28, remaining_time=280)."""
    rest = snapshot_from_status("VIN", load("status_v4_17.json"))  # REST: plugged, InProgress
    event = json.loads((DATA / "mqtt_event_e208.json").read_text(encoding="utf-8"))
    assert event["charging_state"]["cable_detected"] == 0
    merged = merge_mqtt_event(rest, event)
    assert (merged.soc, merged.range_km) == (48.0, 134)
    assert (merged.plugged, merged.charging, merged.charge_status, merged.charge_rate_kmh) == (
        rest.plugged, rest.charging, rest.charge_status, rest.charge_rate_kmh)
    assert merged.energy_at == rest.energy_at


def test_schedule_as_list_does_not_reject_status():
    """Real e-208 payload: `charging.schedule` is `[]`, which used to reject the whole VehicleStatus."""
    snap = snapshot_from_status("VIN", load("status_schedule_list.json"))
    assert (snap.soc, snap.plugged, snap.charging, snap.charge_status) == (61.5, True, True, "InProgress")
    assert snap.next_delayed_time == "PT22H30M"


def test_snapshot_through_rest_parses_schedule_list():
    from psacc.psa.rest import PsaRest
    rest = PsaRest(MagicMock(), MagicMock())
    rest.get = MagicMock(return_value=json.loads((DATA / "status_schedule_list.json").read_text(encoding="utf-8")))
    assert rest.status("vid").electric().charging_info().plugged is True


def test_wrong_typed_leaves_become_none_without_rejecting_status():
    raw = json.loads((DATA / "status_v4_17.json").read_text(encoding="utf-8"))
    charging = raw["energies"][0]["extension"]["electric"]["charging"]
    charging.update(chargingRate="fast", plugged={"x": 1}, schedule="weird", nextDelayedTime=12)
    raw["doorsState"] = ["Locked"]
    raw["lastPosition"] = {"geometry": {"coordinates": "nowhere"}}
    raw["preconditioning"] = {"airConditioning": 3}
    raw["updatedAt"] = 5
    raw["energies"].insert(0, "garbage")
    snap = snapshot_from_status("VIN", VehicleStatus.model_validate(raw))
    assert (snap.soc, snap.charge_status, snap.charging) == (61.5, "InProgress", True)
    assert snap.plugged is None and snap.charge_rate_kmh is None and snap.next_delayed_time is None
    assert snap.locked is None and snap.latitude is None and snap.precond_on is None
    assert snap.energy_at == datetime(2024, 8, 1, 10, 15, 30, tzinfo=timezone.utc)


def test_wrong_typed_soc_becomes_none():
    raw = {"energies": [{"type": "Electric", "level": "n/a", "autonomy": [], "extension": {"electric": "x"}}]}
    snap = snapshot_from_status("VIN", VehicleStatus.model_validate(raw))
    assert snap.soc is None and snap.range_km is None and snap.plugged is None


def test_snapshot_real_payload_extras():
    snap = snapshot_from_status("VIN", load("status_real_2026_11.json"))
    assert snap.mileage_km == 37255.7
    assert snap.battery_health == 95
    assert snap.position_at == datetime(2026, 11, 12, 14, 20, tzinfo=timezone.utc)


def test_position_time_falls_back_to_status_time():
    status = load("status_real_2026_11.json")
    status.last_position.properties = None
    snap = snapshot_from_status("VIN", status)
    assert snap.position_at == snap.at


def test_legacy_battery_health():
    status = VehicleStatus.model_validate({"energy": [{"type": "Electric", "battery": {"health": {"resistance": 90}}}]})
    assert snapshot_from_status("VIN", status).battery_health == 90


def test_extras_missing_are_none():
    snap = snapshot_from_status("VIN", VehicleStatus.model_validate({}))
    assert (snap.mileage_km, snap.position_at, snap.battery_health) == (None, None, None)
