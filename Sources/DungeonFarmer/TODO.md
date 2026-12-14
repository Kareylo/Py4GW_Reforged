# Dungeon bots: missing dungeons

Each dungeon is its own widget in `Widgets/Automation/Bots/Missions/Dungeons/`
(`<Name> BT.py`, a few lines handing its `DUNGEON` to `Sources/DungeonFarmer/bot.py`).
Adding one: a module here with a `DUNGEON`, plus that widget file.

Checked 2026-12-12 across this repo (all local and remote branches), `autoIt/`
and map ids in `Py4GWCoreLib/enums_src/Map_enums.py`. In order, easiest first.

Done (7): Sepulchre, Cathedral, Bloodstone, Darkrime, Heart, Vloxen, Arachni.

## To migrate

- [ ] **Catacombs of Kathandrax** (outpost 648 -> 647 -> 651 -> levels 570, 571, 676; boss Ilsundur) - written 2026-12-13 in `catacombs_of_kathandrax.py`, never run live
  - `Sources/ZaishenBounty/CatacombsOfKathandrax.py`: route only (paths,
    blessings, 3 gadgets), ends at the boss. Quest, chest and reward to add.
- [ ] **Slavers' Exile** (maps 577, 620-623; five wings, one boss each)
  - `Widgets/Automation/Bots/Farmers/Weapons/Voltaic Spear BT.py`: Justiciar
    Thommis wing with its chest, multibox.
  - `Bots/marks_coding_corner/VoltaicSpearTeamFarm.py`: older Thommis team farm.
  - `autoIt/BotsHub/src/missions/Voltaic.au3`: AutoIt Thommis farm.
  - `Sources/ZaishenBounty/SlaversExileSelvetarm.py`: route to Selvetarm.
  - Other wings (Forgewight, Duncan the Black, Rand Stormweaver): no source.

## No source: route must be recorded in game

- [ ] **Rragar's Menagerie** (maps 573-575, boss Rragar Maneater)
- [ ] **Ooze Pit** (map 576, boss Prismatic Ooze)
- [ ] **Raven's Point** (maps 617-619, boss Plague of Destruction)

## Out of scope (already farmed elsewhere)

Removed from Dungeon Farmer on 2026-12-14 because a standalone BT bot already
runs them in `Widgets/Automation/Bots/Missions/Dungeons/` (PRs 282, 284, 289
and 290 closed):

- Bogroot Growths: `Bogroot Growths BT.py` (and the older `Frog Scepter bot.py`).
- Frostmaw's Burrows: `Frostmaws BT.py`.
- Oola's Lab: `OolasLab BT.py`.
- Shards of Orr: `Shards Of Orr BT.py` (and the older `SoO.py`).

- Secret Lair of the Snowmen (map 701): `Widgets/Automation/Bots/Farmers/Titles/Deldrimor title farm by Wick Divinus.py`.
- Fronis Irontoe's Lair (map 704): `Widgets/Automation/Bots/Levelers/KillroyStoneskin/Kilroy Stonekins Punch-Out Extravaganza.py`.

## Side note

`Map_enums.py` misspells two names: 576 "Ooza Pit", 581-583 "Shards of Oor".
