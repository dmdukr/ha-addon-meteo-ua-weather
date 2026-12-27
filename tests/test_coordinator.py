"""Failed updates must not drop a fresh forecast. Home Assistant is stubbed."""
import asyncio
import importlib
import sys
import types
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class _Coordinator:
    def __class_getitem__(cls, _):
        return cls

    def __init__(self, hass, logger, name, update_interval):
        self.hass, self.name, self.update_interval, self.data = hass, name, update_interval, None


class _UpdateFailed(Exception):
    pass


def _load():
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        return m

    stubs = {
        "homeassistant": mod("homeassistant"),
        "homeassistant.config_entries": mod("ce", ConfigEntry=object),
        "homeassistant.core": mod("core", HomeAssistant=object),
        "homeassistant.helpers": mod("helpers"),
        "homeassistant.helpers.aiohttp_client": mod("ac", async_get_clientsession=lambda h: None),
        "homeassistant.helpers.update_coordinator": mod(
            "uc", DataUpdateCoordinator=_Coordinator, UpdateFailed=_UpdateFailed),
    }
    pkg = mod("meteo_ua_t")
    pkg.__path__ = [str(ROOT / "custom_components/meteo_ua")]
    stubs["meteo_ua_t"] = pkg
    with mock.patch.dict(sys.modules, stubs):
        return importlib.import_module("meteo_ua_t.coordinator")


class StaleForecastTest(unittest.TestCase):
    def setUp(self):
        self.m = _load()
        entry = types.SimpleNamespace(data={"city_id": "8742", "city_slug": "novosilky", "city_name": "X"})
        hass = types.SimpleNamespace(config=types.SimpleNamespace(language="uk"))
        self.c = self.m.MeteoUaCoordinator(hass, entry)
        for name in ("build_current", "build_hourly", "build_daily"):
            p = mock.patch.object(self.m, name, lambda wx, loc: wx)
            p.start()
            self.addCleanup(p.stop)

    def update(self, result, now):
        fetch = mock.AsyncMock(side_effect=[result])
        with mock.patch.object(self.m, "async_fetch_wx", fetch), \
                mock.patch.object(self.m.time, "monotonic", lambda: now):
            self.c.data = asyncio.run(self.c._async_update_data())
        return self.c.data

    def test_keeps_forecast_then_expires_and_recovers(self):
        good = self.update({"v": 1}, 100)
        self.assertEqual(self.c.update_interval, timedelta(minutes=30))
        for exc in (self.m.MeteoUaNotReady("404"), TimeoutError()):
            self.assertIs(self.update(exc, 100 + 3 * 3600 - 1), good)
            self.assertEqual(self.c.update_interval, timedelta(minutes=5))
        with self.assertRaises(_UpdateFailed):
            self.update(self.m.MeteoUaNotReady("404"), 100 + 3 * 3600)
        self.assertEqual(self.update({"v": 2}, 20000)["current"], {"v": 2})
        self.assertEqual(self.c.update_interval, timedelta(minutes=30))

    def test_first_failure_without_data_raises(self):
        with self.assertRaises(_UpdateFailed):
            self.update(self.m.MeteoUaNotReady("404"), 100)
        self.assertEqual(self.c.update_interval, timedelta(minutes=5))


if __name__ == "__main__":
    unittest.main()
