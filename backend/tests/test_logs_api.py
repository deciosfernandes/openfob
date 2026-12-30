import pytest

from psacc import settings
from tests.test_api import PASSWORD, data_dir, make_client  # noqa: F401  (data_dir: autouse tmp data dir)

OLD = "INFO:     psacc.x - written before lines had a timestamp\n2026-12-29 23:59:10,000 INFO:     psacc.x - old line\n"
NEW = (
    "2026-12-30 10:00:05,123 INFO:     psacc.x - first\n"
    "2026-12-30 10:30:00,000 ERROR:     psacc.x - boom\n"
    "Traceback (most recent call last):\n"
    "  File \"x.py\", line 1\n"
    "2026-12-30 11:15:00,000 WARNING:     psacc.x - careful\n"
)


@pytest.fixture
def logged(data_dir, tmp_path):  # noqa: F811
    assert settings.DATA_DIR == tmp_path
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    with make_client() as c:
        assert c.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 200
        # written after start-up, so the app's own start-up lines are not in the files
        (log_dir / "psacc.log.1").write_text(OLD, encoding="utf-8")
        (log_dir / "psacc.log").write_text(NEW, encoding="utf-8")
        yield c


def texts(res):
    assert res.status_code == 200
    return [e["text"].split(" - ")[-1].split("\n")[0] for e in res.json()["entries"]]


def test_logs_are_listed_oldest_first_across_rotated_files(logged):
    res = logged.get("/api/logs")
    assert texts(res)[:5] == ["written before lines had a timestamp", "old line", "first", "boom", "careful"]
    boom = res.json()["entries"][3]
    assert boom["level"] == "ERROR" and boom["at"] == "2026-12-30 10:30:00"
    assert boom["text"].endswith('  File "x.py", line 1')  # the traceback stays with its entry


def test_logs_filter_by_time_range_and_level(logged):
    assert texts(logged.get("/api/logs", params={"start": "2026-12-30T10:00", "end": "2026-12-30T10:30"})) == [
        "first", "boom"]
    assert texts(logged.get("/api/logs", params={"start": "2026-12-30T10:01", "level": "warning"})) == [
        "boom", "careful"]


def test_logs_limit_keeps_the_newest_and_says_truncated(logged):
    res = logged.get("/api/logs", params={"end": "2026-12-30T11:15", "limit": 2})
    assert texts(res) == ["boom", "careful"] and res.json()["truncated"] is True


def test_logs_download_is_a_text_attachment_of_the_range(logged):
    res = logged.get("/api/logs/download", params={"start": "2026-12-30T10:01", "end": "2026-12-30T10:30"})
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/plain")
    assert "attachment" in res.headers["content-disposition"] and ".log" in res.headers["content-disposition"]
    assert res.text.splitlines() == NEW.splitlines()[1:4]


def test_logs_reject_a_bad_time_and_need_a_login(logged):
    assert logged.get("/api/logs", params={"start": "yesterday"}).status_code == 422
    with make_client() as anonymous:
        assert anonymous.get("/api/logs").status_code == 401
        assert anonymous.get("/api/logs/download").status_code == 401
