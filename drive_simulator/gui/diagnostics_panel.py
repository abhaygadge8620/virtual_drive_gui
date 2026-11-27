from datetime import datetime, timezone
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel
from .common import make_table, set_rows


class DiagnosticsPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.endpoint = QLabel()
        self.endpoint.setWordWrap(True)
        layout.addWidget(self.endpoint)
        self.table = make_table(["Diagnostic", "Value"])
        layout.addWidget(self.table)

    def refresh(self, runtime, dropped_logs=0):
        data = runtime.diagnostics()
        self.endpoint.setText(f"Bound endpoint: {runtime.server.local[0]}:{runtime.server.local[1]}\n"
                              f"Allowed peer: {runtime.server.peer[0]}:{runtime.server.peer[1]}\n"
                              f"CAN/UDP: {runtime.can_server.local[0]}:{runtime.can_server.local[1]}  "
                              f"C peer: {runtime.can_server.peer[0]}:{runtime.can_server.peer[1]}")
        rows = []
        for key, value in data.items():
            if key.startswith("last_") and isinstance(value, float):
                value = datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="milliseconds")
            elif isinstance(value, float):
                value = f"{value:.3f}"
            rows.append((key.replace("_", " ").title(), "—" if value is None else value))
        rows.append(("Log queue records dropped", dropped_logs))
        set_rows(self.table, rows)
