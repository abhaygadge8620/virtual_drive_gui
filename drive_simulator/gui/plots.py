from collections import deque
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QDoubleSpinBox, QPushButton, QComboBox, QPlainTextEdit
import pyqtgraph as pg


class MotionPanel(QWidget):
    speed_changed = pyqtSignal(float)
    pause_changed = pyqtSignal(bool)

    def __init__(self, cfg):
        super().__init__()
        self.history = deque(maxlen=cfg.integer("LOGGING", "PLOT_HISTORY"))
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.speed = QDoubleSpinBox()
        self.speed.setRange(.1, 10)
        self.speed.setSingleStep(.1)
        self.speed.setValue(cfg.number("SIMULATION", "SIMULATION_SPEED"))
        self.speed.valueChanged.connect(self.speed_changed.emit)
        self.pause_button = QPushButton("Pause motion")
        self.pause_button.setCheckable(True)
        self.pause_button.toggled.connect(self._pause)
        self.units = QComboBox()
        self.units.addItems(["Angular · deg", "Linear · mm"])
        controls.addWidget(QLabel("Simulation speed"))
        controls.addWidget(self.speed)
        controls.addWidget(self.pause_button)
        controls.addWidget(self.units)
        controls.addStretch()
        layout.addLayout(controls)
        self.values = QLabel()
        layout.addWidget(self.values)
        self.position_plot = pg.PlotWidget(background="#101923")
        self.velocity_plot = pg.PlotWidget(background="#101923")
        self.curves = []
        for plot, label in ((self.position_plot, "Position"), (self.velocity_plot, "Velocity")):
            plot.showGrid(x=True, y=True, alpha=.18)
            plot.setLabel("bottom", "Simulation time", units="s")
            plot.setLabel("left", label)
            plot.getAxis("bottom").enableAutoSIPrefix(False)
            plot.getAxis("left").enableAutoSIPrefix(False)
            plot.addLegend()
            self.curves.append({name: plot.plot(pen=pg.mkPen(color, width=2), name=name) for name, color in (("TILT", "#63dcc5"), ("PAN", "#65aaff"))})
            layout.addWidget(plot, 2)
        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        self.events.setMaximumHeight(100)
        layout.addWidget(self.events)
        self.last_events = []

    def _pause(self, paused):
        self.pause_button.setText("Resume motion" if paused else "Pause motion")
        self.pause_changed.emit(paused)

    def record(self, snapshot):
        if not self.history or snapshot["time"] != self.history[-1]["time"]:
            self.history.append({"time": snapshot["time"], "axes": snapshot["axes"]})

    def refresh(self, snapshot):
        self.record(snapshot)
        unit = "deg" if self.units.currentIndex() == 0 else "mm"
        times = [s["time"] for s in self.history]
        for plot in (self.position_plot, self.velocity_plot):
            plot.setXRange(max(0, snapshot["time"] - 30), max(10, snapshot["time"]), padding=0)
        for name in ("TILT", "PAN"):
            positions = [s["axes"][name][f"position_{unit}"] for s in self.history]
            velocities = [s["axes"][name][f"velocity_{unit}"] for s in self.history]
            self.curves[0][name].setData(times, positions)
            self.curves[1][name].setData(times, velocities)
        self.position_plot.setLabel("left", "Position", units=unit)
        self.velocity_plot.setLabel("left", "Velocity", units=f"{unit}/s")
        self.values.setText("   •   ".join(f"{name}: {axis[f'position_{unit}']:+.2f} {unit} | {axis[f'velocity_{unit}']:+.2f} {unit}/s" for name, axis in snapshot["axes"].items()))
        if snapshot["transitions"] != self.last_events:
            self.events.setPlainText("\n".join(snapshot["transitions"][-20:]))
            self.last_events = snapshot["transitions"]
