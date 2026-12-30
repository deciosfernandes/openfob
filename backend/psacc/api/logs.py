"""Read access to the rotating application log, for debugging from the Settings page."""
import re
from datetime import datetime

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from .. import settings
from . import TZ

router = APIRouter(prefix="/api")

_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3} (\w+):")  # how file_log_handler() starts a line
_MINUTE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"  # log (Azores) time, as <input type=datetime-local> gives it
_SEVERE = {"WARNING", "ERROR", "CRITICAL"}


def _entries(start: str | None, end: str | None, warnings_only: bool = False) -> list[dict]:
    """Log entries, oldest first: a line without a timestamp (a traceback) belongs to the entry above it.

    The files are at most 5 x 2 MB, so they are read whole. Stamps compare as text, to the minute, both ends included;
    a line written before the log had timestamps is kept only when no range is asked for.
    """
    log_dir = settings.DATA_DIR / "logs"
    lo, hi = (start or "").replace("T", " "), (end or "").replace("T", " ")
    out: list[dict] = []
    keep = stamped = False  # stamped: a line with a timestamp was seen, so a bare line continues that entry
    for path in [*(log_dir / f"psacc.log.{n}" for n in range(4, 0, -1)), log_dir / "psacc.log"]:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stamp = _STAMP.match(line)
            if stamp or not stamped:
                stamped = stamped or bool(stamp)
                at, level = stamp.groups() if stamp else (None, None)
                keep = (not warnings_only or level in _SEVERE) and (
                    (not lo and not hi) if at is None else (not lo or at[:16] >= lo) and (not hi or at[:16] <= hi))
                if keep:
                    out.append({"at": at, "level": level, "text": line})
            elif keep:
                out[-1]["text"] += "\n" + line
    return out


@router.get("/logs")
def logs(start: str | None = Query(None, pattern=_MINUTE), end: str | None = Query(None, pattern=_MINUTE),
         level: str | None = Query(None, pattern="^warning$"), limit: int = Query(500, ge=1, le=2000)) -> dict:
    entries = _entries(start, end, warnings_only=level == "warning")
    return {"entries": entries[-limit:], "truncated": len(entries) > limit}


@router.get("/logs/download", response_class=PlainTextResponse)
def download(start: str | None = Query(None, pattern=_MINUTE),
             end: str | None = Query(None, pattern=_MINUTE)) -> PlainTextResponse:
    text = "".join(e["text"] + "\n" for e in _entries(start, end))
    name = f"psacc-{datetime.now(TZ):%Y%m%d-%H%M}.log"
    return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{name}"'})
