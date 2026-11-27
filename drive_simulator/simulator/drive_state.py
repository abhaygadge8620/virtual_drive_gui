from enum import Enum


class DriveState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    READY = "READY"
    ENABLED = "ENABLED"
    MOTION = "SIMULATED_MOTION"
    STOPPED = "STOPPED"
    FAULT = "FAULT"
