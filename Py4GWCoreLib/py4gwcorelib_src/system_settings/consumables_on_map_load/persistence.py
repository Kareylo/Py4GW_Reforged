"""Settings-backed persistence for consumables-on-map-load."""

from .model import CONSUMABLE_ENTRIES
from .model import ConsumablesOnMapLoadConfig


DOCUMENT = "Widgets/System/Consumables On Map Load.ini"
SECTION = "Consumables On Map Load"


def _settings():
    try:
        from Py4GWCoreLib.py4gwcorelib_src.Settings import Settings

        return Settings(DOCUMENT, "account")
    except Exception:
        return None


def local_is_ready() -> bool:
    settings = _settings()
    if settings is None:
        return False
    try:
        return settings.is_ready()
    except Exception:
        return False


def section_values(config: ConsumablesOnMapLoadConfig) -> dict[str, object]:
    values: dict[str, object] = {}
    for key, item in config.items.items():
        values["%s_enabled" % key] = item.enabled
        values["%s_prefer_infinite" % key] = item.prefer_infinite
    return values


def load() -> ConsumablesOnMapLoadConfig:
    config = ConsumablesOnMapLoadConfig()
    settings = _settings()
    if settings is None:
        return config

    for entry in CONSUMABLE_ENTRIES:
        item = config.items[entry.key]
        item.enabled = settings.get_bool(SECTION, "%s_enabled" % entry.key, item.enabled)
        item.prefer_infinite = settings.get_bool(SECTION, "%s_prefer_infinite" % entry.key, item.prefer_infinite)
    return config


def save(config: ConsumablesOnMapLoadConfig) -> None:
    settings = _settings()
    if settings is None:
        return

    for key, value in section_values(config).items():
        settings.set(SECTION, key, value)
