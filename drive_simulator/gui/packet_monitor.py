from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt, QSortFilterProxyModel
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLineEdit, QPushButton, QTableView, QPlainTextEdit, QFileDialog, QAbstractItemView, QMessageBox
from ..network.packet_logger import PacketLogger

FIELDS = ("timestamp", "direction", "source_ip", "source_port", "destination_ip", "destination_port", "protocol", "length", "command", "validation", "hex_data")
HEADERS = ("Timestamp (UTC)", "Direction", "Source IP", "Src port", "Destination IP", "Dst port", "Protocol", "Bytes", "Command", "Validation", "Hex data")


class PacketModel(QAbstractTableModel):
    def __init__(self, capacity):
        super().__init__()
        self.capacity, self.packets = capacity, []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.packets)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(FIELDS)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            return str(getattr(self.packets[index.row()], FIELDS[index.column()]))
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return HEADERS[section]

    def append(self, packets):
        if not packets:
            return
        self.beginResetModel()
        self.packets = (self.packets + packets)[-self.capacity:]
        self.endResetModel()


class PacketFilter(QSortFilterProxyModel):
    direction = "All"
    command = ""
    validation = "All"

    def filterAcceptsRow(self, row, parent):
        packet = self.sourceModel().packets[row]
        return ((self.direction == "All" or packet.direction == self.direction)
                and self.command.lower() in packet.command.lower()
                and (self.validation == "All" or self.validation == packet.validation.split(":", 1)[0]))


class PacketMonitor(QWidget):
    def __init__(self, capacity):
        super().__init__()
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.direction = QComboBox()
        self.direction.addItems(["All", "RX", "TX"])
        self.command = QLineEdit()
        self.command.setPlaceholderText("Filter command or register…")
        self.validation = QComboBox()
        self.validation.addItems(["All", "VALID", "INVALID", "REJECTED", "DROPPED", "SOURCE_REJECTED", "WRONG_UNIT", "SYNTHETIC_CORRUPTION"])
        export = QPushButton("Export filtered CSV")
        for widget in (self.direction, self.command, self.validation, export):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.model = PacketModel(capacity)
        self.proxy = PacketFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setColumnWidth(0, 215)
        self.table.setColumnWidth(8, 170)
        self.table.setColumnWidth(9, 180)
        self.table.setColumnWidth(10, 550)
        self.table.clicked.connect(self.inspect)
        layout.addWidget(self.table)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(150)
        layout.addWidget(self.detail)
        self.direction.currentTextChanged.connect(self.filter)
        self.validation.currentTextChanged.connect(self.filter)
        self.command.textChanged.connect(self.filter)
        export.clicked.connect(self.export)

    def filter(self):
        self.proxy.direction = self.direction.currentText()
        self.proxy.command = self.command.text()
        self.proxy.validation = self.validation.currentText()
        self.proxy.invalidateFilter()

    def inspect(self, index):
        packet = self.model.packets[self.proxy.mapToSource(index).row()]
        self.detail.setPlainText(f"{packet.timestamp} | {packet.direction} | {packet.command}\n{packet.validation}\n{packet.hex_data}\n{packet.decoded}")

    def filtered_packets(self):
        return [self.model.packets[self.proxy.mapToSource(self.proxy.index(row, 0)).row()] for row in range(self.proxy.rowCount())]

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export visible packets", "packets.csv", "CSV (*.csv)")
        if path:
            try:
                PacketLogger.export_csv(path, self.filtered_packets())
            except OSError as exc:
                QMessageBox.warning(self, "Export failed", str(exc))
