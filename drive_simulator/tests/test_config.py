import pytest
from drive_simulator.config import Settings


@pytest.mark.parametrize("section,key,value", [
    ("NETWORK", "LOCAL_IP", "0.0.0.0"), ("NETWORK", "PEER_IP", "239.1.2.3"),
    ("NETWORK", "LOCAL_PORT", "65536"), ("NETWORK", "PEER_PORT", "-1"),
    ("NETWORK", "PROTOCOL", "TCP"), ("PROTOCOL", "UNIT_ID", "0"),
    ("PROTOCOL", "DEGREE_MOVE_REGISTER", "456"), ("SIMULATION", "UPDATE_RATE_HZ", "NaN"),
    ("SIMULATION", "SIMULATION_SPEED", "inf"), ("FAULT_INJECTION", "PACKET_LOSS_PERCENT", "101"),
    ("GENERAL", "AUTO_START", "perhaps"), ("TILT", "MAX_POSITION_DEG", "-60"),
    ("PAN", "INITIAL_POSITION_DEG", "200"), ("LOGGING", "PACKET_HISTORY", "10001"),
    ("SIMULATION", "INITIAL_VELOCITY", "1"), ("NETWORK", "UNKNOWN_KEY", "1"),
])
def test_invalid_configuration(cfg, section, key, value):
    cfg.set(section, key, value)
    with pytest.raises(ValueError):
        cfg.validate()


def test_configuration_save_reload(cfg):
    cfg.set("SIMULATION", "SIMULATION_SPEED", "2")
    cfg.save()
    reloaded = Settings(cfg.path)
    assert reloaded.number("SIMULATION", "SIMULATION_SPEED") == 2


def test_missing_and_unknown_sections(cfg, tmp_path):
    with pytest.raises(ValueError):
        Settings(tmp_path / "missing.ini")
    cfg.ini.add_section("MYSTERY")
    with pytest.raises(ValueError):
        cfg.validate()


def test_missing_required_key(cfg):
    cfg.ini.remove_option("NETWORK", "LOCAL_PORT")
    with pytest.raises(ValueError):
        cfg.validate()


def test_malformed_ini_has_clear_error(tmp_path):
    path = tmp_path / "bad.ini"
    path.write_text("LOCAL_IP=127.0.0.1", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid INI syntax"):
        Settings(path)


def test_legacy_profile_defaults_can_to_disabled(cfg):
    cfg.ini.remove_section("CAN")
    with cfg.path.open("w", encoding="utf-8") as stream:
        cfg.ini.write(stream)
    assert not Settings(cfg.path).flag("CAN", "ENABLED")


@pytest.mark.parametrize("key,value", [("LOCAL_IP", "0.0.0.0"), ("PEER_IP", "239.1.1.1"),
                                       ("LOCAL_PORT", "0"), ("PEER_PORT", "65536"),
                                       ("FRESHNESS_TIMEOUT_MS", "nan"), ("ENABLED", "perhaps")])
def test_invalid_can_configuration(cfg, key, value):
    cfg.set("CAN", key, value)
    with pytest.raises(ValueError):
        cfg.validate()
