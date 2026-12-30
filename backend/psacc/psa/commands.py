"""Pure builders of the MQTT remote commands and their wire format (no I/O)."""
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import uuid4

from psacc.psa.constants import (DEFAULT_PRECONDITIONING_PROGRAM, DELAYED_CHARGE, IMMEDIATE_CHARGE, MQTT_BRANDCODE,
                                 PSA_CORRELATION_DATE_FORMAT, PSA_DATE_FORMAT)
from psacc.psa.session import SessionData

REQUEST_TOPIC = "psa/RemoteServices/from/cid/"
RESPONSE_TOPIC = "psa/RemoteServices/to/cid/"
EVENT_TOPIC = "psa/RemoteServices/events/MPHRTServices/"


@dataclass(frozen=True)
class Command:
    kind: str  # "wakeup" | "charge" | "precondition" | "lock" | "horn" | "lights"
    vin: str
    topic: str  # suffix appended to the request topic of the customer
    params: dict  # req_parameters; never mutated after construction


def wakeup(vin: str) -> Command:
    return Command("wakeup", vin, "/VehCharge/state", {"action": "state"})


def charge(vin: str, hour: int, minute: int, mode: Literal["charge", "defer"]) -> Command:
    charge_type = IMMEDIATE_CHARGE if mode == "charge" else DELAYED_CHARGE
    return Command("charge", vin, "/VehCharge", {"program": {"hour": hour, "minute": minute}, "type": charge_type})


def precondition(vin: str, on: bool, programs: dict | None) -> Command:
    params = {"asap": "activate" if on else "deactivate", "programs": programs or DEFAULT_PRECONDITIONING_PROGRAM}
    return Command("precondition", vin, "/ThermalPrecond", params)


def lock(vin: str, locked: bool) -> Command:
    return Command("lock", vin, "/Doors", {"action": "lock" if locked else "unlock"})


def horn(vin: str, count: int) -> Command:
    return Command("horn", vin, "/Horn", {"nb_horn": count, "action": "activate"})


def lights(vin: str, duration_s: int) -> Command:
    return Command("lights", vin, "/Lights", {"action": "activate", "duration": duration_s})


def mqtt_customer_id(data: SessionData) -> str:
    """The customer id of the MQTT topics: the brand prefix of the account id mapped to the broker's brand code."""
    return MQTT_BRANDCODE[data.customer_id[:2]] + data.customer_id[2:]


def encode(cmd: Command, customer_id: str, token: str, now: datetime) -> tuple[str, str, str]:
    """(full topic, json payload, correlation id); every call makes a new correlation id (PSA rejects replays)."""
    correlation_id = uuid4().hex + now.strftime(PSA_CORRELATION_DATE_FORMAT)[:-3]
    body = {"access_token": token, "customer_id": customer_id, "correlation_id": correlation_id,
            "req_date": now.strftime(PSA_DATE_FORMAT), "vin": cmd.vin, "req_parameters": cmd.params}
    return REQUEST_TOPIC + customer_id + cmd.topic, json.dumps(body), correlation_id
