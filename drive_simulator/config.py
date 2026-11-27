"""Strict INI configuration. All rates and engineering units are explicit."""
from __future__ import annotations

import configparser
import ipaddress
import math
import json
import sys
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("config.wsl.ini" if sys.platform == "linux" else "config.ini")
CAN_DEFAULTS = {"enabled": "false", "local_ip": "169.254.214.170", "local_port": "53021",
                "peer_ip": "169.254.214.171", "peer_port": "53020", "freshness_timeout_ms": "1000"}


class Settings:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path).resolve()
        self.ini = configparser.ConfigParser(interpolation=None)
        try:
            if not self.ini.read(self.path, encoding="utf-8"):
                raise ValueError(f"Configuration not found: {self.path}")
        except configparser.Error as exc:
            raise ValueError(f"Invalid INI syntax in {self.path}: {exc}") from exc
        # Older saved profiles remain usable with CAN disabled until selected.
        if not self.ini.has_section("CAN"):
            self.ini["CAN"] = CAN_DEFAULTS
        self.validate()

    def text(self, section, key):
        return self.ini.get(section, key).strip()

    def number(self, section, key):
        value = self.ini.getfloat(section, key)
        if not math.isfinite(value):
            raise ValueError(f"[{section}] {key} must be finite")
        return value

    def integer(self, section, key):
        return self.ini.getint(section, key)

    def flag(self, section, key):
        return self.ini.getboolean(section, key)

    def set(self, section, key, value):
        self.ini.set(section, key, str(value))

    def save(self):
        self.validate()
        temporary = self.path.with_suffix(".ini.tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            self.ini.write(stream)
        temporary.replace(self.path)

    def validate(self):
        try:
            schema = json.loads(Path(__file__).with_name("config_schema.json").read_text(encoding="utf-8"))
            # Explicit key sets below are also checked by typed reads. A separate
            # schema prevents unknown entries from silently taking effect.
            for section in self.ini.sections():
                if section not in schema:
                    raise ValueError(f"Unknown configuration section [{section}]")
                for key in self.ini[section]:
                    if key not in schema[section]:
                        raise ValueError(f"Unknown configuration entry [{section}] {key}")
            for section in schema:
                for key in schema[section]:
                    self.text(section, key)
            for key in ("LOCAL_IP", "PEER_IP"):
                address = ipaddress.IPv4Address(self.text("NETWORK", key))
                if address.is_unspecified or address.is_multicast or str(address) == "255.255.255.255":
                    raise ValueError(f"{key} must be an explicit unicast IPv4 address")
            for key in ("LOCAL_PORT", "PEER_PORT"):
                self._range("NETWORK", key, 1, 65535, integer=True)
                self._range("CAN", key, 1, 65535, integer=True)
            self._range("CAN", "FRESHNESS_TIMEOUT_MS", 10, 60000)
            for key in ("LOCAL_IP", "PEER_IP"):
                address = ipaddress.IPv4Address(self.text("CAN", key))
                if address.is_unspecified or address.is_multicast or str(address) == "255.255.255.255":
                    raise ValueError(f"[CAN] {key} must be an explicit unicast IPv4 address")
            if self.flag("CAN", "ENABLED"):
                local = (self.text("CAN", "LOCAL_IP"), self.integer("CAN", "LOCAL_PORT"))
                peer = (self.text("CAN", "PEER_IP"), self.integer("CAN", "PEER_PORT"))
                modbus = (self.text("NETWORK", "LOCAL_IP"), self.integer("NETWORK", "LOCAL_PORT"))
                if local == peer or local == modbus:
                    raise ValueError("CAN local endpoint must differ from its peer and the Modbus listener")
            if self.text("NETWORK", "PROTOCOL") != "UDP":
                raise ValueError("Only the discovered UDP drive endpoint is supported")
            if self.text("GENERAL", "LOG_LEVEL") not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
                raise ValueError("Invalid LOG_LEVEL")
            if not self.text("GENERAL", "SIMULATOR_NAME") or not self.text("LOGGING", "LOG_DIRECTORY"):
                raise ValueError("Name and log directory cannot be empty")
            for section, keys in {
                "GENERAL": ["AUTO_START"], "SIMULATION": ["ENABLED"], "TELEMETRY": ["ENABLED"],
                "FAULT_INJECTION": ["ENABLED", "NOISE_ENABLED", "COMMUNICATION_TIMEOUT", "CORRUPT_CRC", "INVALID_LENGTH", "ENCODER_FREEZE"],
                "LOGGING": ["SAVE_PACKET_LOG", "SAVE_TELEMETRY"],
                "CAN": ["ENABLED"],
            }.items():
                for key in keys:
                    self.flag(section, key)
            for section, key, low, high in [
                ("GENERAL", "GUI_REFRESH_HZ", 1, 30), ("SIMULATION", "UPDATE_RATE_HZ", 10, 1000),
                ("TELEMETRY", "UPDATE_RATE_HZ", 1, 1000), ("SIMULATION", "SIMULATION_SPEED", .1, 10),
                ("SIMULATION", "RESPONSE_DELAY_MS", 0, 10000), ("NETWORK", "SOCKET_TIMEOUT_MS", 1, 100),
                ("NETWORK", "FRESHNESS_TIMEOUT_MS", 10, 60000), ("FAULT_INJECTION", "PACKET_LOSS_PERCENT", 0, 100),
                ("FAULT_INJECTION", "LATENCY_MS", 0, 10000), ("FAULT_INJECTION", "NOISE_STD_DEG", 0, 10),
                ("TELEMETRY", "QUANTIZATION_DEG", .01, 10), ("TELEMETRY", "QUANTIZATION_MM", .01, 10),
                ("TELEMETRY", "DCBUS_VOLTS", 0, 65535), ("TELEMETRY", "CURRENT_AMPS", 0, 327.67),
            ]:
                self._range(section, key, low, high)
            for section, key, low, high in [
                ("NETWORK", "MAX_PENDING", 1, 10000), ("PROTOCOL", "UNIT_ID", 1, 247),
                ("SIMULATION", "RANDOM_SEED", 0, 2**32-1), ("LOGGING", "MAX_BYTES", 10000, 100000000),
                ("LOGGING", "BACKUP_COUNT", 1, 20), ("LOGGING", "PACKET_HISTORY", 100, 10000),
                ("LOGGING", "PLOT_HISTORY", 100, 10000),
            ]:
                self._range(section, key, low, high, integer=True)
            if self.integer("PROTOCOL", "DEGREE_MOVE_REGISTER") not in {455, 458}:
                raise ValueError("DEGREE_MOVE_REGISTER must be evidenced profile 455 or 458")
            for key in ("RPM_RAW", "ABS_COUNT_RAW", "VERSION_RAW", "REVISION_RAW", "RELEASE_DATE_RAW", "PROBE_RAW"):
                self._range("TELEMETRY", key, 0, 65535, integer=True)
            for key in ("ANGULAR_VELOCITY_DEG_S", "ANGULAR_ACCEL_DEG_S2", "ANGULAR_DECEL_DEG_S2",
                        "LINEAR_VELOCITY_MM_S", "LINEAR_ACCEL_MM_S2", "LINEAR_DECEL_MM_S2",
                        "MAX_LINEAR_VELOCITY_MM_S", "MAX_LINEAR_ACCEL_MM_S2", "MAX_LINEAR_DECEL_MM_S2"):
                self._range("SIMULATION", key, .01, 32767)
            for axis in ("TILT", "PAN"):
                lo, initial, hi = [self.number(axis, key) for key in ("MIN_POSITION_DEG", "INITIAL_POSITION_DEG", "MAX_POSITION_DEG")]
                if not -180 <= lo <= initial <= hi <= 180 or lo == hi:
                    raise ValueError(f"{axis}: require -180 <= min <= initial <= max <= 180 and min < max")
            lo, initial, hi = [self.number("SIMULATION", key) for key in ("LINEAR_MIN_MM", "INITIAL_LINEAR_MM", "LINEAR_MAX_MM")]
            if not -327.68 <= lo <= initial <= hi <= 327.67 or lo == hi:
                raise ValueError("Linear limits/initial position must fit signed centi-mm")
            if self.number("SIMULATION", "INITIAL_VELOCITY") != 0:
                raise ValueError("Power-on axes are disabled; INITIAL_VELOCITY must be 0")
            for key, maximum in (("LINEAR_VELOCITY_MM_S", "MAX_LINEAR_VELOCITY_MM_S"),
                                 ("LINEAR_ACCEL_MM_S2", "MAX_LINEAR_ACCEL_MM_S2"),
                                 ("LINEAR_DECEL_MM_S2", "MAX_LINEAR_DECEL_MM_S2")):
                if self.number("SIMULATION", key) > self.number("SIMULATION", maximum):
                    raise ValueError(f"{key} exceeds {maximum}")
        except (configparser.Error, ValueError) as exc:
            raise ValueError(f"Invalid configuration: {exc}") from exc

    def _range(self, section, key, low, high, integer=False):
        value = self.integer(section, key) if integer else self.number(section, key)
        if not low <= value <= high:
            raise ValueError(f"[{section}] {key} must be in {low}..{high}")
