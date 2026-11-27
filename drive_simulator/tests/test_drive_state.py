import pytest
from drive_simulator.protocol.parser import Request
from drive_simulator.protocol.decoder import decode_response
from drive_simulator.protocol.commands import Fault, ALARMS, HOLDING_FIELDS
from drive_simulator.protocol.validation import RequestRejected, scaled_pair


def command(drive, address, axis=3):
    return drive.handle(Request(1, 6, address, 1, (axis,)))


def write(drive, address, values):
    return drive.handle(Request(1, 16, address, len(values), tuple(values)))


def ready(drive):
    command(drive, 439, 0x1800)
    command(drive, 448)


def test_power_on_and_restart(drive):
    assert drive.snapshot()["axes"]["PAN"]["state"] == "READY"
    ready(drive)
    assert drive.snapshot()["axes"]["PAN"]["state"] == "ENABLED"
    drive.set_connected(False)
    assert drive.snapshot()["axes"]["PAN"]["state"] == "DISCONNECTED"
    drive.set_connected(True)
    assert not drive.axes[2].enabled


def test_brake_disable_estop_and_reset(drive):
    command(drive, 448)
    with pytest.raises(RequestRejected, match="brake"):
        command(drive, 458, 2)
    command(drive, 439, 0x1800)
    command(drive, 446, 2)
    assert drive.axes[2].status() & Fault.EMERGENCY
    command(drive, 448, 2)
    with pytest.raises(RequestRejected, match="fault"):
        command(drive, 458, 2)
    command(drive, 449, 2)
    command(drive, 458, 2)
    command(drive, 447, 2)
    assert drive.axes[2].status() & Fault.DISABLED
    assert drive.axes[2].motion.velocity == 0


@pytest.mark.parametrize("fault", ALARMS)
def test_alarm_bits_not_shadowed_by_system_status(drive, fault):
    ready(drive)
    drive.inject_alarm(2, fault, True)
    response = decode_response(drive.handle(Request(1, 4, 924, 2)))
    assert response.values[0] & fault
    assert not response.values[0] & Fault.HEALTHY
    assert drive.snapshot()["axes"]["PAN"]["state"] == "FAULT"
    drive.inject_alarm(2, fault, False)
    assert drive.axes[2].status() & Fault.HEALTHY


def test_batched_profile_applies_all_fields_atomically(drive):
    write(drive, 782, (*scaled_pair(-12.5), 15, 0, 30, 0, 40, 0))
    axis = drive.axes[2]
    assert (axis.linear.target, axis.linear.max_velocity, axis.linear.accel_limit, axis.linear.decel_limit) == (-12.5, 15, 30, 40)
    before = dict(drive.holding)
    with pytest.raises(RequestRejected):
        write(drive, 782, (*scaled_pair(10), 0, 0, 30, 0, 40, 0))
    assert drive.holding == before
    assert axis.linear.target == -12.5


def test_startup_degree_limits_and_inverted_coordinates(drive):
    write(drive, 316, scaled_pair(-50))
    write(drive, 318, scaled_pair(0))
    write(drive, 816, (*scaled_pair(-80), *scaled_pair(80)))
    assert (drive.axes[2].angular.minimum, drive.axes[2].angular.maximum) == (-80, 80)
    with pytest.raises(RequestRejected):
        write(drive, 316, scaled_pair(0))
    with pytest.raises(RequestRejected):
        write(drive, 818, scaled_pair(100))


@pytest.mark.parametrize("address,values", [(999, (1, 0)), (315, (0,)), (314, (1000, 0xFFFF)), (284, (0, 0)), (314, (100, 0))])
def test_unknown_and_invalid_parameter_writes(drive, address, values):
    with pytest.raises(RequestRejected):
        write(drive, address, values)


def test_unknown_command_and_wrong_axis(drive):
    for address, axis in ((455, 2), (448, 0), (448, 4), (999, 3), (439, 0xFFFF)):
        with pytest.raises(RequestRejected):
            command(drive, address, axis)


def test_pdf_command_profile(cfg):
    from drive_simulator.simulator.virtual_drive import VirtualDrive
    cfg.set("PROTOCOL", "DEGREE_MOVE_REGISTER", 455)
    drive = VirtualDrive(cfg)
    ready(drive)
    command(drive, 455, 2)
    with pytest.raises(RequestRejected):
        command(drive, 458, 2)


def test_all_holding_slots_roundtrip(drive):
    for offset in (0, 500):
        for address in HOLDING_FIELDS:
            request = Request(1, 3, address + offset, 2)
            response = decode_response(drive.handle(request), request)
            assert response.values == (drive.holding[address + offset], drive.holding[address + offset + 1])


def test_degree_feedback_unsigned_wrap_and_linear_units(drive):
    drive.axes[1].angular.position = -10
    drive.axes[1].linear.position = -12.5
    drive.sample_feedback()
    assert decode_response(drive.handle(Request(1, 4, 414, 2))).values == (35000, 0)
    assert decode_response(drive.handle(Request(1, 4, 416, 2))).values == scaled_pair(-12.5)


def test_encoder_freeze_has_no_invented_alarm_bit(drive):
    drive.injection.encoder_freeze = True
    before = drive.input_registers[914]
    drive.axes[2].angular.position = 10
    drive.sample_feedback()
    assert drive.input_registers[914] == before
    assert drive.axes[2].faults == 0


def test_telemetry_metadata_and_shared_io(drive):
    ready(drive)
    request = Request(1, 4, 350, 6)
    assert decode_response(drive.handle(request), request).values == (100, 0, 1, 0, 2025, 0)
    drive.axes[1].angular.position = -50
    drive.axes[2].angular.position = 90
    drive.sample_feedback()
    assert drive.input_registers[422] == 0x1800 | 1 | 16


def test_noise_reproducible_for_same_seed(cfg):
    from drive_simulator.simulator.virtual_drive import VirtualDrive
    cfg.set("FAULT_INJECTION", "NOISE_ENABLED", True)
    a, b = VirtualDrive(cfg), VirtualDrive(cfg)
    series = []
    for _ in range(20):
        a.sample_feedback()
        b.sample_feedback()
        assert a.input_registers == b.input_registers
        series.append(a.input_registers[914])
    assert len(set(series)) > 1
