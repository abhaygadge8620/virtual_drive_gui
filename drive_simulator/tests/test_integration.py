import csv
import time
import pytest
from drive_simulator.protocol.parser import Request
from drive_simulator.protocol.validation import scaled_pair
from drive_simulator.network.packet_logger import PacketLogger
from .test_network import exchange
from .conftest import wait_until


def test_full_loopback_virtual_motion_and_fault(live):
    runtime, peer = live
    exchange(peer, Request(1, 6, 439, 1, (0x1800,)))
    exchange(peer, Request(1, 6, 448, 1, (3,)))
    exchange(peer, Request(1, 16, 814, 2, scaled_pair(2)))
    exchange(peer, Request(1, 6, 458, 1, (2,)))
    wait_until(lambda: runtime.drive.snapshot()["axes"]["PAN"]["position_deg"] == 2, timeout=2)
    wait_until(lambda: runtime.drive.input_registers[914] == 200)
    assert exchange(peer, Request(1, 4, 914, 2)).values == (200, 0)
    runtime.pause(True)
    current_time = runtime.drive.snapshot()["time"]
    time.sleep(.05)
    assert runtime.drive.snapshot()["time"] == pytest.approx(current_time, abs=.011)
    exchange(peer, Request(1, 6, 446, 1, (2,)))
    assert exchange(peer, Request(1, 4, 924, 2)).values[0] & 0x800
    exchange(peer, Request(1, 6, 449, 1, (2,)))
    assert not exchange(peer, Request(1, 4, 924, 2)).values[0] & 0x800
    runtime.pause(False)


def test_packet_history_bounded_and_csv(tmp_path):
    packets = PacketLogger(5)
    for i in range(10):
        packets.record("RX", ("127.0.0.1", 1), ("127.0.0.1", 2), bytes((i,)), "READ", "VALID", str(i))
    assert len(packets.since(0)) == 5
    path = tmp_path / "packets.csv"
    packets.export_csv(path, packets.since(0))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 5
    assert rows[-1]["hex_data"] == "09"


def test_sustained_polling_does_not_starve_simulation(live):
    runtime, peer = live
    started = time.perf_counter()
    initial_time = runtime.drive.snapshot()["time"]
    for _ in range(500):
        assert exchange(peer, Request(1, 4, 914, 2)).values == (0, 0)
    duration = time.perf_counter() - started
    wait_until(lambda: runtime.server.snapshot()["transmitted"] == 500)
    assert runtime.server.snapshot()["invalid"] == 0
    assert runtime.server.snapshot()["dropped"] == 0
    assert runtime.drive.snapshot()["time"] > initial_time
    print(f"\n500 request/reply exchanges: {duration:.3f}s, {500/duration:.1f} exchanges/s")
