import os
from pathlib import Path
import shutil
import socket
import time
import pytest

from drive_simulator.config import Settings, DEFAULT_PATH
from drive_simulator.runtime import Runtime
from drive_simulator.simulator.virtual_drive import VirtualDrive

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def pytest_addoption(parser):
    parser.addoption("--virtual-adapter", action="store_true", help="Also test the local Microsoft KM-TEST adapter's .170/.171 addresses")


@pytest.fixture
def cfg(tmp_path):
    path = tmp_path / "config.ini"
    shutil.copyfile(DEFAULT_PATH, path)
    settings = Settings(path)
    settings.set("NETWORK", "ADAPTER_NAME", "")
    settings.set("NETWORK", "LOCAL_IP", "127.0.0.1")
    settings.set("NETWORK", "PEER_IP", "127.0.0.1")
    settings.set("CAN", "LOCAL_IP", "127.0.0.1")
    settings.set("CAN", "PEER_IP", "127.0.0.1")
    settings.set("CAN", "ENABLED", "false")
    return settings


@pytest.fixture
def drive(cfg):
    model = VirtualDrive(cfg)
    model.set_connected(True)
    return model


def free_port(ip="127.0.0.1"):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((ip, 0))
        return sock.getsockname()[1]


def wait_until(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.005)
    assert predicate(), "Condition not met before timeout"


@pytest.fixture
def live(cfg):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.bind(("127.0.0.1", 0))
        peer.settimeout(.5)
        cfg.set("NETWORK", "PEER_PORT", peer.getsockname()[1])
        cfg.set("NETWORK", "LOCAL_PORT", free_port())
        runtime = Runtime(cfg)
        runtime.start()
        peer.connect(runtime.server.local)
        try:
            yield runtime, peer
        finally:
            runtime.stop()
