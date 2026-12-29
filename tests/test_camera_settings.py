import json

from engine.camera_settings import CameraSettings


def test_legacy_grade_settings_become_neutral_look(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    (tmp_path / "camera-settings.json").write_text(json.dumps({
        "grade_enabled": True,
        "saturation": 1.4,
        "exposure_value": 1.5,
        "awb_mode": "indoor",
    }))

    settings = CameraSettings.load()

    assert settings.filter_name == "clean"
    assert settings.exposure_value == 0.0
    assert settings.awb_mode == "auto"


def test_filter_settings_only_accept_known_looks():
    settings = CameraSettings()
    settings.merge({"filter_name": "warm", "filter_strength": 5})
    assert settings.filter_name == "warm"
    assert settings.filter_strength == 1.0
    settings.merge({"filter_name": "made-up"})
    assert settings.filter_name == "warm"


def test_saved_unknown_look_falls_back_to_clean(tmp_path, monkeypatch):
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    (tmp_path / "camera-settings.json").write_text(json.dumps({"filter_name": "made-up"}))
    assert CameraSettings.load().filter_name == "clean"


def test_saved_custom_white_balance_becomes_auto(tmp_path, monkeypatch):
    # "Custom" locked the colours until a restart and is no longer offered.
    monkeypatch.setenv("PICCIE_DATA_DIR", str(tmp_path))
    (tmp_path / "camera-settings.json").write_text(
        json.dumps({"filter_name": "warm", "awb_mode": "custom", "colour_gain_r": 1.6})
    )
    settings = CameraSettings.load()
    assert (settings.awb_mode, settings.filter_name) == ("auto", "warm")
