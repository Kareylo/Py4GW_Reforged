"""Pure data for the consumables-on-map-load feature."""

from dataclasses import dataclass
from dataclasses import field

from Py4GWCoreLib.enums_src.Model_enums import ModelID


@dataclass(frozen=True)
class ConsumableEntry:
    """A consumable whose effect lasts for the whole instance."""

    key: str
    label: str
    regular_model: ModelID
    infinite_model: ModelID


@dataclass
class ConsumableConfig:
    enabled: bool = False
    prefer_infinite: bool = False


CONSUMABLE_ENTRIES: tuple[ConsumableEntry, ...] = (
    ConsumableEntry(
        "birds_eye_compass",
        "Bird's Eye Compass",
        ModelID.Birds_Eye_Compass,
        ModelID.Infinite_Birds_Eye_Compass,
    ),
    ConsumableEntry(
        "stalkers_ration",
        "Stalker's Ration",
        ModelID.Stalkers_Ration,
        ModelID.Infinite_Stalkers_Ration,
    ),
)


def _default_items() -> dict[str, ConsumableConfig]:
    return {entry.key: ConsumableConfig() for entry in CONSUMABLE_ENTRIES}


@dataclass
class ConsumablesOnMapLoadConfig:
    items: dict[str, ConsumableConfig] = field(default_factory=_default_items)

    def any_enabled(self) -> bool:
        return any(item.enabled for item in self.items.values())
