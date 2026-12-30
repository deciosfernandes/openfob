import json
from datetime import datetime, timezone

import pytest

from psacc.psa import commands
from psacc.psa.AccountInformation import AccountInformation
from psacc.psa.constants import DEFAULT_PRECONDITIONING_PROGRAM
from psacc.psa.session import SessionData

NOW = datetime(2026, 12, 30, 10, 20, 30, 123456, tzinfo=timezone.utc)


def test_charge_defer_payload():
    cmd = commands.charge("VIN1", 0, 10, "defer")
    assert (cmd.kind, cmd.vin) == ("charge", "VIN1")
    assert (cmd.topic, cmd.params) == ("/VehCharge", {"program": {"hour": 0, "minute": 10}, "type": "delayed"})


def test_charge_now_is_immediate():
    cmd = commands.charge("VIN1", 3, 5, "charge")
    assert (cmd.topic, cmd.params) == ("/VehCharge", {"program": {"hour": 3, "minute": 5}, "type": "immediate"})


def test_wakeup_payload():
    cmd = commands.wakeup("VIN1")
    assert (cmd.kind, cmd.topic, cmd.params) == ("wakeup", "/VehCharge/state", {"action": "state"})


def test_lock_unlock_horn_lights_precondition_payloads():
    assert commands.lock("V", True).params == {"action": "lock"}
    assert commands.lock("V", False).params == {"action": "unlock"}
    assert commands.lock("V", True).topic == "/Doors"
    horn = commands.horn("V", 2)
    assert (horn.kind, horn.topic, horn.params) == ("horn", "/Horn", {"nb_horn": 2, "action": "activate"})
    lights = commands.lights("V", 10)
    assert (lights.kind, lights.topic, lights.params) == ("lights", "/Lights", {"action": "activate", "duration": 10})
    on = commands.precondition("V", True, None)
    assert (on.kind, on.topic) == ("precondition", "/ThermalPrecond")
    assert on.params == {"asap": "activate", "programs": DEFAULT_PRECONDITIONING_PROGRAM}
    programs = {"program1": {"on": 1}}
    assert commands.precondition("V", False, programs).params == {"asap": "deactivate", "programs": programs}


def test_encode_has_token_customer_vin_and_fresh_correlation_id():
    cmd = commands.charge("VIN1", 0, 10, "defer")
    topic, payload, cid = commands.encode(cmd, "AP-123", "tok", NOW)
    body = json.loads(payload)
    assert topic == "psa/RemoteServices/from/cid/AP-123/VehCharge"
    assert body["access_token"] == "tok" and body["vin"] == "VIN1" and body["correlation_id"] == cid
    assert body["customer_id"] == "AP-123"
    assert body["req_date"] == "2026-12-30T10:20:30Z"
    assert body["req_parameters"] == cmd.params
    assert cid.endswith("20261230102030123")
    assert len(cid) == 32 + 17
    assert commands.encode(cmd, "AP-123", "tok", NOW)[2] != cid


def test_topics():
    assert commands.RESPONSE_TOPIC == "psa/RemoteServices/to/cid/"
    assert commands.EVENT_TOPIC == "psa/RemoteServices/events/MPHRTServices/"


@pytest.mark.parametrize("brand", ["AP", "AC", "DS", "OP", "VX"])
def test_mqtt_customer_id_matches_old_account_information(brand):
    customer_id = brand + "-abc-123"
    data = SessionData(client_id="cid", client_secret="s", realm="clientsB2CPeugeot", brand=brand,
                       country_code="PT", customer_id=customer_id)
    old = AccountInformation("cid", customer_id, "clientsB2CPeugeot", "PT").get_mqtt_customer_id()
    assert commands.mqtt_customer_id(data) == old
