"""
Raptor farm in Riven Earth, as a BottingTree bot.

Ported from BotsHub `src/farms/Raptors.au3` (Apache-2.0, copyright 2025
caustic-kronos), by Rattiev, based on Vaettir Bot by gigi, modified by Night and
Gahais. Build: https://gwpvx.fandom.com/wiki/Build:W/N_Raptor_Farmer

The bot structure is a list of named tree steps. The timing-critical combat runs
as generators inside action nodes, because its skill order depends on waits and
live checks. HeroAI stays off so it cannot break that timing, and the hero's
skills are locked so it only acts when this script tells it to.

Warrior only: the original author notes the Dervish variant takes too much damage.
"""

from __future__ import annotations

import math
import os
import random
import time
import types
from collections.abc import Callable, Generator
from typing import Any

import PyImGui
import PySystem

from Py4GWCoreLib import GLOBAL_CACHE, Agent, AgentArray, HeroType, Party, Player, Routines
from Py4GWCoreLib.BottingTree import BottingTree
from Py4GWCoreLib.Item import Item
from Py4GWCoreLib.Map import Map
from Py4GWCoreLib.enums_src.GameData_enums import DyeColor, Range
from Py4GWCoreLib.enums_src.Title_enums import TitleID
from Py4GWCoreLib.py4gwcorelib_src.BehaviorTree import BehaviorTree
from Py4GWCoreLib.py4gwcorelib_src.Console import Console, ConsoleLog
from Py4GWCoreLib.py4gwcorelib_src.system_settings.loot_filters import LootFilters
from Py4GWCoreLib.py4gwcorelib_src.system_settings.loot_filters import dyes as dye_data
from Sources.ApoSource.ApoBottingLib import wrappers as BT
from Sources.aC_Scripts.aC_api.Verify_Blessing import Blessings

BOT_NAME = "Raptors BT"
MODULE_NAME = BOT_NAME
MODULE_ICON = "Assets/Textures/Skill_Icons/[150] - Mark of Pain.jpg"
ICON_PATH = os.path.join(
    PySystem.Console.get_projects_path(), "Assets", "Textures", "Skill_Icons", "[150] - Mark of Pain.jpg"
)

RATA_SUM_ID = 640
RIVEN_EARTH_ID = 501
WARRIOR_PROFESSION_ID = 1

# The source's skills with Curses 10, Swordsmanship 10, Tactics 11, enough for a req 9 sword.
PLAYER_TEMPLATE = "OQQTcUqWXySgmUlJvovYUbHctAA"
# The same bar with "Finish Him!" in place of Shield Bash in slot 8.
FINISH_HIM_TEMPLATE = "OQQTcUqWXySgmUlJvovYUbHMmEA"
HERO_TEMPLATE = "OQijEqmMKODbe8O2Efjrx0bWMA"
HERO_POSITION = 1

ENTER_RIVEN_EARTH_PATH = [(19700.0, 16800.0), (20084.0, 16854.0)]
RETURN_TO_RATA_SUM_PATH = [(-25800.0, -4150.0), (-26309.0, -4112.0)]
# Found in game: the source's (-20000, 3000) leads to the wrong NPC, north of the route.
ASURA_BLESSING_NPC = (-24272.0, -5719.0)
ASURA_BLESSING_DIALOG = 0x84
BLESSING_DIALOG_WAIT_MS = 500
ASURA_TITLE_MAX_POINTS = 160000
HERO_FLAG_POSITION = (-25309.0, -4212.0)
FIRST_TARGET_POSITION = (-20042.0, -10251.0)
AGGRO_PATH = [
    (-20000.0, -10300.0),
    (-19500.0, -11500.0),
    (-20500.0, -12000.0),
    (-21000.0, -12200.0),
    (-21500.0, -12000.0),
    (-22000.0, -12000.0),
]
BOSS_SEARCH_PATH = [(-22300.0, -12000.0), (-22600.0, -12000.0)]
BOSS_AGGROED_POSITION = (-22400.0, -12400.0)

MARK_OF_PAIN = 1
I_AM_UNSTOPPABLE = 2
PROTECTORS_DEFENSE = 3
WARY_STANCE = 4
HUNDRED_BLADES = 5
SOLDIERS_DEFENSE = 6
WHIRLWIND_ATTACK = 7
SHIELD_BASH = 8
FINISH_HIM = 8
FINISH_HIM_SKILL_ID = 2353
FINISH_HIM_HEALTH_LIMIT = 0.5
FINISH_HIM_RESULT_WAIT_MS = 500

HERO_VOCAL_WAS_SOGOLON = 1
HERO_INCOMING = 2
HERO_FALL_BACK = 3
HERO_ENDURING_HARMONY = 4
HERO_MAKE_HASTE = 5
HERO_STAND_YOUR_GROUND = 6
HERO_CANT_TOUCH_THIS = 7
HERO_BLADETURN_REFRAIN = 8

MOVE_TOLERANCE = Range.Nearby.value
MOVE_TIMEOUT_MS = 180_000
MOVE_BLOCKED_MS = 2_000
MOVE_PROGRESS_DISTANCE = 40.0
MOVE_SIDESTEP_DISTANCE = 480.0
MOVE_SIDESTEP_MS = 1_000
MOVE_REISSUE_MS = 500
CAST_TIMEOUT_MS = 3_000
MOP_RETRIES = 200
MOP_TIMEOUT_MS = 10_000
BALL_WAIT_POLLS = 40
ADRENALINE_POLLS = 200
SPIKE_FOE_THRESHOLD = 10
SPIKE_TIMEOUT_MS = 60_000
MAX_SURVIVORS = 4
SURVIVE_INTERVAL_S = 0.5
DROP_SCAN_INTERVAL_S = 0.5
STUCK_INTERVAL_S = 10.0
RESIGN_AFTER_REVIVE_S = 1.0
RESIGN_RETRY_S = 3.0

SkillRun = Generator[Any, Any, None]

_setup_done = False
_run_failed = False
_runs_succeeded = 0
_runs_failed = 0
_bot_was_started = False
_start_generation = 0
_awaiting_revive = False
_next_resign_at = 0.0
_run_counted = False
_looting = False
_next_survive_at = 0.0
_next_stuck_at = 0.0
_last_run_progress = 0.0
_run_started_at = 0.0
_total_run_time = 0.0
_timed_runs = 0
_gold_drops = 0
_black_dye_drops = 0
_seen_drops: set[int] = set()
_next_drop_scan_at = 0.0
botting_tree: BottingTree | None = None


def _log(message: str, message_type: int = Console.MessageType.Info) -> None:
    ConsoleLog(MODULE_NAME, message, message_type)


def _in_run() -> bool:
    return (
        not _run_failed
        and not Map.IsMapLoading()
        and int(Map.GetMapID() or 0) == RIVEN_EARTH_ID
        and Agent.IsAlive(Player.GetAgentID())
    )


def _fail_run(reason: str) -> None:
    global _run_failed
    if not _run_failed:
        _log("Run failed: %s" % reason, Console.MessageType.Warning)
    _run_failed = True


def _wait(ms: int) -> SkillRun:
    yield from Routines.Yield.wait(ms)


def _foes_around(position: tuple[float, float], radius: float) -> list[int]:
    return list(Routines.Agents.GetFilteredEnemyArray(position[0], position[1], radius))


def _foes_near_player(radius: float) -> list[int]:
    return _foes_around(Player.GetXY(), radius)


def _nearest_foe_to(position: tuple[float, float], radius: float = Range.Compass.value) -> int:
    foes = AgentArray.Sort.ByDistance(_foes_around(position, radius), position)
    return int(foes[0]) if foes else 0


def _boss_foe() -> int:
    for agent_id in _foes_near_player(Range.Compass.value):
        if Agent.HasBossGlow(agent_id):
            return int(agent_id)
    return 0


def _boss_aggroed() -> bool:
    boss = _boss_foe()
    return bool(boss and Agent.IsInCombatStance(boss))


def _raptors_balled() -> bool:
    # At most two foes may still be outside the ball.
    return len(_foes_near_player(Range.Area.value)) >= len(_foes_near_player(Range.Earshot.value)) - 2


def _skill_ready(slot: int) -> bool:
    skill = GLOBAL_CACHE.SkillBar.GetSkillData(slot)
    return skill is not None and int(skill.recharge) == 0


def _has_finish_him() -> bool:
    return int(GLOBAL_CACHE.SkillBar.GetSkillIDBySlot(FINISH_HIM)) == FINISH_HIM_SKILL_ID


def _whirlwind_ready() -> bool:
    return bool(Routines.Checks.Skills.HasEnoughAdrenalineBySlot(WHIRLWIND_ATTACK))


def _cast(slot: int, target_id: int = 0) -> SkillRun:
    """Use a skill and wait for the cast to finish, so queued actions cannot pile up."""

    GLOBAL_CACHE.SkillBar.UseSkill(slot, target_id)
    yield from _wait(100)
    deadline = time.monotonic() + CAST_TIMEOUT_MS / 1000.0
    while Agent.IsCasting(Player.GetAgentID()) and time.monotonic() < deadline:
        yield from _wait(50)


def _cast_shield_bash() -> SkillRun:
    if not _has_finish_him():
        yield from _cast(SHIELD_BASH)


def _hero_skill(slot: int, target_id: int = 0) -> None:
    GLOBAL_CACHE.SkillBar.HeroUseSkill(target_id, slot, HERO_POSITION)


def _move_to(position: tuple[float, float], give_up_when_blocked: bool = False) -> SkillRun:
    """Walk to a point past raptors that body block the player.

    On the way the player sidesteps a block, as the source does, because leaving a
    waypoint out cuts the pull short. Only the last points may give up: being blocked
    there means the ball has formed, so waiting would delay the defensive skills.
    """

    deadline = time.monotonic() + MOVE_TIMEOUT_MS / 1000.0
    anchor = Player.GetXY()
    blocked_deadline = time.monotonic() + MOVE_BLOCKED_MS / 1000.0
    while _in_run() and time.monotonic() < deadline:
        x, y = Player.GetXY()
        if ((x - position[0]) ** 2 + (y - position[1]) ** 2) ** 0.5 <= MOVE_TOLERANCE:
            return
        if ((x - anchor[0]) ** 2 + (y - anchor[1]) ** 2) ** 0.5 > MOVE_PROGRESS_DISTANCE:
            anchor = (x, y)
            blocked_deadline = time.monotonic() + MOVE_BLOCKED_MS / 1000.0
        elif time.monotonic() >= blocked_deadline:
            if give_up_when_blocked:
                _log("Blocked on the way to (%.0f, %.0f), moving on." % position, Console.MessageType.Warning)
                return
            angle = random.uniform(0.0, 2.0 * math.pi)
            Player.Move(x + MOVE_SIDESTEP_DISTANCE * math.cos(angle), y + MOVE_SIDESTEP_DISTANCE * math.sin(angle))
            yield from _wait(MOVE_SIDESTEP_MS)
            anchor = Player.GetXY()
            blocked_deadline = time.monotonic() + MOVE_BLOCKED_MS / 1000.0
            continue
        Player.Move(position[0], position[1])
        yield from _wait(MOVE_REISSUE_MS)


def _generator_step(name: str, factory: Callable[[], SkillRun]) -> BehaviorTree:
    """Run a combat generator inside an action node, then let the tree continue."""

    state: dict[str, SkillRun | None] = {"run": None}
    generation = _start_generation

    def _tick() -> BehaviorTree.NodeState:
        nonlocal generation
        run = state["run"]
        # A generator left over from a stopped bot must not resume mid-combat.
        if run is None or generation != _start_generation:
            run = factory()
            state["run"] = run
            generation = _start_generation
        try:
            next(run)
            return BehaviorTree.NodeState.RUNNING
        except StopIteration:
            state["run"] = None
            return BehaviorTree.NodeState.SUCCESS

    return BehaviorTree(BehaviorTree.ActionNode(_tick, name=name))


def _subtree(name: str, builder: Callable[[], BehaviorTree]) -> BehaviorTree:
    return BehaviorTree(BehaviorTree.SubtreeNode(subtree_fn=lambda _node: builder(), name=name))


def _skip(name: str) -> BehaviorTree:
    return BT.Succeeder(name)


# region Steps


def InitializeBot() -> BehaviorTree:
    def _reset_run() -> BehaviorTree.NodeState:
        global _run_failed, _awaiting_revive, _run_counted, _looting
        _seen_drops.clear()
        _run_failed = False
        _awaiting_revive = False
        _run_counted = False
        _looting = False
        return BehaviorTree.NodeState.SUCCESS

    return BT.Sequence(
        name="Initialize Raptors BT",
        children=[
            ensure_botting_tree().Config.Pacifist(account_isolation=True, multi_account=False, auto_loot=True),
            BehaviorTree(BehaviorTree.ActionNode(_reset_run, name="Reset Run State")),
        ],
    )


def _lock_hero_skills() -> BehaviorTree.NodeState:
    hero_agent_id = Party.Heroes.GetHeroAgentIDByPartyPosition(HERO_POSITION)
    if not hero_agent_id:
        _log("Could not find the hero to lock its skills.", Console.MessageType.Warning)
        return BehaviorTree.NodeState.FAILURE
    for slot in range(1, 9):
        Party.Heroes.SetSkillAIEnabled(hero_agent_id, slot, False)
    return BehaviorTree.NodeState.SUCCESS


def _check_profession() -> BehaviorTree.NodeState:
    if int(Agent.GetProfessionIDs(Player.GetAgentID())[0]) == WARRIOR_PROFESSION_ID:
        return BehaviorTree.NodeState.SUCCESS
    _log("This farm needs a Warrior primary.", Console.MessageType.Error)
    return BehaviorTree.NodeState.FAILURE


def _finish_setup() -> BehaviorTree.NodeState:
    global _setup_done
    _setup_done = True
    return BehaviorTree.NodeState.SUCCESS


def _set_asura_title() -> BehaviorTree.NodeState:
    Player.SetActiveTitle(int(TitleID.Asuran))
    return BehaviorTree.NodeState.SUCCESS


def _player_template() -> str:
    if GLOBAL_CACHE.SkillBar.IsSkillLearnt(FINISH_HIM_SKILL_ID):
        _log("Finish Him is learned: using it in slot 8 instead of Shield Bash.")
        return FINISH_HIM_TEMPLATE
    return PLAYER_TEMPLATE


def _setup_tree() -> BehaviorTree:
    if _setup_done:
        return _skip("Setup Already Done")

    # The trip through the portal makes later Riven Earth entries start at the portal side.
    return BT.Sequence(
        name="Setup Farm",
        children=[
            BT.Travel(target_map_id=RATA_SUM_ID, log=True),
            BehaviorTree(BehaviorTree.ActionNode(_check_profession, name="Check Profession")),
            BehaviorTree(BehaviorTree.ActionNode(_set_asura_title, name="Set Asura Title")),
            BT.SetHardMode(True),
            BT.LoadSkillbar(_player_template(), log=True),
            BT.LeaveParty(),
            BT.CreateParty(hero_ids=[int(HeroType.GeneralMorgahn.value)], log=True),
            BT.LoadHeroSkillbar(HERO_POSITION, HERO_TEMPLATE, log=True),
            BT.Wait(500),
            BehaviorTree(BehaviorTree.ActionNode(_lock_hero_skills, name="Lock Hero Skills")),
            BT.MoveAndExitMap(ENTER_RIVEN_EARTH_PATH, target_map_id=RIVEN_EARTH_ID, timeout_ms=60_000, log=True),
            BT.MoveAndExitMap(RETURN_TO_RATA_SUM_PATH, target_map_id=RATA_SUM_ID, timeout_ms=60_000, log=True),
            BehaviorTree(BehaviorTree.ActionNode(_finish_setup, name="Finish Setup")),
        ],
    )


def SetupFarm() -> BehaviorTree:
    return _subtree("Setup Farm Once", _setup_tree)


def EnterRivenEarth() -> BehaviorTree:
    return BT.Sequence(
        name="Enter Riven Earth",
        children=[
            BT.Travel(target_map_id=RATA_SUM_ID, log=True),
            BT.MoveAndExitMap(ENTER_RIVEN_EARTH_PATH, target_map_id=RIVEN_EARTH_ID, timeout_ms=60_000, log=True),
        ],
    )


def _opening_shouts() -> SkillRun:
    global _run_started_at
    _run_started_at = time.monotonic()
    # The source waits 2 s after the map load before its first hero skill.
    yield from _wait(2000)
    _hero_skill(HERO_VOCAL_WAS_SOGOLON)
    yield from _wait(1200)
    _hero_skill(HERO_INCOMING)


def _report_blessing() -> BehaviorTree.NodeState:
    me = Player.GetAgentID()
    if not any(GLOBAL_CACHE.Effects.EffectExists(me, skill_id) for skill_id in Blessings.Asuran_Bodyguard.ids):
        _log("The Asura blessing was not applied.", Console.MessageType.Warning)
    return BehaviorTree.NodeState.SUCCESS


def _blessing_tree() -> BehaviorTree:
    if not _in_run():
        return _skip("Skip Asura Blessing")

    title = Player.GetTitle(int(TitleID.Asuran))
    points = int(title.current_points) if title is not None else 0
    if points >= ASURA_TITLE_MAX_POINTS:
        return _skip("Asura Title Maxed")
    # The dialog needs a moment to open, and the blessing a moment to apply.
    return BT.Sequence(
        name="Take Asura Blessing",
        children=[
            BT.MoveAndInteract(ASURA_BLESSING_NPC, pause_on_combat=False, log=True),
            BT.Wait(BLESSING_DIALOG_WAIT_MS),
            BT.SendDialog(ASURA_BLESSING_DIALOG, log=True),
            BT.Wait(BLESSING_DIALOG_WAIT_MS),
            BehaviorTree(BehaviorTree.ActionNode(_report_blessing, name="Report Asura Blessing")),
        ],
    )


def TakeBlessing() -> BehaviorTree:
    return _subtree("Take Asura Blessing", _blessing_tree)


def _move_to_cave() -> SkillRun:
    if not _in_run():
        return

    me = Player.GetAgentID()
    Player.Move(-22015.0, -7502.0)
    yield from _wait(7000)
    _hero_skill(HERO_FALL_BACK)
    yield from _wait(500)
    yield from _cast(I_AM_UNSTOPPABLE)
    yield from _move_to((-21333.0, -8384.0))
    _hero_skill(HERO_ENDURING_HARMONY, me)
    yield from _wait(1800)
    _hero_skill(HERO_MAKE_HASTE, me)
    yield from _wait(50)
    _hero_skill(HERO_STAND_YOUR_GROUND)
    yield from _wait(50)
    _hero_skill(HERO_CANT_TOUCH_THIS)
    yield from _wait(50)
    _hero_skill(HERO_BLADETURN_REFRAIN, me)
    Player.Move(-20930.0, -9480.0)
    Party.Heroes.FlagAllHeroes(HERO_FLAG_POSITION[0], HERO_FLAG_POSITION[1])


def _aggro_raptors() -> SkillRun:
    if not _in_run():
        return

    Player.Move(-20695.0, -9900.0)
    # The nearest foe to the player could be an Angorodon, so target near the raptors instead.
    target = _nearest_foe_to(FIRST_TARGET_POSITION)
    if not target:
        _fail_run("no raptor found at the cave entrance")
        return

    yield from _cast_shield_bash()
    for _ in range(MOP_RETRIES):
        if not _in_run() or not _skill_ready(MARK_OF_PAIN):
            break
        yield from _cast(MARK_OF_PAIN, target)

    for position in AGGRO_PATH:
        yield from _move_to(position)
    for position in BOSS_SEARCH_PATH:
        if not _boss_aggroed():
            yield from _move_to(position, give_up_when_blocked=True)
    # Always here, unlike the source: in game the spike only killed the boss from this spot.
    _log("Boss aggroed before the spike: %s." % _boss_aggroed())
    yield from _move_to(BOSS_AGGROED_POSITION, give_up_when_blocked=True)


def _mark_of_pain_target() -> int:
    boss = _boss_foe()
    player_position = Player.GetXY()
    anchor = player_position
    if boss:
        boss_position = Agent.GetXY(boss)
        distance = (
            (boss_position[0] - player_position[0]) ** 2 + (boss_position[1] - player_position[1]) ** 2
        ) ** 0.5
        if distance <= Range.Spellcast.value:
            anchor = boss_position

    foes = AgentArray.Sort.ByDistance(_foes_near_player(Range.Compass.value), anchor)
    for agent_id in foes:
        if not Agent.IsHexed(agent_id):
            return int(agent_id)
    return 0


def _send_stuck_if_needed() -> None:
    """Only for rubberbanding: /stuck moves the player, and spamming it can flag the account."""

    global _next_stuck_at

    now = time.monotonic()
    if (
        now < _next_stuck_at
        or Agent.IsMoving(Player.GetAgentID())
        or _foes_near_player(Range.Nearby.value)
    ):
        return
    _next_stuck_at = now + STUCK_INTERVAL_S
    _log("Sending /stuck.", Console.MessageType.Warning)
    Player.SendChatCommand("stuck")


def _wait_for_ball() -> SkillRun:
    for poll in range(BALL_WAIT_POLLS):
        if not _in_run() or (_skill_ready(MARK_OF_PAIN) and _raptors_balled()):
            return
        if poll > 10:
            _send_stuck_if_needed()
        yield from _wait(250)


def _kill_raptors() -> SkillRun:
    if not _in_run():
        return

    if _skill_ready(I_AM_UNSTOPPABLE):
        yield from _cast(I_AM_UNSTOPPABLE)
    yield from _cast(PROTECTORS_DEFENSE)
    yield from _cast(HUNDRED_BLADES)
    yield from _cast(WARY_STANCE)

    target = _mark_of_pain_target()
    yield from _wait_for_ball()

    deadline = time.monotonic() + MOP_TIMEOUT_MS / 1000.0
    for _ in range(MOP_RETRIES):
        if not target or not _in_run() or not _skill_ready(MARK_OF_PAIN) or time.monotonic() >= deadline:
            break
        yield from _cast(MARK_OF_PAIN, target)

    if _skill_ready(I_AM_UNSTOPPABLE):
        yield from _cast(I_AM_UNSTOPPABLE)
    yield from _cast(SOLDIERS_DEFENSE)

    for _ in range(ADRENALINE_POLLS):
        if not _in_run() or _whirlwind_ready():
            break
        yield from _wait(50)

    _log("Spiking %d raptors." % len(_foes_near_player(Range.Earshot.value)))
    yield from _cast_shield_bash()

    deadline = time.monotonic() + SPIKE_TIMEOUT_MS / 1000.0
    while _in_run() and time.monotonic() < deadline:
        foes_left = len(_foes_near_player(Range.Earshot.value))
        if foes_left <= SPIKE_FOE_THRESHOLD:
            _log("Spike finished, %d foes left nearby." % foes_left)
            return
        if _whirlwind_ready():
            yield from _cast(WHIRLWIND_ATTACK, _nearest_foe_to(Player.GetXY()))
        yield from _wait(250)
    _log("Spike ended early, %d foes left nearby." % len(_foes_near_player(Range.Earshot.value)))


def _finish_boss() -> SkillRun:
    if not _in_run() or not _has_finish_him():
        return

    boss = _boss_foe()
    if not boss:
        _log("No boss left for Finish Him.")
        return
    health = Agent.GetHealth(boss)
    # Above the limit the shout has no effect, and out of earshot it cannot reach.
    if health >= FINISH_HIM_HEALTH_LIMIT or boss not in _foes_near_player(Range.Earshot.value):
        _log("Finish Him skipped, boss at %.0f%%." % (health * 100))
        return
    if not _skill_ready(FINISH_HIM):
        _log("Finish Him is still recharging.", Console.MessageType.Warning)
        return

    yield from _cast(FINISH_HIM, boss)
    # Give the shout time to land before reading the boss's health.
    yield from _wait(FINISH_HIM_RESULT_WAIT_MS)
    _log("Finish Him cast, boss went from %.0f%% to %.0f%%." % (health * 100, Agent.GetHealth(boss) * 100))


def _next_survival_skill() -> int:
    energy_points = float(Agent.GetEnergy(Player.GetAgentID()) or 0.0) * float(
        Agent.GetMaxEnergy(Player.GetAgentID()) or 0.0
    )
    if energy_points > 5:
        slots = (I_AM_UNSTOPPABLE, SOLDIERS_DEFENSE)
        if not _has_finish_him():
            slots = (I_AM_UNSTOPPABLE, SHIELD_BASH, SOLDIERS_DEFENSE)
        for slot in slots:
            if _skill_ready(slot):
                return slot
    if energy_points > 10 and _skill_ready(WARY_STANCE):
        return WARY_STANCE
    return 0


def _survive_while_looting() -> None:
    """Runs every frame, because the library loot step cannot call back between pickups."""

    global _next_survive_at

    now = time.monotonic()
    if not _looting or now < _next_survive_at or not _in_run():
        return
    _next_survive_at = now + SURVIVE_INTERVAL_S
    slot = _next_survival_skill()
    if slot:
        GLOBAL_CACHE.SkillBar.UseSkill(slot, 0)


def _track_drops() -> None:
    """Counts every drop seen on the ground, whether or not it ends up picked up."""

    global _gold_drops, _black_dye_drops, _next_drop_scan_at

    now = time.monotonic()
    if now < _next_drop_scan_at or int(Map.GetMapID() or 0) != RIVEN_EARTH_ID:
        return
    _next_drop_scan_at = now + DROP_SCAN_INTERVAL_S

    for agent_id in AgentArray.GetItemArray():
        if agent_id in _seen_drops:
            continue
        item_agent = Agent.GetItemAgentByID(agent_id)
        if item_agent is None:
            continue
        _seen_drops.add(agent_id)
        item_id = item_agent.item_id
        if Item.Rarity.IsGold(item_id):
            _gold_drops += 1
        elif dye_data.is_dye(item_id) and dye_data.color_of(item_id) == int(DyeColor.Black):
            _black_dye_drops += 1


def _drops_in_range() -> int:
    return len(LootFilters().GetLootArray(Range.Earshot.value))


def _begin_looting() -> BehaviorTree.NodeState:
    global _looting
    _looting = True
    _log("Looting, %d drops in range." % _drops_in_range())
    return BehaviorTree.NodeState.SUCCESS


def _end_looting() -> BehaviorTree.NodeState:
    global _looting
    _looting = False
    _log("Looting done, %d drops left." % _drops_in_range())
    return BehaviorTree.NodeState.SUCCESS


def _loot_tree() -> BehaviorTree:
    if not _in_run():
        return _skip("Skip Loot")
    # Drops need a moment to appear, and an empty list would resign straight away.
    return BT.Sequence(
        name="Loot Drops",
        children=[
            BT.Wait(1000),
            BehaviorTree(BehaviorTree.ActionNode(_begin_looting, name="Begin Looting")),
            BT.LootItems(distance=Range.Earshot.value, timeout_ms=20_000),
            BehaviorTree(BehaviorTree.ActionNode(_end_looting, name="End Looting")),
        ],
    )


def LootRaptors() -> BehaviorTree:
    return _subtree("Loot Raptors", _loot_tree)


def _check_result() -> BehaviorTree.NodeState:
    global _runs_succeeded, _runs_failed, _run_counted, _total_run_time, _timed_runs

    # The library's wipe recovery can restart this step, so count each run only once.
    if _run_counted:
        return BehaviorTree.NodeState.SUCCESS
    _run_counted = True
    _total_run_time += time.monotonic() - _run_started_at
    _timed_runs += 1

    if not _run_failed and not Agent.IsAlive(Player.GetAgentID()):
        _fail_run("character died")
    survivors = len(_foes_near_player(Range.Spellcast.value))
    if not _run_failed and survivors > MAX_SURVIVORS:
        _fail_run("%d raptors survived" % survivors)

    if _run_failed:
        _runs_failed += 1
    else:
        _runs_succeeded += 1
    _log("Runs: %d succeeded, %d failed." % (_runs_succeeded, _runs_failed))
    return BehaviorTree.NodeState.SUCCESS


def _send_resign() -> BehaviorTree.NodeState:
    Player.SendChatCommand("resign")
    return BehaviorTree.NodeState.SUCCESS


def _resign_tree() -> BehaviorTree:
    # A death has already resigned, so the run may end back in the outpost.
    if int(Map.GetMapID() or 0) == RATA_SUM_ID:
        return _skip("Already In Rata Sum")

    # Sent directly: the boss is still alive, so this must not wait on the message queue.
    return BT.Sequence(
        name="Resign After Loot",
        children=[
            BehaviorTree(BehaviorTree.ActionNode(_send_resign, name="Send Resign")),
            BT.WaitForMapLoad(map_id=RATA_SUM_ID, timeout_ms=60_000),
        ],
    )


def FinishRun() -> BehaviorTree:
    return BT.Sequence(
        name="Finish Raptor Run",
        children=[
            BehaviorTree(BehaviorTree.ActionNode(_check_result, name="Check Farm Result")),
            _subtree("Resign To Rata Sum", _resign_tree),
        ],
    )


def get_execution_steps() -> list[tuple[str, Callable[[], BehaviorTree]]]:
    return [
        ("Initialize Bot", InitializeBot),
        ("Setup Farm", SetupFarm),
        ("Enter Riven Earth", EnterRivenEarth),
        ("Opening Shouts", lambda: _generator_step("Opening Shouts", _opening_shouts)),
        ("Take Asura Blessing", TakeBlessing),
        ("Move To Cave", lambda: _generator_step("Move To Cave", _move_to_cave)),
        ("Aggro Raptors", lambda: _generator_step("Aggro Raptors", _aggro_raptors)),
        ("Kill Raptors", lambda: _generator_step("Kill Raptors", _kill_raptors)),
        ("Finish Boss", lambda: _generator_step("Finish Boss", _finish_boss)),
        ("Loot Raptors", LootRaptors),
        ("Finish Run", FinishRun),
    ]


# endregion


def _configure_tree_upkeep(tree: BottingTree) -> BottingTree:
    # SetMainRoutine always adds the wipe recovery service, and it provides the return
    # to the outpost after a resign, so this bot relies on it.
    return tree.Config.ConfigureUpkeep(
        looting_enabled=True,
        auto_inventory_handler_enabled=True,
        heroai_state_logging=False,
    )


def ensure_botting_tree() -> BottingTree:
    global botting_tree

    if botting_tree is None:
        botting_tree = BottingTree.Create(
            MODULE_NAME,
            main_routine=get_execution_steps(),
            routine_name="RaptorFarm",
            repeat=True,
            multi_account=False,
            isolation_enabled=True,
            configure_fn=_configure_tree_upkeep,
        )
        botting_tree.UI.override_draw_help(_draw_help_tab)
        setattr(botting_tree.UI, "_draw_main_child", types.MethodType(_draw_main_tab, botting_tree.UI))
    return botting_tree


def _draw_run_stats() -> None:
    average = _total_run_time / _timed_runs if _timed_runs else 0.0
    PyImGui.text(
        "Runs : %d. Success : %d, Failed : %d" % (_runs_succeeded + _runs_failed, _runs_succeeded, _runs_failed)
    )
    PyImGui.text("Average Run time : %.1f s" % average)
    PyImGui.text("Gold drop : %d" % _gold_drops)
    PyImGui.text("Black dye drop : %d" % _black_dye_drops)


def _run_progress(tree: BottingTree, step_name: str) -> float:
    """Share of the run's steps reached, keeping the last value while a sub-step is named."""

    global _last_run_progress

    if not tree.IsStarted():
        _last_run_progress = 0.0
        return _last_run_progress
    step_names = tree.GetNamedPlannerStepNames()
    if step_name in step_names:
        _last_run_progress = (step_names.index(step_name) + 1) / len(step_names)
    return _last_run_progress


def _draw_main_tab(
    ui: Any,
    main_child_dimensions: tuple[int, int] = (350, 300),
    icon_path: str = "",
    iconwidth: int = 96,
) -> None:
    """Bound over the library's main tab body, to show only what this bot needs."""

    tree = ui.parent
    step_name = str(ui._current_step_name())
    if PyImGui.begin_table("raptors_header_table", 2, PyImGui.TableFlags.RowBg | PyImGui.TableFlags.BordersOuterH):
        PyImGui.table_setup_column("Icon", PyImGui.TableColumnFlags.WidthFixed, iconwidth)
        PyImGui.table_setup_column("Status", PyImGui.TableColumnFlags.WidthFixed, main_child_dimensions[0] - iconwidth)
        PyImGui.table_next_row()
        PyImGui.table_set_column_index(0)
        ui._draw_texture(icon_path, (float(iconwidth), float(iconwidth)))
        PyImGui.table_set_column_index(1)
        PyImGui.text(BOT_NAME)
        PyImGui.text("Current: %s" % step_name)
        PyImGui.end_table()

    progress = _run_progress(tree, step_name)
    PyImGui.progress_bar(progress, -1, 0, "%d%%" % round(progress * 100))

    if tree.IsStarted():
        if PyImGui.button("Stop##RaptorsStop"):
            tree.Stop()
        PyImGui.same_line(0, -1)
        if PyImGui.button(("Resume" if tree.IsPaused() else "Pause") + "##RaptorsPause"):
            tree.Pause(not tree.IsPaused())
    elif PyImGui.button("Start##RaptorsStart"):
        tree.RestartFromNamedPlannerStep(tree.GetNamedPlannerStepNames()[0], auto_start=True)

    PyImGui.separator()
    _draw_run_stats()


def _help_section(title: str, lines: tuple[str, ...]) -> None:
    PyImGui.separator()
    PyImGui.text(title)
    PyImGui.separator()
    for line in lines:
        PyImGui.text_wrapped(line)


def _draw_help_tab() -> None:
    _help_section(
        "Character",
        (
            "Warrior primary, Necromancer secondary, with Rata Sum and Riven Earth unlocked.",
            "All 8 skills learned: Mark of Pain, I Am Unstoppable!, Protector's Defense, Wary Stance, "
            "Hundred Blades, Soldier's Defense, Whirlwind Attack, Shield Bash.",
            "The bot loads the skills and attributes on Start: Curses 10, Swordsmanship 10, Tactics 11.",
            "If the character has learned \"Finish Him!\", the bot loads it in slot 8 instead of Shield Bash "
            "and casts it on the boss if he survives the spike below 50% health.",
        ),
    )
    _help_section(
        "Equipment",
        (
            "Mandatory: a customized sword of Shelter, with a requirement of 10 or lower.",
            "A Tactics shield with Through Thick and Thin (+10 armor against Piercing damage).",
            "Knight insignias on all armor pieces.",
            "A superior Vigor rune and a superior Absorption rune.",
        ),
    )
    _help_section(
        "Hero",
        (
            "General Morgahn. The bot adds him, loads his skills and locks them.",
            "Attributes: 16 in Command, 10 in Restoration, the rest in Leadership.",
        ),
    )
    _help_section(
        "Running the farm",
        (
            "Press Start anywhere: the bot travels to Rata Sum, sets Hard Mode and the Asura title, "
            "then goes through the portal once to set the respawn point.",
            "The Py4GW Loot settings decide what is picked up, so enable them first.",
            "The boss sometimes survives and can kill you while looting. The bot then resigns and "
            "starts the next run by itself.",
        ),
    )


def _reset_on_start(tree: BottingTree) -> None:
    """Each Start redoes setup: travelling to the outpost loses the portal-side respawn."""

    global _bot_was_started, _setup_done, _start_generation

    started = tree.IsStarted()
    if started and not _bot_was_started:
        _setup_done = False
        _start_generation += 1
    _bot_was_started = started


def _resign_on_death() -> None:
    """Runs every frame, so a death is seen even while a step is busy.

    A /resign sent while dead does not end the run here: the game still revives the
    player at a shrine, so the resign that counts is the one sent after the revive.
    """

    global _awaiting_revive, _next_resign_at

    if int(Map.GetMapID() or 0) != RIVEN_EARTH_ID:
        _awaiting_revive = False
        return

    # IsDead, not "not IsAlive": IsAlive is also False while the agent is still loading.
    now = time.monotonic()
    if Agent.IsDead(Player.GetAgentID()):
        _fail_run("character died")
        _awaiting_revive = True
        _next_resign_at = now + RESIGN_AFTER_REVIVE_S
    elif _awaiting_revive and now >= _next_resign_at:
        # Repeated until the map changes: a command sent during the revive can be lost.
        _next_resign_at = now + RESIGN_RETRY_S
        Player.SendChatCommand("resign")


def main() -> None:
    tree = ensure_botting_tree()
    _reset_on_start(tree)
    if Map.IsMapLoading():
        return

    if tree.IsStarted():
        _resign_on_death()
        _survive_while_looting()
        _track_drops()

    tree.tick()
    tree.UI.draw_window(
        icon_path=ICON_PATH,
        iconwidth=96,
        main_child_dimensions=(500, 420),
    )


if __name__ == "__main__":
    main()
