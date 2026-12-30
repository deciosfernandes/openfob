import socket

import pytest
import requests


def test_real_network_access_fails_loudly():
    """`.invalid` never resolves (RFC 2606); with the guard broken the call fails on DNS, not on the internet."""
    with pytest.raises(RuntimeError, match="network access in tests"):
        socket.socket().connect(("203.0.113.1", 80))  # TEST-NET-3: never routed
    with pytest.raises(RuntimeError, match="network access in tests"):
        socket.socket().connect_ex(("203.0.113.1", 80))
    with pytest.raises((RuntimeError, requests.ConnectionError)) as err:
        requests.get("http://example.invalid", timeout=2)
    assert "network access in tests" in str(err.value) or "example.invalid" in str(err.value)


def test_loopback_is_allowed():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        client = socket.socket()
        client.connect(server.getsockname())
        client.close()
    finally:
        server.close()
