# ApexForge v15 — MUD client for MajorMUD / ParaMUD (BirdEnuf BBS)

*ApexForge v1.15 is created by Ken Myrick.*

ApexForge is a Tk desktop MUD client with a MegaMUD-style automation engine built in: run scripts and loops from anywhere on the map, fight with threat ordering, heal, buff, loot, bank, open doors, follow and protect a party, learn the map as you play, and keep per-character stats.
It is plain Python (standard library only, nothing to `pip install`). Windows is the main platform; Linux works too.

> Status honesty: everything here has been tested against simulated rooms and your own session logs. **It has not all been verified live on the real BBS.** Items not yet confirmed live are listed in section 14, and `/trace on` (section 9) is how to capture what the game really says so they can be fixed.

---------------------------------------------------------------------

## 1. What is in this package (and what is not)

| Item | Included | Notes |
|---|---|---|
| The client (`ApexForge.py`) and every module (`apex_*.py`) | Yes | 47 Python files, all you need to run |
| Launchers: `ApexForgeAuto.py` (automation on, **tabs: one window, a tab per character**), `ApexForgeSingle.py` (one session, no tabs) | Yes | `run.bat` / `run.sh` call `ApexForgeAuto.py` |
| `Default/monsters.txt` | Yes | Monster table used for HP / antimagic / colour decisions |
| `maps_ref/*.json` (72 ASCII reference maps) | Yes | A position hint only (see 7) |
| **MegaMUD map data** (`Rooms.md` and the `.mp` path files) | **No — you supply it** | Copy your stock data into `Default\stock\` (see 3). Without it the client runs fine as a plain MUD client, but `/goto`, `/run`, the Where-to page and the map have nothing to route over |
| ParaMUD database | **No** | Not available yet. When you have the files, put them in `Default\paramud\` (see 7) |
| Your settings, logins, characters, learned map | Created on first run | Stored next to `ApexForge.py` (see 12) |

So: this zip is everything the **program** needs to install fresh. The only thing it cannot contain is your MegaMUD data, which is yours to copy in.

## 2. Requirements

* Python **3.10 or newer** with Tk. You are using `py -3.15`; the code was tested on 3.12 and is plain standard-library Python.
* Windows 10/11 (primary) or Linux. On Debian/Ubuntu install Tk with `sudo apt install python3-tk`. The Windows installer from python.org includes it.
* No third-party packages. (A Qt interface is planned, see 15; it is not part of v15.)
* Sounds: on Windows they use `winsound` (nothing to install). On Linux they use `paplay`/`aplay` if present, else the terminal bell.

## 3. Fresh install (Windows)

1. Unzip `ApexForge_v15_full.zip` into a folder of its own, e.g. `D:\ApexForge\experimental`.
2. Copy your MegaMUD data into the `Default` folder:
   ```
   Default\
     monsters.txt            (already there)
     stock\                  <- your stock Rooms.md + all .mp files
     winterhawk\  mudrev\    <- optional extra packs, if you have them
     paramud\                <- ParaMUD pack, when you get it
   ```
   Any sub-folder name works; the names `stock`, `winterhawk`, `mudrev`, `paramud` are recognised as profiles (see 7).
3. Start it:
   ```
   py -3.15 ApexForgeAuto.py
   ```
   or double-click `run.bat`. (Always use `ApexForgeAuto.py`: it has automation and the tabs for several characters. `ApexForgeSingle.py` is the one-session window; plain `ApexForge.py` is the bare client without automation. `apex_tabs.py` can also be started directly and does the same as `ApexForgeAuto.py`.)
4. `File > Connect` (Ctrl+N), or open the **Servers** page from the Settings menu, add `bbs.birdenuf.com`, port `2003`, and save your login (see 6).

### Linux
```
sudo apt install python3-tk        # once
cd ApexForge_v15_full
./run.sh                           # or: python3 ApexForgeAuto.py
```

### Upgrading an existing install in place
Unzip somewhere else (e.g. Downloads), open PowerShell in that folder and run
```
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Target "D:\ApexForge\experimental"
```
It backs up every file it replaces into `backup_before_v15_<time>\` and copies only `apex_*.py` and the launchers. It never touches your settings, logins, players, maps or `Default\` data. (Do not run it from inside the target folder.)

## 4. The screen

* **Game window** in the middle; a **panel** with tabs for things you look at while playing: *Where to?*, *Monitor*, *Script*, *Party*, *Map*, *Chat*, *Why?*, *Quests*, *Stats*, *Who*, *Players*, *Tools*, *Log*.
* **Settings menu** (menu bar) holds every settings page, grouped: **Fighting** (Combat, Healing, Buffs, Safety) · **Travel and loot** (Loot, Items, Outfit, Needs, Roam) · **Automation** (Triggers, Code, Edit, Sounds, Pad) · **Connection** (Servers, Comms). Settings pages are deliberately not tabs.
* **Session tabs** (above the game): `+` or Ctrl+T new tab (its own connection, screen and automation), Ctrl+W close, Ctrl+Tab / Alt+1..9 switch, double-click to rename. Amber = new text, red = an alert fired. Each extra tab keeps its own folder `sessions\<name>\`.
* **Split scrollback:** wheel up / PageUp splits the window: top = history you scroll, bottom = the live game. Enter, End or Esc closes it.
* Font: `Ctrl +` / `Ctrl -`. Copy/paste: Ctrl+C / Ctrl+V.


## 4b. Characters: one profile per character (menu bar > Characters)

Every character has its own folder `characters\<Name>\` holding **its** settings, stats, triggers, variables, scripts, sounds, players, quests and room/script history. Open as many characters as you like at once, each in its own tab, each logged in and running independently.

**Shared on purpose:** the server list with the logins (`apex_servers.json`) and the **learned maps** (`apex_learned*.json`). The learned map is one file **per server**, so characters on the same server share what any of them has walked, and characters on different servers never mix maps. If two tabs learn at the same time the client merges the other tab's rooms in before it writes, so neither erases the other.

| Menu item | What it does |
|---|---|
| **New character...** | Asks for the character name, BBS user-id, password, server and (optionally) an existing character to copy settings from. Makes a login slot, the profile folder and a tab, then runs the login. |
| **Build profile** (also a button at the bottom of the panel) | In the game: reads `st`, `spells`, `i` and `exp`, then fills in only what is still blank: heal and buff spell codes from your real spell list, party heal/buff, the character's class/race/level, and what it can do (picklocks, hide, sneak). Never overwrites a choice you made. |
| **Run profile** (button) | Turns on attack / heal / buff / loot / walk, walks to the start of the script the profile last ran (from wherever the character is), and runs it. The profile remembers the last script you started. |
| **Save this tab's settings as a character...** | Copies the current tab's settings, stats, players and quests into a new character folder (use it once to keep your existing Mofo setup as a profile). |
| **<each character> > Open (log in)** | Opens (or switches to) that character's tab and logs in with its slot. |
| **<each character> > Open and run its script** | Same, then once in the game builds the profile if it was never built, and runs it. |
| Show folder / Remove from list | Remove only forgets the entry; the folder and files stay on disk. |

Typical first-time use: **Characters > New character** -> wait for the login -> **Build profile** -> pick a script on *Where to?* and press Start once (or use **Best spots**, below) -> from then on **Open and run its script**.

## 4c. Best spots: where to script at each level (menu bar > Characters > Best spots..., or `/best [level]`)

The stock map data does not say which monsters live where, so this does not guess from room names. It ranks scripts by what was **actually witnessed**:
* **Script runs (strongest evidence).** While a script is hunting, the client records for that script and the character's level: kills, exp and hunting seconds (the walk to the start is not counted). Rate = exp per hunting hour, counted only within +-2 levels of the level you ask about.
* **Room history (weaker).** Per room: visits, seconds, kills, exp (at each level) and which monsters were seen. Used for the *peak rooms* list and, at half weight, for scripts that were never timed.
* **Script file header (hint only).** Many `.mp` files carry a range such as `Black Caves Level 2-8`. Scripts with no kills on record but a range that covers the level are listed under *Worth trying*.
* **Pooling.** Characters on the same server can pool their records, so a level-12 cleric's runs help the level-12 paladin (tick *Pool characters on this server*).
Every row shows its evidence (`run at level`, `run, other level`, `at level`, `any level`, `hint only`) so you can see how much to trust it. The dialog has a level box and a **Go there and run the selected** button. It starts empty on a new install and fills in as you play; it is not a pre-made list.

## 5. Quick start: a character that hunts by itself

1. Connect and log in.
2. Open **Where to?**. Pick where you want to be (a room, a region, a bank, a shop). The client finds the way from wherever you are standing.
3. Choose a **loop** or location there (the map shows the loop's path). Press **Start**.
4. The character walks to the start of the loop, runs it, fights what it should, heals/rests, buffs, loots, banks when full, and carries on.
5. Watch the **Monitor** page: state, room, HP, what it is doing and *why* (the **Why?** page keeps the reasoning for every decision).
6. **Stop** at any time with the Stop button on the Monitor or Script page.

Typing in the game window always works and always wins: when you type, automation steps aside for a moment.

## 6. Servers and logins

Settings > Connection > **Servers** keeps a list of servers (name, host, port) and a login macro per character. `/recordlogin` records the login sequence you type once, so reconnects can replay it. The BirdEnuf template (User-ID, paging prompts, menu `1`, then `E`) accepts both menu wordings (`Make your selection...` and `Selection (C,W,A,1,2,...)`), and standing answers such as `(N)onstop` only fire while the game is still waiting at that prompt, so a late answer can never land in the main menu. Slots saved with the older template are upgraded automatically when the file loads. Passwords are saved in a local file next to the program; a proper encrypted store is on the to-do list (section 15), so keep that folder private.
Each server has its own learned map and its own players table (a name on one server is never mixed with another).

## 7. Maps, scripts, "go anywhere"

**Where the map comes from.** The client loads `Rooms.md` and every `.mp` in `Default\` and its sub-folders into one merged network. Packs number the same room differently, so rooms are matched by title and exits. Rooms you walk yourself are added to a per-server **learned map** and fill holes in the packs.
Profiles (Tools page): `all` (everything found), `stock`, `stock+winterhawk`, `stock+mudrev`, `paramud` (that folder alone).

**Room identity.** A room id is a hash of the title plus the exit bits, so look-alike rooms (`Western Road` ×3) are told apart by their exits.

**Start from anywhere.** Starting a script no longer needs you to be in its first room: the client works out where you are (from the room title and exits), routes to the script's start, then runs it. If it cannot tell where you are it says so and what it thinks the candidates are (`/where`).

**Walk-back.** Before each script step the client checks the room against what the `.mp` file expects. If you were pushed, fled, or a door stayed shut, it routes back over the merged map and continues. After a few failed tries it tells you and carries on.

**ASCII reference maps** (`maps_ref`, 72 maps) are used only as a position hint to help locate you; they are low-fidelity (about 17% of rooms could be matched) and are not used for routing.

**Typed commands (work from any room the map can reach):**

| Command | What it does |
|---|---|
| `/goto <room, waypoint, bank or shop>` (also `/go`) | Walk there, e.g. `/goto temple`, `/goto bank` |
| `/goto <place> then <script>` | Walk there, then start that script |
| `/wp add <name>` / `/wp del <name>` / `/wp` | Save the room you are in as a named waypoint, delete one, list them |
| `/rooms <text>` | Which map rooms match that text |
| `/scripts [text]` | List the MegaMUD scripts (optionally filtered) |
| `/run <script text>` | Walk to the script's start and run it |
| `/loop <route name>` | Run a route you recorded, repeating |
| `/route <name>` | Run a recorded route: walks to where you started recording, then runs it |
| `/where` (`/here`) | Room, exits, what the locator believes, candidate rooms |
| `/scriptcheck [text\|all]` | Test every move of the scripts against the map: unknown rooms, missing exits, exits that lead elsewhere. Writes `apex_script_report.txt` |
| `/mapcheck` (`/mapreport`) | Map consistency report, writes `apex_map_report.txt` |

**Make your own loops.** On the Map page use *build loop*: click rooms in order, name it, save. It appears next to the stock scripts in Where to?. You can also record a route by walking it (route recorder), then `/route` or `/loop` it.

## 8. Fighting

* **Targets** (`/targets` or `/fight` lists them). Targets are ranked by **threat, not list order**: red/pink name colours first, then yellow/green, with blue/grey last and (by default) skipped. Anything hitting you is added as a target even if it was not on the room list.
* **Never attacked:** storekeepers, shopkeepers, innkeepers, clerks, vendors, bankers, tellers, peddlers, stablemasters, librarians, apothecaries, armourers, weaponsmiths, jewelers, guards, templars, healers, priests, messengers, townsfolk, trainers, capitalised player-like names, plus your own *Never attack* list (Combat page).
* **Consistent attacking.** Combat in this game restarts if you send `a <mob>` while already engaged, wasting the round, so the client only sends an attack when it is not engaged, or when no damage has been dealt/taken for about two rounds.
* **Look and respond.** When something unknown hits you, the client `look`s to identify it and fights back. After each move it looks, checks attackers, then attacks.
* Limits on the Combat page: attack command (`{last}` = last word of the monster name, `{name}` = full name), skip monsters over N HP, max monsters in the room, skip AntiMagic monsters, fight what attacks me, how long an attacker is remembered.

## 9. Healing, buffs, safety, loot

* **Healing / Buffs / Safety pages:** heal and rest thresholds, spells and when to cast them, cures, panic (flee) and group retreat, buff timers.
* **Loot / bank:** pick up coins and items, drop junk, deposit at the bank.
* **Auto-bank (on by default).** When your purse is heavy or over the coin threshold, the character walks to the **nearest bank** on the map (any room whose name contains "bank", or the one you named in *Bank room name*), deposits, then walks back to the exact spot the script was at and resumes. A named bank that is not on the map cancels with a message rather than guessing. Options on the Loot page: bank threshold, deposit whenever in a bank room, weight %.
* **Equipment needs** (Needs page, `/needs`): reads your pack and warns/handles missing gear for a script. `/needs refresh` rereads, `/needs ignore` mutes for 10 min.

## 10. Doors, lockpicking, hide and sneak

**Doors** (Loot/bank page: Open doors in the way, try picking locks, then bash, Bash only above HP %). When a character is **leading or walking alone**:
1. A `closed door <dir>` in the exits (or a "door is closed/locked" refusal) starts a door job.
2. `open <dir>`. If it says locked →
3. `picklock <dir>` (up to 5 tries) — **only if the character has a Picklocks rating**. No rating → skip straight to bash.
4. `bash <dir>` (up to 8 tries, only while HP is above the set %; it rests first if low). After a bash or a successful pick it sends `open <dir>` once more so the door swings open, then the original step is retried.
5. If nothing works it stops the script and tells you, so you can open it by hand or pick another route.
Party **followers never do this**; the leader opens the way and they walk after. The map remembers what worked at each door and starts with that method next time.

**Who can pick locks / hide / sneak.** Decided by your own `st` screen first (`Picklocks: N`, `Stealth: N`; above 0 = yes, **0 = no**), otherwise by class/race:
* Picklocks: Missionary, Ninja, Thief, Bard, Gypsy (class), and Gnome (race).
* Hide and sneak: those five classes plus Ranger and Mystic, and the racially stealthy races (Halfling, Elf, Dark-Elf, Goblin, Nekojin).
(Source: the MajorMUD class table on breakintochat.com; the official MajorMUD help says `HIDE`/`SNEAK` work "if your class permits it" and that the lock command is `picklock <direction>`.) The Monitor page shows a *Skills* row for the current character.

**Auto-hide / auto-sneak** (both **off** by default; Loot/bank page): before each step the client sends `hide` then `sneak` (the full word; `sn` is not relied on). Fighting ends both and they come back afterwards. A character that cannot do either is told once and nothing is sent.

## 11. Party play

* The Party page tracks members (HP, status), who leads, and who follows. Followers walk after the leader's `-- Following your Party leader` messages; the leader runs the script.
* **Protect the party:** a monster seen hitting a party member becomes a target (ranked like one hitting you) and the leader does not walk on while it lives.
* Heals/buffs can be shared (Party page: *party share*, off by default).
* Remote orders (see 13) from trusted players can stop/start things.

## 12. Learning, stats, players

* **Learned map (per server).** Every room you walk, every exit seen, doors that needed opening and how, and which script positions disagree with the pack data are recorded and merged into routing. It grows the more you play and it is saved automatically.
* **Stats page / Monitor.** Session experience, kills, coins, exp per hour, hits, heals and casts, read from the game's own lines (the stats-parsing bug caused by the game's redrawn prompt is fixed; replaying your 2026-12-08 log gives 410,625 exp / 158 kills, matching the log). Reset on the Stats page.
* **Players page.** Everyone seen (who list, the room's *Also here*, the party) with rank: neutral, friend, trusted, attack on sight. Invite-on-sight for friend/trusted, alerts for attack-on-sight.
* **Quests, Why?, Who** pages: quest tracker, the reasoning log for each decision, and the who list.


## 12b. Monitor and Stats: what each number means (checked against your 2026-12-08 log)

Replaying that whole log through the client gives: experience **410,625** and kills **158** (both pages agree; one kill = one "You gain N experience" line, including a party member's kill), damage taken **560**, damage dealt **16,287** (10,829 melee plus 5,458 from attack spells, shown as "(5,458 spells)"), coins picked up **157,760 copper** (15 pp 77 gp 6 sp). The Monitor's *Exp* and *Needed* are live (the last `exp`/`st` reading plus what you have gained since) and match the Stats page's "Exp to next level".
* The Character box fills from `st`/`exp`; the client now sends one `st` per login when the class is unknown. *Name*/*Class* show `?` until it has been read (the **Update** button reads it again).
* Exp/hour needs elapsed time, so it reads `?` for the first moments of a session.

## 13. Security (chat can never drive the client)

* Anything that arrives as **chat** (says, gossips, telepaths, whispers, yells, shouts, broadcasts, tells, pages, asks, exclaims) is fenced off: it never reaches triggers, scripts, needs, combat or room parsing, and control codes inside it are stripped. A player cannot fake a room, a monster, a "you gain experience" line or a server message by typing one.
* Triggers do not react to chat by default.
* **Remote orders** only work from friend/trusted players and only from a fixed list: `@status`, `@monitor`, `@help` (friend or trusted); `@remote stop | alloff | rest | attack|heal|buff|loot on|off | roam on|off | invite <name> | join <name> | who` (trusted only). No other game command can be sent this way. Switch the whole thing off on the Players page.
* **Character editor protection:** while you type `train stats` / the game's character screen is open, the client sends nothing of its own and ignores aliases, macros and numpad moves until the game leaves the editor. `/editoroff` / `/editoron` override by hand.

## 14. Triggers, aliases, code, sounds (Automation menu)

* **Triggers / aliases / timers / macros / variables**, with a small scripting language (`/code`, `/set`, `/eval`, `/vars`, `/stopcode`). `#sound <name or .wav>` plays a sound from a trigger.
* **Sounds page:** master switch, volume, per-event sounds (alert, lowhp, disconnect, tell, invite, level, death, kos) and "game line -> sound" rules. Built-in tones: beep chime ding alarm low high siren tada click.
* **Pad / Edit:** the on-screen button pad and the editor pages (see their own help text).

## 15. All typed commands at a glance

`/best [level]` `/goto` `/go` `/wp` `/waypoint` `/rooms` `/scripts` `/run` `/loop` `/route` `/where` `/here` `/targets` `/fight` `/needs` `/scriptcheck` `/mapcheck` `/mapreport` `/trace` `/perf` `/rawcap` `/recordlogin` `/editoroff` `/editoron` `/code` `/set` `/eval` `/vars` `/stopcode`
Keys: Ctrl+N connect · Ctrl+D disconnect · Ctrl+T/W new/close tab · Ctrl+Tab / Alt+1..9 switch tab · Ctrl +/- font.
Diagnostics: `/trace on|off|clear` writes one line per script step to `apex_trace.log`; `/perf` shows timing and the stall watchdog; `/rawcap` records 90 seconds of raw game text to `apex_rawcap.txt`.

## 16. Files the client creates (next to `ApexForge.py`)

`apex_settings.json` (all settings) · `apex_servers.json` and login macros · `apex_players.json` · `apex_stats.json` · `apex_map.json`, `apex_learned.json` (learned map) · `apex_sites.json` · `apex_requirements.json` (equipment needs) · `apex_rules.json` · `apex_tabs.json` · `apex_quests.json` · `apex_triggers.json` / `apex_vars.json` / `apex_scripts.json` / `apex_sounds.json` · `logs\` · `sessions\<tab>\` (extra tabs) · reports (`apex_map_report.txt`, `apex_script_report.txt`, `apex_trace.log`, `apex_perf.log`). **Back up this lot** (not the `.py` files) to keep your characters' knowledge when moving machines. Delete a file to reset that one thing.

## 17. Troubleshooting

| Symptom | Fix |
|---|---|
| "The map isn't loaded (no Rooms.md / .mp files)" | Copy your MegaMUD data into `Default\stock\` and restart |
| "No monsters.txt found" | Put `monsters.txt` in `Default\` |
| Tk error on Linux | `sudo apt install python3-tk` |
| Script stops with "no exit" | The step's direction is not an exit of the room you are in. The client retries, then re-routes; send `apex_trace.log` (`/trace on`) if it keeps happening |
| "3 room(s) fit 'Western Road'" | Look-alike rooms; the client uses exits to decide. `/where` shows the candidates; walk one more room and it will lock on |
| Stats stay at zero | Make sure you launched `ApexForgeAuto.py`, not `ApexForge.py` |
| Character does not hide/sneak | Class/race cannot (Monitor > Skills says why), or the option is off |
| Something odd | `/trace on`, reproduce it, send `apex_trace.log` and the session log |

## 18. Not yet verified live / known gaps

* The exact wording the game replies with to `hide`, `sneak`, `picklock`, and a bashed door, and whether sneak stays on room to room. Matching is loose and any unrecognised reply is written to the trace log so it can be corrected.
* The `who` list and `look <player>` text (Players page may not fill until a real log is seen).
* "Mofo gave you 0 gold" and the stray `Attack: a a` seen in recent logs are not yet explained.
* ParaMUD maps: waiting for the database files.
* Interface: the Tk interface is still the one in v15. A Qt (PySide6 6.12 for Python 3.15) front end running as a separate process on a token-protected local bridge is planned; the engine is already separate from the UI.
* Passwords are stored in a local file (not encrypted yet).
* The map's per-server learning does not yet invent new loops by itself; you build them (Map page) or record them.
* Best spots has no data on a new install: it learns from your own play (scripts timed per level). Level hints come only from script files that carry a 'Level a-b' header.
* Settings that live in a character's folder are not merged back to the others: change one character's heal spells and only that character changes.

## 19. Changes in v15

* Session stats fixed (game prompt redraw fragments stripped).
* Nearest-bank auto-bank with return to the script spot.
* Doors: open / picklock / bash / open, class-aware, remembered per door.
* Auto-hide and auto-sneak (off by default), skills read from `st`.
* Protect-the-party targeting.
* Characters menu: one profile folder per character, New character, Build profile, Run profile, shared server list and per-server learned maps.
* Best spots: per-level ranking of scripts and rooms from witnessed kills.
* Monitor/Stats corrected (kills counted per kill, spell damage counted, live Exp/Needed, Skills row shown).
* BirdEnuf login: the template waits for either menu wording and a late "(N)onstop" answer can no longer be typed into the main menu (that is what started LORD II). Saved slots are upgraded automatically.
* Earlier in v14: start-from-anywhere, Where-to? page, loops on the map, false-off-script fix, threat-ordered targeting, storekeeper protection, chat-spoof guard, Settings moved to the menu bar.

## 20. Update: Who / Players, assisting the leader, looking after kills, banking when Heavy

- **Who tab / Players tab.** The `who` reader now only accepts the real BirdEnuf layout (`Good Eeter hearthnbubble  -  Defender`). Room titles, monsters and anything else that arrives while the list is captured (the old "Gnoll Encampment" entries) can no longer become players. Old junk entries (never seen, no title, no rank, no note) are removed when the file loads, or press **Clean junk** on the Players page. Friend / Trusted ranks now also show a star on the Who page. The rank buttons need a name selected first and say so if not.
- **Look after every kill.** Each `You gain N experience` line always sends `l` (even in fast mode), so the next enemy in the room is found and engaged.
- **Followers assist.** Setting *Followers attack the leader's target* (on by default): when the leader's `moves to attack X` / `smashes X` line is seen, a follower attacks X first, then looks if no fight starts within 3 seconds and tries again.
- **Heavy -> bank.** Setting *Go to the bank when I turn Heavy* (Settings > Items, on by default, needs Auto-bank on and a script walking). When the game shows `Encumbrance: ... - Heavy` or says `You are too heavy to move`, and you carry coins above the pocket money, the character walks to the bank, deposits and walks back to its script spot. Use **Choose the bank** (Settings > Items) to pick a specific bank room from the map, or leave it on automatic for the nearest one.

## 21. Update: loops that really repeat, safe routes, reconnect after a drop

- **Loops repeat until you press Stop.** In the stock path library only about 1 script in 10 is a closed circuit (its last room is its first room); the rest used to run once and stop. Setting *Repeat scripts until I press Stop* (on by default) closes those paths: after the last step the character walks from the end room back to the start by the shortest route on the merged map (or, failing that, the recorded path backwards) and goes round again. Travel paths whose way back is long (more than about twice the path) are not looped, and say so in the log (`Loop: ...`). In a test over 800 real paths, 98% now repeat; the typical way back is 11 steps.
- **Stay out of rooms I cannot survive.** Setting *Stay out of rooms I cannot survive* (on by default). Rooms where the character died (until it is 3+ levels stronger than when it died there) and rooms where this client has seen a monster with more than N x your max HP (*...too strong above this many times my max HP*, default 8) are removed from every route the client plans itself: walking to a script's start, the way back at the end of a lap, bank and shop trips, Go-to. A script whose own recorded path crosses such a room is not started. `/danger` lists them and why, `/unsafe on` switches the checks off for 30 minutes, `/unsafe off` turns them back on. Only rooms and monsters it has actually seen count, so a new install knows little until it has played. The death messages it listens for (`You have died`, `You were slain`, ...) are guesses and unverified.
- **Reconnect after a drop.** When the game shows `[Connection closed by remote host.]` the client waits 10 minutes (Servers > slot > *Wait this many minutes first*) and then logs the slot back in, up to 100 tries. On by default for every slot. A wrong password or a stuck login screen stops it. If the BBS still says the old session is logged in, it tries again after the same wait.
