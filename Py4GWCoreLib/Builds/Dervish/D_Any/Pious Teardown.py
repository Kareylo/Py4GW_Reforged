import time

from Py4GWCoreLib import GLOBAL_CACHE
from Py4GWCoreLib import BuildMgr
from Py4GWCoreLib import Profession
from Py4GWCoreLib import Range
from Py4GWCoreLib import Routines
from Py4GWCoreLib import Utils
from Py4GWCoreLib.Agent import Agent
from Py4GWCoreLib.BuildMgr import BuildCoroutine
from Py4GWCoreLib.Builds.Any.HeroAI import HeroAI_Build
from Py4GWCoreLib.Builds.Skills import SkillsTemplate
from Py4GWCoreLib.Builds.Skills.dervish.EarthPrayers import mirage_cloak_foe_nearby
from Py4GWCoreLib.Player import Player
from Py4GWCoreLib.Skill import Skill

Pious_Renewal_ID = Skill.GetID("Pious_Renewal")
Pious_Fury_ID = Skill.GetID("Pious_Fury")
Pious_Assault_ID = Skill.GetID("Pious_Assault")
Irresistible_Sweep_ID = Skill.GetID("Irresistible_Sweep")
Twin_Moon_Sweep_ID = Skill.GetID("Twin_Moon_Sweep")
Wearying_Strike_ID = Skill.GetID("Wearying_Strike")
Rending_Sweep_ID = Skill.GetID("Rending_Sweep")
Mirage_Cloak_ID = Skill.GetID("Mirage_Cloak")
Aura_of_Holy_Might_Kurzick_ID = Skill.GetID("Aura_of_Holy_Might_kurzick")
Aura_of_Holy_Might_Luxon_ID = Skill.GetID("Aura_of_Holy_Might_luxon")
Eremites_Attack_ID = Skill.GetID("Eremites_Attack")
Pious_Haste_ID = Skill.GetID("Pious_Haste")
Drunken_Master_ID = Skill.GetID("Drunken_Master")
Masochism_ID = Skill.GetID("Masochism")
Asuran_Scan_ID = Skill.GetID("Asuran_Scan")
Deaths_Charge_ID = Skill.GetID("Deaths_Charge")
Necrotic_Traversal_ID = Skill.GetID("Necrotic_Traversal")
I_Am_Unstoppable_ID = Skill.GetID("I_Am_Unstoppable")
Save_Yourselves_Kurzick_ID = Skill.GetID("Save_Yourselves_kurzick")
Save_Yourselves_Luxon_ID = Skill.GetID("Save_Yourselves_luxon")
For_Great_Justice_ID = Skill.GetID("For_Great_Justice")

# Skills that remove one of the Dervish's own enchantments.
TEARDOWN_IDS = (
    Pious_Fury_ID,
    Pious_Assault_ID,
    Irresistible_Sweep_ID,
    Twin_Moon_Sweep_ID,
    Wearying_Strike_ID,
    Rending_Sweep_ID,
    Eremites_Attack_ID,
)
# The build page's optional skills; Pious Haste also removes an enchantment but is a gap closer here.
OPTIONAL_IDS = (
    Pious_Haste_ID,
    Drunken_Master_ID,
    Masochism_ID,
    Asuran_Scan_ID,
    Deaths_Charge_ID,
    Necrotic_Traversal_ID,
    I_Am_Unstoppable_ID,
    Save_Yourselves_Kurzick_ID,
    Save_Yourselves_Luxon_ID,
    For_Great_Justice_ID,
)
TWIN_MOON_SWEEP_HEAL_BELOW = 0.6
# How long Pious Renewal may hold every other skill after an upkeep enchantment.
RENEWAL_OWED_TIMEOUT_S = 3.0
# Pious Renewal this close to its end no longer waits for a teardown before a missing Mirage Cloak.
RENEWAL_NEAR_END_MS = 2000
# Wait after Pious Renewal and each teardown (the shared helpers default to 250 ms).
FAST_AFTERCAST_MS = 100


class Pious_Teardown(BuildMgr):
    """PvE Dervish/Any: Pious Renewal before every teardown, Aura of Holy Might and Mirage Cloak kept up.

    Each teardown removes Pious Renewal, so Aura of Holy Might hits adjacent foes and Pious Renewal
    recharges itself with energy. Aura of Holy Might and Mirage Cloak are cast only in aggro with a foe
    nearby. Mirage Cloak comes first: recast as soon as it drops while Pious Renewal is down or about to
    end; a fresh Pious Renewal is spent on a teardown first. Mirage Cloak delays the next enchantment, so
    after either upkeep cast, a new Pious Renewal is owed: nothing else is cast until it is up (or the
    owed window runs out, or it cannot be cast). Pious Renewal is then always the newest enchantment when a teardown fires. Skills listed here are
    blocked for the HeroAI fallback: an ungated teardown would strip Aura of Holy Might instead.

    Optionals: Masochism, Drunken Master and the shouts run after the upkeep; Death's Charge,
    Necrotic Traversal and Pious Haste close the gap when no foe is adjacent; Asuran Scan goes on the
    target only once Aura of Holy Might and Mirage Cloak are up; Eremite's Attack is one more teardown.
    """

    def __init__(self, match_only: bool = False):
        super().__init__(
            name="Pious Teardown",
            required_primary=Profession.Dervish,
            template_code="",
            required_skills=[
                Pious_Renewal_ID,
            ],
            optional_skills=[
                *TEARDOWN_IDS,
                Mirage_Cloak_ID,
                Aura_of_Holy_Might_Kurzick_ID,
                Aura_of_Holy_Might_Luxon_ID,
                *OPTIONAL_IDS,
            ],
        )
        if match_only:
            return

        self.SetFallback("HeroAI", HeroAI_Build(standalone_fallback=True))
        self.SetSkillCastingFn(self._run_local_skill_logic)
        self.skills: SkillsTemplate = SkillsTemplate(self)
        self._renewal_owed_until: float = 0.0
        self._owed_renewal_cast: bool = False

    def _melee_target(self) -> int:
        """The enemy target, only when it stands adjacent to the player."""
        target_found, _ = self._resolve_target("EnemyInjured")
        target_agent_id = self.current_target_id if target_found else 0
        if not target_agent_id or Agent.IsDead(target_agent_id):
            return 0
        if Utils.Distance(Player.GetXY(), Agent.GetXY(target_agent_id)) > Range.Adjacent.value:
            return 0
        return target_agent_id

    def ScoreMatch(
        self,
        current_primary: Profession | None = None,
        current_secondary: Profession | None = None,
        current_skills: list[int] | None = None,
    ) -> int:
        # Pious Renewal alone is not this build: without a teardown it is never cast.
        if current_skills is None:
            current_skills = self._get_current_skills()
        if not any(skill_id in current_skills for skill_id in TEARDOWN_IDS):
            return -1
        return super().ScoreMatch(current_primary, current_secondary, current_skills)

    def _owe_renewal(self, extra_wait_ms: int = 0) -> None:
        self._renewal_owed_until = time.monotonic() + RENEWAL_OWED_TIMEOUT_S + extra_wait_ms / 1000.0
        self._owed_renewal_cast = False

    def _run_local_skill_logic(self) -> BuildCoroutine:
        if not Routines.Checks.Skills.CanCast():
            return False

        dervish = self.skills.Dervish
        player_agent_id = Player.GetAgentID()
        renewal_up = Routines.Checks.Agents.HasEffect(player_agent_id, Pious_Renewal_ID)

        # After an upkeep enchantment, Pious Renewal comes next and nothing else does: Mirage Cloak
        # delays the next enchantment, so the cast is retried until the effect shows.
        # An old Pious Renewal still up when Mirage Cloak went out does not count: wait for it to end.
        if self._renewal_owed_until:
            if (self._owed_renewal_cast and renewal_up) or time.monotonic() > self._renewal_owed_until:
                self._renewal_owed_until = 0.0
            elif (
                renewal_up
                or self._owed_renewal_cast
                or self._is_local_cast_pending()
                or self.CanCastSkillID(Pious_Renewal_ID)
            ):
                if (yield from dervish.Mysticism.Pious_Renewal(aftercast_delay=FAST_AFTERCAST_MS)):
                    self._owed_renewal_cast = True
                return True
            else:
                # Pious Renewal cannot be cast (energy, recharge): stop holding back the fallback.
                # The upkeep aftercast still pending is not that: CanCastSkillID refuses during it.
                self._renewal_owed_until = 0.0

        if mirage_cloak_foe_nearby(self):
            renewal_left_ms = (
                int(GLOBAL_CACHE.Effects.GetEffectTimeRemaining(player_agent_id, Pious_Renewal_ID) or 0)
                if renewal_up
                else 0
            )
            # Mirage Cloak first, unless a fresh Pious Renewal is waiting for its teardown.
            if renewal_left_ms <= RENEWAL_NEAR_END_MS and (yield from dervish.EarthPrayers.Mirage_Cloak()):
                self._owe_renewal(renewal_left_ms)
                return True
            # Aura of Holy Might only while Pious Renewal is down: the next teardown must remove
            # Pious Renewal, not the enchantment cast after it.
            if not renewal_up and (yield from self.skills.Any.PvE.Aura_of_Holy_Might()):
                self._owe_renewal()
                return True

        # Optional upkeep: none of these is a Dervish enchantment, so Pious Renewal stays the newest one.
        if (yield from self.skills.Necromancer.SoulReaping.Masochism()):
            return True
        if (yield from self.skills.Any.PvE.Drunken_Master()):
            return True
        if (yield from self.skills.Any.NoAttribute.I_Am_Unstoppable()):
            return True
        if (yield from self.skills.Any.NoAttribute.Save_Yourselves_kurzick()):
            return True
        if (yield from self.skills.Any.NoAttribute.Save_Yourselves_luxon()):
            return True
        if (yield from self.skills.Warrior.NoAttribute.For_Great_Justice()):
            return True

        if not self.IsInAggro():
            return False
        target_agent_id = self._melee_target()
        if not target_agent_id:
            return (yield from self._close_the_gap(renewal_up))

        # Asuran Scan only once the upkeep enchantments are up (or not on the bar).
        if self._upkeep_up(player_agent_id) and (
            yield from self.skills.Any.PvE.Asuran_Scan(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)
        ):
            return True

        # Pious Fury would end Drunken Master (the build's variant for it).
        drunken_master_up = Routines.Checks.Agents.HasEffect(player_agent_id, Drunken_Master_ID)
        if not renewal_up:
            if not any(
                self.IsSkillEquipped(skill_id) and self.CanCastSkillID(skill_id)
                for skill_id in TEARDOWN_IDS
                if not (drunken_master_up and skill_id == Pious_Fury_ID)
            ):
                return False
            return (yield from dervish.Mysticism.Pious_Renewal(aftercast_delay=FAST_AFTERCAST_MS))

        if not drunken_master_up and (
            yield from dervish.Mysticism.Pious_Fury(aftercast_delay=FAST_AFTERCAST_MS)
        ):
            return True
        if Agent.GetHealth(player_agent_id) < TWIN_MOON_SWEEP_HEAL_BELOW and (
            yield from dervish.ScytheMastery.Twin_Moon_Sweep(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)
        ):
            return True
        if (yield from dervish.ScytheMastery.Irresistible_Sweep(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        if (yield from dervish.ScytheMastery.Pious_Assault(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        if (yield from dervish.ScytheMastery.Eremites_Attack(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        if (yield from dervish.ScytheMastery.Wearying_Strike(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        if (yield from dervish.ScytheMastery.Rending_Sweep(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        if (yield from dervish.ScytheMastery.Twin_Moon_Sweep(target_agent_id, aftercast_delay=FAST_AFTERCAST_MS)):
            return True
        return False

    def _upkeep_up(self, player_agent_id: int) -> bool:
        """Aura of Holy Might and Mirage Cloak are each up, or not on the bar."""
        aura_ids = [
            skill_id
            for skill_id in (Aura_of_Holy_Might_Kurzick_ID, Aura_of_Holy_Might_Luxon_ID)
            if self.IsSkillEquipped(skill_id)
        ]
        if aura_ids and not any(Routines.Checks.Agents.HasEffect(player_agent_id, skill_id) for skill_id in aura_ids):
            return False
        if self.IsSkillEquipped(Mirage_Cloak_ID) and not Routines.Checks.Agents.HasEffect(
            player_agent_id, Mirage_Cloak_ID
        ):
            return False
        return True

    def _close_the_gap(self, renewal_up: bool) -> BuildCoroutine:
        """In aggro with no adjacent foe: Death's Charge, Necrotic Traversal, then Pious Haste."""
        if (yield from self.skills.Assassin.ShadowArts.Deaths_Charge()):
            return True
        if (yield from self.skills.Necromancer.DeathMagic.Necrotic_Traversal()):
            return True
        # Pious Haste must spend Pious Renewal, and would end Pious Fury or Drunken Master.
        player_agent_id = Player.GetAgentID()
        if not renewal_up or any(
            Routines.Checks.Agents.HasEffect(player_agent_id, stance_id)
            for stance_id in (Pious_Fury_ID, Drunken_Master_ID)
        ):
            return False
        return (yield from self.skills.Dervish.Mysticism.Pious_Haste(aftercast_delay=FAST_AFTERCAST_MS))
