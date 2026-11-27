import logging
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QComboBox, QPushButton, QCheckBox, QDoubleSpinBox, QLabel, QPlainTextEdit
from ..protocol.commands import ALARMS


class FaultPanel(QWidget):
    alarm_requested = pyqtSignal(int, int, bool)
    injection_changed = pyqtSignal(dict)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        layout = QVBoxLayout(self)
        alarms = QGroupBox("Source-defined drive alarms")
        controls = QHBoxLayout(alarms)
        self.axis = QComboBox()
        for label, value in (("Both axes", 3), ("TILT", 1), ("PAN", 2)):
            self.axis.addItem(label, value)
        self.fault = QComboBox()
        for fault in ALARMS:
            self.fault.addItem(f"{fault.name.replace('_', ' ').title()} · 0x{fault.value:04X}", fault.value)
        activate = QPushButton("Activate")
        clear = QPushButton("Clear selected")
        activate.clicked.connect(lambda: self.alarm_requested.emit(self.axis.currentData(), self.fault.currentData(), True))
        clear.clicked.connect(lambda: self.alarm_requested.emit(self.axis.currentData(), self.fault.currentData(), False))
        for widget in (self.axis, self.fault, activate, clear):
            controls.addWidget(widget)
        layout.addWidget(alarms)
        synthetic = QGroupBox("Synthetic transport / measurement tests")
        form = QFormLayout(synthetic)
        note = QLabel("These controls are test mechanisms, not additional drive alarm bits. Encoder freeze has no evidenced alarm bit.")
        note.setWordWrap(True)
        form.addRow(note)
        self.checks = {}
        for key, label in (("communication_timeout", "Suppress communication"), ("corrupt_crc", "Corrupt outgoing CRC"),
                           ("invalid_length", "Truncate outgoing packets"), ("encoder_freeze", "Freeze encoder feedback (synthetic)"),
                           ("noise_enabled", "Add measurement noise")):
            checkbox = QCheckBox(label)
            checkbox.setChecked(cfg.flag("FAULT_INJECTION", key))
            self.checks[key] = checkbox
            form.addRow(checkbox)
            checkbox.toggled.connect(self.changed)
        self.numbers = {}
        for key, label, maximum, step in (("packet_loss_percent", "RX packet loss (%)", 100, 1),
                                          ("latency_ms", "Reply latency (ms)", 10000, 10),
                                          ("noise_std_deg", "Noise standard deviation (deg)", 10, .01)):
            spin = QDoubleSpinBox()
            spin.setRange(0, maximum)
            spin.setSingleStep(step)
            spin.setValue(cfg.number("FAULT_INJECTION", key))
            self.numbers[key] = spin
            form.addRow(label, spin)
            spin.valueChanged.connect(self.changed)
        reset = QPushButton("Clear synthetic tests")
        reset.clicked.connect(self.clear_synthetic)
        form.addRow(reset)
        layout.addWidget(synthetic)
        self.active = QLabel()
        layout.addWidget(self.active)
        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        self.events.setMaximumBlockCount(200)
        layout.addWidget(self.events)
        if not cfg.flag("FAULT_INJECTION", "ENABLED"):
            alarms.setEnabled(False)
            synthetic.setEnabled(False)
            self.events.setPlainText("Fault injection is disabled in config.ini")

    def values(self):
        return {key: widget.isChecked() for key, widget in self.checks.items()} | {key: widget.value() for key, widget in self.numbers.items()}

    def changed(self):
        values = self.values()
        self.injection_changed.emit(values)

    def clear_synthetic(self):
        for widget in self.checks.values():
            widget.setChecked(False)
        self.numbers["packet_loss_percent"].setValue(0)
        self.numbers["latency_ms"].setValue(0)

    def save(self):
        for key, value in self.values().items():
            self.cfg.set("FAULT_INJECTION", key, value)

    def append_event(self, message):
        self.events.appendPlainText(message)
        logging.getLogger(__name__).info(message)

    def refresh(self, snapshot):
        self.active.setText("    ".join(f"{name}: alarms 0x{axis['faults']:04X}" for name, axis in snapshot["axes"].items()))
