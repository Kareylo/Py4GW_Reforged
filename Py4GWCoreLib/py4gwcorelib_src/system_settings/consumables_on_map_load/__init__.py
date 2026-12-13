"""Automatic one-shot consumable use when entering explorable maps."""

from .controller import ConsumablesOnMapLoadController
from .controller import get_controller

__all__ = ["ConsumablesOnMapLoadController", "get_controller"]
