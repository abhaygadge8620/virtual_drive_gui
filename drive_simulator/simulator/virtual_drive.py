from __future__ import annotations

from collections import deque
from dataclasses import dataclass, asdict
import logging
import random
import threading
import time

from ..protocol.commands import COMMAND_REGISTERS, HOLDING_FIELDS, INPUT_FIELDS, Fault, ALARMS, command_name
from ..protocol.encoder import read_response, write_response
from ..protocol.validation import RequestRejected, scaled_pair, signed16
from ..protocol.can import POSITION_ID, COMMAND_NAMES, parse_command, position_frame, degrees_to_counts
from .drive_state import DriveState
from .motion_model import MotionModel
from .fault_injection import FaultInjection

log = logging.getLogger(__name__)


@dataclass
class Axis:
    name: str
    angular: MotionModel
    linear: MotionModel
    enabled: bool = False
    brake: bool = True
    faults: int = 0
    active_unit: str = "deg"
    last_command: str = ""
    last_rejected: str = ""
    stopped: bool = False
    can_profile_set: bool = False

    @property
    def motion(self):
        return self.angular if self.active_unit == "deg" else self.linear

    def stop(self, immediate=True):
        self.angular.stop(immediate)
        self.linear.stop(immediate)
        self.stopped = True

    def state(self, connected):
        if not connected:
            return DriveState.DISCONNECTED
        if self.faults:
            return DriveState.FAULT
        if not self.enabled:
            return DriveState.READY
        if self.motion.mode != "idle":
            return DriveState.MOTION
        return DriveState.STOPPED if self.stopped else DriveState.ENABLED

    def status(self):
        word = self.faults
        if not self.faults:
            word |= Fault.HEALTHY
        if not self.enabled:
            word |= Fault.DISABLED
        if self.angular.mode == self.linear.mode == "idle":
            word |= Fault.MOTION_COMPLETE
        return int(word)


class VirtualDrive:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.random = random.Random(cfg.integer("SIMULATION", "RANDOM_SEED"))
        self.injection = FaultInjection.from_settings(cfg)
        self.connected = False
        self.simulation_time = 0.0
        self.last_accepted = ""
        self.last_rejected = ""
        self.last_command_time = None
        self.feedback_timestamp = time.time()
        self.transitions = deque(maxlen=200)
        self.outputs = 0
        self.axes = {}
        for number, name in ((1, "TILT"), (2, "PAN")):
            angular = MotionModel(cfg.number(name, "INITIAL_POSITION_DEG"), cfg.number(name, "MIN_POSITION_DEG"),
                                  cfg.number(name, "MAX_POSITION_DEG"), cfg.number("SIMULATION", "ANGULAR_VELOCITY_DEG_S"),
                                  cfg.number("SIMULATION", "ANGULAR_ACCEL_DEG_S2"), cfg.number("SIMULATION", "ANGULAR_DECEL_DEG_S2"))
            linear = MotionModel(cfg.number("SIMULATION", "INITIAL_LINEAR_MM"), cfg.number("SIMULATION", "LINEAR_MIN_MM"),
                                 cfg.number("SIMULATION", "LINEAR_MAX_MM"), cfg.number("SIMULATION", "LINEAR_VELOCITY_MM_S"),
                                 cfg.number("SIMULATION", "LINEAR_ACCEL_MM_S2"), cfg.number("SIMULATION", "LINEAR_DECEL_MM_S2"))
            angular.target, linear.target = angular.position, linear.position
            self.axes[number] = Axis(name, angular, linear)
        self.commands = COMMAND_REGISTERS | {cfg.integer("PROTOCOL", "DEGREE_MOVE_REGISTER"): "MOVE_DEG"}
        self.holding = {148: cfg.integer("TELEMETRY", "PROBE_RAW"), 149: 0}
        for number, axis in self.axes.items():
            offset = (number - 1) * 500
            defaults = {282: scaled_pair(axis.linear.position), 284: (int(axis.linear.max_velocity), 0),
                        286: (int(axis.linear.accel_limit), 0), 288: (int(axis.linear.decel_limit), 0),
                        310: (0, 0), 314: scaled_pair(axis.angular.position),
                        316: scaled_pair(axis.angular.minimum), 318: scaled_pair(axis.angular.maximum)}
            for address, pair in defaults.items():
                self.holding[address + offset], self.holding[address + offset + 1] = pair
        self.input_registers = {}
        self.can_counts = {}
        self._last_states = {}
        self._sample_feedback()

    def set_connected(self, value):
        with self.lock:
            self.connected = value
            if not value:
                for axis in self.axes.values():
                    axis.enabled = False
                    axis.stop()
            self._record_states()
            self._sample_feedback()

    def _record_states(self):
        for axis in self.axes.values():
            state = axis.state(self.connected).value
            if self._last_states.get(axis.name) != state:
                message = f"{self.simulation_time:.3f}s {axis.name}: {state}"
                self.transitions.append(message)
                log.info(message)
                self._last_states[axis.name] = state

    def step(self, dt):
        with self.lock:
            if not self.connected or not self.cfg.flag("SIMULATION", "ENABLED"):
                return
            self.simulation_time += dt
            for axis in self.axes.values():
                if axis.enabled and not axis.brake and not axis.faults:
                    axis.angular.step(dt)
                    axis.linear.step(dt)
                else:
                    axis.stop()
            self._record_states()

    def sample_feedback(self):
        with self.lock:
            self._sample_feedback()

    def _sample_feedback(self):
        result = {}
        io = self.outputs << 8
        for number, axis in self.axes.items():
            offset = (number - 1) * 500
            position = axis.angular.position
            if self.injection.enabled and self.injection.noise_enabled:
                position += self.random.gauss(0, self.injection.noise_std_deg)
            if not (self.injection.enabled and self.injection.encoder_freeze and number in self.can_counts):
                self.can_counts[number] = degrees_to_counts(position)
            quantum = self.cfg.number("TELEMETRY", "QUANTIZATION_DEG")
            deg_raw = int(round((round(position / quantum) * quantum % 360) * 100)) % 36000
            quantum_mm = self.cfg.number("TELEMETRY", "QUANTIZATION_MM")
            mm = max(-327.68, min(327.67, round(axis.linear.position / quantum_mm) * quantum_mm))
            mm_pair = scaled_pair(mm)
            pairs = {350: (self.cfg.integer("TELEMETRY", "VERSION_RAW"), 0),
                     352: (self.cfg.integer("TELEMETRY", "REVISION_RAW"), 0),
                     354: (self.cfg.integer("TELEMETRY", "RELEASE_DATE_RAW"), 0),
                     408: (self.cfg.integer("TELEMETRY", "ABS_COUNT_RAW"), 0),
                     410: (deg_raw, 0), 412: mm_pair, 414: (deg_raw, 0), 416: mm_pair,
                     418: (self.cfg.integer("TELEMETRY", "RPM_RAW"), 0),
                     420: scaled_pair(self.cfg.number("TELEMETRY", "CURRENT_AMPS")), 424: (axis.status(), 0)}
            for address, pair in pairs.items():
                if self.injection.enabled and self.injection.encoder_freeze and address in (408, 410, 412, 414, 416):
                    pair = (self.input_registers.get(address + offset, pair[0]), self.input_registers.get(address + offset + 1, pair[1]))
                result[address + offset], result[address + offset + 1] = pair
            low, high = (0, 1) if number == 1 else (3, 4)
            if axis.angular.position <= axis.angular.minimum:
                io |= 1 << low
            if axis.angular.position >= axis.angular.maximum:
                io |= 1 << high
        result[422], result[423] = io, 0
        result[426], result[427] = int(self.cfg.number("TELEMETRY", "DCBUS_VOLTS")), 0
        self.input_registers = result
        self.feedback_timestamp = time.time()

    def inject_alarm(self, axis_id, fault, enabled):
        if fault not in ALARMS:
            raise ValueError("Only source-defined alarm bits can be injected")
        with self.lock:
            if not self.injection.enabled:
                raise ValueError("Fault injection is disabled in config.ini")
            axes = list(self.axes.values()) if axis_id == 3 else [self.axes[axis_id]]
            for axis in axes:
                axis.faults = (axis.faults | fault) if enabled else (axis.faults & ~fault)
                if enabled:
                    axis.stop()
                log.info("Alarm %s %s on %s", fault.name, enabled, axis.name)
            self._record_states()
            self._sample_feedback()

    def handle(self, request):
        with self.lock:
            name = command_name(request.function, request.address, self.cfg.integer("PROTOCOL", "DEGREE_MOVE_REGISTER"))
            try:
                if request.function in (3, 4):
                    registers = self.holding if request.function == 3 else self.input_registers
                    addresses = range(request.address, request.address + request.count)
                    if any(address not in registers for address in addresses):
                        raise RequestRejected("Read contains unsupported register")
                    return read_response(request, [registers[a] for a in addresses])
                if request.function == 6:
                    self._command(request.address, request.values[0])
                elif request.function == 16:
                    self._write_parameters(request.address, request.values)
                else:
                    raise RequestRejected(f"Unsupported function {request.function:02X}", 1)
                self.last_accepted = name
                self.last_command_time = time.time()
                self._record_states()
                self._sample_feedback()
                log.info("Accepted %s", name)
                return write_response(request)
            except RequestRejected as exc:
                self.last_rejected = f"{name}: {exc}"
                log.warning("Rejected %s", self.last_rejected)
                raise

    def _write_parameters(self, start, values):
        addresses = list(range(start, start + len(values)))
        parameter_words = {base + offset + n for base in HOLDING_FIELDS for offset in (0, 500) for n in (0, 1)}
        if any(address not in parameter_words for address in addresses):
            raise RequestRejected("Write contains unsupported holding register")
        candidate = self.holding | dict(zip(addresses, values))
        updates = []
        for number, axis in self.axes.items():
            offset = (number - 1) * 500
            for base, (name, _, scale) in HOLDING_FIELDS.items():
                address = base + offset
                if address not in addresses and address + 1 not in addresses:
                    continue
                if address not in addresses or address + 1 not in addresses:
                    raise RequestRejected("Source parameter writes require complete two-word slots", 3)
                raw, upper = candidate[address], candidate[address + 1]
                value = signed16(raw) / scale
                expected = 0xFFFF if signed16(raw) < 0 and name in ("POSITION", "DEG_POS", "DEG_LOW", "DEG_UPP") else 0
                if upper != expected:
                    raise RequestRejected(f"{name}: unexpected upper word", 3)
                if name in ("POSITION", "DEG_POS"):
                    motion = axis.linear if name == "POSITION" else axis.angular
                    if not motion.minimum <= value <= motion.maximum:
                        raise RequestRejected(f"{axis.name} {name} exceeds configured limits", 3)
                if name in ("VELOCITY", "ACCEL", "DECEL"):
                    maximum_key = {"VELOCITY": "MAX_LINEAR_VELOCITY_MM_S", "ACCEL": "MAX_LINEAR_ACCEL_MM_S2", "DECEL": "MAX_LINEAR_DECEL_MM_S2"}[name]
                    if not 0 < value <= self.cfg.number("SIMULATION", maximum_key):
                        raise RequestRejected(f"{name} outside configured nonzero range", 3)
                updates.append((axis, name, value))
            new_low = signed16(candidate[316 + offset]) / 100
            new_high = signed16(candidate[318 + offset]) / 100
            if not (self.cfg.number(axis.name, "MIN_POSITION_DEG") <= new_low < new_high <= self.cfg.number(axis.name, "MAX_POSITION_DEG")):
                raise RequestRejected(f"{axis.name}: register limits must be ordered and within configured SIL bounds", 3)
            if not new_low <= axis.angular.position <= new_high:
                raise RequestRejected(f"{axis.name}: limit write would exclude current position", 3)
        # Commit only after every address/value has passed validation.
        self.holding = candidate
        for axis, name, value in updates:
            if name == "POSITION":
                axis.linear.target = value
            elif name == "DEG_POS":
                axis.angular.target = value
            elif name == "VELOCITY":
                axis.linear.max_velocity = value
            elif name == "ACCEL":
                axis.linear.accel_limit = value
            elif name == "DECEL":
                axis.linear.decel_limit = value
            elif name == "DEG_LOW":
                axis.angular.minimum = value
            elif name == "DEG_UPP":
                axis.angular.maximum = value
            axis.last_command = f"SET {name} = {value:g}"

    def handle_can(self, frame):
        """Apply CAN commands to the same axes used by Modbus and the GUI."""
        with self.lock:
            if frame.remote:
                if frame.can_id != POSITION_ID or frame.dlc != 8:
                    raise RequestRejected("Only position RTR 0x201 with DLC=8 is supported")
                return position_frame(self.can_counts[1], self.can_counts[2])
            name = "CAN command"
            axis = None
            try:
                number, code, value = parse_command(frame)
                axis = self.axes[number]
                name = f"CAN {COMMAND_NAMES[code]} {axis.name}"
                if code == 41:
                    axis.angular.max_velocity, axis.angular.accel_limit = value
                    axis.angular.decel_limit = value[1]
                    axis.can_profile_set = True
                elif code == 40:
                    reason = ("disabled" if not axis.enabled else "brake engaged" if axis.brake
                              else "fault latched" if axis.faults else "send CAN profile 41 before move 40"
                              if not axis.can_profile_set else "")
                    if reason:
                        raise RequestRejected(reason, 4)
                    if not axis.angular.minimum <= value <= axis.angular.maximum:
                        raise RequestRejected("CAN target outside angular limits", 3)
                    axis.angular.target = value
                    axis.active_unit = "deg"
                    axis.linear.stop(immediate=True)
                    axis.angular.mode = "target"
                    axis.stopped = False
                    offset = (number - 1) * 500
                    self.holding[314 + offset], self.holding[315 + offset] = scaled_pair(value)
                elif code == 12:
                    # SIL policy: reset CAN motion parameters, preserving encoder position,
                    # enable/brake state and faults. No physical re-zero.
                    axis.stop()
                    axis.angular.target = axis.angular.position
                    offset = (number - 1) * 500
                    self.holding[314 + offset], self.holding[315 + offset] = scaled_pair(axis.angular.position)
                    axis.angular.max_velocity = self.cfg.number("SIMULATION", "ANGULAR_VELOCITY_DEG_S")
                    axis.angular.accel_limit = self.cfg.number("SIMULATION", "ANGULAR_ACCEL_DEG_S2")
                    axis.angular.decel_limit = self.cfg.number("SIMULATION", "ANGULAR_DECEL_DEG_S2")
                    axis.can_profile_set = False
                elif code == 25:
                    axis.stop()
                else:
                    self._command({21: 447, 22: 448, 23: 449, 24: 445, 39: 446}[code], number)
                axis.last_command = name
                self.last_accepted = name
                self.last_command_time = time.time()
                self._record_states()
                self._sample_feedback()
                log.info("Accepted %s", name)
            except RequestRejected as exc:
                self.last_rejected = f"{name}: {exc}"
                if axis is not None:
                    axis.last_rejected = self.last_rejected
                log.warning("Rejected %s", self.last_rejected)
                raise
            return None  # The supplied C implementation expects no command echo.

    def _command(self, address, value):
        name = self.commands.get(address)
        if name is None:
            raise RequestRejected(f"Unsupported command register {address}")
        if name == "OUTPUTS":
            if value & ~0x1800:
                raise RequestRejected("Only evidenced output bits 3/4 are supported", 3)
            self.outputs = value >> 8
            for number, axis in self.axes.items():
                axis.brake = not bool(self.outputs & (1 << (4 if number == 1 else 3)))
                if axis.brake:
                    axis.stop()
            return
        if value not in (1, 2, 3):
            raise RequestRejected("Axis selector must be TILT=1, PAN=2 or BOTH=3", 3)
        axes = list(self.axes.values()) if value == 3 else [self.axes[value]]
        if name in ("MOVE_DEG", "MOVE_MM", "HOME", "FORWARD", "REVERSE"):
            for axis in axes:
                reason = "disabled" if not axis.enabled else "brake engaged" if axis.brake else "fault latched" if axis.faults else ""
                if name == "HOME" and not axis.angular.minimum <= 0 <= axis.angular.maximum:
                    reason = "home zero outside angular limits"
                if name == "MOVE_DEG" and not axis.angular.minimum <= axis.angular.target <= axis.angular.maximum:
                    reason = "target outside angular register limits"
                if reason:
                    axis.last_rejected = f"{name}: {reason}"
                    raise RequestRejected(f"{axis.name}: {reason}", 4)
        for axis in axes:
            axis.last_command = name
            if name == "ENABLE":
                axis.enabled = True
                axis.stopped = False
            elif name == "DISABLE":
                axis.enabled = False
                axis.stop()
            elif name == "RESET":
                axis.faults = 0
                axis.can_profile_set = False
                axis.stop()
            elif name == "ESTOP":
                axis.faults |= Fault.EMERGENCY
                axis.stop()
            elif name == "HALT":
                axis.stop(immediate=False)
            else:
                axis.stopped = False
                axis.active_unit = "deg" if name in ("MOVE_DEG", "HOME") else "mm"
                (axis.linear if axis.active_unit == "deg" else axis.angular).stop(immediate=True)
                if name == "HOME":
                    axis.angular.target = 0.0
                axis.motion.mode = {"FORWARD": "forward", "REVERSE": "reverse"}.get(name, "target")

    # ---- Front-panel (GUI operator) commands -------------------------------
    # These build the same Modbus requests a peer would send, so every panel
    # action passes the identical validation path as a command from the C LCU.

    def _panel_request(self, function, address, values):
        from ..protocol.parser import Request
        return self.handle(Request(self.cfg.integer("PROTOCOL", "UNIT_ID"), function, address, len(values), tuple(values)))

    def operator_command(self, name, axis_value):
        """name: ENABLE, DISABLE, RESET, ESTOP, HALT, HOME, FORWARD, REVERSE; axis 1=TILT 2=PAN 3=BOTH."""
        registers = {command: address for address, command in self.commands.items()}
        if name not in registers or name in ("OUTPUTS", "MOVE_DEG", "MOVE_MM"):
            raise ValueError(f"Unsupported panel command {name}")
        self._panel_request(6, registers[name], (axis_value,))

    def operator_move_deg(self, axis_value, degrees):
        """Write DEG_POS for each selected axis, then issue the degree-move command."""
        with self.lock:
            numbers = [1, 2] if axis_value == 3 else [axis_value]
            for number in numbers:
                self._panel_request(16, 314 + (number - 1) * 500, scaled_pair(degrees))
            self._panel_request(6, self.cfg.integer("PROTOCOL", "DEGREE_MOVE_REGISTER"), (axis_value,))

    def operator_jog(self, axis_number, direction):
        """Angular jog: degree-move toward the register limit; the panel sends HALT on release.
        (Source FORWARD/REVERSE commands jog the linear mm profile, not degrees.)"""
        with self.lock:
            angular = self.axes[axis_number].angular
            self.operator_move_deg(axis_number, angular.maximum if direction > 0 else angular.minimum)

    def set_brake(self, axis_value, released):
        """Release or engage the brake output (TILT bit 4, PAN bit 3) without touching the other axis."""
        with self.lock:
            word = self.outputs << 8
            for number in ([1, 2] if axis_value == 3 else [axis_value]):
                bit = 0x1000 if number == 1 else 0x0800
                word = (word | bit) if released else (word & ~bit)
            self._panel_request(6, 439, (word,))

    def set_zero(self, axis_value):
        """Define the current angular position as 0° (encoder re-zero). Axis must be at rest."""
        with self.lock:
            numbers = [1, 2] if axis_value == 3 else [axis_value]
            for number in numbers:
                axis = self.axes[number]
                m = axis.angular
                at_rest = abs(m.velocity) < 1e-9 and (m.mode == "idle" or (m.mode == "target" and abs(m.target - m.position) < 1e-6))
                if not at_rest:
                    raise RequestRejected(f"{axis.name}: stop the axis before setting zero", 4)
                if not axis.angular.minimum <= 0 <= axis.angular.maximum:
                    raise RequestRejected(f"{axis.name}: 0° is outside the angular limits", 4)
            for number in numbers:
                axis = self.axes[number]
                previous = axis.angular.position
                axis.angular.position = axis.angular.target = 0.0
                offset = (number - 1) * 500
                self.holding[314 + offset], self.holding[315 + offset] = 0, 0
                axis.last_command = f"SET_ZERO (was {previous:+.2f}°)"
                log.info("Set zero on %s; previous position %.3f deg", axis.name, previous)
            self.last_accepted = "SET_ZERO"
            self.last_command_time = time.time()
            self._record_states()
            self._sample_feedback()

    def snapshot(self):
        with self.lock:
            return {"time": self.simulation_time, "timestamp": self.feedback_timestamp,
                    "connected": self.connected, "last_accepted": self.last_accepted,
                    "injection": asdict(self.injection),
                    "last_rejected": self.last_rejected, "last_command_time": self.last_command_time,
                    "transitions": list(self.transitions), "registers": dict(self.input_registers),
                    "axes": {axis.name: {"state": axis.state(self.connected).value, "enabled": axis.enabled,
                              "brake": axis.brake, "faults": axis.faults, "status": axis.status(),
                              "position_deg": axis.angular.position, "position_mm": axis.linear.position,
                              "can_counts": self.can_counts[1 if axis.name == "TILT" else 2],
                              "can_profile_set": axis.can_profile_set,
                              "target_deg": axis.angular.target, "min_deg": axis.angular.minimum,
                              "max_deg": axis.angular.maximum,
                              "velocity_deg": axis.angular.velocity, "velocity_mm": axis.linear.velocity,
                              "velocity": axis.motion.velocity, "acceleration": axis.motion.acceleration,
                              "unit": axis.active_unit, "last_command": axis.last_command,
                              "last_rejected": axis.last_rejected} for axis in self.axes.values()}}
