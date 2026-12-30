from psacc.psa.mqtt import MqttLink


def test_stop_before_connect_is_safe_and_not_connected():
    link = MqttLink(lambda: None, lambda rc: None, lambda topic, payload: None)
    assert link.connected() is False
    link.stop()
    link.stop()
    assert link.connected() is False
