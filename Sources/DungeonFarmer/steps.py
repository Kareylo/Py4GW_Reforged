"""Reusable planner steps for dungeon runs.

Recovery contract, imposed by BottingTree: after a shrine revive, a wipe, or a
failure, the *current named step* is restarted. Two rules follow for dungeons:

- cut named steps at resurrection shrines, so a restarted step is walkable from
  the shrine the party wakes up at;
- wrap each step with `on_map`, which skips a step already passed and sends the
  run back to town when the party was kicked out of the dungeon.
"""

from __future__ import annotations

from collections.abc import Sequence

import PySystem

from Py4GWCoreLib import GLOBAL_CACHE
from Py4GWCoreLib.Agent import Agent
from Py4GWCoreLib.AgentArray import AgentArray
from Py4GWCoreLib.enums_src.Multiboxing_enums import SharedCommandType
from Py4GWCoreLib.Map import Map
from Py4GWCoreLib.Party import Party
from Py4GWCoreLib.Player import Player
from Py4GWCoreLib.py4gwcorelib_src.BehaviorTree import BehaviorTree
from Py4GWCoreLib.py4gwcorelib_src.Utils import Utils
from Sources.ApoSource.ApoBottingLib import wrappers as BT

from .model import CONTEXT
from .model import Dungeon
from .model import Point
from .model import Step

MODULE_NAME = 'Dungeon Farmer'
TOWN_STEP = 'Prepare In Town'
FATAL_MESSAGE_KEY = 'dungeon_farmer_fatal_message'

DELDRIMOR_BLESSING_DIALOG = 0x84
# Dwarven Raider, every rank, and its Veteran version.
DWARVEN_RAIDER_EFFECTS = (2445, 2446, 2447, 2448, 2549, 2565, 2566, 2567, 2568)
CLEAR_RADIUS = 1100.0
NPC_SEARCH_RADIUS = 1320.0
PLATE_RADIUS = 40.0
PLATE_SEARCH_RADIUS = 150.0
PLATE_ORDER_INTERVAL_MS = 750
# Close enough to click; the interact walks the last steps.
BEACON_APPROACH = 300.0
BEACON_TALK_RANGE = 200.0
BATTLE_OVER_AFTER_MS = 1500

_State = BehaviorTree.NodeState


# region Run control


def log(message: str, warning: bool = False) -> None:
    message_type = PySystem.Console.MessageType.Warning if warning else PySystem.Console.MessageType.Info
    PySystem.Console.Log(MODULE_NAME, message, message_type)


def restart_run(reason: str) -> BehaviorTree:
    """Send the planner back to the town step.

    Stays RUNNING on purpose: a FAILURE would make the planner overwrite the
    request with a restart of the current step.
    """

    def _request(node: BehaviorTree.Node) -> BehaviorTree.NodeState:
        if node.blackboard.get('restart_step_name_request') != TOWN_STEP:
            log(f'{reason} Restarting the run from town.', warning=True)
            node.blackboard['restart_step_name_request'] = TOWN_STEP
        return _State.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name='RestartRun', action_fn=_request))


def stop_bot(reason: str) -> BehaviorTree:
    """Ask the widget to stop the bot; the widget owns the BottingTree instance."""

    def _request(node: BehaviorTree.Node) -> BehaviorTree.NodeState:
        node.blackboard[FATAL_MESSAGE_KEY] = reason
        return _State.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name='StopBot', action_fn=_request))


def best_effort(name: str, child: BehaviorTree, warning: str) -> BehaviorTree:
    """Run an optional child; log instead of failing the whole step."""

    def _warn() -> BehaviorTree.NodeState:
        log(warning, warning=True)
        return _State.SUCCESS

    return BT.Selector(
        name=name,
        children=[child, BehaviorTree(BehaviorTree.ActionNode(name=f'{name}Skipped', action_fn=_warn))],
    )


def flag_heroes_at(point: Point) -> BehaviorTree:
    """Ask for the heroes at `point`; `hero_flag_service` places and lifts the actual flag."""

    def _request() -> BehaviorTree.NodeState:
        CONTEXT.hero_flag = point
        return _State.SUCCESS

    return BehaviorTree(BehaviorTree.ActionNode(name='FlagHeroes', action_fn=_request))


def unflag_heroes() -> BehaviorTree:
    def _request() -> BehaviorTree.NodeState:
        CONTEXT.hero_flag = None
        return _State.SUCCESS

    return BT.Sequence(
        name='Unflag Heroes',
        children=[
            BehaviorTree(BehaviorTree.ActionNode(name='ForgetHeroFlag', action_fn=_request)),
            BT.UnflagAllHeroes(),
        ],
    )


def hero_flag_service() -> BehaviorTree:
    """Keep the heroes where the running step wants them, except during a battle.

    A flagged hero holds its ground while the player fights out of reach, so the
    flag is lifted when a battle starts and put back once it has stayed quiet.
    """
    applied: Point | None = None
    last_fight_ms: int | None = None

    def _tick(node: BehaviorTree.Node) -> BehaviorTree.NodeState:
        nonlocal applied, last_fight_ms
        if not Map.IsMapReady() or not Map.IsExplorable():
            applied = None
            last_fight_ms = None
            return _State.RUNNING
        now = int(Utils.GetBaseTimestamp())
        # COMBAT_ACTIVE drops when the player dies, but the battle is not over for the heroes.
        if node.blackboard.get('COMBAT_ACTIVE', False) or Agent.IsDead(Player.GetAgentID()):
            last_fight_ms = now
        fighting = last_fight_ms is not None and now - last_fight_ms < BATTLE_OVER_AFTER_MS
        wanted = None if fighting else CONTEXT.hero_flag
        if wanted == applied:
            return _State.RUNNING
        if wanted is None:
            Party.Heroes.UnflagAllHeroes()
        else:
            Party.Heroes.FlagAllHeroes(wanted[0], wanted[1])
        applied = wanted
        return _State.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name='HeroFlagService', action_fn=_tick))


def on_map(dungeon: Dungeon, map_id: int, name: str, children: Sequence[BehaviorTree]) -> BehaviorTree:
    """Run `children` on `map_id`; skip them on a later map, restart the run on an earlier one."""

    def _map_ready() -> BehaviorTree.NodeState:
        ready = Map.IsMapReady() and Party.IsPartyLoaded() and int(Map.GetMapID() or 0) > 0
        return _State.SUCCESS if ready else _State.RUNNING

    def _resolve(_node: BehaviorTree.Node) -> BehaviorTree:
        current_map = int(Map.GetMapID() or 0)
        if current_map == map_id:
            return BT.Sequence(name=name, children=[unflag_heroes(), *children])
        route = dungeon.route_map_ids
        if current_map in route and route.index(current_map) > route.index(map_id):
            return BT.Succeeder(f'{name} already passed')
        return restart_run(f"Step '{name}' expected map {map_id} but the party is on map {current_map}.")

    return BT.Sequence(
        name=f'{name} (guarded)',
        children=[
            BehaviorTree(BehaviorTree.WaitUntilNode(name='WaitMapReady', condition_fn=_map_ready)),
            BT.Subtree(name=f'{name} (resolve map)', subtree_fn=_resolve),
        ],
    )


# endregion


# region Town


def _begin_run() -> BehaviorTree:
    def _begin() -> BehaviorTree.NodeState:
        CONTEXT.stats.begin()
        return _State.SUCCESS

    return BehaviorTree(BehaviorTree.ActionNode(name='BeginRun', action_fn=_begin))


def _check_free_slots() -> BehaviorTree:
    def _build(_node: BehaviorTree.Node) -> BehaviorTree:
        free_slots = int(GLOBAL_CACHE.Inventory.GetFreeSlotCount() or 0)
        minimum = CONTEXT.options.min_free_slots
        if free_slots < minimum:
            return stop_bot(f'Only {free_slots} free inventory slots (minimum {minimum}). Empty your bags.')
        return BT.Succeeder('EnoughFreeSlots')

    return BT.Subtree(name='Check Free Slots', subtree_fn=_build)


def _apply_difficulty() -> BehaviorTree:
    def _build(_node: BehaviorTree.Node) -> BehaviorTree:
        hard_mode = CONTEXT.options.hard_mode
        if hard_mode and not Party.IsHardModeUnlocked():
            log('Hard Mode is not unlocked on this character; running in Normal Mode.', warning=True)
            hard_mode = False
        return BT.SetHardMode(hard_mode)

    return BT.Subtree(name='Apply Difficulty', subtree_fn=_build)


def _missing_heroes(dungeon: Dungeon) -> list[int]:
    return [hero.hero_id for hero in dungeon.heroes if not Party.GetHeroIndex(hero.hero_id)]


def _form_team(dungeon: Dungeon) -> BehaviorTree:
    def _team_complete() -> BehaviorTree.NodeState:
        return _State.RUNNING if _missing_heroes(dungeon) else _State.SUCCESS

    def _build(_node: BehaviorTree.Node) -> BehaviorTree:
        expected = {hero.hero_id for hero in dungeon.heroes}
        present = {int(hero.hero_id) for hero in Party.GetHeroes() or []}
        if present == expected:
            return BT.Succeeder('TeamAlreadyFormed')
        return BT.Sequence(
            name='Form Team',
            children=[
                BT.CreateParty(hero_ids=[hero.hero_id for hero in dungeon.heroes]),
                best_effort(
                    'WaitForTeam',
                    BehaviorTree(
                        BehaviorTree.WaitUntilNode(
                            name='WaitForTeam',
                            condition_fn=_team_complete,
                            throttle_interval_ms=250,
                            timeout_ms=8000,
                        )
                    ),
                    'Some heroes did not join (not unlocked?); continuing with a smaller team.',
                ),
            ],
        )

    return BT.Subtree(name='Form Team', subtree_fn=_build)


def _load_builds(dungeon: Dungeon) -> BehaviorTree:
    def _set_behaviors() -> BehaviorTree.NodeState:
        behaviors = {hero.hero_id: hero.behavior for hero in dungeon.heroes}
        for member in Party.GetHeroes() or []:
            behavior = behaviors.get(int(member.hero_id))
            if behavior is not None and member.agent_id:
                Party.Heroes.SetHeroBehavior(member.agent_id, behavior)
        return _State.SUCCESS

    def _build(_node: BehaviorTree.Node) -> BehaviorTree:
        children: list[BehaviorTree] = []
        profession = Agent.GetProfessionNames(Player.GetAgentID())[0]
        template = dungeon.player_templates.get(profession, '')
        if template:
            children.append(BT.LoadSkillbar(template))
        else:
            log(f"No player build for profession '{profession}'; keeping the current skillbar.", warning=True)
        for hero in dungeon.heroes:
            # Positions come from the live party: a hero that failed to join shifts the rest.
            position = int(Party.GetHeroIndex(hero.hero_id))
            if position:
                children.append(BT.LoadHeroSkillbar(position, hero.template))
        children.append(
            BehaviorTree(
                BehaviorTree.ActionNode(name='SetHeroBehaviors', action_fn=_set_behaviors, aftercast_ms=250),
            )
        )
        return BT.Sequence(name='Load Builds', children=children)

    return BT.Subtree(name='Load Builds', subtree_fn=_build)


def _setup_team(dungeon: Dungeon) -> BehaviorTree:
    def _build(_node: BehaviorTree.Node) -> BehaviorTree:
        if not CONTEXT.options.manage_team:
            return BT.Succeeder('KeepCurrentTeam')
        return BT.Sequence(name='Setup Team', children=[_form_team(dungeon), _load_builds(dungeon)])

    return BT.Subtree(name='Setup Team', subtree_fn=_build)


def _drop_finished_quest(dungeon: Dungeon) -> BehaviorTree:
    """A completed quest no longer opens the dungeon, so it has to be taken again."""
    return BT.Selector(
        name='Drop Finished Quest',
        children=[
            BT.Sequence(
                name='Abandon Finished Quest',
                children=[
                    BT.IsQuestState(dungeon.quest_id, 'complete'),
                    BT.AbandonQuest(dungeon.quest_id),
                    BT.Wait(1000),
                ],
            ),
            BT.Succeeder('NoFinishedQuest'),
        ],
    )


def _prepare_in_town(dungeon: Dungeon) -> BehaviorTree:
    return BT.Sequence(
        name=TOWN_STEP,
        children=[
            BT.Travel(target_map_id=dungeon.town_map_id),
            unflag_heroes(),
            _check_free_slots(),
            _setup_team(dungeon),
            _apply_difficulty(),
            _drop_finished_quest(dungeon),
            # Last, so retrying this step never counts as a failed run.
            _begin_run(),
        ],
    )


def build_run_steps(dungeon: Dungeon) -> list[Step]:
    """Complete named-step list of one run: the shared town step, then the dungeon's own steps."""
    return [(TOWN_STEP, lambda: _prepare_in_town(dungeon)), *dungeon.build_steps(dungeon)]


# endregion


# region Dungeon building blocks


def near(point: Point, radius: float) -> bool:
    return Utils.Distance(Player.GetXY(), point) <= radius


def fight_along(
    points: Sequence[Point], name: str, flag_heroes: bool = False, avoid_obstacles: bool = False
) -> BehaviorTree:
    """Walk `points` in order, clearing enemies around each one.

    Obstacle avoidance is off by default: it treats plates, open gates and
    shrines as walls and circles them until the move times out.

    With `flag_heroes`, the heroes are sent ahead to each point in turn. They stay
    flagged at the last one until `unflag_heroes`.
    """

    def _walk(stops: Sequence[Point]) -> BehaviorTree:
        return BT.VanquishNode(list(stops), name=name, clear_area_radius=CLEAR_RADIUS, avoid_obstacles=avoid_obstacles)

    if not flag_heroes:
        return _walk(points)
    return BT.Sequence(
        name=f'{name} (flagged)',
        children=[child for point in points for child in (flag_heroes_at(point), _walk([point]))],
    )


def visit_beacon(shrine: Point, escort_model_id: int = 0) -> BehaviorTree:
    """Talk to the Beacon of Droknar at `shrine`.

    The first visit takes the Dwarven Raider blessing. Later visits collect its
    bonus, which any beacon of the level gives once 25 kills have been counted.
    `escort_model_id` is the quest NPC following the party, never to be mistaken
    for the beacon.
    """

    def _is_beacon(agent_id: int) -> bool:
        return int(Agent.GetModelID(agent_id) or 0) != escort_model_id

    def _target_beacon() -> BehaviorTree.NodeState:
        npcs = AgentArray.Filter.ByDistance(AgentArray.GetNPCMinipetArray(), shrine, NPC_SEARCH_RADIUS)
        beacon = next((npc for npc in AgentArray.Sort.ByDistance(npcs, shrine) if _is_beacon(npc)), 0)
        if not beacon:
            return _State.FAILURE
        Player.ChangeTarget(beacon)
        return _State.SUCCESS

    def _arrived() -> BehaviorTree.NodeState:
        beacon = Player.GetTargetID()
        close = bool(beacon) and near(Agent.GetXY(beacon), BEACON_TALK_RANGE)
        return _State.SUCCESS if close and not Agent.IsMoving(Player.GetAgentID()) else _State.RUNNING

    def _blessed() -> BehaviorTree.NodeState:
        player_id = Player.GetAgentID()
        active = any(GLOBAL_CACHE.Effects.HasEffect(player_id, effect) for effect in DWARVEN_RAIDER_EFFECTS)
        return _State.SUCCESS if active else _State.RUNNING

    def _attempt(index: int) -> BehaviorTree:
        return BT.Sequence(
            name=f'Visit Beacon (attempt {index})',
            children=[
                BT.Move(shrine, tolerance=BEACON_APPROACH, avoid_obstacles=False),
                BehaviorTree(BehaviorTree.ActionNode(name='TargetBeacon', action_fn=_target_beacon, aftercast_ms=250)),
                BT.InteractTarget(),
                BT.Wait(500),
                BehaviorTree(BehaviorTree.WaitUntilNode(name='ReachBeacon', condition_fn=_arrived, timeout_ms=5000)),
                # The blessing check below passes at once on later visits, so the bonus needs its own time.
                BT.Wait(1000),
                BT.SendDialog(DELDRIMOR_BLESSING_DIALOG),
                BT.Wait(1000),
                BehaviorTree(BehaviorTree.WaitUntilNode(name='WaitBlessing', condition_fn=_blessed, timeout_ms=3000)),
            ],
        )

    return best_effort(
        'Visit Beacon',
        BT.Selector(name='Beacon Attempts', children=[_attempt(index) for index in range(1, 4)]),
        'No blessing from the beacon; continuing without it.',
    )


def accept_quest(dungeon: Dungeon, npc: Point, dialog_id: int) -> BehaviorTree:
    """Make sure the dungeon quest is active, stopping the bot after three refusals."""

    def _attempt(index: int) -> BehaviorTree:
        return BT.Sequence(
            name=f'Accept Quest (attempt {index})',
            children=[
                BT.MoveAndDialog(npc, dialog_id, target_distance=NPC_SEARCH_RADIUS),
                BT.WaitForQuestState(dungeon.quest_id, 'active', timeout_ms=5000),
            ],
        )

    return BT.Selector(
        name='Accept Quest',
        children=[
            BT.IsQuestState(dungeon.quest_id, 'active'),
            *[_attempt(index) for index in range(1, 4)],
            stop_bot(f'The quest of {dungeon.name} could not be accepted. Is it available on this character?'),
        ],
    )


def use_summoning_stone() -> BehaviorTree:
    """Fire-and-forget request to the Messaging widget; having no stone must not block the run."""

    def _dispatch() -> BehaviorTree.NodeState:
        email = str(Player.GetAccountEmail() or '').strip()
        if CONTEXT.options.use_summoning_stones and email:
            GLOBAL_CACHE.ShMem.SendMessage(
                email, email, SharedCommandType.UseSummoningStone, (0.0, 0.0, 0.0, 0.0), ('', '', '', '')
            )
        return _State.SUCCESS

    return BehaviorTree(BehaviorTree.ActionNode(name='UseSummoningStone', action_fn=_dispatch))


def cast_hero_skills(hero_id: int, skill_ids: Sequence[int], interval_ms: int) -> BehaviorTree:
    """Have one hero cast skills ahead of a trap, skipping any that is not on its bar."""

    def _cast(skill_id: int) -> BehaviorTree.NodeState:
        position = int(Party.GetHeroIndex(hero_id))
        if position:
            skillbar = GLOBAL_CACHE.SkillBar.GetHeroSkillbar(position)
            for slot, skill in enumerate(skillbar or [], start=1):
                if int(skill.id.id) == skill_id:
                    GLOBAL_CACHE.SkillBar.HeroUseSkill(Player.GetAgentID(), slot, position)
                    break
        return _State.SUCCESS

    return BehaviorTree(
        BehaviorTree.SequenceNode(
            name='CastHeroSkills',
            children=[
                BehaviorTree.ActionNode(
                    name=f'HeroCast({skill_id})',
                    action_fn=lambda skill_id=skill_id: _cast(skill_id),
                    aftercast_ms=interval_ms,
                )
                for skill_id in skill_ids
            ],
        )
    )


def stand_on_plate(plate: Point, hold_ms: int, timeout_ms: int = 60_000) -> BehaviorTree:
    """Press a Proof plate the way a player does: click it, then make sure the party leader stands on it."""
    last_order_ms = 0
    orders = 0

    def _plate_gadget() -> int:
        gadgets = AgentArray.Filter.ByDistance(AgentArray.GetGadgetArray(), plate, PLATE_SEARCH_RADIUS)
        return next(iter(AgentArray.Sort.ByDistance(gadgets, plate)), 0)

    def _press() -> BehaviorTree.NodeState:
        nonlocal last_order_ms, orders
        moving = Agent.IsMoving(Player.GetAgentID())
        if orders and not moving and near(plate, PLATE_RADIUS):
            orders = 0
            return _State.SUCCESS
        now = int(Utils.GetBaseTimestamp())
        if orders and (moving or now - last_order_ms < PLATE_ORDER_INTERVAL_MS):
            return _State.RUNNING
        # Click first. If the click stops short, a plain move covers the last steps.
        gadget = _plate_gadget()
        if gadget and orders % 2 == 0:
            Player.Interact(gadget, False)
        else:
            Player.Move(plate[0], plate[1])
        last_order_ms = now
        orders += 1
        return _State.RUNNING

    return BT.Selector(
        name='Stand On Plate',
        children=[
            BT.Sequence(
                name='Reach Plate',
                children=[
                    BehaviorTree(
                        BehaviorTree.WaitUntilNode(
                            name='PressPlate',
                            condition_fn=_press,
                            throttle_interval_ms=150,
                            timeout_ms=timeout_ms,
                        )
                    ),
                    BT.Wait(hold_ms),
                ],
            ),
            restart_run(f'The plate at {plate} could not be reached.'),
        ],
    )


def gadget_nearby(gadget_id: int, radius: float) -> BehaviorTree:
    def _exists() -> bool:
        return any(
            int(Agent.GetGadgetID(agent_id) or 0) == gadget_id and near(Agent.GetXY(agent_id), radius)
            for agent_id in AgentArray.GetGadgetArray()
        )

    return BehaviorTree(BehaviorTree.ConditionNode(name=f'GadgetNearby({gadget_id})', condition_fn=_exists))


def fight_until_gadget(points: Sequence[Point], gadget_id: int, radius: float, timeout_ms: int) -> BehaviorTree:
    """Circle `points` until the end chest appears, the one reliable sign that the boss is dead."""
    return BT.Selector(
        name='Fight Until Chest',
        children=[
            BehaviorTree(
                BehaviorTree.RepeaterUntilSuccessNode(
                    BT.Sequence(
                        name='Boss Loop',
                        children=[
                            fight_along(points, 'Boss Arena'),
                            BT.Wait(500),
                            gadget_nearby(gadget_id, radius),
                        ],
                    ).root,
                    timeout_ms=timeout_ms,
                    name='RepeatUntilChest',
                )
            ),
            restart_run('The end chest never appeared.'),
        ],
    )


def record_result(dungeon: Dungeon) -> BehaviorTree:
    """Count the run as successful when the quest is complete, before its reward is taken."""

    def _succeed() -> BehaviorTree.NodeState:
        CONTEXT.stats.succeed()
        log(f'{dungeon.name} completed.')
        return _State.SUCCESS

    return best_effort(
        'Record Result',
        BT.Sequence(
            name='Record Success',
            children=[
                BT.IsQuestState(dungeon.quest_id, 'complete'),
                BehaviorTree(BehaviorTree.ActionNode(name='RecordSuccess', action_fn=_succeed)),
            ],
        ),
        'The dungeon quest is not complete at the end chest.',
    )


def collect_rewards(dungeon: Dungeon, npc_model_id: int, dialog_id: int, chest_gadget_id: int) -> BehaviorTree:
    return BT.Sequence(
        name='Collect Rewards',
        children=[
            BT.Wait(3000),
            record_result(dungeon),
            best_effort(
                'Quest Reward',
                BT.Sequence(
                    name='Take Quest Reward',
                    children=[
                        BT.IsQuestState(dungeon.quest_id, 'complete'),
                        BT.MoveAndDialogByModelID(npc_model_id, dialog_id),
                        BT.Wait(1000),
                    ],
                ),
                'Quest reward skipped.',
            ),
            best_effort(
                'End Chest',
                BT.MoveAndInteractWithGadget(gadget_id=chest_gadget_id, search_distance=4000.0, timeout_ms=60_000),
                'The end chest could not be opened.',
            ),
            BT.Wait(3000),
            BT.LootItems(distance=2000.0, timeout_ms=30_000),
        ],
    )


# endregion
