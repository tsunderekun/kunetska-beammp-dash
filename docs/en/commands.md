**English** | [Русский](../commands.md)

# In-game commands

Commands are typed into the BeamMP chat.

Modules, presets, the event calendar, time of day, the reset limit, the race format and ring laps, free repair after a breakdown and the auto-DNF delay are configured in the dashboard, not in chat. The dashboard writes commands to `Resources/Server/KunetskaEvents/runtime/cmd.txt` (falling back to `/tmp/kunetska_events_cmd.txt` only if the runtime directory is unavailable), and the server reads the file every 500 ms; this includes `SET_RACE_FORMAT|...`, `SET_RING_LAPS|N`, `SET_FREE_MECH_REPAIR|1/0` and `SET_AUTO_DNF_DELAY|0|5|10|15|off`. There are no chat commands for these settings.

Ready-check readiness is confirmed with buttons in the HUD (`ke_ready`). There is no separate chat command for it either.

## Races and derby

| Command | What it does |
|---|---|
| `/setfinish` | Legacy: sets the finish at the current position. Works while waiting and after the finish |
| `/randomfinish`, `/rf` | Legacy: picks a random finish on the map manually |
| `/roll` | Spins the car roulette without starting a race |
| `/roulette`, `/race` | Starts a race with the roulette car; without a saved finish it picks a random finish and start itself |
| `/derby` | Legacy: starts a derby (in the dashboard derby is a race format) |
| `/randomderby` | Legacy: picks a random finish and starts a derby |
| `/auto` | Auto mode: the server picks a race or a derby |
| `/stoprace` | Stops the current race or event |
| `/dnf`, `/surrender`, `/leave` | Gives up in the current race or duel |

## Admin commands

The check applies to `/stoprace`, `/randomfinish`, `/rf`, `/auto`, `/derby`, `/addradar*` and `/delradar*`. `/race` and `/setfinish` remain available to everyone.

Manage BeamMP IDs in the dashboard under System → Access → Game permissions. When the list is nonempty, these commands are available to listed IDs and the `ADM`, `ADMIN`, and `OWNER` roles. While it is empty, other players have a 5-second cooldown per command. If the server provides `MP.IsPlayerAdmin`, its answer takes precedence.

## Leaderboard and statistics

| Command | What it does |
|---|---|
| `/top`, `/records`, `/lb` | Sends the leaderboard to the sender |
| `/top all` | Sends the leaderboard to all players |
| `/stats` | Shows session statistics |
| `/rhelp` | Shows help for event commands |

## Radars

| Command | What it does |
|---|---|
| `/addradar Name` | Places a speed camera at the current position |
| `/delradar ID` | Deletes a radar by number |
| `/radars` | Shows the radar list and records |

## Duels

| Command | What it does |
|---|---|
| `/duel Nick` | Challenges a player to a 1×1 duel, the invite lives 30 seconds |
| `/accept` | Accepts a duel |
| `/decline` | Declines a duel |

The main way to start a duel is the "Duel" button in the HUD: pick a player, send an invite with a timer and Accept/Decline buttons. The commands above share the same invite. The server builds a shared grid on a short flat straight, teleports both players, gives them the same car and runs a 3-2-1-GO countdown; the race goes to the finish without checkpoints.

## Server console

These commands are sent to the BeamMP console, not to chat:

| Command | What it does |
|---|---|
| `ke-roll` | Car roulette |
| `ke-start` | Starts an event |
| `ke-stop` | Stops an event |

## See also

- [Races, derby and spheres](events.md)
- [Web dashboard](dashboard.md)
- [Client mod and HUD](client-mod.md)
