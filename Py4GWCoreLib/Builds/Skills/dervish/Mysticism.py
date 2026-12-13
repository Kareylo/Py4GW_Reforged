from __future__ import annotations

from typing import TYPE_CHECKING

from Py4GWCoreLib import Player, Routines
from Py4GWCoreLib.BuildMgr import BuildCoroutine
from Py4GWCoreLib.Skill import Skill

if TYPE_CHECKING:
    from Py4GWCoreLib.BuildMgr import BuildMgr


class Mysticism:
    def __init__(self, build: BuildMgr) -> None:
        self.build: BuildMgr = build

    def _cast_self_effect(self, skill_id: int, aftercast_delay: int = 250) -> BuildCoroutine:
        if not self.build.IsSkillEquipped(skill_id):
            return False
        if Routines.Checks.Agents.HasEffect(Player.GetAgentID(), skill_id):
            return False

        return (yield from self.build.CastSkillID(
            skill_id=skill_id,
            log=False,
            aftercast_delay=aftercast_delay,
        ))

    #region P
    def Pious_Fury(self, aftercast_delay: int = 250) -> BuildCoroutine:
        """Stance: removes 1 Dervish enchantment; the caller decides whether one is up to lose."""
        return (yield from self._cast_self_effect(Skill.GetID("Pious_Fury"), aftercast_delay))

    def Pious_Haste(self, aftercast_delay: int = 250) -> BuildCoroutine:
        """Stance: removes 1 Dervish enchantment and replaces any other stance (Pious Fury included)."""
        return (yield from self._cast_self_effect(Skill.GetID("Pious_Haste"), aftercast_delay))

    def Pious_Renewal(self, aftercast_delay: int = 250) -> BuildCoroutine:
        """Flash enchantment that recharges itself when it ends: the cheap one for teardowns to remove."""
        return (yield from self._cast_self_effect(Skill.GetID("Pious_Renewal"), aftercast_delay))
    #endregion
