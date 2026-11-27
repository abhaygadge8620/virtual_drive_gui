import socket
import time
import pytest
from drive_simulator.protocol.parser import Request
from drive_simulator.protocol.encoder import encode_request
from drive_simulator.protocol.decoder import decode_response
from drive_simulator.protocol.validation import ProtocolError, append_crc
from drive_simulator.network.adapter_manager import discover_adapters, validate_bind
from drive_simulator.runtime import Runtime
from .conftest import wait_until, free_port


def exchange(peer, request):
    peer.send(encode_request(request))
    return decode_response(peer.recv(65535), request)


def test_udp_binding_and_probe(live):
    runtime, peer = live
    assert runtime.server.sock.getsockname()[0] == "127.0.0.1"
    assert exchange(peer, Request(1, 3, 148, 2)).values == (1, 0)
    wait_until(lambda: runtime.server.snapshot()["transmitted"] == 1)
    assert runtime.server.snapshot()["received"] == 1
    assert runtime.server.snapshot()["peer_fresh"]


def test_stopped_responder_does_not_report_active_peer(live):
    runtime, peer = live
    exchange(peer, Request(1, 3, 148, 2))
    wait_until(lambda: runtime.server.snapshot()["peer_fresh"])
    runtime.stop()
    assert not runtime.server.snapshot()["peer_fresh"]


def test_invalid_crc_length_wrong_unit_and_source(live):
    runtime, peer = live
    valid = encode_request(Request(1, 6, 448, 1, (3,)))
    peer.send(valid[:-1] + bytes((valid[-1] ^ 1,)))
    peer.send(b"\x01")
    peer.send(encode_request(Request(2, 6, 448, 1, (3,))))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
        stranger.sendto(valid, runtime.server.local)
    wait_until(lambda: runtime.server.snapshot()["dropped"] == 4)
    assert runtime.server.snapshot()["invalid"] == 2
    assert runtime.server.snapshot()["source_rejected"] == 1
    assert not runtime.drive.axes[2].enabled
    peer.settimeout(.05)
    with pytest.raises(socket.timeout):
        peer.recv(256)
    peer.settimeout(.5)
    assert exchange(peer, Request(1, 3, 148, 2)).values == (1, 0)


def test_unsupported_requests_return_evidenced_exception(live):
    runtime, peer = live
    peer.send(append_crc(bytes((1, 0x41))))
    assert decode_response(peer.recv(256)).exception == 1
    assert exchange(peer, Request(1, 6, 999, 1, (3,))).exception == 2
    assert runtime.drive.last_rejected


def test_timeout_and_packet_loss(live):
    runtime, peer = live
    with runtime.drive.lock:
        runtime.drive.injection.communication_timeout = True
    peer.send(encode_request(Request(1, 6, 448, 1, (3,))))
    peer.settimeout(.06)
    with pytest.raises(socket.timeout):
        peer.recv(256)
    assert not runtime.drive.axes[2].enabled
    with runtime.drive.lock:
        runtime.drive.injection.communication_timeout = False
        runtime.drive.injection.packet_loss_percent = 100
    peer.send(encode_request(Request(1, 3, 148, 2)))
    with pytest.raises(socket.timeout):
        peer.recv(256)
    wait_until(lambda: runtime.server.snapshot()["dropped"] == 2)


def test_freshness_is_diagnostic_not_invented_motor_watchdog(live):
    runtime, peer = live
    runtime.cfg.set("NETWORK", "FRESHNESS_TIMEOUT_MS", 20)
    exchange(peer, Request(1, 6, 448, 1, (2,)))
    wait_until(lambda: not runtime.server.snapshot()["peer_fresh"])
    assert runtime.drive.axes[2].enabled


def test_delay_and_response_corruption(live):
    runtime, peer = live
    with runtime.drive.lock:
        runtime.drive.injection.latency_ms = 80
    started = time.monotonic()
    exchange(peer, Request(1, 3, 148, 2))
    assert time.monotonic() - started >= .07
    for kind in ("corrupt_crc", "invalid_length"):
        with runtime.drive.lock:
            runtime.drive.injection.latency_ms = 0
            runtime.drive.injection.corrupt_crc = kind == "corrupt_crc"
            runtime.drive.injection.invalid_length = kind == "invalid_length"
        peer.send(encode_request(Request(1, 3, 148, 2)))
        with pytest.raises(ProtocolError):
            decode_response(peer.recv(256))


def test_bounded_delay_queue_and_shutdown(live):
    runtime, peer = live
    runtime.stop()
    runtime.cfg.set("NETWORK", "MAX_PENDING", 2)
    runtime.server = type(runtime.server)(runtime.cfg, runtime.drive, runtime.packets)
    runtime.start()
    with runtime.drive.lock:
        runtime.drive.injection.latency_ms = 1000
    for _ in range(10):
        peer.send(encode_request(Request(1, 3, 148, 2)))
    wait_until(lambda: runtime.server.snapshot()["received"] == 10)
    assert runtime.server.snapshot()["pending"] <= 2
    assert runtime.server.snapshot()["dropped"] >= 8
    started = time.monotonic()
    runtime.stop()
    assert time.monotonic() - started < .5
    assert runtime.server.snapshot()["pending"] == 0


def test_repeated_start_stop_and_port_release(live):
    runtime, peer = live
    for _ in range(4):
        exchange(peer, Request(1, 3, 148, 2))
        runtime.stop()
        assert not runtime.server.thread.is_alive()
        assert not runtime.thread.is_alive()
        runtime.start()
    exchange(peer, Request(1, 3, 148, 2))


def test_port_collision_and_invalid_adapter(cfg):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        cfg.set("NETWORK", "LOCAL_PORT", occupied.getsockname()[1])
        runtime = Runtime(cfg)
        with pytest.raises(OSError):
            runtime.start()
        assert runtime.server.snapshot()["socket_errors"] == 1
    cfg.set("NETWORK", "LOCAL_IP", "192.0.2.50")
    with pytest.raises(ValueError, match="not assigned"):
        Runtime(cfg).start()


def test_adapter_discovery_and_no_physical_bind():
    adapters = discover_adapters()
    assert any(a.ipv4 == "127.0.0.1" and a.is_up and a.index > 0 for a in adapters)
    for adapter in adapters:
        if adapter.is_up and not adapter.virtual:
            with pytest.raises(ValueError, match="virtual"):
                validate_bind(adapter.ipv4)
