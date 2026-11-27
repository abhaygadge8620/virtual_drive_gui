import logging
import os
from pathlib import Path
from PyQt6.QtGui import QFontDatabase, QFont
from PyQt6.QtCore import QEvent, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTabWidget, QMessageBox, QPushButton

from ..network.adapter_manager import discover_adapters
from ..protocol.commands import Fault
from ..runtime import Runtime
from .connection_panel import ConnectionPanel
from .drive_status_panel import DriveStatusPanel
from .control_panel import ControlPanel
from ..protocol.validation import RequestRejected
from .plots import MotionPanel
from .telemetry_panel import TelemetryPanel
from .packet_monitor import PacketMonitor
from .fault_panel import FaultPanel
from .diagnostics_panel import DiagnosticsPanel

STYLE = """
QWidget { background: #101923; color: #dde7f1; font-family: 'Segoe UI'; font-size: 10pt; }
QMainWindow { background: #101923; }
QLabel#title { font-size: 23pt; font-weight: 600; color: #f3f8fc; }
QLabel#subtitle { color: #92a6bb; }
QLabel#axis_value { font-size: 22pt; font-weight: 600; padding: 16px; }
QLabel#badge { background: #17352f; color: #63dcc5; padding: 10px 20px; border-radius: 6px; font-weight: 600; }
QTabWidget::pane { border: 1px solid #2b3b4c; border-radius: 5px; }
QTabBar::tab { background: #182431; color: #9db0c3; padding: 12px 17px; margin-right: 2px; }
QTabBar::tab:selected { background: #244151; color: #90eee0; border-bottom: 2px solid #63dcc5; }
QPushButton { background: #233548; border: 1px solid #395269; border-radius: 5px; padding: 9px 16px; }
QPushButton:hover { background: #304b63; }
QPushButton:disabled { color: #65778a; background: #17222e; }
QPushButton#primary { background: #17665a; border-color: #288b78; color: white; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: #182635; border: 1px solid #34495e; padding: 7px; border-radius: 4px; }
QGroupBox { border: 1px solid #34495e; border-radius: 6px; margin-top: 15px; padding: 16px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; color: #9fb6ca; }
QTableWidget, QTableView, QPlainTextEdit { background: #121e2b; alternate-background-color: #192736; border: 1px solid #2d4154; gridline-color: #263a4c; selection-background-color: #285267; }
QHeaderView::section { background: #203245; color: #b9cbdc; padding: 8px; border: 0; }
QStatusBar { color: #92a6bb; }
"""


class AdapterScan(QThread):
    completed = pyqtSignal(list)
    failed = pyqtSignal(str)

    def run(self):
        try:
            self.completed.emit(discover_adapters())
        except Exception as exc:
            self.failed.emit(str(exc))


class DraggableCentralWidget(QWidget):
    """Let the unused inner corners act as window move handles."""

    CORNER_SIZE = 20

    def __init__(self):
        super().__init__()
        self._drag_offset = None
        self.setMouseTracking(True)

    def _in_corner(self, position):
        x, y = position.x(), position.y()
        return (x < self.CORNER_SIZE or x >= self.width() - self.CORNER_SIZE) and (
            y < self.CORNER_SIZE or y >= self.height() - self.CORNER_SIZE
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._in_corner(event.position()):
            window = self.window()
            if window.isMaximized():
                window.showNormal()
                window.move(event.globalPosition().toPoint().x() - window.width() // 2,
                            event.globalPosition().toPoint().y() - self.CORNER_SIZE)
            self._drag_offset = event.globalPosition().toPoint() - window.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        self.setCursor(Qt.CursorShape.SizeAllCursor if self._in_corner(event.position()) else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, cfg, logging_session=None):
        super().__init__()
        self.cfg = cfg
        self.logging_session = logging_session
        self.runtime = Runtime(cfg)
        self.last_packet_sequence = 0
        self.last_packet = None
        self.scan = None
        self.setWindowTitle(cfg.text("GENERAL", "SIMULATOR_NAME") + " · SIL")
        # Qt's Windows offscreen platform has no system font enumeration.
        # Load the installed font for both readable previews and normal fallback.
        if not QFontDatabase.families() and os.name == "nt":
            font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"
            QFontDatabase.addApplicationFont(str(font_path))
        self.setFont(QFont("Segoe UI", 10))
        self.setMinimumSize(1000, 700)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1360, max(1000, available.width() - 40)),
                    min(900, max(700, available.height() - 40)))
        self.setStyleSheet(STYLE)
        central = DraggableCentralWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 16)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("VIRTUAL DRIVE")
        title.setObjectName("title")
        subtitle = QLabel("SOFTWARE-IN-THE-LOOP  /  TWO AXES  /  MODBUS + CAN OVER UDP")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch()
        self.badge = QLabel("OFFLINE")
        self.badge.setObjectName("badge")
        header.addWidget(self.badge)
        self.move_screen_button = QPushButton("Move screen")
        self.move_screen_button.clicked.connect(self.move_to_next_screen)
        header.addWidget(self.move_screen_button)
        self.minimize_button = QPushButton("Minimize")
        self.minimize_button.setToolTip("Minimize the simulator window")
        self.minimize_button.clicked.connect(self.showMinimized)
        header.addWidget(self.minimize_button)
        self.maximize_button = QPushButton("Maximize")
        self.maximize_button.setToolTip("Maximize the simulator window")
        self.maximize_button.clicked.connect(self.toggle_maximized)
        header.addWidget(self.maximize_button)
        layout.addLayout(header)
        layout.addSpacing(12)
        self.tabs = QTabWidget()
        self.connection = ConnectionPanel(cfg)
        self.control = ControlPanel(cfg)
        self.drive_status = DriveStatusPanel()
        self.motion = MotionPanel(cfg)
        self.telemetry = TelemetryPanel(cfg)
        self.packets = PacketMonitor(cfg.integer("LOGGING", "PACKET_HISTORY"))
        self.faults = FaultPanel(cfg)
        self.diagnostics = DiagnosticsPanel()
        for label, panel in (("Connection", self.connection), ("Drive Control", self.control), ("Drive Status", self.drive_status), ("Virtual Motion", self.motion),
                             ("Telemetry", self.telemetry), ("Packet Monitor", self.packets), ("Fault Injection", self.faults), ("Diagnostics", self.diagnostics)):
            self.tabs.addTab(panel, label)
        layout.addWidget(self.tabs)
        self.setCentralWidget(central)
        self.connection.start_requested.connect(self.start_simulator)
        self.connection.stop_requested.connect(self.stop_simulator)
        self.connection.save_requested.connect(self.save_settings)
        self.connection.refresh_requested.connect(self.refresh_adapters)
        self.motion.speed_changed.connect(lambda value: self.runtime.set_speed(value))
        self.motion.pause_changed.connect(lambda value: self.runtime.pause(value))
        self.control.action_requested.connect(self.panel_action)
        self.faults.alarm_requested.connect(self.inject_alarm)
        self.faults.injection_changed.connect(self.change_injection)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(round(1000 / cfg.number("GENERAL", "GUI_REFRESH_HZ")))
        app = QApplication.instance()
        app.screenAdded.connect(self.update_screen_button)
        app.screenRemoved.connect(self.update_screen_button)
        self.update_screen_button()
        self.refresh_adapters()
        self.refresh()

    def update_screen_button(self, _screen=None):
        count = len(QApplication.screens())
        self.move_screen_button.setEnabled(count > 1)
        self.move_screen_button.setToolTip(
            "Move the simulator to the next display" if count > 1
            else "Only one display detected. Set the desktop display mode to Extend."
        )

    def move_to_next_screen(self):
        screens = QApplication.screens()
        if len(screens) < 2:
            self.statusBar().showMessage("Only one display detected. Set the desktop display mode to Extend.")
            return
        current = QApplication.screenAt(self.frameGeometry().center())
        if current not in screens:
            current = self.windowHandle().screen() if self.windowHandle() else None
        index = screens.index(current) if current in screens else 0
        target = screens[(index + 1) % len(screens)]
        self.move_to_screen(target)

    def move_to_screen(self, screen):
        self.showNormal()
        available = screen.availableGeometry()
        self.resize(min(self.width(), max(self.minimumWidth(), available.width() - 40)),
                    min(self.height(), max(self.minimumHeight(), available.height() - 40)))
        self.move(available.x() + (available.width() - self.width()) // 2,
                  available.y() + (available.height() - self.height()) // 2)
        self.raise_()
        self.activateWindow()
        self.statusBar().showMessage(f"Moved to display: {screen.name()}")

    def toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange:
            maximized = self.isMaximized()
            self.maximize_button.setText("Restore" if maximized else "Maximize")
            self.maximize_button.setToolTip("Restore the simulator window" if maximized else "Maximize the simulator window")
        super().changeEvent(event)

    def refresh_adapters(self):
        if self.scan and self.scan.isRunning():
            return
        self.connection.refresh_button.setEnabled(False)
        self.scan = AdapterScan(self)
        self.scan.completed.connect(self._adapters_ready)
        self.scan.failed.connect(lambda error: self.statusBar().showMessage("Adapter discovery failed: " + error))
        self.scan.finished.connect(lambda: self.connection.refresh_button.setEnabled(not self.runtime.drive.connected))
        self.scan.start()

    def _adapters_ready(self, adapters):
        self.connection.populate(adapters)
        if self.cfg.flag("GENERAL", "AUTO_START") and not getattr(self, "auto_started", False):
            self.auto_started = True
            self.start_simulator()

    def start_simulator(self):
        try:
            self.connection.apply()
            self.faults.save()
            self.runtime.stop()
            self.runtime = Runtime(self.cfg)
            self.runtime.set_speed(self.motion.speed.value())
            self.runtime.pause(self.motion.pause_button.isChecked())
            self.runtime.start()
            self.last_packet_sequence = 0
            self.last_packet = None
            self.packets.model.beginResetModel()
            self.packets.model.packets = []
            self.packets.model.endResetModel()
            self.motion.history.clear()
            self.connection.set_running(True)
            self.statusBar().showMessage("Simulator running. Waiting for the configured software peer.")
        except (ValueError, OSError, RuntimeError) as exc:
            logging.getLogger(__name__).exception("Simulator start failed")
            QMessageBox.warning(self, "Cannot start simulator", str(exc))
        self.refresh()

    def stop_simulator(self):
        try:
            self.runtime.stop()
            self.connection.set_running(False)
            self.statusBar().showMessage("Simulator stopped. Sockets closed and worker threads joined.")
        except RuntimeError as exc:
            QMessageBox.warning(self, "Shutdown error", str(exc))
        self.refresh()

    def save_settings(self):
        try:
            if not self.runtime.drive.connected:
                self.connection.apply()
            self.faults.save()
            self.cfg.set("SIMULATION", "SIMULATION_SPEED", self.motion.speed.value())
            self.cfg.save()
            self.statusBar().showMessage(f"Settings saved to {self.cfg.path}")
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Settings not saved", str(exc))

    def inject_alarm(self, axis_id, fault, enabled):
        try:
            self.runtime.drive.inject_alarm(axis_id, Fault(fault), enabled)
            self.faults.append_event(f"Axis {axis_id}: {Fault(fault).name} {'activated' if enabled else 'cleared'}")
        except ValueError as exc:
            self.faults.append_event(str(exc))
        self.refresh()

    def panel_action(self, kind, axis_id, argument, quiet=False):
        drive = self.runtime.drive
        target = {1: "TILT", 2: "PAN", 3: "BOTH"}[axis_id]
        try:
            if kind == "command":
                drive.operator_command(argument, axis_id)
                text = f"{target}: {argument} accepted"
            elif kind == "move":
                drive.operator_move_deg(axis_id, float(argument))
                text = f"{target}: moving to {float(argument):+.2f}°"
            elif kind == "jog":
                drive.operator_jog(axis_id, argument)
                text = f"{target}: jogging {'+' if argument > 0 else '−'} (release to halt)"
            elif kind == "brake":
                drive.set_brake(axis_id, bool(argument))
                text = f"{target}: brake {'released' if argument else 'engaged'}"
            elif kind == "zero":
                drive.set_zero(axis_id)
                text = f"{target}: current position set as 0°"
            elif kind == "power_on":
                drive.set_brake(3, True)
                drive.operator_command("ENABLE", 3)
                text = "BOTH: brakes released and axes enabled"
            else:
                raise ValueError(f"Unknown panel action {kind}")
            if not quiet:
                self.control.show_result(text)
        except (RequestRejected, ValueError) as exc:
            if not quiet:
                self.control.show_result(f"{target}: rejected: {exc}", ok=False)
        self.refresh()

    def change_injection(self, values):
        with self.runtime.drive.lock:
            for key, value in values.items():
                setattr(self.runtime.drive.injection, key, value)
        self.faults.append_event("Synthetic settings: " + str(values))

    def refresh(self):
        snapshot = self.runtime.drive.snapshot()
        diagnostics = self.runtime.diagnostics()
        new_packets = self.runtime.packets.since(self.last_packet_sequence)
        if new_packets:
            self.last_packet = new_packets[-1]
            self.last_packet_sequence = self.last_packet.sequence
            self.packets.model.append(new_packets)
        self.badge.setText("CAN UP" if diagnostics["can_peer_fresh"] else "CAN WAITING" if snapshot["connected"] and diagnostics["can_enabled"]
                           else "UDP ACTIVE" if diagnostics["peer_fresh"] else "UDP LISTENING" if snapshot["connected"] else "OFFLINE")
        self.connection.update_status(diagnostics)
        self.drive_status.refresh(snapshot)
        self.control.refresh(snapshot)   # always: the position feed must keep logging on other tabs
        self.faults.refresh(snapshot)
        self.motion.record(snapshot)
        # Only draw expensive graphs/tables while visible.
        current = self.tabs.currentWidget()
        if current is self.motion:
            self.motion.refresh(snapshot)
        elif current is self.telemetry:
            self.telemetry.refresh(snapshot, self.last_packet)
        elif current is self.diagnostics:
            self.diagnostics.refresh(self.runtime, self.logging_session.dropped if self.logging_session else 0)
        if diagnostics["simulation_error"] or diagnostics["error"] or diagnostics["can_error"]:
            self.statusBar().showMessage(diagnostics["simulation_error"] or diagnostics["error"] or diagnostics["can_error"])
            self.connection.set_running(False)

    def closeEvent(self, event):
        self.timer.stop()
        try:
            self.runtime.stop()
            if self.scan:
                self.scan.wait(2000)
            event.accept()
        except RuntimeError as exc:
            self.statusBar().showMessage(str(exc))
            event.ignore()
