"""Dungeons offered by the Dungeon Farmer dropdown.

Every module of this package that defines a module-level ``DUNGEON`` is offered, sorted by name.
Adding a dungeon is adding its module: no shared list to edit, so dungeons never conflict.
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from .model import Dungeon

# Shared modules: they hold no dungeon and importing them twice is pointless.
_NOT_DUNGEONS = frozenset({'builds', 'model', 'registry', 'steps'})


def _discover() -> tuple[Dungeon, ...]:
    dungeons: list[Dungeon] = []
    for module_info in pkgutil.iter_modules([str(Path(__file__).resolve().parent)]):
        if module_info.ispkg or module_info.name in _NOT_DUNGEONS:
            continue
        module = importlib.import_module(f'{__package__}.{module_info.name}')
        dungeon = getattr(module, 'DUNGEON', None)
        if isinstance(dungeon, Dungeon):
            dungeons.append(dungeon)
    return tuple(sorted(dungeons, key=lambda dungeon: dungeon.name))


DUNGEONS: tuple[Dungeon, ...] = _discover()


def index_of(key: str) -> int:
    """Dropdown index of a saved dungeon key, or the first entry when it is unknown."""
    return next((index for index, dungeon in enumerate(DUNGEONS) if dungeon.key == key), 0)
