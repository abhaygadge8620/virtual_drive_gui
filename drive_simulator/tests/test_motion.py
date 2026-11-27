import pytest
from drive_simulator.simulator.motion_model import MotionModel
from drive_simulator.simulator.simulation_clock import SimulationClock
from .test_drive_state import ready, command, write
from drive_simulator.protocol.validation import scaled_pair


@pytest.mark.parametrize("target", [-40, -1, -.001, 0, .001, 1, 40])
def test_target_arrival_without_overshoot(target):
    motion = MotionModel(0, -90, 90, 10, 20, 20, target=target, mode="target")
    for _ in range(2000):
        motion.step(.01)
        assert abs(motion.velocity) <= 10.000001
        assert abs(motion.acceleration) <= 20.000001
        assert min(0, target) - 1e-8 <= motion.position <= max(0, target) + 1e-8
    assert motion.position == pytest.approx(target)
    assert motion.velocity == 0


def test_acceleration_deceleration_and_limits():
    motion = MotionModel(0, -100, 100, 10, 2, 4, mode="forward")
    for _ in range(100):
        motion.step(.01)
        assert motion.acceleration <= 2 + 1e-8
    assert motion.velocity == pytest.approx(2)
    motion.stop()
    for _ in range(50):
        motion.step(.01)
        assert motion.acceleration >= -4 - 1e-8
    assert motion.velocity == pytest.approx(0, abs=1e-8)
    motion.mode = "forward"
    for _ in range(2000):
        motion.step(.01)
    assert motion.position == 100
    assert motion.velocity == 0


def test_two_axes_and_no_mm_degree_coupling(drive):
    ready(drive)
    write(drive, 314, scaled_pair(-20))
    write(drive, 814, scaled_pair(15))
    command(drive, 458, 3)
    for _ in range(500):
        drive.step(.01)
    assert drive.axes[1].angular.position == -20
    assert drive.axes[2].angular.position == 15
    assert drive.axes[1].linear.position == drive.axes[2].linear.position == 0
    write(drive, 782, (*scaled_pair(5), 10, 0, 20, 0, 30, 0))
    command(drive, 451, 2)
    for _ in range(500):
        drive.step(.01)
    assert drive.axes[2].linear.position == 5
    assert drive.axes[2].angular.position == 15


@pytest.mark.parametrize("address,sign", [(453, 1), (454, -1)])
def test_continuous_velocity_commands(drive, address, sign):
    ready(drive)
    command(drive, address, 2)
    for _ in range(100):
        drive.step(.01)
    assert drive.axes[2].linear.position * sign > 0
    command(drive, 445, 2)
    for _ in range(100):
        drive.step(.01)
    assert drive.axes[2].linear.velocity == 0


def test_home_returns_zero(drive):
    ready(drive)
    command(drive, 452, 1)
    for _ in range(500):
        drive.step(.01)
    assert drive.axes[1].angular.position == 0


def test_clock_pause_speed_and_bounded_catchup():
    clock = SimulationClock(.01)
    assert clock.advance(.1) == 10
    clock.paused = True
    assert clock.advance(10) == 0
    clock.paused = False
    clock.speed = 2
    assert clock.advance(.05) == 10
    assert clock.advance(10) == 20
    assert clock.discarded_wall_seconds == pytest.approx(9.9)


def test_retarget_preserves_velocity_and_respects_asymmetric_profile(drive):
    ready(drive)
    write(drive, 814, scaled_pair(40))
    command(drive, 458, 2)
    for _ in range(50):
        drive.step(.01)
    previous = drive.axes[2].angular.velocity
    assert previous > 0
    write(drive, 814, scaled_pair(20))
    command(drive, 458, 2)
    assert drive.axes[2].angular.velocity == previous
    m = MotionModel(0, -90, 90, 12, 8, 3, target=25, mode="target")
    for _ in range(1500):
        m.step(.01)
        assert -3.000001 <= m.acceleration <= 8.000001
    assert m.position == 25
    assert m.velocity == 0
