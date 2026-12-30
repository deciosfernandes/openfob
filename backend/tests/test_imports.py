from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "psacc"


def _sources() -> list[Path]:
    return list(PACKAGE.rglob("*.py"))


def test_core_modules_import():
    import psacc.psa.account, psacc.psa.commands, psacc.psa.mqtt, psacc.psa.otp.otp, psacc.psa.session  # noqa
    import psacc.psa.setup.app_decoder  # noqa


def test_no_legacy_imports():
    src = "\n".join(p.read_text(encoding="utf-8") for p in _sources())
    assert "psa_car_controller" not in src
    assert "abrp" not in src.lower() and "ecomix" not in src.lower()
    assert "connected_car_api" not in src


def test_old_psa_layer_is_gone():
    assert _sources(), "psacc package not found"
    names = ("psacc.psa.RemoteClient", "psacc.psa.oauth", "psacc.psa_client", "psacc.psa.mqtt_request",
             "oauth2_client", "pickle")
    for name in names:
        users = [str(path.relative_to(PACKAGE)) for path in _sources()
                 for line in path.read_text(encoding="utf-8").splitlines()
                 if line.startswith(("import ", "from ")) and name in line]
        assert not users, f"{name} is still imported by {users}"
