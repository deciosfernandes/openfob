"""Server-side texts in European Portuguese (pt) and English (en), and locale-aware number/date formatting.

Every human-readable text the server produces (HTTP error details, activity log lines, Discord messages, the
notification catalogue) goes through ``t(key, **params)``, which reads ``AppConfig.language`` when it is called, so
a text follows the language in force when it is produced (stored texts keep theirs). ``use_language()`` overrides
the language for the current context (e.g. the first-run setup request, before the choice is stored).

The formatting helpers follow the locale settings (``AppConfig.language``/``date_format``/``units``/``currency``):
decimal comma for pt and point for en, the currency symbol (no conversion: values are stored as entered),
km or miles (display only), 24 h times. Callers that format several values for one text may pass one ``Locale``.
"""

from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Iterator, Literal

from .settings import TZ

logger = logging.getLogger(__name__)

Language = Literal["pt", "en"]
DateFormat = Literal["dmy", "ymd", "mdy"]
Units = Literal["metric", "imperial"]
Currency = Literal["EUR", "GBP", "USD"]
# how the interface shows consumption (per 100 km|mi, Wh per km|mi, km|mi per kWh); no server text shows it
ConsumptionUnit = Literal["per_100", "wh_per_unit", "efficiency"]

LANGUAGES: tuple[str, ...] = ("pt", "en")
DEFAULT_LANGUAGE = "pt"
KM_PER_MILE = 1.609344
CURRENCY_SYMBOLS = {"EUR": "€", "GBP": "£", "USD": "$"}


@dataclass(frozen=True)
class Locale:
    language: str = "pt"
    date_format: str = "dmy"
    units: str = "metric"
    currency: str = "EUR"


_override: contextvars.ContextVar[str | None] = contextvars.ContextVar("psacc_language", default=None)


@contextmanager
def use_language(language: str | None) -> Iterator[None]:
    """Texts produced inside the block use ``language`` (None: the stored one)."""
    token = _override.set(language if language in LANGUAGES else None)
    try:
        yield
    finally:
        _override.reset(token)


def current_locale() -> Locale:
    """The stored locale (one cheap SQLite read; defaults when the database is not open yet or unreadable)."""
    loc = Locale()
    try:
        from . import store  # lazy: store imports modules that use this one

        # no is_open yet: the store is still being imported (its imports build texts), so nothing is open
        if getattr(store, "is_open", lambda: False)():
            cfg = store.get_config()
            loc = Locale(cfg.language, cfg.date_format, cfg.units, cfg.currency)
    except Exception as exc:  # never let a text fail the caller
        logger.warning("could not read the locale: %s", type(exc).__name__)
    override = _override.get()
    return replace(loc, language=override) if override else loc


def language() -> str:
    return current_locale().language


def t(key: str, loc: Locale | None = None, **params: object) -> str:
    """The text for ``key`` in the current language, with ``{name}`` placeholders filled from ``params``."""
    entry = CATALOGUE.get(key)
    if entry is None:
        logger.warning("missing text %r", key)
        return key
    lang = (loc or current_locale()).language
    text = entry.get(lang) or entry[DEFAULT_LANGUAGE]
    return text.format(**params) if params else text


# ---- formatting -------------------------------------------------------------------------------------------


def fmt_num(value: float, decimals: int | None = None, loc: Locale | None = None) -> str:
    """``decimals`` None: as many as needed (up to 6). Decimal comma for pt, point for en; no grouping."""
    loc = loc or current_locale()
    if decimals is None:
        text = str(value) if isinstance(value, int) else (f"{value:.6f}".rstrip("0").rstrip(".") or "0")
    else:
        text = f"{value:.{decimals}f}"
    if text.startswith("-") and not text.strip("-0."):
        text = text[1:]  # no "-0"
    return text.replace(".", ",") if loc.language == "pt" else text


def fmt_pct(value: float | None, decimals: int = 0, loc: Locale | None = None) -> str:
    """``80 %`` (pt) / ``80%`` (en); None: ``?``."""
    if value is None:
        return "?"
    loc = loc or current_locale()
    n = fmt_num(value, decimals, loc)
    return f"{n} %" if loc.language == "pt" else f"{n}%"


def fmt_kwh(value: float | None, decimals: int = 1, loc: Locale | None = None) -> str:
    return "? kWh" if value is None else f"{fmt_num(value, decimals, loc)} kWh"


def currency_symbol(loc: Locale | None = None) -> str:
    loc = loc or current_locale()
    return CURRENCY_SYMBOLS.get(loc.currency, loc.currency)


def fmt_money(value: float, decimals: int = 2, loc: Locale | None = None) -> str:
    """``12,34 €`` (pt) / ``€12.34`` (en), with the configured currency's symbol (amounts are never converted)."""
    loc = loc or current_locale()
    symbol = currency_symbol(loc)
    n = fmt_num(abs(value), decimals, loc)
    sign = "-" if value < 0 and n.strip("0,.") else ""
    return f"{sign}{n} {symbol}" if loc.language == "pt" else f"{sign}{symbol}{n}"


def fmt_distance(km: float, decimals: int = 0, loc: Locale | None = None) -> str:
    """Kilometres, or miles when the units are imperial (converted for display only)."""
    loc = loc or current_locale()
    if loc.units == "imperial":
        return f"{fmt_num(km / KM_PER_MILE, decimals, loc)} mi"
    return f"{fmt_num(km, decimals, loc)} km"


def fmt_date(value: date | datetime, loc: Locale | None = None) -> str:
    """``DD/MM/AAAA`` (dmy), ``YYYY-MM-DD`` (ymd) or ``MM/DD/YYYY`` (mdy); an aware datetime is taken in Azores time."""
    loc = loc or current_locale()
    if isinstance(value, datetime):
        value = (value.astimezone(TZ) if value.tzinfo else value).date()
    if loc.date_format == "ymd":
        return value.strftime("%Y-%m-%d")
    if loc.date_format == "mdy":
        return value.strftime("%m/%d/%Y")
    return value.strftime("%d/%m/%Y")


def fmt_time(value: datetime | tuple[int, int]) -> str:
    """24 h ``HH:MM``; an aware datetime is taken in Azores time."""
    if isinstance(value, datetime):
        local = value.astimezone(TZ) if value.tzinfo else value
        return f"{local.hour:02d}:{local.minute:02d}"
    return f"{value[0]:02d}:{value[1]:02d}"


def fmt_duration(minutes: float, loc: Locale | None = None) -> str:
    """``2h05`` (pt) / ``2h 05m`` (en)."""
    loc = loc or current_locale()
    total = max(0, int(minutes))
    h, m = divmod(total, 60)
    return f"{h}h{m:02d}" if loc.language == "pt" else f"{h}h {m:02d}m"


# ---- catalogue ---------------------------------------------------------------------------------------------

CATALOGUE: dict[str, dict[str, str]] = {
    # generic HTTP errors
    "http.not_found": {"pt": "Não encontrado", "en": "Not found"},
    "http.csrf": {
        "pt": "Pedido recusado: falta o cabeçalho {header}",
        "en": "Request refused: missing {header} header",
    },
    "http.no_psa": {"pt": "Conta PSA não configurada", "en": "PSA account not configured"},
    # request validation (api/__init__.py)
    "val.missing": {"pt": "{label}: valor em falta", "en": "{label}: value missing"},
    "val.min": {"pt": "{label}: tem de ser pelo menos {value}", "en": "{label}: must be at least {value}"},
    "val.max": {"pt": "{label}: tem de ser no máximo {value}", "en": "{label}: must be at most {value}"},
    "val.int": {"pt": "{label}: tem de ser um número inteiro", "en": "{label}: must be a whole number"},
    "val.float": {"pt": "{label}: tem de ser um número", "en": "{label}: must be a number"},
    "val.bool": {"pt": "{label}: tem de ser verdadeiro ou falso", "en": "{label}: must be true or false"},
    "val.too_long": {
        "pt": "{label}: demasiado longo (máximo {n} caracteres)",
        "en": "{label}: too long (maximum {n} characters)",
    },
    "val.too_short": {
        "pt": "{label}: demasiado curto (mínimo {n} caracteres)",
        "en": "{label}: too short (minimum {n} characters)",
    },
    "val.json": {"pt": "Pedido inválido: JSON mal formado", "en": "Invalid request: malformed JSON"},
    "val.extra": {"pt": "{label}: campo desconhecido", "en": "{label}: unknown field"},
    "val.invalid": {"pt": "{label}: valor inválido", "en": "{label}: invalid value"},
    "val.request": {"pt": "Pedido inválido", "en": "Invalid request"},
    # field labels used in validation messages
    "field.request": {"pt": "Pedido", "en": "Request"},
    "field.enabled": {"pt": "Automação", "en": "Automation"},
    "field.offset_min": {"pt": "Desvio", "en": "Offset"},
    "field.battery_limit": {"pt": "Limite de bateria", "en": "Battery limit"},
    "field.password": {"pt": "Palavra-passe", "en": "Password"},
    "field.refresh_min": {"pt": "Intervalo de atualização", "en": "Refresh interval"},
    "field.discord_webhook": {"pt": "Webhook do Discord", "en": "Discord webhook"},
    "field.name": {"pt": "Nome", "en": "Name"},
    "field.lat": {"pt": "Latitude", "en": "Latitude"},
    "field.lon": {"pt": "Longitude", "en": "Longitude"},
    "field.radius_m": {"pt": "Raio", "en": "Radius"},
    "field.price_eur_kwh": {"pt": "Preço ({currency}/kWh)", "en": "Price ({currency}/kWh)"},
    "field.kind": {"pt": "Tipo", "en": "Type"},
    "field.seasons": {"pt": "Estações", "en": "Seasons"},
    "field.months": {"pt": "Meses", "en": "Months"},
    "field.days": {"pt": "Dias", "en": "Days"},
    "field.start": {"pt": "Início", "en": "Start"},
    "field.end": {"pt": "Fim", "en": "End"},
    "field.period": {"pt": "Período", "en": "Period"},
    "field.prices": {"pt": "Preços", "en": "Prices"},
    "field.eur_kwh": {"pt": "Preço ({currency}/kWh)", "en": "Price ({currency}/kWh)"},
    "field.valid_from": {"pt": "Data de início", "en": "Start date"},
    "field.battery_capacity_kwh": {"pt": "Capacidade da bateria", "en": "Battery capacity"},
    "field.notifications": {"pt": "Notificações", "en": "Notifications"},
    "field.locale": {"pt": "Região", "en": "Locale"},
    "field.language": {"pt": "Idioma", "en": "Language"},
    "field.date_format": {"pt": "Formato de data", "en": "Date format"},
    "field.units": {"pt": "Unidades", "en": "Units"},
    "field.currency": {"pt": "Moeda", "en": "Currency"},
    "field.consumption": {"pt": "Unidade de consumo", "en": "Consumption unit"},
    "field.since": {"pt": "Data", "en": "Date"},
    "field.vat_pct": {"pt": "IVA", "en": "VAT"},
    # auth
    "auth.password_too_short": {
        "pt": "A palavra-passe tem de ter pelo menos {n} caracteres",
        "en": "The password must have at least {n} characters",
    },
    "auth.password_already_set": {"pt": "A palavra-passe já está definida", "en": "The password is already set"},
    "auth.password_not_set": {
        "pt": "A palavra-passe ainda não foi definida",
        "en": "The password has not been set yet",
    },
    "auth.too_many_attempts": {
        "pt": "Demasiadas tentativas falhadas. Tente novamente dentro de 5 minutos.",
        "en": "Too many failed attempts. Try again in 5 minutes.",
    },
    "auth.wrong_password": {"pt": "Palavra-passe incorreta", "en": "Incorrect password"},
    "auth.wrong_current_password": {"pt": "Palavra-passe atual incorreta", "en": "Current password is incorrect"},
    "auth.invalid_session": {"pt": "Sessão inválida, inicie sessão", "en": "Invalid session, please sign in"},
    "auth.password_too_long": {
        "pt": "A palavra-passe não pode ter mais de {n} caracteres",
        "en": "The password cannot have more than {n} characters",
    },
    # python -m psacc.reset_password
    "reset.prompt_new": {"pt": "Nova palavra-passe: ", "en": "New password: "},
    "reset.prompt_repeat": {"pt": "Repita a nova palavra-passe: ", "en": "Repeat the new password: "},
    "reset.mismatch": {
        "pt": "As palavras-passe não coincidem. Nada foi alterado.",
        "en": "The passwords do not match. Nothing was changed.",
    },
    "reset.cancelled": {"pt": "Cancelado. Nada foi alterado.", "en": "Cancelled. Nothing was changed."},
    "reset.no_database": {
        "pt": "Base de dados não encontrada em {path}. Nada foi alterado.",
        "en": "No database found at {path}. Nothing was changed.",
    },
    "reset.as_root": {
        "pt": "Não execute este comando como root. Use: "
        "docker compose exec -u psacc psacc python -m psacc.reset_password",
        "en": "Do not run this command as root. Use: "
        "docker compose exec -u psacc psacc python -m psacc.reset_password",
    },
    "reset.done": {
        "pt": "Palavra-passe alterada. Todas as sessões foram terminadas. Se o início de sessão responder "
        "«demasiadas tentativas», aguarde 5 minutos.",
        "en": "Password changed. Every session was signed out. If signing in answers "
        '"too many failed attempts", wait 5 minutes.',
    },
    "activity.password_reset": {
        "pt": "Palavra-passe reposta pela linha de comandos",
        "en": "Password reset from the command line",
    },
    # PSA account setup and settings
    "setup.unknown_app": {"pt": "Aplicação desconhecida", "en": "Unknown app"},
    "setup.no_login": {
        "pt": "Não há nenhum login em curso; recomece o login",
        "en": "No login in progress; start the login again",
    },
    "setup.login_failed": {
        "pt": "Não foi possível concluir o login ({error})",
        "en": "Could not complete the login ({error})",
    },
    "setup.login_setup_failed": {
        "pt": "a preparação do login falhou ({error})",
        "en": "login setup failed ({error})",
    },
    "setup.headless_failed": {"pt": "login automático falhou ({error})", "en": "automatic login failed ({error})"},
    "ui.unknown_car": {"pt": "Carro desconhecido", "en": "Unknown car"},
    "setup.login_rejected": {
        "pt": "a página de login da PSA recusou o email ou a palavra-passe: volte atrás e confirme-os",
        "en": "the PSA login page rejected the email or the password: go back and check them",
    },
    "setup.sms_failed": {"pt": "Não foi possível pedir o SMS ({error})", "en": "Could not request the SMS ({error})"},
    "setup.otp_failed": {"pt": "Não foi possível ativar o OTP ({error})", "en": "Could not activate the OTP ({error})"},
    "setup.psa_unreachable": {
        "pt": "Não foi possível contactar a PSA. Tente novamente dentro de alguns minutos.",
        "en": "Could not reach PSA. Try again in a few minutes.",
    },
    "setup.otp_unreachable": {
        "pt": "Servidor OTP indisponível; tente mais tarde ({error})",
        "en": "OTP server unavailable; try again later ({error})",
    },
    "settings.webhook_https": {
        "pt": "O webhook do Discord tem de começar por https://",
        "en": "The Discord webhook must start with https://",
    },
    "settings.unknown_notification": {
        "pt": "Tipo de notificação desconhecido: {keys}",
        "en": "Unknown notification type: {keys}",
    },
    "settings.webhook_not_set": {"pt": "Webhook do Discord não definido", "en": "Discord webhook not set"},
    "settings.test_sent": {"pt": "Mensagem de teste enviada", "en": "Test message sent"},
    "settings.test_failed": {"pt": "Falha ao enviar a mensagem de teste", "en": "Could not send the test message"},
    "notify.test": {"pt": "✅ OpenFob ligado ao Discord", "en": "✅ OpenFob connected to Discord"},
    # history
    "history.future_date": {"pt": "A data não pode ser no futuro", "en": "The date cannot be in the future"},
    "history.charge_not_found": {"pt": "Carga não encontrada", "en": "Charge not found"},
    "history.trip_not_found": {"pt": "Viagem não encontrada", "en": "Trip not found"},
    "history.bad_range": {
        "pt": "A data inicial tem de ser anterior à final",
        "en": "The start date must be before the end date",
    },
    # places
    "places.not_found": {"pt": "Local não encontrado", "en": "Place not found"},
    "places.position_unknown": {"pt": "Posição do carro desconhecida", "en": "Car position unknown"},
    "places.position_stale": {"pt": "Posição do carro desatualizada", "en": "Car position out of date"},
    "places.price_only_other": {
        "pt": "Preço: só se aplica a locais do tipo outro",
        "en": "Price: only applies to places of type other",
    },
    "places.home_exists": {"pt": "Já existe um local de casa", "en": "A home place already exists"},
    "places.work_exists": {"pt": "Já existe um local de trabalho", "en": "A work place already exists"},
    "place.home": {"pt": "Casa", "en": "Home"},
    "place.work": {"pt": "Trabalho", "en": "Work"},
    "place.other": {"pt": "outro local", "en": "another place"},
    "place.unknown": {"pt": "local desconhecido", "en": "unknown place"},
    # tariff validation
    "tariff.slot_invalid": {"pt": "{label}: intervalo inválido {span}", "en": "{label}: invalid interval {span}"},
    "tariff.slot_granularity": {
        "pt": "{label}: os intervalos têm de ser múltiplos de {n} minutos",
        "en": "{label}: intervals must be multiples of {n} minutes",
    },
    "tariff.slot_overlap": {
        "pt": "{label}: o intervalo {span} sobrepõe-se ao anterior",
        "en": "{label}: interval {span} overlaps the previous one",
    },
    "tariff.slot_gap": {"pt": "{label}: falta o intervalo {span}", "en": "{label}: interval {span} is missing"},
    "tariff.month_invalid": {"pt": "{season}: mês {month} inválido", "en": "{season}: invalid month {month}"},
    "tariff.month_twice": {
        "pt": "O mês {month} está em mais de uma estação ({first} e {second})",
        "en": "Month {month} is in more than one season ({first} and {second})",
    },
    "tariff.month_missing": {
        "pt": "O mês {month} não pertence a nenhuma estação",
        "en": "Month {month} does not belong to any season",
    },
    "tariff.days_missing": {"pt": "{season}: faltam os dias {days}", "en": "{season}: missing days {days}"},
    "tariff.no_vazio": {
        "pt": "A tarifa tem de ter pelo menos um intervalo de vazio",
        "en": "The tariff must have at least one off-peak interval",
    },
    "day.weekday": {"pt": "dias úteis", "en": "weekdays"},
    "day.saturday": {"pt": "sábado", "en": "Saturday"},
    "day.sunday": {"pt": "domingo", "en": "Sunday"},
    "period.vazio": {"pt": "vazio", "en": "off-peak"},
    "period.cheias": {"pt": "cheias", "en": "mid-peak"},
    "period.ponta": {"pt": "ponta", "en": "peak"},
    # automation decisions (activity log, last command reason, status paused_reason)
    "where.unset": {"pt": "Defina o local Casa", "en": "Set the Home place"},
    "where.unknown": {"pt": "Posição do carro desconhecida", "en": "Car position unknown"},
    "where.work": {"pt": "No Trabalho (carga já pedida)", "en": "At Work (charge already requested)"},
    "where.other": {"pt": "Fora de Casa ({place})", "en": "Away from Home ({place})"},
    "reason.state_unknown": {"pt": "Estado do carro desconhecido", "en": "Car state unknown"},
    "reason.unplugged": {"pt": "Cabo desligado", "en": "Cable unplugged"},
    "reason.limit": {"pt": "Limite de {pct} atingido", "en": "Limit of {pct} reached"},
    "reason.manual_ended_suffix": {"pt": " (carga manual terminada)", "en": " (manual charge ended)"},
    "reason.manual_active": {"pt": "Carga manual ativa", "en": "Manual charge active"},
    "reason.automation_off": {"pt": "Automação desligada", "en": "Automation off"},
    "reason.work_charge": {"pt": "Carga no Trabalho", "en": "Charging at Work"},
    "reason.vazio": {"pt": "Período de vazio", "en": "Off-peak period"},
    "reason.outside_vazio": {"pt": "Fora do vazio ({period})", "en": "Outside off-peak ({period})"},
    "reason.manual": {"pt": "Carga manual", "en": "Manual charge"},
    # engine activity and notifications
    "engine.deferred_off": {"pt": "diferido desligado", "en": "deferred charging off"},
    "engine.deferred_on": {"pt": "diferido ligado", "en": "deferred charging on"},
    "engine.manual_ignored_unplugged": {
        "pt": "Carga manual ignorada: cabo desligado",
        "en": "Manual charge ignored: cable unplugged",
    },
    "engine.manual_started_automation_off": {
        "pt": "Carga manual iniciada (automação desligada)",
        "en": "Manual charge started (automation off)",
    },
    "engine.manual_started": {"pt": "Carga manual iniciada", "en": "Manual charge started"},
    "engine.manual_cancelled": {"pt": "Carga manual cancelada", "en": "Manual charge cancelled"},
    "engine.manual_cancelled_unplugged": {
        "pt": "Carga manual cancelada (cabo desligado)",
        "en": "Manual charge cancelled (cable unplugged)",
    },
    "engine.manual_ended": {"pt": "⏹ Carga manual terminada ({reason})", "en": "⏹ Manual charge ended ({reason})"},
    "engine.manual_ended.cancelled": {"pt": "cancelada", "en": "cancelled"},
    "engine.manual_ended.unplugged": {"pt": "cabo desligado", "en": "cable unplugged"},
    "engine.cable_plugged": {"pt": "Cabo ligado", "en": "Cable plugged in"},
    "engine.cable_unplugged": {"pt": "Cabo desligado", "en": "Cable unplugged"},
    "engine.notify_cable_plugged": {"pt": "🔌 Cabo ligado", "en": "🔌 Cable plugged in"},
    "engine.notify_cable_unplugged": {"pt": "🔌 Cabo desligado", "en": "🔌 Cable unplugged"},
    "engine.notify_limit": {
        "pt": "🔋 Limite de {limit} atingido: carga parada ({soc})",
        "en": "🔋 Limit of {limit} reached: charging stopped ({soc})",
    },
    "engine.charge_started": {
        "pt": "⚡ Carga iniciada em {where} (bateria {soc})",
        "en": "⚡ Charge started at {where} (battery {soc})",
    },
    "engine.charge_ended": {
        "pt": "🔋 Carga terminada: {kwh} · {cost} · bateria {soc} · {duration}",
        "en": "🔋 Charge ended: {kwh} · {cost} · battery {soc} · {duration}",
    },
    "engine.no_price": {"pt": "sem preço", "en": "no price"},
    "engine.work_charge_started": {"pt": "Carga no Trabalho iniciada", "en": "Charge at Work started"},
    "engine.paused": {"pt": "Automação em pausa: {reason}", "en": "Automation paused: {reason}"},
    "engine.at_home": {"pt": "Em Casa — automação ativa", "en": "At Home — automation active"},
    "engine.at_work": {"pt": "No Trabalho — automação de Casa em pausa", "en": "At Work — Home automation paused"},
    "engine.what.limit": {"pt": "parar a carga no limite de {pct}", "en": "stop charging at the {pct} limit"},
    "engine.what.work": {"pt": "iniciar a carga no Trabalho", "en": "start charging at Work"},
    "engine.what.deferred_disable": {"pt": "desativar a carga diferida", "en": "disable deferred charging"},
    "engine.what.deferred_enable": {"pt": "ativar a carga diferida", "en": "enable deferred charging"},
    "engine.give_up": {
        "pt": "Não consegui {what} após {n} tentativas ({reason})",
        "en": "Could not {what} after {n} attempts ({reason})",
    },
    "engine.alert_limit": {
        "pt": "⚠️ OpenFob: não consegui parar a carga no limite de {pct}.",
        "en": "⚠️ OpenFob: could not stop charging at the {pct} limit.",
    },
    "engine.alert_work": {
        "pt": "⚠️ OpenFob: não consegui iniciar a carga no Trabalho.",
        "en": "⚠️ OpenFob: could not start charging at Work.",
    },
    "engine.alert_charge": {
        "pt": "⚠️ OpenFob: não consegui iniciar a carga no vazio ({reason}).",
        "en": "⚠️ OpenFob: could not start charging in the off-peak period ({reason}).",
    },
    "engine.alert_deferred": {
        "pt": "⚠️ OpenFob: não consegui {what} ({reason}). O carro pode estar a carregar fora do vazio.",
        "en": "⚠️ OpenFob: could not {what} ({reason}). The car may be charging outside off-peak.",
    },
    # poller health alerts
    "alert.psa_auth": {
        "pt": "🔑 OpenFob: sessão PSA expirada, refaça o login em Definições",
        "en": "🔑 OpenFob: PSA session expired, sign in again in Settings",
    },
    "alert.mqtt": {
        "pt": "📡 OpenFob: ligação MQTT à PSA em baixo há mais de 15 min; os comandos ao carro podem falhar.",
        "en": "📡 OpenFob: MQTT connection to PSA down for over 15 min; commands to the car may fail.",
    },
    "alert.psa_otp": {
        "pt": "🔑 OpenFob: a PSA pede nova validação. Refaça só o SMS e o PIN em Definições.",
        "en": "🔑 OpenFob: PSA needs a new validation. Redo only the SMS and PIN in Settings.",
    },
    "alert.psa_restored": {"pt": "✅ OpenFob: ligação à PSA reposta.", "en": "✅ OpenFob: PSA connection restored."},
    "alert.no_data": {
        "pt": "⚠️ OpenFob: sem dados da PSA há {hours} h.",
        "en": "⚠️ OpenFob: no data from PSA for {hours} h.",
    },
    # Controlo page commands
    "control.failed": {"pt": "O comando falhou: {name}", "en": "Command failed: {name}"},
    "control.charge_requested": {
        "pt": "Carga pedida (automação desligada)",
        "en": "Charge requested (automation off)",
    },
    "control.manual_not_started": {
        "pt": "Carga manual não iniciada (ver atividade)",
        "en": "Manual charge not started (see activity)",
    },
    "control.precondition": {"pt": "pré-climatização", "en": "preconditioning"},
    "control.precondition_on": {"pt": "Pré-climatização ligada", "en": "Preconditioning on"},
    "control.precondition_off": {"pt": "Pré-climatização desligada", "en": "Preconditioning off"},
    "control.lock": {"pt": "trancar", "en": "lock"},
    "control.unlock": {"pt": "destrancar", "en": "unlock"},
    "control.locked": {"pt": "Carro trancado", "en": "Car locked"},
    "control.unlocked": {"pt": "Carro destrancado", "en": "Car unlocked"},
    "control.horn": {"pt": "buzina", "en": "horn"},
    "control.horn_done": {"pt": "Buzina acionada", "en": "Horn sounded"},
    "control.lights": {"pt": "luzes", "en": "lights"},
    "control.lights_done": {"pt": "Luzes acionadas", "en": "Lights flashed"},
    "control.wakeup": {"pt": "acordar o carro", "en": "wake up the car"},
    "control.wakeup_done": {"pt": "Carro acordado", "en": "Car woken up"},
    # notification catalogue (Definições → Notificações)
    "notif.group.failures": {"pt": "Falhas", "en": "Failures"},
    "notif.group.charge": {"pt": "Carga", "en": "Charging"},
    "notif.group.automation": {"pt": "Automação", "en": "Automation"},
    "notif.group.cable": {"pt": "Cabo e limite", "en": "Cable and limit"},
    "notif.psa_auth.label": {"pt": "Sessão PSA perdida", "en": "PSA session lost"},
    "notif.psa_auth.description": {
        "pt": "A sessão da conta PSA expirou e é preciso refazer o login.",
        "en": "The PSA account session expired and you need to sign in again.",
    },
    "notif.mqtt.label": {"pt": "Ligação MQTT em baixo", "en": "MQTT connection down"},
    "notif.mqtt.description": {
        "pt": "A ligação MQTT à PSA está em baixo há mais de 15 minutos.",
        "en": "The MQTT connection to PSA has been down for more than 15 minutes.",
    },
    "notif.no_data.label": {"pt": "Sem dados da PSA", "en": "No data from PSA"},
    "notif.no_data.description": {
        "pt": "Não há leituras bem-sucedidas da PSA há mais de 6 horas.",
        "en": "There has been no successful read from PSA for more than 6 hours.",
    },
    "notif.command_failed.label": {"pt": "Comando falhado", "en": "Command failed"},
    "notif.command_failed.description": {
        "pt": "Um comando da automação falhou após todas as tentativas.",
        "en": "An automation command failed after every attempt.",
    },
    "notif.charge_started.label": {"pt": "Carga iniciada", "en": "Charge started"},
    "notif.charge_started.description": {
        "pt": "Início de uma carga, com o local e a bateria.",
        "en": "A charge started, with the place and the battery level.",
    },
    "notif.charge_ended.label": {"pt": "Carga terminada", "en": "Charge ended"},
    "notif.charge_ended.description": {
        "pt": "Fim de uma carga, com kWh, custo, bateria final e duração.",
        "en": "A charge ended, with kWh, cost, final battery level and duration.",
    },
    "notif.command_ok.label": {"pt": "Comando confirmado", "en": "Command confirmed"},
    "notif.command_ok.description": {
        "pt": "Um comando da automação (diferido ligado ou desligado) foi confirmado.",
        "en": "An automation command (deferred charging on or off) was confirmed.",
    },
    "notif.manual_ended.label": {"pt": "Carga manual terminada", "en": "Manual charge ended"},
    "notif.manual_ended.description": {
        "pt": "O \"Carregar agora\" terminou (cancelado, cabo desligado ou limite).",
        "en": "\"Charge now\" ended (cancelled, cable unplugged or limit).",
    },
    "notif.cable_plugged.label": {"pt": "Cabo ligado", "en": "Cable plugged in"},
    "notif.cable_plugged.description": {
        "pt": "O cabo de carga foi ligado.",
        "en": "The charging cable was plugged in.",
    },
    "notif.cable_unplugged.label": {"pt": "Cabo desligado", "en": "Cable unplugged"},
    "notif.cable_unplugged.description": {
        "pt": "O cabo de carga foi desligado.",
        "en": "The charging cable was unplugged.",
    },
    "notif.battery_limit.label": {"pt": "Limite da bateria atingido", "en": "Battery limit reached"},
    "notif.battery_limit.description": {
        "pt": "A carga parou no limite da bateria.",
        "en": "Charging stopped at the battery limit.",
    },
}
