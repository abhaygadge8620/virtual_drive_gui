"""Python-only CAN wire, motion and UDP integration checks."""
import socket
import time

import pytest

from drive_simulator.protocol.can import (CanFrame, encode_frame, decode_frame, parse_command,
                                          position_frame, degrees_to_counts, COUNTS_PER_DEGREE)
from drive_simulator.protocol.validation import ProtocolError, RequestRejected
from drive_simulator.runtime import Runtime
from .conftest import free_port, wait_until


def command(code, axis=1, payload=None):
    return CanFrame(1, payload if payload is not None else bytes([0, 0, axis, code, 0, 0, 0, 0]))


def profile(axis=1, velocity=2000, acceleration=400):
    return command(41, axis, bytes([0, 0, axis, 41]) + acceleration.to_bytes(2, "big") + velocity.to_bytes(2, "big"))


def move(degrees, axis=1):
    value = round(degrees * 100).to_bytes(4, "big", signed=True)
    return command(40, axis, value[:2] + bytes([axis, 40, 0, 0]) + value[2:])


def decode_positions(frame):
    # Independent reconstruction of drive_can.c's reordered int32 fields.
    result = []
    for start in (0, 4):
        low_high = frame.data[start:start + 4]
        result.append(int.from_bytes(low_high[2:] + low_high[:2], "big", signed=True) / COUNTS_PER_DEGREE)
    return result


def test_wire_vectors_and_c_axis_layout():
    poll = bytes.fromhex("01020040080000000000000000000000")
    assert decode_frame(poll) == CanFrame(0x201, remote=True)
    assert encode_frame(CanFrame(0x201, remote=True)) == poll
    assert position_frame(-4096, 4096).data.hex() == "f000ffff10000000"
    assert encode_frame(position_frame(-4096, 4096)).hex() == "0102000008000000f000ffff10000000"
    assert parse_command(CanFrame(1, bytes.fromhex("ffff00280000f830"))) == (1, 40, -20)
    assert parse_command(CanFrame(1, bytes.fromhex("00000129019007d0"))) == (2, 41, (2, 4))
    assert degrees_to_counts(-2.25) == -4096
    assert degrees_to_counts(2.25) == 4096


@pytest.mark.parametrize("packet", [
    b"", bytes(15), bytes(17),
    bytes.fromhex("01020080080000000000000000000000"),  # extended frame
    bytes.fromhex("01020020080000000000000000000000"),  # error frame
    bytes.fromhex("01020040090000000000000000000000"),  # invalid DLC
    bytes.fromhex("01020040080100000000000000000000"),  # reserved byte
    bytes.fromhex("01020040080000000100000000000000"),  # RTR has data
])
def test_malformed_frames(packet):
    with pytest.raises(ProtocolError):
        decode_frame(packet)


def test_can_motion_and_modbus_feedback_share_axes(drive):
    drive.set_brake(3, True)
    drive.operator_command("ENABLE", 3)
    drive.handle_can(profile(0, 8000, 1600))
    drive.handle_can(profile(1, 8000, 1600))
    drive.handle_can(move(-12, 0))
    drive.handle_can(move(2, 1))
    for _ in range(150):
        drive.step(.01)
    drive.sample_feedback()
    snapshot = drive.snapshot()
    assert snapshot["axes"]["PAN"]["position_deg"] == 2
    assert snapshot["axes"]["TILT"]["position_deg"] == -12
    assert snapshot["registers"][914] == 200
    assert snapshot["registers"][414] == 34800
    assert drive.holding[814] == 200
    assert decode_positions(drive.handle_can(CanFrame(0x201, remote=True))) == pytest.approx([-12, 2], abs=.001)


def test_rejected_moves_do_not_mutate_target_or_bypass_interlocks(drive):
    before = drive.axes[2].angular.target
    drive.handle_can(profile())
    with pytest.raises(RequestRejected, match="disabled"):
        drive.handle_can(move(5))
    drive.operator_command("ENABLE", 2)
    with pytest.raises(RequestRejected, match="brake"):
        drive.handle_can(move(5))
    drive.set_brake(2, True)
    with pytest.raises(RequestRejected, match="limits"):
        drive.handle_can(move(95))
    assert drive.axes[2].angular.target == before
    drive.handle_can(command(39))
    with pytest.raises(RequestRejected, match="fault"):
        drive.handle_can(move(5))
    drive.handle_can(command(23))
    with pytest.raises(RequestRejected, match="profile"):
        drive.handle_can(move(5))


@pytest.mark.parametrize("frame", [command(250), command(40, 2), profile(velocity=0), profile(acceleration=0),
                                       CanFrame(2, bytes(8)), CanFrame(1, bytes(7), dlc=7)])
def test_reject_unsupported_commands_without_motion(drive, frame):
    before = drive.snapshot()["axes"]
    with pytest.raises(RequestRejected):
        drive.handle_can(frame)
    for name, old in before.items():
        new = drive.snapshot()["axes"][name]
        for field in ("target_deg", "position_deg", "velocity_deg", "enabled", "brake"):
            assert new[field] == old[field]


def test_reset_can_preserves_encoder_and_requires_new_profile(drive):
    drive.set_brake(1, True)
    drive.operator_command("ENABLE", 1)
    drive.handle_can(profile(0))
    drive.handle_can(move(-12, 0))
    drive.handle_can(command(12, 0))
    assert drive.axes[1].angular.position == -10
    assert drive.holding[314] == (-1000 & 0xFFFF)
    assert not drive.axes[1].can_profile_set


def test_can_halt_disable_and_faults(drive):
    drive.set_brake(2, True)
    drive.handle_can(command(22))
    drive.handle_can(profile(velocity=8000, acceleration=1600))
    drive.handle_can(move(20))
    for _ in range(50):
        drive.step(.01)
    assert drive.axes[2].angular.velocity > 0
    drive.handle_can(command(24))
    for _ in range(100):
        drive.step(.01)
    assert drive.axes[2].angular.velocity == 0
    assert 0 < drive.axes[2].angular.position < 20
    drive.handle_can(command(39))
    assert drive.axes[2].faults & 0x800
    drive.handle_can(command(23))
    assert not drive.axes[2].faults
    drive.handle_can(command(21))
    assert not drive.axes[2].enabled


def test_encoder_freeze_affects_can_feedback(drive):
    before = drive.handle_can(CanFrame(0x201, remote=True))
    drive.injection.encoder_freeze = True
    drive.axes[2].angular.position = 4
    drive.sample_feedback()
    assert drive.handle_can(CanFrame(0x201, remote=True)) == before
    drive.injection.encoder_freeze = False
    drive.sample_feedback()
    assert decode_positions(drive.handle_can(CanFrame(0x201, remote=True)))[1] == pytest.approx(4, abs=.001)


@pytest.fixture
def can_live(cfg):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.bind(("127.0.0.1", 0))
        peer.settimeout(.5)
        cfg.set("NETWORK", "LOCAL_PORT", free_port())
        cfg.set("NETWORK", "PEER_PORT", free_port())
        cfg.set("CAN", "ENABLED", "true")
        cfg.set("CAN", "LOCAL_PORT", free_port())
        cfg.set("CAN", "PEER_PORT", peer.getsockname()[1])
        runtime = Runtime(cfg)
        runtime.start()
        peer.connect(runtime.can_server.local)
        try:
            yield runtime, peer
        finally:
            runtime.stop()


def poll(peer):
    peer.send(encode_frame(CanFrame(0x201, remote=True)))
    return decode_frame(peer.recv(256))


def test_udp_can_motion_reply_and_packet_monitor(can_live):
    runtime, peer = can_live
    runtime.drive.set_brake(3, True)
    runtime.drive.operator_command("ENABLE", 3)
    assert decode_positions(poll(peer)) == pytest.approx([-10, 0], abs=.001)
    peer.send(encode_frame(profile(velocity=8000, acceleration=1600)))
    peer.send(encode_frame(move(2)))
    wait_until(lambda: runtime.drive.axes[2].angular.position > 0)
    during = decode_positions(poll(peer))[1]
    wait_until(lambda: runtime.drive.axes[2].angular.position == 2, timeout=2)
    wait_until(lambda: runtime.drive.input_registers[914] == 200)
    assert decode_positions(poll(peer))[1] == pytest.approx(2, abs=.001)
    assert during < 2
    assert runtime.can_server.snapshot()["peer_fresh"]
    packets = runtime.packets.since(0)
    assert any(p.protocol == "CAN/UDP" and "MOVE_DEG" in p.command for p in packets)
    assert any(p.direction == "TX" and p.command == "CAN POSITION 0x201" for p in packets)


def test_can_health_requires_reply_expires_and_stops(can_live):
    runtime, peer = can_live
    runtime.cfg.set("CAN", "FRESHNESS_TIMEOUT_MS", "100")
    peer.send(encode_frame(profile()))
    wait_until(lambda: runtime.can_server.snapshot()["received"] == 1)
    assert not runtime.can_server.snapshot()["peer_fresh"]
    poll(peer)
    wait_until(lambda: runtime.can_server.snapshot()["peer_fresh"])
    wait_until(lambda: runtime.can_server.snapshot()["link_state"] == "Stale")
    runtime.stop()
    assert runtime.can_server.snapshot()["link_state"] == "Stopped"


def test_can_invalid_source_and_command_are_not_applied(can_live):
    runtime, peer = can_live
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
        stranger.sendto(encode_frame(command(22)), runtime.can_server.local)
    peer.send(b"bad")
    peer.send(encode_frame(command(250)))
    wait_until(lambda: runtime.can_server.snapshot()["rejected"] == 1)
    assert runtime.can_server.snapshot()["source_rejected"] == 1
    assert runtime.can_server.snapshot()["invalid"] == 1
    assert not runtime.drive.axes[2].enabled
    assert not runtime.can_server.snapshot()["peer_fresh"]
    assert poll(peer).can_id == 0x201


def test_can_loss_and_delayed_shutdown(can_live):
    runtime, peer = can_live
    runtime.drive.injection.communication_timeout = True
    peer.send(encode_frame(command(22)))
    wait_until(lambda: runtime.can_server.snapshot()["dropped"] == 1)
    assert not runtime.drive.axes[2].enabled
    runtime.drive.injection.communication_timeout = False
    runtime.drive.injection.latency_ms = 1000
    peer.send(encode_frame(CanFrame(0x201, remote=True)))
    wait_until(lambda: runtime.can_server.snapshot()["pending"] == 1)
    runtime.stop()
    assert runtime.can_server.snapshot()["pending"] == 0
    assert not runtime.can_server.snapshot()["peer_fresh"]


def test_can_bind_failure_rolls_back_modbus(cfg):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        cfg.set("NETWORK", "LOCAL_PORT", free_port())
        cfg.set("CAN", "ENABLED", "true")
        cfg.set("CAN", "LOCAL_PORT", occupied.getsockname()[1])
        runtime = Runtime(cfg)
        with pytest.raises(OSError):
            runtime.start()
        assert not runtime.server.snapshot()["thread_alive"]
        assert not runtime.drive.connected
        assert runtime.can_server.snapshot()["error"]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as available:
            available.bind(runtime.server.local)


def test_can_runtime_restart_and_worker_failure(can_live):
    runtime, peer = can_live
    poll(peer)
    runtime.stop()
    runtime.start()
    assert not runtime.can_server.snapshot()["peer_fresh"]
    assert poll(peer).can_id == 0x201
    runtime.can_server.stop()
    wait_until(lambda: bool(runtime.simulation_error))
    wait_until(lambda: not runtime.drive.connected)
    assert not runtime.server.snapshot()["thread_alive"]


def test_can_corrupted_reply_does_not_mark_link_up(can_live):
    runtime, peer = can_live
    runtime.drive.injection.invalid_length = True
    peer.send(encode_frame(CanFrame(0x201, remote=True)))
    assert len(peer.recv(256)) == 15
    assert not runtime.can_server.snapshot()["peer_fresh"]
