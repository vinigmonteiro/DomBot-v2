import importlib

import pytest

from app import config


def test_risk_defaults_to_ten_percent_when_env_missing(monkeypatch):
    monkeypatch.delenv("RISK_PER_TRADE", raising=False)
    importlib.reload(config)
    assert config.RISK == pytest.approx(0.10)
    assert config.RISK_SOURCE == "padrão do código"


def test_risk_uses_render_environment_value_and_reports_source(monkeypatch):
    monkeypatch.setenv("RISK_PER_TRADE", "0.10")
    importlib.reload(config)
    assert config.RISK == pytest.approx(0.10)
    assert config.RISK_SOURCE == "variável de ambiente RISK_PER_TRADE"


def test_risk_rejects_value_above_twenty_percent(monkeypatch):
    monkeypatch.setenv("RISK_PER_TRADE", "0.25")
    with pytest.raises(ValueError):
        importlib.reload(config)
    monkeypatch.delenv("RISK_PER_TRADE", raising=False)
    importlib.reload(config)
