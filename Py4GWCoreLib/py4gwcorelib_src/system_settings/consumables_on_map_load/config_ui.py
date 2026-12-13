"""System Settings UI for automatic consumable use."""

import PyImGui

from . import model
from .controller import ConsumablesOnMapLoadController
from .controller import get_controller


def _draw_consumables_on_map_load(controller: ConsumablesOnMapLoadController) -> None:
    PyImGui.text_wrapped(
        "Uses each enabled consumable once after entering an explorable map. Solo missions and "
        "PvP areas may refuse them. Regular items are spent on every map load. Items must be in the "
        "backpack, belt pouch, or bag 1-2; the equipment pack is not searched."
    )
    PyImGui.separator()

    for entry in model.CONSUMABLE_ENTRIES:
        item = controller.config.items[entry.key]
        enabled = PyImGui.checkbox("%s##consumables_on_load_%s_enabled" % (entry.label, entry.key), item.enabled)
        if enabled != item.enabled:
            controller.set_enabled(entry.key, enabled)

        PyImGui.indent(20.0)
        prefer_infinite = PyImGui.checkbox(
            "Prefer infinite##consumables_on_load_%s_prefer_infinite" % entry.key,
            item.prefer_infinite,
        )
        if prefer_infinite != item.prefer_infinite:
            controller.set_prefer_infinite(entry.key, prefer_infinite)
        PyImGui.unindent(20.0)


def add_sections(win, group) -> None:
    """Add consumable selection to Map & Missions."""

    controller = get_controller()
    win.add_account_section(
        group,
        "map.consumables_on_load",
        "Consumables On Map Load",
        lambda c=controller: _draw_consumables_on_map_load(c),
    )
