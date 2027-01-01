"""Charge policy: the cases where a manual charge or the place decides."""

from datetime import UTC, datetime

from psacc.automation.decide import Decision, decide, not_home_reason
from psacc.gateway import CarSnapshot
from psacc.settings import TZ
from psacc.store import CarConfig, Override
from psacc.tariff.presets import EDA_TRI_SEMANAL

CFG = CarConfig(vin="V")
OFF = CarConfig(vin="V", automation_enabled=False)
OVR = Override(started_at=datetime(2026, 11, 12, 18, 0, tzinfo=UTC), reason="manual")
PONTA = datetime(2026, 11, 12, 19, 0, tzinfo=TZ)  # Thursday, winter: 18:30-21:30 is ponta
VAZIO = datetime(2026, 11, 12, 1, 0, tzinfo=TZ)


def car(soc=50.0, plugged=True, charging=None):
    return CarSnapshot(
        vin="V", at=datetime(2026, 11, 12, tzinfo=UTC), soc=soc, range_km=None, plugged=plugged, charging=charging,
        charge_status=None, charge_rate_kmh=None, next_delayed_time=None, latitude=None, longitude=None,
        locked=None, precond_on=None,
    )  # fmt: skip


def test_manual_charge_keeps_charging_with_the_automation_switched_off():
    assert decide(PONTA, OFF, EDA_TRI_SEMANAL, car(), OVR) == Decision("charge", "Carga manual ativa")
    assert decide(PONTA, OFF, EDA_TRI_SEMANAL, car(), None) == Decision(None, "Automação desligada")


def test_automation_switched_off_sends_nothing_even_in_vazio_or_at_work():
    assert decide(VAZIO, OFF, EDA_TRI_SEMANAL, car(), None) == Decision(None, "Automação desligada")
    assert decide(VAZIO, OFF, EDA_TRI_SEMANAL, car(), None, where="work") == Decision(None, "Automação desligada")


def test_at_work_a_charge_is_asked_for_unless_told_it_was_already_sent():
    assert decide(PONTA, CFG, EDA_TRI_SEMANAL, car(), None, where="work") == Decision("charge", "Carga no Trabalho")
    sent = decide(PONTA, CFG, EDA_TRI_SEMANAL, car(), None, where="work", work_charge_sent=True)
    assert sent == Decision(None, "No Trabalho (carga já pedida)")


def test_at_home_the_reason_names_the_period_that_defers_the_charge():
    assert decide(PONTA, CFG, EDA_TRI_SEMANAL, car(), None) == Decision("defer", "Fora do vazio (ponta)")
    cheias = datetime(2026, 11, 12, 12, 0, tzinfo=TZ)
    assert decide(cheias, CFG, EDA_TRI_SEMANAL, car(), None) == Decision("defer", "Fora do vazio (cheias)")
    assert decide(VAZIO, CFG, EDA_TRI_SEMANAL, car(), None) == Decision("charge", "Período de vazio")


def test_limit_is_reached_at_exactly_the_configured_percentage():
    cfg = CarConfig(vin="V", battery_limit=70)
    assert decide(VAZIO, cfg, EDA_TRI_SEMANAL, car(soc=69.9), None) == Decision("charge", "Período de vazio")
    assert decide(VAZIO, cfg, EDA_TRI_SEMANAL, car(soc=70.0), None) == Decision(
        "defer", "Limite de 70 % atingido", limit=70
    )


def test_reason_away_from_home_names_the_place_or_says_it_is_unknown():
    assert not_home_reason("other", "Continente") == "Fora de Casa (Continente)"
    assert not_home_reason("other") == "Fora de Casa (local desconhecido)"
    assert not_home_reason("unknown") == "Posição do carro desconhecida"
    assert not_home_reason("unset") == "Defina o local Casa"
