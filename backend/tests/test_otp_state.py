import json
import pickle

import pytest
import requests

from psacc.psa.otp import otp as otp_module
from psacc.psa.otp.otp import ConfigException, Otp, OtpServerError, activate, generate_code

KIW = "c5" * 64  # any odd modulus: only the public-key cipher is built from it


def make_activated_otp() -> Otp:
    otp = Otp("macid", device_id="0123456789abcdef")
    otp.iwalea = "f" * 32
    otp.Kfact = "ab" * 8
    otp.pinmode = 1
    otp.codepin = "1234"
    otp.Kiw = KIW
    otp.defi = "7"
    otp.data.iwK1 = "11" * 16
    otp.data.iwK0 = "22" * 16
    otp.data.iwsecval = "33" * 16
    otp.data.iwsecid = "sid"
    otp.data.iwH = bytes.fromhex("deadbeef")  # IWData.synchro stores raw bytes here
    otp.data.iwsrvid = ["a", "b"]
    otp.__setstate__({})  # builds the cipher, as unpickling does
    return otp


def comparable(otp: Otp) -> dict:
    """__getstate__ with the nested IWData (no __eq__, back-reference) and Tokenizer flattened."""
    state = otp.__getstate__()
    data = {k: v for k, v in vars(state.pop("data")).items() if k != "IW"}
    data["tokenizer"] = vars(data["tokenizer"])
    state["data"] = data
    return state


@pytest.fixture
def stub_network(monkeypatch):
    """Replace the two network steps: finalize advances K1 like a real answer would."""
    def finalyze(self, random_bytes=None):
        self.data.iwK1 = "%032x" % (int(self.data.iwK1, 16) + 1)
        return Otp.OK

    monkeypatch.setattr(Otp, "activation_start", lambda self: True)
    monkeypatch.setattr(Otp, "activation_finalyze", finalyze)


def test_dict_round_trip_equals_pickle_round_trip():
    otp = make_activated_otp()
    via_pickle = pickle.loads(pickle.dumps(otp))
    via_dict = Otp.from_dict(json.loads(json.dumps(otp.to_dict())))
    assert comparable(via_dict) == comparable(via_pickle)
    assert via_dict._get_otp_code() == via_pickle._get_otp_code()
    assert via_dict.data.IW is via_dict
    assert via_dict.cipher is not None


def test_generate_code_matches_old_object_and_advances_state(stub_network):
    otp = make_activated_otp()
    state = json.loads(json.dumps(otp.to_dict()))
    expected = pickle.loads(pickle.dumps(otp)).get_otp_code()
    code, new_state = generate_code(state)
    assert code == expected
    assert new_state != state
    assert new_state["data"]["iwK1"] != state["data"]["iwK1"]
    # the advanced state is usable again
    assert generate_code(new_state)[0] != code


@pytest.mark.parametrize("state", [{}, {"Kiw": None}, {"Kiw": KIW}, {"Kiw": "zz", "data": {}}, None, []])
def test_generate_code_on_garbage_raises_config_exception(state):
    with pytest.raises(ConfigException):
        generate_code(state)


def test_generate_code_when_code_is_none_raises_config_exception(stub_network, monkeypatch):
    monkeypatch.setattr(Otp, "get_otp_code", lambda self: None)
    with pytest.raises(ConfigException):
        generate_code(make_activated_otp().to_dict())


def test_state_dict_is_json_serialisable():
    state = make_activated_otp().to_dict()
    assert json.loads(json.dumps(state)) == state
    assert "cipher" not in state
    assert "IW" not in state["data"]


def test_activate_returns_state_and_reuses_device_id(monkeypatch):
    seen = {}

    def init(self, Kfact=None, Kiw=None, pinmode=None):
        seen["device_id"] = self.device_id
        self.Kiw = KIW
        self.Kfact = Kfact

    monkeypatch.setattr(Otp, "init", init)
    monkeypatch.setattr(Otp, "activation_start", lambda self: self.init("ab" * 8, "00", 1) or True)
    monkeypatch.setattr(Otp, "activation_finalyze", lambda self, random_bytes=None: Otp.OK)
    state = activate("sms", "4321", {"device_id": "cafe"})
    assert seen["device_id"] == "cafe"
    assert state["device_id"] == "cafe"
    assert state["smsCode"] == "sms"
    assert state["codepin"] == "4321"
    json.dumps(state)


def test_activate_failure_stays_visible(monkeypatch):
    def start(self):
        raise ConfigException({"err": "NOK"})

    monkeypatch.setattr(Otp, "activation_start", start)
    with pytest.raises(ConfigException):
        activate("sms", "4321")


def test_pickle_file_helpers_are_gone():
    for name in ("save_otp", "load_otp", "otp_path", "new_otp_session", "RenameUnpickler"):
        assert not hasattr(otp_module, name)


def _bad_response(self, param, setup=False):
    raise ValueError("Bad response from server")


@pytest.mark.parametrize("failure", [requests.ConnectionError("down"), requests.Timeout("slow")])
def test_generate_code_transport_failure_is_server_error(monkeypatch, failure):
    def start(self):
        raise failure

    monkeypatch.setattr(Otp, "activation_start", start)
    with pytest.raises(OtpServerError) as info:
        generate_code(make_activated_otp().to_dict())
    assert info.value.__cause__ is failure


def test_generate_code_bad_server_answer_is_server_error(monkeypatch):
    monkeypatch.setattr(Otp, "request", _bad_response)
    with pytest.raises(OtpServerError):
        generate_code(make_activated_otp().to_dict())


def test_generate_code_unparsable_xml_is_server_error(monkeypatch):
    class Reply:
        text = "<?xml version='1.0'?><broken"

    monkeypatch.setattr(otp_module.requests, "get", lambda *a, **k: Reply())
    with pytest.raises(OtpServerError):
        generate_code(make_activated_otp().to_dict())


def test_activate_server_failure_is_server_error(monkeypatch):
    def start(self):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(Otp, "activation_start", start)
    with pytest.raises(OtpServerError):
        activate("sms", "4321")
    monkeypatch.setattr(Otp, "activation_start", lambda self: self.request({}, setup=True))
    monkeypatch.setattr(Otp, "request", _bad_response)
    with pytest.raises(OtpServerError):
        activate("sms", "4321")


class _Reply:
    def __init__(self, text):
        self.text = text


@pytest.mark.parametrize("body", ["", "<html>502</html>"])
@pytest.mark.parametrize("call", ["generate", "activate"])
def test_non_xml_body_is_server_error(monkeypatch, body, call):
    monkeypatch.setattr(otp_module.requests, "get", lambda *a, **k: _Reply(body))
    with pytest.raises(OtpServerError):
        if call == "generate":
            generate_code(make_activated_otp().to_dict())
        else:
            activate("sms", "4321")


@pytest.mark.parametrize("answer", [{}, {"err": "OK"}, {"err": "OK", "Kiw": "00"}])
@pytest.mark.parametrize("call", ["generate", "activate"])
def test_malformed_setup_answer_is_server_error(monkeypatch, answer, call):
    monkeypatch.setattr(Otp, "request", lambda self, param, setup=False: answer)
    with pytest.raises(OtpServerError):
        if call == "generate":
            generate_code(make_activated_otp().to_dict())
        else:
            activate("sms", "4321")


def test_old_object_config_exception_passes_through(monkeypatch):
    def start(self):
        raise ConfigException({"err": "NOK"})

    monkeypatch.setattr(Otp, "activation_start", start)
    with pytest.raises(ConfigException):
        generate_code(make_activated_otp().to_dict())


def test_activate_ignores_previous_that_is_not_a_dict(monkeypatch):
    monkeypatch.setattr(Otp, "activation_start", lambda self: True)
    monkeypatch.setattr(Otp, "activation_finalyze", lambda self, random_bytes=None: Otp.OK)
    state = activate("sms", "4321", "x")
    assert state["smsCode"] == "sms"
