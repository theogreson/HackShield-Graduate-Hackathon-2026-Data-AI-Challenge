import pytest

from vericlaim.agents import photo_model


@pytest.fixture(autouse=True)
def _photo_model_off(monkeypatch):
    """Run every test without the optional VehiDE damage model, so a machine with
    ultralytics installed gets the same results as one without. The tests of the
    model path switch a stub on (tests/test_photo_model.py)."""
    monkeypatch.setenv(photo_model.SWITCH, "off")
