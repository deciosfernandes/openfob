"""HTTP API: shared helpers (JSON encoding, localised validation errors) and the car runtime wiring.

The car runtime lives on ``app.state``: ``cars`` (vin -> CarRuntime, default car first; empty while no PSA
account is configured), ``default_vin``, the shared ``notifier``, and ``gateway``/``engine``/``poller`` pointing at
the default car's runtime. ``start_car``/``stop_car`` (re)build and tear it down. A request picks its car with the
``X-PSACC-VIN`` header (missing or unknown: the default car). ``psa_auth_episode`` keeps the PSA auth state last
alerted by the stopped account, for the factory to hand to the next one (setup steps rebuild the account).
"""

import dataclasses
import logging
import threading
from datetime import date, datetime
from typing import Any, Callable, Mapping

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ValidationError

from .. import store
from ..automation.engine import Engine
from ..gateway import CarGateway
from ..i18n import CATALOGUE, Locale, current_locale, fmt_num, t
from ..poller import Poller
from ..settings import TZ

logger = logging.getLogger(__name__)

VIN_HEADER = "X-PSACC-VIN"

STOP_TIMEOUT_S = 5  # app shutdown: wait this long for an account's owner thread
SWAP_STOP_TIMEOUT_S = 25  # before a setup step or a rebuild: longer than the longest PSA request (20 s)

# one gateway (a single car) or vin -> gateway (every car of the account); None: no PSA account
GatewayFactory = Callable[[], CarGateway | Mapping[str, CarGateway] | None]


def no_psa() -> str:
    return t("http.no_psa")


# ---- JSON ---------------------------------------------------------------------------------------------


def to_json(obj: Any) -> Any:
    """JSON-ready value; datetimes become ISO-8601 in the display timezone (always with an offset)."""
    if isinstance(obj, datetime):
        return obj.astimezone(TZ).isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, BaseModel):
        return to_json(obj.model_dump())
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return to_json(dataclasses.asdict(obj))
    if isinstance(obj, dict):
        return {k: to_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_json(v) for v in obj]
    return obj


# ---- validation errors in the configured language -------------------------------------------------------


def _label(field: str, loc: Locale) -> str:
    if not field:
        return t("field.request", loc)
    if f"field.{field}" in CATALOGUE:
        return t(f"field.{field}", loc, currency=loc.currency)
    return field


def _bound(value: Any, loc: Locale) -> str:
    return fmt_num(value, loc=loc) if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def _error_text(err: dict, loc: Locale) -> str:
    ctx = err.get("ctx") or {}
    kind = err.get("type", "")
    if kind == "value_error" and "error" in ctx:
        return str(ctx["error"])
    field = next((str(p) for p in reversed(err.get("loc", ())) if isinstance(p, str) and p != "body"), "")
    label = _label(field, loc)
    if kind == "missing":
        return t("val.missing", loc, label=label)
    if kind in ("greater_than_equal", "greater_than"):
        return t("val.min", loc, label=label, value=_bound(ctx.get("ge", ctx.get("gt")), loc))
    if kind in ("less_than_equal", "less_than"):
        return t("val.max", loc, label=label, value=_bound(ctx.get("le", ctx.get("lt")), loc))
    if kind.startswith("int_"):
        return t("val.int", loc, label=label)
    if kind.startswith("float_"):
        return t("val.float", loc, label=label)
    if kind.startswith("bool_"):
        return t("val.bool", loc, label=label)
    if kind == "string_too_long":
        return t("val.too_long", loc, label=label, n=ctx.get("max_length"))
    if kind == "string_too_short":
        return t("val.too_short", loc, label=label, n=ctx.get("min_length"))
    if kind == "json_invalid":
        return t("val.json", loc)
    if kind == "extra_forbidden":
        return t("val.extra", loc, label=label)
    return t("val.invalid", loc, label=label)


def validation_detail(errors: list[dict]) -> str:
    """One sentence, in the configured language, for a list of pydantic errors (``ValidationError.errors()``)."""
    loc = current_locale()
    return "; ".join(dict.fromkeys(_error_text(e, loc) for e in errors)) or t("val.request", loc)


pt_detail = validation_detail  # former name (the messages used to be pt-PT only)


def unprocessable(exc: ValidationError) -> HTTPException:
    return HTTPException(status_code=422, detail=validation_detail(exc.errors()))


# ---- car runtime ----------------------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class CarRuntime:
    vin: str
    gateway: CarGateway
    engine: Engine
    poller: Poller


class CarNotifier:
    """Prefixes the car's name to its messages, so they can be told apart when the account has several cars."""

    def __init__(self, notifier, prefix: str):
        self._notifier, self._prefix = notifier, prefix

    def send(self, kind: str, msg: str) -> None:
        self._notifier.send(kind, self._prefix + msg)


def _gateways(loaded: CarGateway | Mapping[str, CarGateway] | None) -> dict[str, CarGateway]:
    """vin -> gateway, the default car (``AppConfig.vin`` if present, else the first one) first."""
    if loaded is None:
        return {}
    gateways = dict(loaded) if isinstance(loaded, Mapping) else {loaded.vin: loaded}
    default = store.get_config().vin
    if default in gateways:
        gateways = {default: gateways[default], **gateways}
    return gateways


def _car_name(gateway: CarGateway) -> str:
    try:
        return gateway.name() or gateway.vin
    except Exception:
        return gateway.vin


def _step(what: str, fn: Callable[[], Any]) -> None:
    """One cleanup step: whatever it raises is logged (type only) and never skips the steps after it."""
    try:
        fn()
    except Exception as exc:
        logger.warning("could not %s: %s", what, type(exc).__name__)


def _close_gateways(gateways: list[CarGateway], timeout: float = STOP_TIMEOUT_S, state=None) -> None:
    """Stops each distinct PSA account once (the cars share it), waiting up to ``timeout`` for its owner thread;
    gateways without one (fakes) are skipped. The stopped account's auth episode is kept on ``state``."""
    accounts = {id(a): a for g in gateways if (a := getattr(g, "account", None)) is not None}
    for account in accounts.values():
        try:
            account.stop(timeout)  # the owner thread and MQTT of a replaced account must not keep running
        except Exception as exc:
            logger.warning("could not stop the PSA account: %s", type(exc).__name__)
        if state is not None:
            state.psa_auth_episode = getattr(account, "auth_episode", None)


def _shutdown(runtimes: list[CarRuntime], timeout: float = STOP_TIMEOUT_S, state=None) -> None:
    """Terminal: a stopped poller and a closed engine never act again, even if a poll was still in flight. Every
    step runs even when an earlier one raised: above all, the account is always stopped."""
    for rt in runtimes:
        _step("stop the poller", rt.poller.stop)
    for rt in runtimes:
        _step("close the engine", rt.engine.close)
    _close_gateways([rt.gateway for rt in runtimes], timeout, state)


def _install(state, cars: dict[str, CarRuntime]) -> list[CarRuntime]:
    """Swap in the new runtimes at once; returns the old ones."""
    old = list(state.cars.values())
    default = next(iter(cars.values()), None)
    state.cars = cars
    state.default_vin = default.vin if default else None
    state.gateway = default.gateway if default else None
    state.engine = default.engine if default else None
    state.poller = default.poller if default else None
    return old


def stop_car(app: FastAPI, timeout: float = STOP_TIMEOUT_S) -> None:
    state = app.state
    with state.car_lock:
        _shutdown(_install(state, {}), timeout, state)


def _listed(loaded: CarGateway | Mapping[str, CarGateway] | None) -> list[CarGateway]:
    if loaded is None:
        return []
    return list(loaded.values()) if isinstance(loaded, Mapping) else [loaded]


def start_car(app: FastAPI) -> None:
    """(Re)build one gateway, engine and poller per car from the stored PSA account. The cars share one account
    owner (``psacc.psa.account.Account``), which saves the rotated tokens and raises the account-wide alerts.

    The old runtime (pollers, engines, account) is shut down completely before the factory builds the new one:
    never two live accounts on one session file, at the cost of a few seconds with no car runtime. If building
    fails part-way, whatever was built is closed (its account stopped) and the app is left with no cars.
    """
    state = app.state
    with state.car_lock:
        if state.closing:  # the app shut down (a setup step's late finally): build nothing
            return
        _shutdown(_install(state, {}), SWAP_STOP_TIMEOUT_S, state)
        loaded = None
        cars: dict[str, CarRuntime] = {}
        try:
            loaded = state.gateway_factory()
            gateways = _gateways(loaded)
            for vin, gateway in gateways.items():
                notifier = (CarNotifier(state.notifier, f"{_car_name(gateway)}: ") if len(gateways) > 1
                            else state.notifier)
                car_store = store.for_car(vin)
                engine = Engine(gateway, notifier, cars=car_store)
                poller = Poller(gateway, engine, cars=car_store)
                cars[vin] = CarRuntime(vin, gateway, engine, poller)
        except Exception as exc:
            logger.warning("could not build the car runtime: %s", type(exc).__name__)
            for rt in cars.values():
                _step("stop the poller", rt.poller.stop)
                _step("close the engine", rt.engine.close)
            # every gateway the factory gave, built into a runtime or not
            _close_gateways(_listed(loaded), SWAP_STOP_TIMEOUT_S, state)
            cars = {}
        if not cars:
            logger.info("no PSA account configured, car features disabled")
        _install(state, cars)
        for rt in cars.values():
            rt.poller.start()


def init_state(app: FastAPI, gateway_factory: GatewayFactory, notifier) -> None:
    app.state.gateway_factory = gateway_factory
    app.state.notifier = notifier
    app.state.car_lock = threading.Lock()
    app.state.closing = False  # set by the app shutdown: start_car builds nothing any more
    app.state.psa_auth_episode = None  # none at app start
    app.state.cars = {}
    app.state.default_vin = None
    app.state.gateway = app.state.engine = app.state.poller = None


# ---- car selection ------------------------------------------------------------------------------------


def selected_vin(request: Request) -> str | None:
    """The car the request is about: the ``X-PSACC-VIN`` header when it names a known car, else the car selected
    in the stored interface preferences (``store.get_ui().selected_vin``, set by the car picker), else the default car
    (None: no car configured). Known cars are the running ones and, without a runtime, the stored ones."""
    state = request.app.state
    cfg = store.get_config()
    known = list(state.cars) or cfg.vins or ([cfg.vin] if cfg.vin else [])
    for vin in (request.headers.get(VIN_HEADER), store.get_ui().selected_vin):
        if vin in known:
            return vin
    return state.default_vin or store.default_vin()


def selected_runtime(request: Request) -> CarRuntime | None:
    return request.app.state.cars.get(selected_vin(request))


def require_car(request: Request) -> store.CarStore:
    """The selected car's store (503 when no car is configured at all)."""
    vin = selected_vin(request)
    if vin is None:
        raise HTTPException(status_code=503, detail=no_psa())
    return store.for_car(vin)


def require_gateway(request: Request) -> CarGateway:
    rt = selected_runtime(request)
    if rt is None:
        raise HTTPException(status_code=503, detail=no_psa())
    return rt.gateway


def require_engine(request: Request) -> Engine:
    rt = selected_runtime(request)
    if rt is None:
        raise HTTPException(status_code=503, detail=no_psa())
    return rt.engine
