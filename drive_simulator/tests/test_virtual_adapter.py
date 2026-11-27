import json
from dataclasses import asdict
from pathlib import Path
import pytest

from drive_simulator.network.adapter_manager import discover_adapters
from .client import MockClient
from drive_simulator.runtime import Runtime
from drive_simulator.protocol.validation import scaled_pair
from .conftest import free_port, wait_until


def test_windows_km_test_adapter(cfg, request):
    if not request.config.getoption("--virtual-adapter"):
        pytest.skip("Explicit --virtual-adapter option required; localhost is default")
    adapters = discover_adapters()
    matches = {a.ipv4: a for a in adapters if a.is_up and "microsoft km-test loopback" in a.description.lower()}
    local, peer = "169.254.214.170", "169.254.214.171"
    if local not in matches or peer not in matches or matches[local].index != matches[peer].index:
        pytest.skip("Expected two local KM-TEST adapter addresses are not available")
    cfg.set("NETWORK", "ADAPTER_NAME", matches[local].name)
    cfg.set("NETWORK", "LOCAL_IP", local)
    cfg.set("NETWORK", "PEER_IP", peer)
    cfg.set("NETWORK", "LOCAL_PORT", free_port(local))
    cfg.set("NETWORK", "PEER_PORT", free_port(peer))
    runtime = Runtime(cfg)
    try:
        runtime.start()
        with MockClient(runtime.server.local, runtime.server.peer) as client:
            assert client.read(148, function=3) == (1, 0)
            client.command(439, 0x1800)
            client.command(448, 3)
            client.write(814, scaled_pair(2))
            client.command(458, 2)
            wait_until(lambda: runtime.drive.input_registers[914] == 200, timeout=2)
            assert client.read(914) == (200, 0)
            client.command(446, 2)
            assert client.read(924)[0] & 0x800
            client.command(449, 2)
            assert not client.read(924)[0] & 0x800
            client.command(447, 3)
        wait_until(lambda: runtime.server.snapshot()["transmitted"] == 11)
        assert runtime.server.sock.getsockname()[0] == local
        assert runtime.server.snapshot()["invalid"] == 0
        evidence = {"local_adapter": asdict(matches[local]), "peer_adapter": asdict(matches[peer]),
                    "local_endpoint": runtime.server.local, "peer_endpoint": runtime.server.peer,
                    "statistics": runtime.server.snapshot(), "result": "PASS", "scope": "Both endpoints on one local KM-TEST virtual interface; no physical NIC traffic"}
        (Path(__file__).resolve().parents[2] / "docs" / "virtual-adapter-results.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    finally:
        runtime.stop()
