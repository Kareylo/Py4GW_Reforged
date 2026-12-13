"""Dungeons offered by the Dungeon Farmer dropdown. Add a module, then list its DUNGEON here."""

from __future__ import annotations

from . import arachnis_haunt
from . import bloodstone_caves
from . import bogroot_growths
from . import catacombs_of_kathandrax
from . import cathedral_of_flames
from . import darkrime_delves
from . import frostmaws_burrows
from . import heart_of_the_shiverpeaks
from . import oolas_lab
from . import sepulchre_of_dragrimmar
from . import shards_of_orr
from . import vloxen_excavations
from .model import Dungeon

DUNGEONS: tuple[Dungeon, ...] = (
    sepulchre_of_dragrimmar.DUNGEON,
    cathedral_of_flames.DUNGEON,
    bogroot_growths.DUNGEON,
    bloodstone_caves.DUNGEON,
    frostmaws_burrows.DUNGEON,
    darkrime_delves.DUNGEON,
    heart_of_the_shiverpeaks.DUNGEON,
    vloxen_excavations.DUNGEON,
    arachnis_haunt.DUNGEON,
    oolas_lab.DUNGEON,
    shards_of_orr.DUNGEON,
    catacombs_of_kathandrax.DUNGEON,
)


def index_of(key: str) -> int:
    """Dropdown index of a saved dungeon key, or the first entry when it is unknown."""
    return next((index for index, dungeon in enumerate(DUNGEONS) if dungeon.key == key), 0)
