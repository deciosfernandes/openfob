"""Thin paho wrapper for the PSA remote broker: forwards events, holds no token, retry or JSON logic."""
import logging
from typing import Callable

import paho.mqtt.client as mqtt

logger = logging.getLogger(__name__)

MQTT_SERVER = "mwa.mpsa.com"
MQTT_PORT = 8885
KEEPALIVE_S = 60
USERNAME = "IMA_OAUTH_ACCESS_TOKEN"


class MqttLink:
    def __init__(self, on_connect: Callable[[], None], on_disconnect: Callable[[int], None],
                 on_message: Callable[[str, bytes], None]):
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_message = on_message
        self._client: mqtt.Client | None = None
        self._topics: list[str] = []

    def connect(self, token: str, topics: list[str]) -> None:
        """Asynchronous: returns at once; on CONNACK 0 subscribes to `topics`, then calls on_connect."""
        self.stop()
        self._topics = list(topics)
        client = mqtt.Client(clean_session=True, protocol=mqtt.MQTTv311)
        client.tls_set_context()
        client.username_pw_set(USERNAME, token)
        client.on_connect = self._handle_connect
        client.on_disconnect = self._handle_disconnect
        client.on_message = self._handle_message
        self._client = client
        client.connect(MQTT_SERVER, MQTT_PORT, KEEPALIVE_S)
        client.loop_start()

    def set_token(self, token: str) -> None:
        """Used by paho's next reconnect."""
        if self._client:
            self._client.username_pw_set(USERNAME, token)

    def publish(self, topic: str, payload: str) -> None:
        if self._client:
            self._client.publish(topic, payload)

    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected()

    def stop(self) -> None:
        client, self._client = self._client, None
        if client:
            client.on_disconnect = None
            client.disconnect()
            client.loop_stop()

    def _handle_connect(self, client, userdata, flags, result_code, *args):  # pylint: disable=unused-argument
        if result_code != 0:
            logger.warning("MQTT connection refused: %s (rc=%s)", mqtt.connack_string(result_code), result_code)
            return
        for topic in self._topics:
            client.subscribe(topic)
        logger.info("MQTT connected, subscribed to %d topics", len(self._topics))
        self._on_connect()

    def _handle_disconnect(self, client, userdata, result_code):  # pylint: disable=unused-argument
        self._on_disconnect(result_code)

    def _handle_message(self, client, userdata, msg):  # pylint: disable=unused-argument
        self._on_message(msg.topic, msg.payload)
