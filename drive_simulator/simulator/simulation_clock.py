from dataclasses import dataclass


@dataclass
class SimulationClock:
    step_seconds: float
    speed: float = 1.0
    paused: bool = False
    elapsed: float = 0.0
    accumulator: float = 0.0
    discarded_wall_seconds: float = 0.0

    def advance(self, wall_seconds: float) -> int:
        if self.paused:
            return 0
        # Bounded catch-up after scheduler stalls; visible diagnostic, no giant dt.
        bounded = min(max(0.0, wall_seconds), .1)
        self.discarded_wall_seconds += max(0.0, wall_seconds - bounded)
        self.accumulator += bounded * self.speed
        steps = int((self.accumulator + 1e-12) / self.step_seconds)
        self.accumulator -= steps * self.step_seconds
        self.elapsed += steps * self.step_seconds
        return steps
