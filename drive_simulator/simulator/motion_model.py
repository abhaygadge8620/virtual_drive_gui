"""Fixed-step, acceleration-limited SIL trajectory; no hardware I/O."""
from dataclasses import dataclass
import math


@dataclass
class MotionModel:
    position: float
    minimum: float
    maximum: float
    max_velocity: float
    accel_limit: float
    decel_limit: float
    velocity: float = 0.0
    acceleration: float = 0.0
    target: float = 0.0
    mode: str = "idle"

    def stop(self, immediate=False):
        self.mode = "idle" if immediate else "stopping"
        if immediate:
            self.velocity = self.acceleration = 0.0

    def step(self, dt: float):
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError("Simulation dt must be finite and positive")
        old_velocity = self.velocity
        if self.mode == "target":
            self._target_step(dt)
        elif self.mode == "forward":
            self._velocity_step(self.max_velocity, dt)
        elif self.mode == "reverse":
            self._velocity_step(-self.max_velocity, dt)
        else:
            self._velocity_step(0.0, dt)
        if self.position <= self.minimum:
            self.position = self.minimum
            if self.velocity < 0:
                self.stop(immediate=True)
        if self.position >= self.maximum:
            self.position = self.maximum
            if self.velocity > 0:
                self.stop(immediate=True)
        if self.mode == "stopping" and abs(self.velocity) < 1e-10:
            self.mode = "idle"
        self.acceleration = (self.velocity - old_velocity) / dt

    def _velocity_step(self, desired, dt):
        reversing = self.velocity * desired < 0
        if reversing:
            desired = 0.0
        limit = self.decel_limit if reversing or abs(desired) < abs(self.velocity) else self.accel_limit
        difference = desired - self.velocity
        duration = min(dt, abs(difference) / limit)
        accel = math.copysign(limit, difference) if difference else 0.0
        self.position += self.velocity * duration + .5 * accel * duration * duration
        self.velocity += accel * duration
        self.position += self.velocity * (dt - duration)

    def _target_step(self, dt):
        # Integrate exact constant-acceleration segments, splitting a fixed step
        # at acceleration/cruise/braking boundaries. This avoids a final velocity
        # snap that would violate the configured deceleration limit.
        remaining_time = dt
        for _ in range(16):
            distance = self.target - self.position
            if abs(distance) < 1e-9 and abs(self.velocity) < 1e-8:
                self.position = self.target
                self.velocity = 0.0
                self.mode = "idle"
                return
            direction = 1.0 if distance >= 0 else -1.0
            distance = abs(distance)
            speed = self.velocity * direction
            accel, decel = self.accel_limit, self.decel_limit
            if speed < -1e-10:
                acceleration = direction * decel
                until_event = -speed / decel
            elif distance <= speed * speed / (2 * decel) + 1e-9 and speed > 1e-10:
                acceleration = -direction * decel
                until_event = speed / decel
            elif speed > self.max_velocity + 1e-10:
                acceleration = -direction * decel
                until_event = (speed - self.max_velocity) / decel
            elif speed < self.max_velocity - 1e-10:
                room = max(0, distance - speed * speed / (2 * decel))
                switch_time = (-speed + math.sqrt(speed * speed + 2 * accel * room / (1 + accel / decel))) / accel
                until_event = min(switch_time, (self.max_velocity - speed) / accel)
                acceleration = direction * accel
            else:
                until_event = (distance - speed * speed / (2 * decel)) / max(speed, 1e-10)
                acceleration = 0.0
            duration = min(remaining_time, max(1e-12, until_event))
            self.position += self.velocity * duration + .5 * acceleration * duration * duration
            self.velocity += acceleration * duration
            remaining_time -= duration
            if remaining_time <= 1e-12:
                return
        raise RuntimeError("Trajectory integration did not converge")
