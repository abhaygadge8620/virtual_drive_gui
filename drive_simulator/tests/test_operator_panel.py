import time
import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox
from drive_simulator.protocol.validation import RequestRejected
from drive_simulator.gui.control_panel import feedback_degrees
from .conftest import free_port


def run(drive, seconds):
    for _ in range(int(seconds / .01)):
        drive.step(.01)


def test_power_on_move_and_feedback(drive):
    drive.set_brake(3, True)
    drive.operator_command("ENABLE", 3)
    drive.operator_move_deg(2, 15)
    drive.operator_move_deg(1, -30)
    run(drive, 10)
    drive.sample_feedback()
    snap = drive.snapshot()
    assert snap["axes"]["PAN"]["position_deg"] == pytest.approx(15)
    assert snap["axes"]["TILT"]["position_deg"] == pytest.approx(-30)
    assert feedback_degrees(snap["registers"][914]) == pytest.approx(15)
    assert feedback_degrees(snap["registers"][414]) == pytest.approx(-30)


def test_brake_bits_are_independent(drive):
    drive.set_brake(1, True)
    assert not drive.axes[1].brake and drive.axes[2].brake
    drive.set_brake(2, True)
    drive.set_brake(1, False)
    assert drive.axes[1].brake and not drive.axes[2].brake


def test_set_zero_rebases_position_and_requires_rest(drive):
    drive.set_brake(3, True)
    drive.operator_command("ENABLE", 3)
    drive.operator_move_deg(2, 20)
    run(drive, .5)
    with pytest.raises(RequestRejected, match="stop the axis"):
        drive.set_zero(2)
    run(drive, 10)
    drive.set_zero(3)
    assert drive.axes[2].angular.position == 0 and drive.axes[1].angular.position == 0
    assert drive.snapshot()["registers"][914] == 0
    drive.operator_move_deg(2, 10)
    run(drive, 10)
    assert drive.axes[2].angular.position == pytest.approx(10)


def test_jog_halt_estop_reset(drive):
    drive.set_brake(2, True)
    drive.operator_command("ENABLE", 2)
    drive.operator_jog(2, 1)
    run(drive, 1)
    assert drive.axes[2].angular.velocity > 0
    drive.operator_command("HALT", 2)
    run(drive, 2)
    assert drive.axes[2].angular.velocity == pytest.approx(0)
    drive.operator_command("ESTOP", 3)
    with pytest.raises(RequestRejected, match="fault"):
        drive.operator_move_deg(2, 5)
    drive.operator_command("RESET", 3)
    drive.operator_move_deg(2, 5)


def test_control_tab_drives_the_model(cfg, monkeypatch):
    from drive_simulator.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    cfg.set("NETWORK", "LOCAL_PORT", free_port())
    cfg.set("NETWORK", "PEER_PORT", free_port())
    window = MainWindow(cfg)
    try:
        deadline = time.monotonic() + 5
        while window.connection.adapter.count() == 0 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        window.start_simulator()
        assert window.runtime.drive.connected
        window.panel_action("power_on", 3, None)
        window.control.cards["PAN"].target.setValue(5)
        window.control.cards["PAN"].buttons[4].click()   # Move to
        deadline = time.monotonic() + 5
        while abs(window.runtime.drive.axes[2].angular.position - 5) > 1e-3 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert window.runtime.drive.axes[2].angular.position == pytest.approx(5, abs=1e-3)
        window.tabs.setCurrentWidget(window.control)
        window.control.next_feed = 0   # feed is rate-limited; force a sample now
        window.refresh()
        assert not window.grab().isNull()
        assert "+5.00" in window.control.feed.toPlainText()
        window.panel_action("zero", 3, None)
        assert window.runtime.drive.axes[2].angular.position == 0
    finally:
        window.close()
