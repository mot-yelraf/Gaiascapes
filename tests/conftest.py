"""Keep integration tests from sending OSC to the local audio renderer.

Protocol tests can still inspect their mock sockets, and tests that exercise
UDP can bind a separate loopback port.
"""

import socket

import pytest


@pytest.fixture(autouse=True)
def isolate_default_osc_port(monkeypatch):
    """Keep test cues off the production SuperCollider port."""
    sendto = socket.socket.sendto

    def send_test_packet(connection, packet, *args):
        address = args[-1] if args else None
        if (isinstance(address, tuple) and len(address) >= 2
                and address[1] == 57130 and packet.startswith(b"/gaia/")):
            return len(packet)
        return sendto(connection, packet, *args)

    monkeypatch.setattr(socket.socket, "sendto", send_test_packet)
