from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Literal, Protocol

from psacc.psa import commands
from psacc.psa.constants import INPROGRESS
from psacc.psa.models import VehicleStatus

if TYPE_CHECKING:
    from psacc.psa.account import Account

logger = logging.getLogger(__name__)

HORN_COUNT = 2
LIGHTS_DURATION_S = 10


def parse_event_date(value) -> datetime:
    """UTC timestamp of an mqtt event ('2022-03-30T12:00:52Z'), now when missing or malformed."""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


@dataclass(frozen=True)
class CarSnapshot:
    vin: str
    at: datetime  # UTC, status updated_at
    soc: float | None  # %
    range_km: float | None
    plugged: bool | None
    charging: bool | None  # status == "InProgress"
    charge_status: str | None  # raw: InProgress/Stopped/Finished/Disconnected/Failure
    charge_rate_kmh: int | None
    next_delayed_time: str | None  # raw PSA ISO-8601 duration, e.g. "PT22H30M"
    latitude: float | None
    longitude: float | None
    locked: bool | None
    precond_on: bool | None
    energy_at: datetime | None = None  # UTC, timestamp of the electric energy block (source of soc/charging)
    mileage_km: float | None = None
    position_at: datetime | None = None  # UTC, time of the position fix (status time if the car gives none)
    battery_health: float | None = None  # % ("Vida útil da bateria")


class CarGateway(Protocol):
    vin: str

    def name(self) -> str | None: ...

    def snapshot(self, refresh: bool = False) -> CarSnapshot: ...  # refresh=True -> wakeup + fetch

    def set_charge_mode(self, mode: Literal["charge", "defer"], program_hour: tuple[int, int]) -> bool: ...

    def precondition(self, on: bool) -> bool: ...

    def lock(self, locked: bool) -> bool: ...

    def horn(self) -> bool: ...

    def lights(self) -> bool: ...

    def mqtt_connected(self) -> bool: ...

    def auth_ok(self) -> bool: ...  # False while PSA rejects our tokens (login/OTP must be redone)

    def psa_state(self) -> str: ...  # ok | degraded | login_required | otp_required

    def subscribe(self, cb: Callable[[CarSnapshot], None]) -> None: ...  # MQTT-pushed snapshots


def parse_psa_datetime(value: str | None) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _locked(locked_states: list[str] | None) -> bool | None:
    states = [s.lower() for s in locked_states or []]
    if any(s.endswith("unlocked") for s in states):
        return False
    if any(s in ("locked", "superlocked") for s in states):
        return True
    return None


def snapshot_from_status(vin: str, status: VehicleStatus) -> CarSnapshot:
    """Pure conversion of a REST status; missing or odd fields become None."""
    electric = status.electric()
    charging = electric.charging_info() if electric else None
    position = status.last_position
    coordinates = list(position.geometry.coordinates or []) if position and position.geometry else []
    preconditioning = status.preconditioning or status.preconditionning
    air_conditioning = preconditioning.air_conditioning if preconditioning else None
    at = (parse_psa_datetime(status.updated_at) or parse_psa_datetime(electric.updated_at if electric else None)
          or parse_psa_datetime(status.created_at) or datetime.now(timezone.utc))
    charge_status = charging.status if charging else None
    energy_at = (parse_psa_datetime(electric.updated_at) or parse_psa_datetime(electric.created_at)
                 if electric else None)
    position_at = None
    if position:
        position_at = (parse_psa_datetime(position.properties.updated_at if position.properties else None) or at)
    return CarSnapshot(
        vin=vin,
        at=at,
        soc=electric.level if electric else None,
        range_km=electric.autonomy if electric else None,
        plugged=charging.plugged if charging else None,
        charging=None if charge_status is None else charge_status == INPROGRESS,
        charge_status=charge_status,
        charge_rate_kmh=charging.charging_rate if charging else None,
        next_delayed_time=charging.next_delayed_time if charging else None,
        latitude=coordinates[1] if len(coordinates) > 1 else None,
        longitude=coordinates[0] if len(coordinates) > 1 else None,
        locked=_locked(status.doors_state.locked_states) if status.doors_state else None,
        precond_on=air_conditioning.status == "Enabled" if air_conditioning and air_conditioning.status else None,
        energy_at=energy_at,
        mileage_km=status.odometer.mileage if status.odometer else None,
        position_at=position_at,
        battery_health=electric.health_resistance() if electric else None,
    )


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def merge_mqtt_event(last: CarSnapshot, data: dict) -> CarSnapshot | None:
    """Apply an MQTT vehicle event to the last REST snapshot; None when it is older or carries nothing usable.

    Only ``soc_batt`` and ``autonomy_zev`` are taken. ``plugged``/``charging`` come from REST only: on a real
    e-208 the event said ``cable_detected=0`` while the car was plugged in (rate 28, remaining_time 280), so neither
    ``cable_detected`` nor the undocumented charging encoding is trusted.
    """
    at = parse_event_date(data.get("date"))
    if at < last.at:
        return None
    charging_state = data.get("charging_state") or {}
    changes: dict = {}
    if (soc := _number(charging_state.get("soc_batt"))) is not None:
        changes["soc"] = soc
    if (autonomy := _number(charging_state.get("autonomy_zev"))) is not None:
        changes["range_km"] = autonomy
    if not changes:
        return None
    return dataclasses.replace(last, at=at, **changes)  # energy_at stays: MQTT does not refresh plugged/charging


class PsaGateway:
    """CarGateway of one car, a thin view over the account owner that does all PSA I/O.

    ``snapshot`` blocks on the owner (which applies the "newer MQTT lock state wins" rule and remembers the last
    snapshot); subscribers registered here run on the owner thread and must only hand the snapshot over.
    """

    def __init__(self, account: Account, vin: str):
        self.account = account
        self.vin = vin

    def name(self) -> str | None:
        """Brand and label as the PSA account lists the car (e.g. "Peugeot e-208"), None if unknown."""
        car = self.account.vehicle(self.vin)
        if car is None:
            return None
        brand = str(car["brand"]).strip().title() if car.get("brand") else ""  # PSA sends e.g. "PEUGEOT"
        label = str(car["label"]).strip() if car.get("label") else ""
        return f"{brand} {label}".strip() or None

    def snapshot(self, refresh: bool = False) -> CarSnapshot:
        from psacc.psa.account import AccountBusy

        try:
            return self.account.read(self.vin, wake=refresh)
        except AccountBusy as exc:
            raise RuntimeError("PSA status unavailable") from exc

    def _send(self, cmd: commands.Command) -> bool:
        from psacc.psa.account import AccountBusy

        try:
            return self.account.send(cmd)
        except AccountBusy:
            return False

    def set_charge_mode(self, mode: Literal["charge", "defer"], program_hour: tuple[int, int]) -> bool:
        return self._send(commands.charge(self.vin, program_hour[0], program_hour[1], mode))

    def precondition(self, on: bool) -> bool:
        return self._send(commands.precondition(self.vin, on, None))  # the account fills the remembered programs

    def lock(self, locked: bool) -> bool:
        return self._send(commands.lock(self.vin, locked))

    def horn(self) -> bool:
        return self._send(commands.horn(self.vin, HORN_COUNT))

    def lights(self) -> bool:
        return self._send(commands.lights(self.vin, LIGHTS_DURATION_S))

    def mqtt_connected(self) -> bool:
        return self.account.mqtt_connected()

    def psa_state(self) -> str:
        return self.account.state()

    def auth_ok(self) -> bool:
        return self.account.state() in ("ok", "degraded")

    def subscribe(self, cb: Callable[[CarSnapshot], None]) -> None:
        self.account.subscribe(self.vin, cb)
