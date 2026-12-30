"""Suite-wide guard: a test must never open a real outbound connection (PSA, Discord, GitHub, ...)."""
import socket

import pytest

_LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _is_loopback(address) -> bool:
    if not isinstance(address, tuple) or not address:  # AF_UNIX paths and the like stay local
        return True
    return str(address[0]) in _LOOPBACK


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self, address):
        if not _is_loopback(address):
            raise RuntimeError("network access in tests")
        return real_connect(self, address)

    def connect_ex(self, address):
        if not _is_loopback(address):
            raise RuntimeError("network access in tests")
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
