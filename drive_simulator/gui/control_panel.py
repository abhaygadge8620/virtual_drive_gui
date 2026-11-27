"""Front-panel operation of the virtual drive: analog PAN/TILT meters, all
commands per axis and for both axes, set-zero, and a continuous position feed."""
import csv
import time
from datetime import datetime
from PyQt6.QtCore import pyqtSignal, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox, QLabel, QPushButton,
                             QDoubleSpinBox, QComboBox, QPlainTextEdit, QScrollArea, QFileDialog, QSizePolicy)
from .gauge import AnalogGauge
from ..protocol.can import COUNTS_PER_DEGREE

AXES = (("PAN", 2, "#65aaff"), ("TILT", 1, "#63dcc5"))   # name, Modbus axis selector, colour
ESTOP_STYLE = "QPushButton { background: #7a1f2b; border-color: #b03a4a; color: white; font-weight: 600; }"


def feedback_degrees(raw):
    """Decode the wrapped unsigned centidegree feedback word exactly as the peer reads it."""
    deg = raw / 100
    return deg - 360 if deg > 180 else deg


class AxisCard(QGroupBox):
    def __init__(self, panel, name, axis_id, color, minimum, maximum):
        super().__init__(f"{name}  ·  axis {axis_id}")
        self.panel, self.name, self.axis_id = panel, name, axis_id
        layout = QVBoxLayout(self)
        readouts = QHBoxLayout()
        self.gauge = AnalogGauge(name, minimum, maximum, color)
        self.gauge.setMinimumSize(180, 180)
        self.gauge.setMaximumHeight(240)
        readouts.addWidget(self.gauge, 2)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.values = {}
        for row, key in enumerate(("Position", "Feedback reg", "CAN feedback", "Target", "Velocity", "State", "Enabled", "Brake", "Faults", "Last command")):
            grid.addWidget(QLabel(key), row, 0)
            value = QLabel("—")
            value.setWordWrap(True)
            value.setMinimumWidth(0)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(value, row, 1)
            self.values[key] = value
        readouts.addLayout(grid, 3)
        layout.addLayout(readouts)

        self.buttons = []
        def button(text, handler, style=None):
            b = QPushButton(text)
            b.clicked.connect(handler)
            if style:
                b.setStyleSheet(style)
            self.buttons.append(b)
            return b

        row1 = QHBoxLayout()
        row1.addWidget(button("Enable", lambda: panel.send("command", axis_id, "ENABLE")))
        row1.addWidget(button("Disable", lambda: panel.send("command", axis_id, "DISABLE")))
        self.brake_button = button("Release brake", lambda: panel.send("brake", axis_id, not self.brake_released))
        self.brake_released = False
        row1.addWidget(self.brake_button)
        row1.addWidget(button("Reset", lambda: panel.send("command", axis_id, "RESET")))
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.target = QDoubleSpinBox()
        self.target.setRange(minimum, maximum)
        self.target.setDecimals(2)
        self.target.setSingleStep(1)
        self.target.setSuffix(" °")
        row2.addWidget(self.target)
        row2.addWidget(button("Move to", lambda: panel.send("move", axis_id, self.target.value())))
        row2.addWidget(button("Home (0°)", lambda: panel.send("command", axis_id, "HOME")))
        row2.addWidget(button("Set zero", lambda: panel.send("zero", axis_id)))
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        for text, direction in (("<< Jog -", -1), ("Jog + >>", 1)):
            jog = button(text, lambda: None)
            jog.setToolTip("Hold to jog toward the limit; release to halt")
            jog.pressed.connect(lambda d=direction: panel.send("jog", axis_id, d))
            jog.released.connect(lambda: panel.send("command", axis_id, "HALT", quiet=True))
            row3.addWidget(jog)
        row3.addWidget(button("Halt", lambda: panel.send("command", axis_id, "HALT")))
        row3.addWidget(button("E-STOP", lambda: panel.send("command", axis_id, "ESTOP"), ESTOP_STYLE))
        layout.addLayout(row3)

    def refresh(self, axis, registers, connected):
        offset = (self.axis_id - 1) * 500
        fb = registers.get(414 + offset)
        fb_text = f"{feedback_degrees(fb):+.2f}°  (raw {fb})" if fb is not None else "—"
        self.brake_released = not axis["brake"]
        self.brake_button.setText("Engage brake" if self.brake_released else "Release brake")
        target = axis.get("target_deg")
        self.values["Position"].setText(f"{axis['position_deg']:+.3f}°")
        self.values["Feedback reg"].setText(fb_text)
        counts = axis["can_counts"]
        self.values["CAN feedback"].setText(f"{counts / COUNTS_PER_DEGREE:+.3f}°  ({counts} counts)")
        self.values["Target"].setText(f"{target:+.2f}°" if target is not None else "—")
        self.values["Velocity"].setText(f"{axis['velocity_deg']:+.2f} °/s")
        self.values["State"].setText(axis["state"])
        self.values["Enabled"].setText("YES" if axis["enabled"] else "NO")
        self.values["Brake"].setText("RELEASED" if self.brake_released else "ENGAGED")
        self.values["Faults"].setText(f"0x{axis['faults']:04X}" if axis["faults"] else "none")
        self.values["Faults"].setStyleSheet("color: #ff7d88" if axis["faults"] else "")
        self.values["Last command"].setText(axis["last_command"] or "—")
        self.gauge.set_values(axis["position_deg"], target, axis.get("min_deg"), axis.get("max_deg"),
                              axis["state"], bool(axis["faults"]))
        for b in self.buttons:
            b.setEnabled(connected)


class ControlPanel(QWidget):
    action_requested = pyqtSignal(str, int, object, bool)   # kind, axis selector, argument, quiet

    def __init__(self, cfg):
        super().__init__()
        self.setObjectName("driveControl")
        self.setStyleSheet("""
            QWidget#driveControl QPushButton { padding: 7px 10px; }
            QWidget#driveControl QGroupBox { padding: 12px 6px 6px; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)

        cards = QHBoxLayout()
        self.cards = {}
        for name, axis_id, color in AXES:
            card = AxisCard(self, name, axis_id, color, cfg.number(name, "MIN_POSITION_DEG"), cfg.number(name, "MAX_POSITION_DEG"))
            self.cards[name] = card
            cards.addWidget(card, 1)
        layout.addLayout(cards)

        both = QGroupBox("Both axes")
        row = QGridLayout(both)
        for column in range(4):
            row.setColumnStretch(column, 1)
        self.both_buttons = []
        for text, kind, arg, style in (("Power on (release brakes + enable)", "power_on", None, "QPushButton { background: #17665a; border-color: #288b78; color: white; }"),
                                       ("Enable", "command", "ENABLE", None), ("Disable", "command", "DISABLE", None),
                                       ("Reset drive", "command", "RESET", None), ("Home both (0°)", "command", "HOME", None),
                                       ("Set zero both", "zero", None, None), ("Halt both", "command", "HALT", None),
                                       ("E-STOP ALL", "command", "ESTOP", ESTOP_STYLE)):
            b = QPushButton(text)
            if style:
                b.setStyleSheet(style)
            b.clicked.connect(lambda _=False, k=kind, a=arg: self.send(k, 3, a))
            index = len(self.both_buttons)
            row.addWidget(b, index // 4, index % 4)
            self.both_buttons.append(b)
        layout.addWidget(both)
        self.result = QLabel("Start the simulator on the Connection tab, then press Power on.")
        self.result.setWordWrap(True)
        layout.addWidget(self.result)

        feed = QGroupBox("Continuous position feedback")
        feed_layout = QVBoxLayout(feed)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Rate"))
        self.rate = QComboBox()
        self.rate.addItems(["1 Hz", "2 Hz", "5 Hz", "10 Hz"])
        self.rate.setCurrentIndex(2)
        controls.addWidget(self.rate)
        self.pause_feed = QPushButton("Pause feed")
        self.pause_feed.setCheckable(True)
        self.pause_feed.toggled.connect(lambda on: self.pause_feed.setText("Resume feed" if on else "Pause feed"))
        controls.addWidget(self.pause_feed)
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear_feed)
        controls.addWidget(clear)
        save = QPushButton("Save CSV…")
        save.clicked.connect(self.save_csv)
        controls.addWidget(save)
        controls.addStretch()
        feed_layout.addLayout(controls)
        self.feed = QPlainTextEdit()
        self.feed.setReadOnly(True)
        self.feed.setMaximumBlockCount(2000)
        self.feed.setMinimumHeight(170)
        self.feed.setFont(QFont("Consolas", 9))
        feed_layout.addWidget(self.feed)
        layout.addWidget(feed)
        self.rows = []
        self.next_feed = 0.0
        self._clear_feed()

    def send(self, kind, axis_id, argument=None, quiet=False):
        self.action_requested.emit(kind, axis_id, argument, quiet)

    def show_result(self, text, ok=True):
        self.result.setText(text)
        self.result.setStyleSheet("" if ok else "color: #ff7d88")

    def _clear_feed(self):
        self.rows = []
        self.feed.setPlainText(f"{'wall time':<12} {'sim t (s)':>9} | {'PAN °':>8} {'PAN fb °':>8} {'PAN °/s':>8} {'PAN state':<16} | "
                               f"{'TILT °':>8} {'TILT fb °':>9} {'TILT °/s':>8} {'TILT state':<16}")

    def refresh(self, snapshot):
        registers = snapshot["registers"]
        for name, card in self.cards.items():
            card.refresh(snapshot["axes"][name], registers, snapshot["connected"])
        for b in self.both_buttons:
            b.setEnabled(snapshot["connected"])
        now = time.monotonic()
        if snapshot["connected"] and not self.pause_feed.isChecked() and now >= self.next_feed:
            self.next_feed = now + 1 / int(self.rate.currentText().split()[0])
            row = [datetime.now().strftime("%H:%M:%S.%f")[:-3], f"{snapshot['time']:.3f}"]
            parts = []
            for name, axis_id, _ in AXES:
                axis = snapshot["axes"][name]
                fb = registers.get(414 + (axis_id - 1) * 500)
                fb_deg = feedback_degrees(fb) if fb is not None else float("nan")
                row += [f"{axis['position_deg']:.3f}", f"{fb_deg:.2f}", f"{axis['velocity_deg']:.3f}", axis["state"]]
                width = 9 if name == "TILT" else 8
                parts.append(f"{axis['position_deg']:>+8.2f} {fb_deg:>+{width}.2f} {axis['velocity_deg']:>+8.2f} {axis['state']:<16}")
            self.rows.append(row)
            del self.rows[:-20000]
            self.feed.appendPlainText(f"{row[0]:<12} {row[1]:>9} | " + " | ".join(parts))

    def save_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save position feedback", "position_feedback.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["wall_time", "sim_time_s", "pan_deg", "pan_feedback_deg", "pan_velocity_deg_s", "pan_state",
                             "tilt_deg", "tilt_feedback_deg", "tilt_velocity_deg_s", "tilt_state"])
            writer.writerows(self.rows)
        self.show_result(f"Saved {len(self.rows)} feedback rows to {path}")
