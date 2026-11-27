from datetime import datetime, timezone
import time
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPlainTextEdit
from ..protocol.commands import INPUT_FIELDS
from ..protocol.validation import signed16
from .common import make_table, set_rows


class TelemetryPanel(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        layout = QVBoxLayout(self)
        note = QLabel("Register feedback is returned when polled. Electrical, firmware and raw-count values are configurable fixtures.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = make_table(["Field / register", "Value", "Unit", "Timestamp (UTC)", "Validity", "Raw word"])
        layout.addWidget(self.table)
        self.packet = QPlainTextEdit()
        self.packet.setReadOnly(True)
        self.packet.setMaximumHeight(120)
        layout.addWidget(self.packet)

    def refresh(self, snapshot, packet=None):
        stamp = datetime.fromtimestamp(snapshot["timestamp"], timezone.utc).isoformat(timespec="milliseconds")
        stale = not snapshot["connected"] or time.time() - snapshot["timestamp"] > self.cfg.number("NETWORK", "FRESHNESS_TIMEOUT_MS") / 1000
        rows = []
        for axis, offset in (("TILT", 0), ("PAN", 500)):
            for base, (name, unit) in INPUT_FIELDS.items():
                address = base + offset
                raw = snapshot["registers"][address]
                value = raw / 100 if unit == "deg" else signed16(raw) / 100 if unit in ("mm", "A") else raw
                validity = "STALE" if stale else "FIXTURE" if base in (350, 352, 354, 408, 418, 420) else "SIMULATED"
                if not stale and snapshot["injection"]["enabled"]:
                    if snapshot["injection"]["encoder_freeze"] and base in (408, 410, 412, 414, 416):
                        validity = "FROZEN (synthetic)"
                    elif snapshot["injection"]["noise_enabled"] and base in (410, 414):
                        validity = "NOISY (synthetic)"
                rows.append((f"{axis}.{name} [{address}]", value, unit, stamp, validity, f"0x{raw:04X}"))
        for address, name, unit in ((422, "IO_STATUS", "bits"), (426, "DCBUS", "V")):
            raw = snapshot["registers"][address]
            rows.append((f"{name} [{address}]", raw, unit, stamp, "STALE" if stale else "FIXTURE" if address == 426 else "SIMULATED", f"0x{raw:04X}"))
        set_rows(self.table, rows)
        if packet:
            self.packet.setPlainText(f"{packet.direction} {packet.command} · {packet.validation}\n{packet.hex_data}\n{packet.decoded}")
