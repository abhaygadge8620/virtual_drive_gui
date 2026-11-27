from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout, QGroupBox,
                             QLabel, QComboBox, QLineEdit, QSpinBox, QPushButton, QCheckBox, QScrollArea)
from .common import make_table, set_rows


class PortSpinBox(QSpinBox):
    """Scrolling the Connection page must not change a socket endpoint."""
    def wheelEvent(self, event):
        event.ignore()


class ConnectionPanel(QWidget):
    start_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    save_requested = pyqtSignal()
    refresh_requested = pyqtSignal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        intro = QLabel("Modbus and CAN control the same simulated axes. Interface UP describes the local adapter; CAN UP requires a recent position poll and reply.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.adapters_table = make_table(["Adapter", "IPv4", "Subnet mask", "Index", "Interface state", "Description"])
        self.adapters_table.setMaximumHeight(160)
        layout.addWidget(self.adapters_table)
        form = QFormLayout()
        self.adapter = QComboBox()
        self.adapter.currentIndexChanged.connect(self._selected)
        self.local_ip = QLineEdit(cfg.text("NETWORK", "LOCAL_IP"))
        self.local_ip.setReadOnly(True)
        self.local_port = PortSpinBox()
        self.local_port.setRange(1, 65535)
        self.local_port.setValue(cfg.integer("NETWORK", "LOCAL_PORT"))
        self.peer_ip = QLineEdit(cfg.text("NETWORK", "PEER_IP"))
        self.peer_port = PortSpinBox()
        self.peer_port.setRange(1, 65535)
        self.peer_port.setValue(cfg.integer("NETWORK", "PEER_PORT"))
        self.profile = QComboBox()
        self.profile.addItem("Supplied runtime configuration · 458", 458)
        self.profile.addItem("PDF / C defaults · 455", 455)
        self.profile.setCurrentIndex(0 if cfg.integer("PROTOCOL", "DEGREE_MOVE_REGISTER") == 458 else 1)
        for label, widget in (("Virtual adapter", self.adapter), ("Bind IPv4", self.local_ip), ("Local UDP port", self.local_port),
                              ("Peer IPv4", self.peer_ip), ("Peer UDP port", self.peer_port), ("Degree-move register", self.profile)):
            form.addRow(label, widget)
        form.addRow("Protocol", QLabel("Modbus RTU-over-UDP · unit " + cfg.text("PROTOCOL", "UNIT_ID")))
        layout.addLayout(form)
        can_group = QGroupBox("CAN over UDP — software connection from your C application")
        can_form = QGridLayout(can_group)
        self.can_enabled = QCheckBox("Enable CAN responder")
        self.can_enabled.setChecked(cfg.flag("CAN", "ENABLED"))
        can_form.addWidget(self.can_enabled, 0, 0, 1, 4)
        self.can_local_ip = QLineEdit(cfg.text("CAN", "LOCAL_IP"))
        self.can_peer_ip = QLineEdit(cfg.text("CAN", "PEER_IP"))
        self.can_local_port = PortSpinBox()
        self.can_peer_port = PortSpinBox()
        for widget, key in ((self.can_local_port, "LOCAL_PORT"), (self.can_peer_port, "PEER_PORT")):
            widget.setRange(1, 65535)
            widget.setValue(cfg.integer("CAN", key))
        for row, label, ip, port in ((1, "Simulator", self.can_local_ip, self.can_local_port),
                                     (2, "C peer", self.can_peer_ip, self.can_peer_port)):
            can_form.addWidget(QLabel(label + " IP"), row, 0)
            can_form.addWidget(ip, row, 1)
            can_form.addWidget(QLabel("UDP port"), row, 2)
            can_form.addWidget(port, row, 3)
        layout.addWidget(can_group)
        buttons = QHBoxLayout()
        self.start_button = QPushButton("Start Simulator")
        self.start_button.setObjectName("primary")
        self.stop_button = QPushButton("Stop Simulator")
        self.stop_button.setEnabled(False)
        self.save_button = QPushButton("Save settings")
        self.refresh_button = QPushButton("Refresh adapters")
        for button, signal in ((self.start_button, self.start_requested), (self.stop_button, self.stop_requested),
                               (self.save_button, self.save_requested), (self.refresh_button, self.refresh_requested)):
            button.clicked.connect(signal.emit)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.status = QLabel("Stopped · no sockets open")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.can_status = QLabel("CAN: stopped")
        self.can_status.setWordWrap(True)
        layout.addWidget(self.can_status)
        layout.addStretch()

    def populate(self, adapters):
        wanted = self.local_ip.text()
        self.adapter.blockSignals(True)
        self.adapter.clear()
        set_rows(self.adapters_table, [(a.name, a.ipv4, a.netmask, a.index, "UP" if a.is_up else "DOWN", a.description) for a in adapters])
        for a in adapters:
            if a.virtual and a.is_up:
                self.adapter.addItem(f"{a.name} · {a.ipv4}", a)
        selected = -1
        for index in range(self.adapter.count()):
            if self.adapter.itemData(index).ipv4 == wanted:
                selected = index
                if self.adapter.itemData(index).name == self.cfg.text("NETWORK", "ADAPTER_NAME"):
                    break
        self.adapter.setCurrentIndex(selected)
        self.adapter.blockSignals(False)
        self._selected()

    def _selected(self):
        adapter = self.adapter.currentData()
        if adapter:
            self.local_ip.setText(adapter.ipv4)

    def apply(self):
        adapter = self.adapter.currentData()
        if not adapter:
            raise ValueError(f"Configured address {self.local_ip.text()} is not available on an active local virtual adapter. "
                             "Select the adapter used by the C software; refresh after configuring its address.")
        for key, value in (("ADAPTER_NAME", adapter.name), ("LOCAL_IP", adapter.ipv4), ("LOCAL_PORT", self.local_port.value()),
                           ("PEER_IP", self.peer_ip.text().strip()), ("PEER_PORT", self.peer_port.value())):
            self.cfg.set("NETWORK", key, value)
        self.cfg.set("PROTOCOL", "DEGREE_MOVE_REGISTER", self.profile.currentData())
        self.cfg.set("CAN", "ENABLED", self.can_enabled.isChecked())
        for key, value in (("LOCAL_IP", self.can_local_ip.text().strip()), ("LOCAL_PORT", self.can_local_port.value()),
                           ("PEER_IP", self.can_peer_ip.text().strip()), ("PEER_PORT", self.can_peer_port.value())):
            self.cfg.set("CAN", key, value)
        self.cfg.validate()

    def set_running(self, running):
        for widget in (self.adapter, self.local_port, self.peer_ip, self.peer_port, self.profile, self.refresh_button,
                       self.can_enabled, self.can_local_ip, self.can_local_port, self.can_peer_ip, self.can_peer_port):
            widget.setEnabled(not running)
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def update_status(self, data):
        freshness = "Valid UDP requests received" if data["peer_fresh"] else "Awaiting UDP requests / stale"
        self.status.setText(f"UDP: {data['state']} · {freshness}\nRX {data['received']}   TX {data['transmitted']}   "
                            f"Invalid {data['invalid']}   Dropped {data['dropped']}   Wrong peer {data['source_rejected']}\n"
                            f"Last peer: {data['last_peer'] or '—'}")
        self.can_status.setText(f"CAN/UDP: {data['can_link_state']}   RX {data['can_received']}   TX {data['can_transmitted']}   "
                                f"Rejected {data['can_rejected']}   Invalid {data['can_invalid']}   Wrong peer {data['can_source_rejected']}\n"
                                f"{data['can_error'] or 'Position request: RTR 0x201. Commands: ID 0x001. See CAN_PROTOCOL.md for the C transport format.'}")
