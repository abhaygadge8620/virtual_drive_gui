import time
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QHBoxLayout, QGroupBox
from .common import make_table, set_rows


class DriveStatusPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        cards = QHBoxLayout()
        self.labels = {}
        for name in ("TILT", "PAN"):
            group = QGroupBox(name)
            column = QVBoxLayout(group)
            label = QLabel("DISCONNECTED")
            label.setObjectName("axis_value")
            label.setWordWrap(True)
            column.addWidget(label)
            self.labels[name] = label
            cards.addWidget(group)
        layout.addLayout(cards)
        self.table = make_table(["Axis", "State", "Enabled", "Brake", "Position (deg)", "Position (mm)", "Velocity", "Acceleration", "Status"])
        layout.addWidget(self.table)
        self.commands = QLabel()
        self.commands.setWordWrap(True)
        layout.addWidget(self.commands)
        note = QLabel("Positions use drive coordinates. Linear and angular motion are independent SIL models.\n"
                      "CAN command 41 sets angular speed and acceleration; Modbus speed registers remain mm/s.")
        note.setWordWrap(True)
        layout.addWidget(note)

    def refresh(self, snapshot):
        rows = []
        for name, axis in snapshot["axes"].items():
            unit = axis["unit"]
            rows.append((name, axis["state"], axis["enabled"], "ENGAGED" if axis["brake"] else "RELEASED",
                         f"{axis['position_deg']:.2f}", f"{axis['position_mm']:.2f}", f"{axis['velocity']:.2f} {unit}/s",
                         f"{axis['acceleration']:.2f} {unit}/s²", f"0x{axis['status']:04X}"))
            self.labels[name].setText(f"{axis['position_deg']:+.2f}°\n{axis['state']}")
            self.labels[name].setStyleSheet("color: #ff7d88" if axis["faults"] else "color: #63dcc5")
        set_rows(self.table, rows)
        age = time.time() - snapshot["timestamp"]
        self.commands.setText(f"Last accepted: {snapshot['last_accepted'] or '—'}\n"
                              f"Last rejected: {snapshot['last_rejected'] or '—'}\nFeedback age: {age * 1000:.0f} ms")
