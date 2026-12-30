"""Interface preferences kept on the server: theme, selected car and the Painel layout per screen size."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import store
from ..i18n import t

router = APIRouter(prefix="/api")

MAX_WIDGETS = 40
Size = Literal["lg", "md", "sm"]


class UiIn(BaseModel):
    """Partial update: only the keys sent change. ``dashboard`` merges per screen size (null drops that size;
    ``"dashboard": null`` drops them all); ``selected_vin`` null goes back to the default car."""
    model_config = ConfigDict(extra="forbid")
    theme: Literal["system", "light", "dark"] | None = None
    selected_vin: str | None = Field(default=None, max_length=32)
    dashboard: dict[Size, list[store.DashboardItem] | None] | None = None

    @field_validator("dashboard")
    @classmethod
    def _sane_layouts(cls, v):
        for items in (v or {}).values():
            if items is not None and (len(items) > MAX_WIDGETS or len({item.i for item in items}) != len(items)):
                raise ValueError("too many widgets, or the same widget twice")
        return v


@router.get("/ui")
def get_ui() -> store.UiPrefs:
    return store.get_ui()


@router.put("/ui")
def put_ui(body: UiIn, request: Request) -> store.UiPrefs:
    prefs = store.get_ui()
    sent = body.model_fields_set
    if "theme" in sent and body.theme is not None:
        prefs.theme = body.theme
    if "selected_vin" in sent:
        cfg = store.get_config()
        known = list(request.app.state.cars) or cfg.vins or ([cfg.vin] if cfg.vin else [])
        if body.selected_vin is not None and body.selected_vin not in known:
            raise HTTPException(422, t("ui.unknown_car"))
        prefs.selected_vin = body.selected_vin
    if "dashboard" in sent:
        layouts = {} if body.dashboard is None else {**prefs.dashboard, **body.dashboard}
        prefs.dashboard = {size: items for size, items in layouts.items() if items is not None}
    store.set_ui(prefs)
    return prefs
