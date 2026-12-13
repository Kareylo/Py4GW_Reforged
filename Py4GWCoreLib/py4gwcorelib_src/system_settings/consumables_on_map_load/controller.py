"""Profiled map-load callback for one-shot consumable use."""

from typing import Optional

from Py4GWCoreLib.Map import Map
from Py4GWCoreLib.Player import Player

from . import model
from . import persistence
from ..item_runtime import StableMapGate
from ..item_runtime import get_item_operation_lease


_CALLBACK_NAME = "Consumables On Map Load"
_ARRIVAL_DELAY_SECONDS = 2.0


def _log(message: str, warning: bool = True) -> None:
    try:
        import PySystem

        message_type = PySystem.Console.MessageType.Warning if warning else PySystem.Console.MessageType.Info
        PySystem.Console.Log(_CALLBACK_NAME, message, message_type)
    except Exception:
        pass


class ConsumablesOnMapLoadController:
    """Use each enabled consumable once after every explorable map load.

    `_armed` starts false and is only set by observing a real load, so reloading
    this module mid-map cannot spend another finite item. It is deliberately not
    reset by `MapValid()`, which is also false during cinematics.
    """

    def __init__(self) -> None:
        self.config = persistence.load()
        self._registered = False
        self._settings_account_email = ""
        self._armed = False
        self._map_gate = StableMapGate()

    def set_enabled(self, key: str, enabled: bool) -> None:
        self.config.items[key].enabled = bool(enabled)
        persistence.save(self.config)

    def set_prefer_infinite(self, key: str, prefer_infinite: bool) -> None:
        self.config.items[key].prefer_infinite = bool(prefer_infinite)
        persistence.save(self.config)

    def reload_account_settings(self) -> bool:
        self.config = persistence.load()
        return True

    def register(self) -> None:
        """Register one profiled Main callback, idempotently across widget reloads."""

        try:
            import PyCallback

            from Py4GWCoreLib.py4gwcorelib_src.Profiling import ProfilingRegistry

            PyCallback.PyCallback.RemoveByName(_CALLBACK_NAME)
            PyCallback.PyCallback.Register(
                _CALLBACK_NAME,
                PyCallback.Phase.Update,
                self._callback,
                priority=99,
                context=PyCallback.Context.Main,
            )
            ProfilingRegistry().register(_CALLBACK_NAME)
            self._registered = True
        except Exception as exc:
            _log("callback registration error: %s" % exc)

    def unregister(self) -> None:
        try:
            import PyCallback

            PyCallback.PyCallback.RemoveByName(_CALLBACK_NAME)
        except Exception:
            pass
        self._registered = False

    def _callback(self) -> None:
        try:
            from Py4GWCoreLib.py4gwcorelib_src.Profiling import ProfilingRegistry

            registry = ProfilingRegistry()
            if registry.enabled:
                registry.runcall_scope("widgets", "%s:main" % _CALLBACK_NAME, self._apply)
                return
        except Exception:
            pass
        self._apply()

    def _refresh_local_config_after_bind(self) -> bool:
        try:
            account_email = str(Player.GetAccountEmail() or "").strip()
        except Exception:
            return False
        if not account_email:
            return False
        if account_email == self._settings_account_email:
            return True
        if not persistence.local_is_ready():
            return False
        self.config = persistence.load()
        self._settings_account_email = account_email
        return True

    def _use_entry(self, entry: model.ConsumableEntry) -> None:
        from Py4GWCoreLib import GLOBAL_CACHE

        item = self.config.items[entry.key]
        if not item.enabled:
            return

        models = (entry.infinite_model, entry.regular_model)
        if not item.prefer_infinite:
            models = (entry.regular_model, entry.infinite_model)

        for model_id in models:
            item_id = int(GLOBAL_CACHE.Inventory.GetFirstModelID(int(model_id)) or 0)
            if item_id:
                GLOBAL_CACHE.Inventory.UseItem(item_id)
                _log("Queued %s (model %d)." % (entry.label, int(model_id)), warning=False)
                return

    def _apply(self) -> None:
        try:
            # Bind account settings before any toggle can save defaults over them.
            config_ready = self._refresh_local_config_after_bind()
            if Map.IsMapLoading() or not Map.IsExplorable():
                self._armed = True
                return

            if not self._armed or not config_ready:
                return
            if not self.config.any_enabled():
                self._armed = False
                return
            if self._map_gate.context(_ARRIVAL_DELAY_SECONDS) is None:
                return
            if not get_item_operation_lease().is_available(_CALLBACK_NAME):
                return

            self._armed = False
            for entry in model.CONSUMABLE_ENTRIES:
                self._use_entry(entry)
        except Exception as exc:
            _log("consumable use error: %s" % exc)


_controller: Optional[ConsumablesOnMapLoadController] = None


def get_controller() -> ConsumablesOnMapLoadController:
    """Return the process-wide consumables-on-map-load controller."""

    global _controller
    if _controller is None:
        _controller = ConsumablesOnMapLoadController()
    return _controller
