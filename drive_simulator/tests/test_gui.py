import os
import time
import pytest
from PyQt6.QtCore import QEvent, QPointF, QRect, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QMessageBox
from drive_simulator.gui.main_window import MainWindow
from drive_simulator.main import configure_gui_platform
from drive_simulator.network.packet_logger import PacketLogger
from .conftest import free_port


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def pump(app, condition, timeout=2):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert condition()


def test_all_tabs_render_start_stop_and_close(app, cfg, monkeypatch):
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(str(args[-1])))
    cfg.set("NETWORK", "LOCAL_PORT", free_port())
    cfg.set("NETWORK", "PEER_PORT", free_port())
    window = MainWindow(cfg)
    try:
        window.show()
        pump(app, lambda: window.connection.adapter.count() > 0)
        assert window.tabs.count() == 8
        for index in range(8):
            window.tabs.setCurrentIndex(index)
            window.refresh()
            app.processEvents()
            assert not window.grab().isNull()
        window.start_simulator()
        assert window.runtime.drive.connected
        assert window.badge.text() == "UDP LISTENING"
        assert "CAN/UDP: Disabled" in window.connection.can_status.text()
        assert not errors
        window.motion.pause_button.setChecked(True)
        assert window.runtime.clock.paused
        window.inject_alarm(2, 8, True)
        assert window.runtime.drive.axes[2].faults & 8
        window.inject_alarm(2, 8, False)
        window.stop_simulator()
        assert not window.runtime.thread.is_alive()
        window.start_simulator()
        assert window.runtime.drive.connected
        assert not errors
    finally:
        window.close()
        app.processEvents()
    assert not window.runtime.server.thread.is_alive()


def test_window_controls_minimize_maximize_and_restore(app, cfg):
    window = MainWindow(cfg)
    try:
        window.show()
        window.maximize_button.click()
        app.processEvents()
        assert window.isMaximized()
        assert window.maximize_button.text() == "Restore"
        window.maximize_button.click()
        app.processEvents()
        assert not window.isMaximized()
        assert window.maximize_button.text() == "Maximize"
        window.minimize_button.click()
        app.processEvents()
        assert window.isMinimized()
    finally:
        window.close()
        app.processEvents()


def test_each_corner_drags_window_across_desktop_coordinates(app, cfg):
    window = MainWindow(cfg)
    try:
        window.show()
        app.processEvents()
        central = window.centralWidget()
        for corner in ((5, 5), (central.width() - 5, 5),
                       (5, central.height() - 5), (central.width() - 5, central.height() - 5)):
            window.move(100, 100)
            app.processEvents()
            local = QPointF(*corner)
            global_pos = QPointF(central.mapToGlobal(local.toPoint()))
            press = QMouseEvent(QEvent.Type.MouseButtonPress, local, global_pos,
                                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            central.mousePressEvent(press)
            move = QMouseEvent(QEvent.Type.MouseMove, local, global_pos + QPointF(-140, 30),
                               Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            central.mouseMoveEvent(move)
            assert window.pos().x() == -40
            assert window.pos().y() == 130
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, local, global_pos + QPointF(-140, 30),
                                  Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            central.mouseReleaseEvent(release)
    finally:
        window.close()
        app.processEvents()


def test_move_to_screen_fits_window_on_display_above_primary(app, cfg):
    class OtherScreen:
        def availableGeometry(self):
            return QRect(280, -1080, 1920, 1032)

        def name(self):
            return "Second display"

    window = MainWindow(cfg)
    try:
        window.show()
        window.move_to_screen(OtherScreen())
        app.processEvents()
        bounds = OtherScreen().availableGeometry()
        assert bounds.contains(window.geometry())
        assert window.pos().y() < 0
        assert "Second display" in window.statusBar().currentMessage()
    finally:
        window.close()
        app.processEvents()


def test_wsl_gui_uses_x11_unless_platform_is_explicit(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    configure_gui_platform()
    assert os.environ["QT_QPA_PLATFORM"] == "xcb"
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")
    configure_gui_platform()
    assert os.environ["QT_QPA_PLATFORM"] == "wayland"


def test_packet_filters_are_exact(app, cfg):
    from drive_simulator.gui.packet_monitor import PacketMonitor
    monitor = PacketMonitor(100)
    logger = PacketLogger(100)
    for validation in ("VALID", "INVALID: CRC mismatch", "DROPPED"):
        logger.record("RX", ("127.0.0.1", 1), ("127.0.0.1", 2), b"x", "READ_HOLDING@148", validation)
    monitor.model.append(logger.since(0))
    monitor.validation.setCurrentText("VALID")
    assert len(monitor.filtered_packets()) == 1
    monitor.direction.setCurrentText("TX")
    assert monitor.filtered_packets() == []
    monitor.direction.setCurrentText("All")
    monitor.validation.setCurrentText("All")
    monitor.command.setText("148")
    assert len(monitor.filtered_packets()) == 3
    monitor.close()


def test_missing_configured_address_never_silently_selects_loopback(app, cfg):
    from drive_simulator.gui.connection_panel import ConnectionPanel
    from drive_simulator.network.adapter_manager import Adapter
    cfg.set("NETWORK", "LOCAL_IP", "169.254.214.170")
    panel = ConnectionPanel(cfg)
    loopback = Adapter("lo", "127.0.0.1", "255.0.0.0", 1, True)
    expected = Adapter("dummy0", "169.254.214.170", "255.255.0.0", 2, True, "Virtual test adapter")
    try:
        panel.populate([loopback])
        assert panel.adapter.currentData() is None
        assert panel.local_ip.text() == expected.ipv4
        with pytest.raises(ValueError, match="169.254.214.170 is not available"):
            panel.apply()
        panel.populate([loopback, expected])
        assert panel.adapter.currentData() == expected
        panel.apply()
        assert cfg.text("NETWORK", "ADAPTER_NAME") == "dummy0"
        assert cfg.text("NETWORK", "LOCAL_IP") == expected.ipv4
    finally:
        panel.close()


def test_gui_timer_keeps_running_during_udp_load(app, cfg, monkeypatch):
    import threading
    from PyQt6.QtCore import QTimer
    from .client import MockClient
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(str(args[-1])))
    cfg.set("NETWORK", "LOCAL_PORT", free_port())
    cfg.set("NETWORK", "PEER_PORT", free_port())
    window = MainWindow(cfg)
    ticks = []
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    def load():
        try:
            with MockClient(window.runtime.server.local, window.runtime.server.peer) as client:
                for _ in range(300):
                    client.read(914)
        except Exception as exc:
            errors.append(str(exc))
    worker = None
    try:
        pump(app, lambda: window.connection.adapter.count() > 0)
        window.start_simulator()
        timer.start()
        worker = threading.Thread(target=load)
        worker.start()
        pump(app, lambda: not worker.is_alive(), timeout=5)
        assert not errors
        assert len(ticks) >= 1
        assert window.runtime.server.snapshot()["received"] == 300
    finally:
        if worker:
            worker.join(1)
        timer.stop()
        window.close()


def test_incoming_can_moves_live_gui_and_feedback(app, cfg, monkeypatch):
    import socket
    from .test_can import profile, move, poll, decode_positions
    from drive_simulator.protocol.can import encode_frame
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(str(args[-1])))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.bind(("127.0.0.1", 0))
        peer.settimeout(.5)
        cfg.set("NETWORK", "LOCAL_PORT", free_port())
        cfg.set("NETWORK", "PEER_PORT", free_port())
        cfg.set("CAN", "ENABLED", "true")
        cfg.set("CAN", "LOCAL_PORT", free_port())
        cfg.set("CAN", "PEER_PORT", peer.getsockname()[1])
        window = MainWindow(cfg)
        try:
            window.show()
            pump(app, lambda: window.connection.adapter.count() > 0)
            window.start_simulator()
            assert not errors
            assert window.badge.text() == "CAN WAITING"
            window.panel_action("power_on", 3, None)
            window.tabs.setCurrentIndex(1)
            peer.connect(window.runtime.can_server.local)
            poll(peer)
            peer.send(encode_frame(profile(velocity=8000, acceleration=1600)))
            peer.send(encode_frame(move(3)))
            card = window.control.cards["PAN"]
            pump(app, lambda: float(card.values["Position"].text().rstrip("°")) > .1)
            assert window.badge.text() == "CAN UP"
            assert "CAN MOVE_DEG" in card.values["Last command"].text()
            assert "counts" in card.values["CAN feedback"].text()
            assert any(row["axes"]["PAN"]["position_deg"] > 0 for row in window.motion.history)
            assert decode_positions(poll(peer))[1] > 0
            pump(app, lambda: card.values["Position"].text() == "+3.000°", timeout=3)
            assert decode_positions(poll(peer))[1] == pytest.approx(3, abs=.001)
        finally:
            window.close()
            app.processEvents()
        assert not window.runtime.can_server.snapshot()["thread_alive"]
