"""Offline regression for the consumables-on-map-load arming logic.

Run: python -m unittest "Examples and tests/tests/test_consumables_on_map_load.py"
"""

import importlib.util
import pathlib
import sys
import types
import unittest
from typing import Optional


ROOT = pathlib.Path(__file__).resolve().parents[2]
FEATURE_DIR = ROOT / "Py4GWCoreLib" / "py4gwcorelib_src" / "system_settings" / "consumables_on_map_load"
SETTINGS_PKG = "Py4GWCoreLib.py4gwcorelib_src.system_settings"
FEATURE_PKG = SETTINGS_PKG + ".consumables_on_map_load"

COMPASS = 1
INFINITE_COMPASS = 2
RATION = 3
INFINITE_RATION = 4


def _package(name: str) -> types.ModuleType:
    value = types.ModuleType(name)
    value.__path__ = []
    sys.modules[name] = value
    return value


def _module(name: str, **attrs: object) -> types.ModuleType:
    value = types.ModuleType(name)
    for key, attr in attrs.items():
        setattr(value, key, attr)
    sys.modules[name] = value
    return value


class FakeMap:
    loading = False
    explorable = False

    @classmethod
    def IsMapLoading(cls) -> bool:
        return cls.loading

    @classmethod
    def IsExplorable(cls) -> bool:
        return cls.explorable


class FakePlayer:
    email = "account@example.invalid"

    @classmethod
    def GetAccountEmail(cls) -> str:
        return cls.email


class FakeModelID:
    Birds_Eye_Compass = COMPASS
    Infinite_Birds_Eye_Compass = INFINITE_COMPASS
    Stalkers_Ration = RATION
    Infinite_Stalkers_Ration = INFINITE_RATION


class FakeSettings:
    """Shared in-memory account settings document."""

    store: dict[str, object] = {}
    ready = True

    def __init__(self, document: str, scope: str) -> None:
        self.document = document
        self.scope = scope

    def is_ready(self) -> bool:
        return FakeSettings.ready

    def get_bool(self, section: str, key: str, default: bool) -> bool:
        if not FakeSettings.ready:
            return default
        return bool(FakeSettings.store.get(key, default))

    def set(self, section: str, key: str, value: object) -> None:
        FakeSettings.store[key] = value


class FakeStableMapGate:
    stable = True

    def context(self, arrival_delay_seconds: float = 0.0) -> Optional[tuple[int, bool, bool]]:
        return (1, True, False) if FakeStableMapGate.stable else None


class FakeLease:
    available = True

    def is_available(self, owner: str) -> bool:
        return FakeLease.available


_LEASE = FakeLease()


def _get_item_operation_lease() -> FakeLease:
    return _LEASE


class FakeInventory:
    def __init__(self) -> None:
        self.items: dict[int, int] = {}
        self.used: list[int] = []

    def GetFirstModelID(self, model_id: int) -> int:
        return self.items.get(model_id, 0)

    def UseItem(self, item_id: int) -> None:
        self.used.append(item_id)


class FakeGlobalCache:
    Inventory = FakeInventory()


class FakeConsole:
    logs: list[str] = []

    class MessageType:
        Warning = "warning"
        Info = "info"

    @staticmethod
    def Log(sender: str, message: str, message_type: str) -> None:
        FakeConsole.logs.append(message)


def _load(name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("%s.%s" % (FEATURE_PKG, name), str(FEATURE_DIR / ("%s.py" % name)))
    assert spec is not None and spec.loader is not None, "could not load %s" % name
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    setattr(sys.modules[FEATURE_PKG], name, module)
    return module


core = _package("Py4GWCoreLib")
setattr(core, "GLOBAL_CACHE", FakeGlobalCache)
for _name in ("Py4GWCoreLib.enums_src", "Py4GWCoreLib.py4gwcorelib_src", SETTINGS_PKG, FEATURE_PKG):
    _package(_name)
_module("Py4GWCoreLib.Map", Map=FakeMap)
_module("Py4GWCoreLib.Player", Player=FakePlayer)
_module("Py4GWCoreLib.enums_src.Model_enums", ModelID=FakeModelID)
_module("Py4GWCoreLib.py4gwcorelib_src.Settings", Settings=FakeSettings)
_module(
    SETTINGS_PKG + ".item_runtime",
    StableMapGate=FakeStableMapGate,
    get_item_operation_lease=_get_item_operation_lease,
)
_module("PySystem", Console=FakeConsole)

model = _load("model")
persistence = _load("persistence")
controller_module = _load("controller")


class ConsumablesOnMapLoadTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeMap.loading = False
        FakeMap.explorable = True
        FakePlayer.email = "account@example.invalid"
        FakeSettings.store = {}
        FakeSettings.ready = True
        FakeStableMapGate.stable = True
        FakeLease.available = True
        FakeGlobalCache.Inventory = FakeInventory()
        FakeConsole.logs = []

    @property
    def used(self) -> list[int]:
        return FakeGlobalCache.Inventory.used

    def _enable(self, key: str, prefer_infinite: bool = False) -> None:
        FakeSettings.store["%s_enabled" % key] = True
        FakeSettings.store["%s_prefer_infinite" % key] = prefer_infinite

    def _load_map(self, controller: object) -> None:
        apply = getattr(controller, "_apply")
        FakeMap.loading = True
        FakeMap.explorable = False
        apply()
        FakeMap.loading = False
        FakeMap.explorable = True

    def test_built_mid_map_makes_no_use(self) -> None:
        self._enable("birds_eye_compass")
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        for _ in range(3):
            controller._apply()
        self.assertEqual([], self.used, "a controller created inside an explorable must not spend items")

    def test_load_then_explorable_uses_exactly_once(self) -> None:
        self._enable("birds_eye_compass")
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        for _ in range(3):
            controller._apply()
        self.assertEqual([101], self.used, "one map load must queue exactly one use")
        self.assertTrue(any(log.startswith("Queued") for log in FakeConsole.logs), FakeConsole.logs)

    def test_cinematic_in_explorable_gives_no_new_use(self) -> None:
        self._enable("birds_eye_compass")
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        controller._apply()
        # A cinematic leaves the map explorable but unstable for the gate.
        FakeStableMapGate.stable = False
        controller._apply()
        FakeStableMapGate.stable = True
        controller._apply()
        self.assertEqual([101], self.used, "a cinematic must not re-arm the controller")

    def test_busy_lease_delays_use_and_keeps_armed(self) -> None:
        self._enable("birds_eye_compass")
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        FakeLease.available = False
        controller._apply()
        self.assertEqual([], self.used, "a busy item lease must delay the use")
        self.assertTrue(controller._armed, "a busy item lease must keep the controller armed")
        FakeLease.available = True
        controller._apply()
        self.assertEqual([101], self.used, "the delayed use must happen once the lease frees")

    def test_nothing_enabled_disarms(self) -> None:
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        controller._apply()
        self.assertFalse(controller._armed, "nothing enabled must disarm")
        controller.set_enabled("birds_eye_compass", True)
        controller._apply()
        self.assertEqual([], self.used, "enabling after disarm must wait for the next map load")

    def test_prefer_infinite_order(self) -> None:
        self._enable("birds_eye_compass", prefer_infinite=True)
        self._enable("stalkers_ration", prefer_infinite=False)
        FakeGlobalCache.Inventory.items = {
            COMPASS: 101,
            INFINITE_COMPASS: 102,
            RATION: 103,
            INFINITE_RATION: 104,
        }
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        controller._apply()
        self.assertEqual([102, 103], self.used, "prefer_infinite must pick the infinite model first")

    def test_prefer_infinite_falls_back_to_regular(self) -> None:
        self._enable("birds_eye_compass", prefer_infinite=True)
        FakeGlobalCache.Inventory.items = {COMPASS: 101}
        controller = controller_module.ConsumablesOnMapLoadController()
        self._load_map(controller)
        controller._apply()
        self.assertEqual([101], self.used, "a missing infinite item must fall back to the regular one")

    def test_settings_bind_outside_explorable_before_toggle(self) -> None:
        FakeSettings.ready = False
        controller = controller_module.ConsumablesOnMapLoadController()
        self._enable("birds_eye_compass", prefer_infinite=True)
        FakeSettings.ready = True
        FakeMap.explorable = False
        controller._apply()
        controller.set_enabled("stalkers_ration", True)
        self.assertEqual(True, FakeSettings.store["birds_eye_compass_enabled"], "stored values must survive a toggle")
        self.assertEqual(True, FakeSettings.store["birds_eye_compass_prefer_infinite"])


if __name__ == "__main__":
    unittest.main()
