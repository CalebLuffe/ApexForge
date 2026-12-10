"""apex_dock: the ApexForge side panel. It REPLACES the client's old Stats box (same spot, same show/hide toggle).
One page per job, opened from the ApexForge menu or the tab row:
  Monitor  - live vitals, room, monsters, session stats
  Script   - pick a region and a .mp path, see exactly what it does, start/stop it
  Combat / Healing / Buffs / Safety - one settings page each (saved to apex_settings.json)
  Tools    - typing shortcuts (3n 2e, a;a) and the route recorder
  Log      - what the automation did and why
A big badge at the top always shows the script state: NO SCRIPT / SELECTED / ACTIVE / PAUSED.
The bottom row holds the master switches. Everything starts OFF."""
import os
import re
import time
import tkinter as tk
from tkinter import ttk, messagebox
import apex_paths as AP
from apex_auto import DEFAULTS
import apex_dock_extra as X

BG, SEC, CELL = "#2b2b2b", "#363636", "#1c1c1c"
FG, DIM = "#f0f0f0", "#a8a8a8"
GREEN, AMBER, RED, BLUE, GREY, OFF = "#2e9e4f", "#d99a00", "#c0392b", "#2f7fd0", "#555555", "#444444"
STATE_COLOR = {"none": GREY, "selected": AMBER, "active": GREEN, "paused": BLUE}
PAGES = [("where", "Where to?"), ("monitor", "Monitor"), ("script", "Script"), ("combat", "Combat"), ("healing", "Healing"), ("buffs", "Buffs"),
         ("safety", "Safety"), ("loot", "Loot"), ("items", "Items"), ("party", "Party"), ("outfit", "Outfit"), ("why", "Why?"), ("quests", "Quests"), ("map", "Map"), ("chat", "Chat"), ("tools", "Tools"), ("servers", "Servers"), ("pad", "Pad"), ("comms", "Comms"), ("stats", "Stats"), ("triggers", "Triggers"), ("roam", "Roam"), ("who", "Who"), ("players", "Players"), ("sounds", "Sounds"), ("code", "Code"), ("edit", "Edit"), ("needs", "Needs"), ("log", "Log")]
PLAY_KEYS = ("where", "monitor", "script", "party", "map", "chat", "why", "quests", "stats", "who", "players", "tools", "log")      # the tab strip: things you look at or press while playing
SETTINGS_MENU = (("Fighting", ("combat", "healing", "buffs", "safety")), ("Travel and loot", ("loot", "items", "outfit", "needs", "roam")),
                 ("Automation", ("triggers", "code", "edit", "sounds", "pad")), ("Connection", ("servers", "comms")))                  # every settings page: the Settings menu only, never a tab
SETTINGS_KEYS = tuple(k for _g, ks in SETTINGS_MENU for k in ks)
TAB_COLS = 5                                                                      # tabs per row: equal-width cells in a grid, so nothing is squeezed or cut off
FONT, FONTB, FONTS = ("Segoe UI", 9), ("Segoe UI", 9, "bold"), ("Segoe UI", 8)

COMBAT_FIELDS = [
    ("attack_cmd", "Attack command", "{last} = last word of the monster's name (a rat, a thief). {name} = full name."),
    ("ignore", "Never attack (words)", "Comma list. Always skipped as well: capitalised names, guardsmen, templars, healers, priests, messengers, old man, townsfolk, shopkeepers, trainers."),
    ("skip_colors", "Never attack names in colour", "Colours as your screen shows them: blue, red, green, yellow, magenta, cyan, white. Comma list. Default: blue."),
    ("max_hps", "Skip monsters over HP", "0 = no limit. Needs Default\\monsters.txt."),
    ("max_room_mobs", "Max monsters in room", "0 = no limit. Above this it won't engage and the script waits."),
    ("skip_antimagic", "Skip AntiMagic monsters", "Needs Default\\monsters.txt."),
    ("fight_back", "Fight what attacks me", "When something hits you, it is attacked too, even if it wasn't on the room's list. Town folk are still never attacked."),
    ("attacker_secs", "Remember an attacker for (seconds)", "How long a monster that hit you stays a target after its last hit."),
    ("group_retreat", "Retreat when this many monsters are here", "0 = never. With this many monsters in the room, you flee at the HP % below instead of the normal Panic level (Safety page)."),
    ("group_retreat_hp", "...and my HP is below %", "With a crowd in the room you flee at this HP instead of the normal panic level.")]
ATTACK_SPELL_FIELDS = [
    ("atk_spell_on", "Cast attack spells in fights", "Each round it casts the strongest attack spell you can afford, then goes back to your weapon when you can't. Heals still come first and their mana is always kept back. Off by default."),
    ("atk_spells", "Attack spells (short names, strongest first)", "Filled in from your `spells` list the first time (harm, hamm, agon, hfor ...). Example: hfor, agon, hamm, harm."),
    ("atk_weapon_between", "Also swing the weapon between spells", "Off (recommended): one action happens per 5-second round and the last command wins, so a weapon swing sent right after a cast cancels the spell. On: the old behaviour."),
    ("atk_cmd", "Cast command", "{spell} = the short name, {last} = last word of the monster's name, {name} = full name. Default: {spell} {last}  ->  hamm rat"),
    ("atk_mana_floor", "Stop casting below mana %", "Below this it fights with your weapon only, so you keep mana for heals and buffs."),
    ("atk_max_casts", "Most casts per monster", "0 = no limit. 2 = open with two spells, then weapon only."),
    ("atk_min_hps", "Only cast on monsters with at least this many HP", "0 = always. Saves mana on weak monsters. Needs Default\\monsters.txt.")]
HEAL_FIELDS = [
    ("heal_mana_min", "Heal needs mana >=", ""),
    ("combat_heal_below", "Heal mid-fight below HP %", "Emergency heal while something is hitting you."),
    ("rest_below", "Heal / rest when quiet below HP %", ""), ("resume_at", "...until HP %", ""),
    ("rest_cmd", "Rest command", "Used only when you can't afford a heal."),
    ("cast_gap", "Seconds between casts", "The game allows one spell per round.")]
CURE_FIELDS = [
    ("cure_blind_cmd", "Cure blindness spell", "Spell short-name from your `spells` list. Cast every few seconds while blind (needs HEAL on). Empty = just wait it out."),
    ("cure_poison_cmd", "Cure poison spell", "Cleric: 'cure' (cure poison). The poison, fear, paralysis, disease, sleep and stun texts now come from your messages.md."),
    ("cure_disease_cmd", "Cure disease spell", "Spell short-name for diseases (rotting, 'You are diseased'). Empty = just wait it out."),
    ("anti_idle_secs", "Anti-idle: send a command after N quiet seconds", "0 = off. Only when no script is walking. Keeps the connection from timing out.")]
MACRO_FIELDS = [
    ("idle_cmd", "Anti-idle command", "Harmless command used for anti-idle."),
    ("macros", "Macros", "name=cmd;cmd | name2=cmd. Type !name in the input box. Example: rest=rest;rest | buffs=bles;stre")]
BUFF_FIELDS = [
    ("buff_cmd", "Buff spell (bless)", "Filled in from your `spells` list."),
    ("buff_mana_min", "Buff needs mana >=", "One heal's worth of mana is always kept back."),
    ("buff_every", "Recast every (seconds)", "It also recasts the moment the game says the buff wore off."),
    ("buff_in_fight", "Re-cast a buff that runs out mid-fight", "When the game says 'The effects of bless wear off!' during a fight, the buff goes back up (never before a needed heal). Only buffs listed here are re-cast."),
    ("extra_buffs", "More buffs (spell:minutes, ...)", "Example: stre:5, prot:10. Spell short-names from `spells`. Each is recast on its own timer, and when the game says it wore off.")]
SAFETY_FIELDS = [
    ("panic_hp_below", "Panic below HP %", "If HP falls this low and you can't heal: stop the script, beep, flee."),
    ("flee_cmd", "Escape command", "Sent when you are about to die, or while dying. Leave empty and the script only stops and beeps. Sysop accounts: sys goto silvermere (works even at negative HP)."),
    ("manual_hold", "Hands-off seconds after you type", "Walking, resting and buffing wait this long. Attacks do not."),
    ("step_gap", "Minimum seconds between steps", ""),
    ("fast", "Fast mode (MegaMUD-style pacing)", "Steps the moment a room prints, searches only where it paid off, short gaps between commands. Turn OFF if the BBS starts dropping letters."),
    ("search_every", "Fast mode: search every Nth visit", "A room is always searched on the first visit and wherever a search ever found something; otherwise every Nth visit. 1 = every time.")]
PARTY_FIELDS = [
    ("auto_party", "Party support", "Reads your party list and heals/buffs teammates by name. Only people in the list are ever targeted. Off by default."),
    ("party_mana_keep", "Keep this much mana for yourself", "Teammate spells never take you below this."),
    ("party_buffs", "Buffs for teammates (spell:minutes, ...)", "e.g. bles:5, gbls:10. Cast quietly, one member at a time, never mid-fight."),
    ("party_share", "Leader: share coins with the party", "After you pick up coins, say @share and give each member standing here an equal part (give N silver to Name). The same thing MegaMUD's auto-share cash does. Off by default."),
    ("party_heavy_give", "Follower: give coins to the leader when too heavy", "If 'You are too heavy to move!' drops you from the party, give all your coins to the leader standing here (they can @share them back). Off by default."),
    ("party_share_min", "...when carrying at least (copper)", "Below this nothing is shared."),
    ("party_auto_join", "Join when invited", "When someone you have partied with before invites you (\"X has invited you to follow it\" or a @join telepath), send 'join X' for you. Needs Party support ON."),
    ("party_join_from", "Also join these names (comma list)", "People who have never been in your party but may invite you, e.g. name1, name2 (names belong to one server: a name here is a different player elsewhere). Strangers are never joined."),
    ("party_wait_below", "Leader: wait while a member is below % HP", "0 = never wait. Only applies when you lead."),
    ("party_auto_invite", "Auto re-invite", "When a remembered party member is in your room but not in your party, invite them again (once a minute). Off = use the buttons below."),
    ("party_rejoin", "Follower: ask to be taken back after falling out", "When the game says I am no longer following the leader (or I am not in a party after I was), ask them to invite me again, then join as soon as the invite arrives."),
    ("party_rejoin_chan", "...how to ask: auto, telepath, whisper or say", "auto tries, in order: join <leader> (an open invite), telepath <leader> @invite (what MegaMUD listens to), whisper <leader> @invite, then plain @invite. Pick one to use only that."),
    ("party_left_behind", "Follower: if the leader walks on without me", "When I could not follow (fighting, resting, a toll gate, held): tell the leader @wait, walk the way they went, and say @ok when they are in the room again. Held by a spell: say @held, then @ok."),
    ("party_held_pattern", "...what the game prints when I am held (regex, blank = built-in guess)", "The exact words are not logged yet: send me the line and I will build it in."),
    ("party_held_end", "...and when the hold ends (regex, blank = built-in guess)", ""),
    ("party_say_wait", "Follower: say @wait / @ok to the leader", "When your HP drops below the rest level you say @wait; at the resume level you say @ok. (Same words MegaMUD uses.)"),
    ("party_mana_wait", "...also when your mana is below %", "Healers: say @wait and rest when mana (from the party list) drops under this."),
    ("party_mana_ok", "...@ok once mana is back to %", "Together with the HP resume level."),
    ("party_wait_max", "Leader: longest wait for @ok (minutes)", "After this the script moves on anyway."),
    ("party_ignore_wait", "Leader: ignore @wait", "Keep walking even when a member asks you to stop."),
    ("party_ignore_panic", "Leader: ignore @panic", "Off = a member's @panic holds the script and beeps."),
    ("party_poll", "Read the party list every (seconds)", "Sends 'par' (5 or more).")]
ITEM_FIELDS = [
    ("item_default", "Rule for items you haven't set", "take, sell or leave. New items are added to the list below as you see them."),
    ("auto_sell", "Auto-sell", "While a script runs: when you carry items marked Sell and get heavy, walk to the shop, sell them, bank the coins, walk back. Off by default."),
    ("sell_shop", "Shop room name", "The room's title as the game shows it, e.g. Helfgrim's Blades."),
    ("sell_enc_pct", "Go sell at encumbrance %", "Only when you are carrying something marked Sell. 'Sell now' below ignores this.")]
LOOT_FIELDS = [
    ("loot_items", "Also pick up items", "Off = coins only. On = items too, one by one (this server has no 'get all')."),
    ("max_enc_pct", "Stop picking up items at encumbrance %", "Light and Medium only. Coins are always taken. Skipped items mark the room as a loot site."),
    ("loot_skip", "Never pick up (words)", "Fixtures you can't carry: gravestone, sign, ..."),
    ("auto_bank", "Auto-bank", "While a script runs: walk to the bank, deposit your coins, walk back to the script's start.  On by default; leave the room name blank and it uses the nearest bank."),
    ("auto_doors", "Open doors in the way", "When leading or walking alone: open a closed door; if it is locked, pick it; if that fails, bash it; then carry on. Followers never do this. It remembers what worked at each door."),
    ("door_pick", "...try picking locks", "Only classes with the Picklocks skill can (Thief, Ninja, Bard, Gypsy, Missionary; Gnomes too). The client reads your 'st' screen: no Picklocks rating there means it never picks and bashes instead. Command used: picklock <direction>."),
    ("auto_hide", "Auto-hide before moving", "Only for characters that can hide (Thief, Ninja, Bard, Gypsy, Missionary, Ranger, Mystic; Halfling, Elf, Dark-Elf, Goblin, Nekojin). Sends 'hide' before a step. Fighting breaks it, so it hides again after."),
    ("auto_sneak", "Auto-sneak room to room", "Same classes / races as hide. Sends 'sneak' before the walk so you move unseen. Hide first, then sneak, if both are on."),
    ("door_bash", "...then bash it open", "Bashing can hurt. It waits until your HP is above the % below."),
    ("door_bash_hp", "...bash only above HP %", "Below this it rests first."),
    ("loop_forever", "Repeat scripts until I press Stop", "A path that ends in a different room than it began (most of them) is closed: after the last step the character walks back to the start by the shortest known route and goes round again. Off = run once."),
    ("avoid_deadly", "Stay out of rooms I cannot survive", "Rooms where you died (until you are 3+ levels stronger) and rooms holding a monster with far more hit points than you are taken out of every route, and a script that crosses one is not started. /danger lists them; /unsafe on overrides for 30 minutes."),
    ("danger_hp_mult", "...a monster is 'too strong' above this many times my max HP", "Default 8. Lower = more careful. Only monsters this client has actually seen in a room count."),
    ("assist_leader", "Followers attack the leader's target", "When someone else leads, hit the monster the leader is attacking first (read from 'Eeter moves to attack ...' / 'Eeter smashes ...'), then look to make sure the fight started."),
    ("protect_party", "Protect the party", "A monster seen hitting a party member becomes a target (hit like one hitting you), and a leader does not walk on while it lives."),
    ("bank_here", "Deposit whenever I'm in the bank", "Needs Auto-bank ON. Standing in the bank room (leading, following a leader, or running alone) with enough coins: it deposits. A follower says @wait to the leader first and @ok after."),
    ("look_after_fight", "Look at the room after a fight", "After *Combat Off* it sends `l` before walking on, so drops and items on the floor are seen and picked up. Needs Loot or Search on. (After every KILL a look is always sent, whatever this says, so the next enemy in the room is found.)"),
    ("bank_here_min", "...when carrying at least (copper)", "Below this it leaves your coins alone."),
    ("bank_keep", "...always keep this much (copper)", "Pocket money that is never deposited. 2000 = 20 gold, enough for town tolls (Silvermere's gate is 5 gold crowns). 0 = deposit everything."),
    ("bank_min_copper", "Go to the bank at coins worth (copper)", "Needs your Wealth from 'i' (taken after every pickup). 0 = never for coins. 10 copper = 1 silver, 100 silver... see the bank's conversion table."),
    ("bank_when_heavy", "Go to the bank when I turn Heavy", "When the game says Heavy (or 'You are too heavy to move') and you carry coins beyond the pocket money: walk to the bank, deposit, then walk back to the script spot. Needs Auto-bank ON and a script walking."),
    ("bank_enc_pct", "...or at encumbrance % (with coins to deposit)", "0 = off. Depositing coins only helps a little: items are the real weight."),
    ("bank_name", "Bank room name", "Blank = the nearest bank on the map. Or type the room title as the game shows it."),
    ("bank_dep_cmd", "Deposit command", "{amt} = your whole Wealth in copper, e.g. dep 89250 (the bank turns it back into big coins)."),
    ("search_cmd", "Search command", "Sent once on arriving in each room while SEARCH is on and a script is walking.")]
TRAVEL_FIELDS = [
    ("orient_ok", "Find my place before a trip", "When two rooms share a name (Western Road...) or this room isn't on a map, take a few safe steps (never through closed doors, never while fighting) until the room is recognised, then carry on to the script. On by default."),
    ("wander_ok", "Wander when lost", "If the client can't tell where you are, it looks around and walks open exits (never closed doors, never while something is attacking) until it recognises a room."),
    ("teleport_ok", "Use sys goto when lost", "Sysop accounts only. Teleports to a known town first, then walks from there. Off by default."),
    ("teleport_cmd", "Teleport command", "Sent first when lost and the box above is ON. Example: sys goto silvermere. Needs to be a town the map knows.")]
COMMS_FIELDS = [
    ("comms_pattern", "Catch lines matching (regex)", "Copies telepaths, pages, gossips and whispers here so a fight can't scroll them away. The game's exact chat wording isn't captured yet, so this is a broad guess: send me a log with a real telepath and I'll tighten it."),
    ("comms_beep", "Beep on a match", ""),
    ("highlights", "Highlight words in the game window", "word:colour, word:colour. Colours: red green yellow blue magenta cyan white orange."),
    ("round_secs", "Round length (seconds) for the round bar", "The bar in the status bar is an estimate that re-syncs on your first hit each round.")]
INPUT_FIELDS = [
    ("editor_guard", "Protect the character editor (train stats)", "While the game's character editor is open (train stats: surname, stats) nothing automatic is sent and nothing alters your typing: no aliases, macros, speedwalk, hotkeys or numpad moves. Resumes when the editor closes. /editoroff releases it by hand."),
    ("script_resync", "Scripts: walk back if moved off the route", "Before each step the walker checks the room against the script. If you were pushed, fled or a door stayed shut, it walks back over the map (files + rooms you walked) and carries on. /scriptcheck tests every script against the map."),
    ("session_log", "Write every session to logs/", "One text file per server per day, in the logs folder next to ApexForge.py. Colour codes are removed."),
    ("hotkeys", "Hotkeys", "key=command | key=command.  Example: F5=cast hfor | Control-F1=rest | KP_8=n.  Keys are Tk names (F1-F12, KP_0-KP_9, Control-F2, Alt-a). Commands go through aliases and ; stacking. Takes effect within a second."),
    ("stack_input", "Speedwalk and ; stacking", "Type '3n 2e' to walk, or 'a rat;a rat' to send several commands. Lines starting with say/gossip/telepath/yell are never split. Off by default.")]


PADSHORT = {"northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw", "north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d"}


class Dock(tk.Frame):
    def __init__(self, parent, app, eng, lib, save, toggle_capture, capturing, send, servers=None):
        tk.Frame.__init__(self, parent, bg=BG, width=390)
        self.pack_propagate(False)
        self.app, self.eng, self.lib, self.save = app, eng, lib, save
        self.toggle_capture, self.capturing, self.send = toggle_capture, capturing, send
        self.servers = servers; self.on_servers = lambda: None            # the menubar's Connect menu hooks this
        if servers is not None: servers.on_change = self._servers_changed
        self.v = {}                       # the client's old panel API
        self.vars = {}; self._syncing = False; self.page = None; self.pages = {}; self.log_seen = 0
        self.tabs = {}; self.flag_btns = {}
        head = tk.Frame(self, bg=BG); head.pack(fill="x", padx=8, pady=(6, 2))
        self.title_lbl = tk.Label(head, text="ApexForge", bg=BG, fg=FG, font=FONTB, anchor="w")
        self.title_lbl.pack(side="left")
        tk.Button(head, text="×", command=app.toggle_stats_menu, bg=OFF, fg="white", relief="flat", bd=0, padx=6).pack(side="right")
        self._build_card()
        self.page_var = tk.StringVar(value="monitor")                     # the menubar's ApexForge menu shows the same current page
        tabbar = tk.Frame(self, bg=BG); tabbar.pack(fill="x", padx=6, pady=(2, 6))
        for c_ in range(TAB_COLS): tabbar.grid_columnconfigure(c_, weight=1, uniform="tab")
        for n_, (key, label) in enumerate([p for p in PAGES if p[0] in PLAY_KEYS]):
            b = tk.Button(tabbar, text=label, command=lambda k=key: self.show(k), relief="flat", bd=0, padx=2, pady=5,
                          font=FONT, bg=OFF, fg="white", activebackground="#666666", activeforeground="white", cursor="hand2")
            b.grid(row=n_ // TAB_COLS, column=n_ % TAB_COLS, sticky="ew", padx=2, pady=2); self.tabs[key] = b
        foot = tk.Frame(self, bg=BG); foot.pack(side="bottom", fill="x", padx=6, pady=6)      # packed before the body so it is never squeezed out
        prof = tk.Frame(self, bg=BG); prof.pack(side="bottom", fill="x", padx=6, pady=(0, 0))      # the character profile: build it from the game, then run it
        for txt, fn_ in (("Build profile", "char_build"), ("Run profile", "char_run")):
            tk.Button(prof, text=txt, command=lambda n_=fn_: (getattr(self, n_, None) or (lambda: None))(), relief="flat", bd=0, pady=4, font=FONTB, fg="white", bg="#2e6f9e", activebackground="#3d8bc4", activeforeground="white", cursor="hand2").pack(side="left", fill="x", expand=True, padx=1)
        self.crumb = tk.Frame(self, bg=SEC)                                      # shown above a settings page: where you are and a way back
        self.crumb_lbl = tk.Label(self.crumb, text="", bg=SEC, fg=FG, font=FONTB, anchor="w"); self.crumb_lbl.pack(side="left", padx=8, pady=3)
        tk.Button(self.crumb, text="\u2190 Back", command=self.back_from_settings, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="right", padx=6, pady=3)
        self.last_play = "where"
        self.body = tk.Frame(self, bg=BG); self.body.pack(fill="both", expand=True)
        for flag, label in (("auto_attack", "ATTACK"), ("auto_heal", "HEAL"), ("auto_buff", "BUFF"), ("auto_loot", "LOOT"), ("auto_search", "SEARCH"), ("auto_move", "WALK")):
            b = tk.Button(foot, text=label, command=lambda f=flag: self.toggle_flag(f), relief="flat", bd=0, pady=4,
                          font=FONTS, fg="white", bg=OFF, activeforeground="white")
            b.pack(side="left", fill="x", expand=True, padx=1); self.flag_btns[flag] = b
        tk.Button(foot, text="ALL OFF", command=self.all_off, relief="flat", bd=0, pady=4, font=FONTB,
                  fg="white", bg=RED, activebackground="#e74c3c", activeforeground="white").pack(side="left", padx=(6, 0))
        SCROLL = ("where", "combat", "healing", "buffs", "safety", "loot", "party", "tools", "stats", "triggers", "roam", "who", "players", "sounds", "code", "edit", "needs")                  # form pages are taller than the panel: they scroll
        for key, builder in (("monitor", self._page_monitor), ("script", self._page_script), ("combat", self._page_combat),
                             ("healing", self._page_healing), ("buffs", self._page_buffs), ("safety", self._page_safety), ("loot", self._page_loot), ("items", self._page_items), ("party", self._page_party), ("outfit", self._page_outfit), ("why", self._page_why), ("quests", self._page_quests), ("map", self._page_map), ("chat", self._page_chat),
                             ("tools", self._page_tools), ("servers", self._page_servers), ("pad", self._page_pad), ("comms", self._page_comms), ("stats", lambda f: X.build_stats(self, f)), ("triggers", lambda f: X.build_triggers(self, f)), ("roam", lambda f: X.build_roam(self, f)), ("who", lambda f: X.build_who(self, f)), ("players", lambda f: X.build_players(self, f)), ("sounds", lambda f: X.build_sounds(self, f)), ("code", lambda f: X.build_code(self, f)), ("edit", lambda f: X.build_edit(self, f)), ("needs", lambda f: X.build_needs(self, f)), ("where", lambda f: X.build_where(self, f)), ("log", self._page_log)):
            outer = fr = tk.Frame(self.body, bg=BG)
            if key in SCROLL: outer, fr = self._scroller(self.body)
            try: builder(fr)
            except Exception as ex:                                       # one broken page must never take the whole panel down
                tk.Label(fr, text="This page failed to build: %s" % ex, bg=BG, fg=RED, wraplength=340, justify="left").pack(padx=8, pady=12)
            self.pages[key] = outer
        self.show("monitor")
        self.after(500, self.refresh)

    def _scroller(self, parent):
        """-> (outer frame to show, inner frame to build into): a page that scrolls when it is taller than the panel."""
        outer = tk.Frame(parent, bg=BG)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0); sb = tk.Scrollbar(outer, command=cv.yview); cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=BG); win = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(win, width=e.width))
        def wheel(e): cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        cv.bind("<Enter>", lambda _e: cv.bind_all("<MouseWheel>", wheel)); cv.bind("<Leave>", lambda _e: cv.unbind_all("<MouseWheel>"))
        return outer, inner

    # ---- client compatibility
    def update_values(self, values): pass            # the old panel's numbers are replaced by the engine's own

    # ---- top card: the script state, impossible to miss
    def _build_card(self):
        card = tk.Frame(self, bg=SEC); card.pack(fill="x", padx=6, pady=(0, 4))
        self.badge = tk.Label(card, text="NO SCRIPT SELECTED", bg=GREY, fg="white", font=("Segoe UI", 11, "bold"), pady=6)
        self.badge.pack(fill="x")
        self.sc_name = tk.Label(card, text="Pick one on the Script page", bg=SEC, fg=FG, anchor="w", font=FONTB)
        self.sc_name.pack(fill="x", padx=6, pady=(4, 0))
        self.sc_info = tk.Label(card, text="", bg=SEC, fg=DIM, anchor="w", font=FONTS)
        self.sc_info.pack(fill="x", padx=6)
        self.bar = tk.Canvas(card, height=8, bg=CELL, highlightthickness=0); self.bar.pack(fill="x", padx=6, pady=4)
        self.bar_fill = self.bar.create_rectangle(0, 0, 0, 8, fill=GREEN, outline="")
        r = tk.Frame(card, bg=SEC); r.pack(fill="x", padx=6, pady=(0, 6))
        tk.Button(r, text="▶ Start", command=self.start_selected, bg=GREEN, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left")
        tk.Button(r, text="■ Stop", command=lambda: self.eng.stop("Stopped by you."), bg=OFF, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left", padx=4)

    # ---- navigation
    def show(self, key):
        self.__dict__.setdefault("_sync_seen", {}).clear()
        for k, fr in self.pages.items(): fr.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.page = key
        try: self.page_var.set(key)
        except Exception: pass
        for k, b in self.tabs.items(): b.config(bg=BLUE if k == key else OFF)
        if key in SETTINGS_KEYS:
            lab = dict(PAGES).get(key, key); grp = next((g for g, ks in SETTINGS_MENU if key in ks), "")
            self.crumb_lbl.config(text="Settings  \u203a  %s  \u203a  %s" % (grp, lab))
            if not self.crumb.winfo_ismapped(): self.crumb.pack(fill="x", padx=6, pady=(0, 4), before=self.body)
        else:
            self.last_play = key
            self.crumb.pack_forget()
        self.refresh_now()
    def back_from_settings(self): self.show(getattr(self, "last_play", "where") if getattr(self, "last_play", "where") in self.pages else "where")

    def toggle_flag(self, flag):
        e = self.eng
        if flag == "auto_move":
            if e.auto_move: e.auto_move = False; e.say("Walking paused by you.")
            elif e.queue: e.auto_move = True; e.say("Walking resumed.")
            else: e.say("Nothing to resume: pick a script and press Start.")
        else:
            on = not getattr(e, flag); setattr(e, flag, on); e.say("%s %s" % (flag[5:].title(), "ON" if on else "off"))
            if on and flag in ("auto_heal", "auto_buff") and not (e.heal_cmd and e.buff_cmd) and self.app.sock:
                self.send("spells")                                   # learn your spells once
        self.refresh_now()
    def all_off(self): self.eng.all_off(); self.refresh_now()
    def run_current(self):
        """One click: pick the highlighted script and run it from wherever the character stands."""
        if not self.app.sock: self.eng.say("Connect first."); return
        self.select_current(); self.start_selected()
    def start_selected(self):
        if not self.app.sock: self.eng.say("Connect first."); return
        sel = getattr(self, "_start_args", None)
        self.eng.start(self.eng.selected, **(sel() if sel else {}))
        self.refresh_now()

    # ---- settings forms
    def _form(self, parent, title, fields):
        box = tk.LabelFrame(parent, text=" %s " % title, bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4); box.columnconfigure(1, weight=1)
        for i, (attr, label, hint) in enumerate(fields):
            tk.Label(box, text=label, bg=SEC, fg=FG, anchor="w", font=FONT).grid(row=i * 2, column=0, sticky="w", padx=6, pady=(4, 0))
            if isinstance(DEFAULTS[attr], bool):
                var = tk.BooleanVar(value=bool(getattr(self.eng, attr)))
                w = tk.Button(box, width=8, relief="flat", bd=0, font=FONTB, pady=2, fg="white",
                              command=lambda a=attr, v=var: self._toggle_bool(a, v))
                self._paint_bool(w, var.get())
                w.grid(row=i * 2, column=1, sticky="w")
            else:
                var = tk.StringVar(value=str(getattr(self.eng, attr)))
                w = tk.Entry(box, textvariable=var, width=16, bg=CELL, fg="white", insertbackground="white", relief="flat")
                w.grid(row=i * 2, column=1, sticky="ew", padx=6, pady=(4, 0))
                var.trace_add("write", lambda *_a, a=attr, v=var: self._typed(a, v))
            if hint:
                tk.Label(box, text=hint, bg=SEC, fg=DIM, anchor="w", font=FONTS, wraplength=320, justify="left").grid(
                    row=i * 2 + 1, column=0, columnspan=2, sticky="w", padx=6)
            self.vars[attr] = (var, w)
        return box
    def _paint_bool(self, w, on):
        w.config(text="ON" if on else "OFF", bg=GREEN if on else OFF, activebackground=GREEN if on else OFF, activeforeground="white")
    def _toggle_bool(self, attr, var):
        on = not bool(getattr(self.eng, attr)); var.set(on); self._set(attr, on)
    def _set(self, attr, value):
        setattr(self.eng, attr, value); self.save()
        try:
            w = self.vars[attr][1]
            if isinstance(value, bool): self._paint_bool(w, value)
        except Exception: pass
    def _typed(self, attr, var):
        if self._syncing: return
        d = DEFAULTS[attr]
        try:
            v = var.get().strip()
            val = int(float(v)) if type(d) is int else float(v) if type(d) is float else v
        except ValueError: return
        setattr(self.eng, attr, val); self.save()
    def _sync_forms(self):
        try: focus = self.focus_get()
        except Exception: focus = None
        seen = self.__dict__.setdefault("_sync_seen", {})          # last value pushed to each field: only fields that changed cost anything (this ran ~45 widget updates twice a second)
        for attr, (var, w) in self.vars.items():
            cur = getattr(self.eng, attr)
            if seen.get(attr, seen) == cur and w is not focus: continue
            if isinstance(cur, bool):
                if var.get() != cur: var.set(cur)
                try: self._paint_bool(w, cur)
                except Exception: pass
                seen[attr] = cur
            elif w is not focus:
                if var.get() != str(cur):
                    self._syncing = True
                    try: var.set(str(cur))
                    finally: self._syncing = False
                seen[attr] = cur

    # ---- pages
    def _page_combat(self, fr):
        self._form(fr, "Combat", COMBAT_FIELDS)
        self._form(fr, "Attack spells", ATTACK_SPELL_FIELDS)
        box = tk.LabelFrame(fr, text=" Only on the selected script ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4); box.columnconfigure(0, weight=1)
        self.ss_lbl = tk.Label(box, text="No script selected", bg=SEC, fg=FG, anchor="w", font=FONT); self.ss_lbl.grid(row=0, column=0, sticky="w", padx=6, pady=(4, 0))
        self.ss_var = tk.StringVar(value=""); self._ss_name = None; self._ss_sync = False
        tk.Entry(box, textvariable=self.ss_var, bg=CELL, fg="white", insertbackground="white", relief="flat").grid(row=1, column=0, sticky="ew", padx=6, pady=2)
        tk.Label(box, text="Never attack these words while this script runs, e.g. gravedigger, bat.", bg=SEC, fg=DIM, anchor="w", font=FONTS, wraplength=320, justify="left").grid(row=2, column=0, sticky="w", padx=6, pady=(0, 4))
        self.ss_var.trace_add("write", lambda *_a: self._ss_typed())
    def _ss_typed(self):
        if self._ss_sync or not self._ss_name: return
        v = self.ss_var.get().strip()
        if v: self.eng.script_ignore[self._ss_name] = v
        else: self.eng.script_ignore.pop(self._ss_name, None)
        self.save()
    def _sync_script_ignore(self):
        pf = self.eng.selected; name = pf.label if pf else None
        if name == self._ss_name: return
        self._ss_name = name; self._ss_sync = True
        try:
            self.ss_lbl.config(text=("Script: " + name) if name else "No script selected - pick one on the Script page")
            self.ss_var.set(self.eng.script_ignore.get(name, "") if name else "")
        finally: self._ss_sync = False
    # ---- Healing: the heal spell table (apex_heals)
    def _page_healing(self, fr):
        import apex_heals as AH
        e = self.eng; self._hb_rows = []; self._heal_sig = None
        box = tk.LabelFrame(fr, text=" Heal spells ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); box.pack(fill="x", padx=6, pady=4)
        tk.Label(box, text="One row per spell. Tick where it may be used and the HP % below which it is. When several fit, the lowest % wins (the most specific), then the stronger spell; if you can't afford it the next one is tried.",
                 bg=SEC, fg=DIM, font=FONTS, wraplength=340, justify="left", anchor="w").pack(fill="x", padx=6, pady=(4, 2))
        tk.Label(box, text="Self / Party: use it on yourself / on teammates.   <%: only below this HP %.   Group: party-wide spell (healing rain), cast when 'min#' teammates here are hurt.",
                 bg=SEC, fg=DIM, font=FONTS, wraplength=340, justify="left", anchor="w").pack(fill="x", padx=6, pady=(0, 2))
        self.hb_grid = tk.Frame(box, bg=SEC); self.hb_grid.pack(fill="x", padx=4, pady=2)
        ar = tk.Frame(box, bg=SEC); ar.pack(fill="x", padx=6, pady=2)
        self.hb_add_var = tk.StringVar(); self.hb_add = ttk.Combobox(ar, textvariable=self.hb_add_var, state="readonly", width=26); self.hb_add.pack(side="left")
        tk.Button(ar, text="+ Add", command=self._hb_add, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left", padx=4)
        br = tk.Frame(box, bg=SEC); br.pack(fill="x", padx=6, pady=(0, 4))
        tk.Button(br, text="Fill from my spells", command=self._hb_fill, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left")
        tk.Button(br, text="Reset", command=self._hb_reset, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left", padx=4)
        tk.Button(br, text="Read spells", command=lambda: self.send("spells"), bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left")
        tb = tk.LabelFrame(fr, text=" What would it cast? ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); tb.pack(fill="x", padx=6, pady=4)
        tr = tk.Frame(tb, bg=SEC); tr.pack(fill="x", padx=6, pady=(4, 0))
        self.hb_t = [tk.StringVar(value="30"), tk.StringVar(value="15"), tk.StringVar(value="60")]
        for lab, v in (("My HP %", self.hb_t[0]), ("Teammate %", self.hb_t[1]), ("Mana", self.hb_t[2])):
            tk.Label(tr, text=lab, bg=SEC, fg=FG, font=FONTS).pack(side="left", padx=(0, 2))
            tk.Entry(tr, textvariable=v, width=4, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left", padx=(0, 8)); v.trace_add("write", lambda *_a: self._hb_explain())
        self.hb_out = tk.Label(tb, text="", bg=SEC, fg=FG, font=FONTS, wraplength=340, justify="left", anchor="w"); self.hb_out.pack(fill="x", padx=6, pady=(2, 4))
        self._form(fr, "When to heal", HEAL_FIELDS)
        self._heal_rebuild()
    def _hb_save(self):
        self.save(); self._heal_sig = repr(self.eng.heal_book) + "|%d" % len(self.eng.spells)
    def _heal_rebuild(self):
        import apex_heals as AH
        e = self.eng
        for w in self.hb_grid.winfo_children(): w.destroy()
        info = {x[2].lower(): (x[3], x[1]) for x in e.spells}
        for c, t in enumerate(("Spell", "Self", "<%", "Party", "<%", "Group", "min#", "")):
            tk.Label(self.hb_grid, text=t, bg=SEC, fg=DIM, font=FONTS).grid(row=0, column=c, padx=2, sticky="w" if c == 0 else "")
        if not e.heal_book:
            tk.Label(self.hb_grid, text="No heal spells yet. Connect and press 'Read spells' (or 'Fill from my spells').", bg=SEC, fg=AMBER, font=FONTS, wraplength=330, justify="left").grid(row=1, column=0, columnspan=8, sticky="w", padx=4, pady=4)
        def bind_chk(parent, i, key):
            var = tk.BooleanVar(value=bool(e.heal_book[i][key]))
            def cmd(): e.heal_book[i][key] = bool(var.get()); self._hb_save(); self._hb_explain()
            tk.Checkbutton(parent, variable=var, command=cmd, bg=SEC, activebackground=SEC, selectcolor=CELL, fg=FG).grid(row=i + 1, column=bind_chk.col, padx=0)
        def bind_num(i, key, lo, hi, col, width=3):
            var = tk.StringVar(value=str(e.heal_book[i][key]))
            def typed(*_a):
                t = var.get().strip()
                if t.isdigit(): e.heal_book[i][key] = max(lo, min(hi, int(t))); self._hb_save(); self._hb_explain()
            ent = tk.Entry(self.hb_grid, textvariable=var, width=width, bg=CELL, fg="white", insertbackground="white", relief="flat", justify="center"); ent.grid(row=i + 1, column=col, padx=2, pady=1)
            var.trace_add("write", typed)
        for i, b in enumerate(e.heal_book):
            name, cost = info.get(b["code"], ("not in your spell list", 0))
            tk.Label(self.hb_grid, text="%s %s%s" % (b["code"], name.replace("healing", "heal")[:9], (" (%d)" % cost) if cost else ""), bg=SEC, fg=FG if b["code"] in info else RED, font=FONTS, anchor="w", width=15).grid(row=i + 1, column=0, sticky="w", padx=2)
            for col, key in ((1, "self_use"), (3, "party_use"), (5, "group")):
                bind_chk.col = col; bind_chk(self.hb_grid, i, key)
            bind_num(i, "self_below", 1, 100, 2); bind_num(i, "party_below", 1, 100, 4); bind_num(i, "group_min", 1, 6, 6, 3)
            tk.Button(self.hb_grid, text="×", command=lambda k=i: self._hb_del(k), bg=OFF, fg="white", relief="flat", bd=0, padx=4, font=FONTS).grid(row=i + 1, column=7, padx=2)
        have = {b["code"] for b in e.heal_book}
        opts = ["%s  %s (%d mana)" % (x[2], x[3], x[1]) for x in sorted(e.spells, key=lambda x: (not AH.is_heal_name(x[3]), x[1])) if x[2].lower() not in have]
        self.hb_add["values"] = opts; self.hb_add_var.set(opts[0] if opts else "")
        self._heal_sig = repr(e.heal_book) + "|%d" % len(e.spells); self._hb_explain()
    def _hb_add(self):
        import apex_heals as AH
        v = self.hb_add_var.get().strip()
        if not v: return
        code = v.split(" ")[0].lower(); nm = next((x[3] for x in self.eng.spells if x[2].lower() == code), "")
        row = AH.clean({"code": code, "self_use": True, "self_below": 100, "party_use": False, "party_below": 50, "group": AH.is_group_name(nm), "group_min": 2})
        if row: self.eng.heal_book.append(row); self.save(); self._heal_rebuild()
    def _hb_del(self, i):
        if 0 <= i < len(self.eng.heal_book): del self.eng.heal_book[i]; self.save(); self._heal_rebuild()
    def _hb_fill(self):
        import apex_heals as AH
        have = {b["code"] for b in self.eng.heal_book}
        for r in AH.default_book(self.eng.spells, self.eng):
            if r["code"] not in have: self.eng.heal_book.append(r)
        self.save(); self._heal_rebuild()
        if not self.eng.spells: self.eng.say("No spell list yet: press 'Read spells' while connected.")
    def _hb_reset(self):
        import apex_heals as AH
        if messagebox.askyesno("Heal spells", "Rebuild the table from your spell list and the old single-spell settings?", parent=self):
            self.eng.heal_book = AH.default_book(self.eng.spells, self.eng); self.save(); self._heal_rebuild()
    def _hb_explain(self):
        import apex_heals as AH
        try:
            a, b, c = (int(v.get()) for v in self.hb_t)
            self.hb_out.config(text=AH.explain(self.eng.heal_book, self.eng.spells, a, b, c))
        except Exception: self.hb_out.config(text="Type numbers in the three boxes.")
    def _heal_sync(self):
        """The table changed behind the panel's back (built from your spell list, loaded): redraw it."""
        if getattr(self, "_heal_sig", None) is None: return
        if repr(self.eng.heal_book) + "|%d" % len(self.eng.spells) != self._heal_sig: self._heal_rebuild()
    def _page_buffs(self, fr): self._form(fr, "Buffs", BUFF_FIELDS); self._form(fr, "Cures & keep-alive", CURE_FIELDS)
    def _page_safety(self, fr): self._form(fr, "Safety & pacing", SAFETY_FIELDS)

    def _bar(self, parent, label):
        row = tk.Frame(parent, bg=BG); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text=label, bg=BG, fg=FG, width=5, anchor="w", font=FONTB).pack(side="left")
        c = tk.Canvas(row, height=16, bg=CELL, highlightthickness=0); c.pack(side="left", fill="x", expand=True)
        rect = c.create_rectangle(0, 0, 0, 16, fill=GREEN, outline="")
        txt = c.create_text(6, 8, text="", anchor="w", fill="white", font=FONTS)
        return c, rect, txt

    def _page_monitor(self, fr):
        self.hp_bar = self._bar(fr, "HP"); self.mp_bar = self._bar(fr, "MANA")
        box = tk.LabelFrame(fr, text=" Right now ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4); box.columnconfigure(1, weight=1)
        self.mon_vars = {}
        for i, (k, label) in enumerate((("room", "Room"), ("where", "Where am I"), ("exits", "Exits"), ("mons", "Monsters"), ("mode", "Mode"))):
            tk.Label(box, text=label, bg=SEC, fg=DIM, anchor="nw", font=FONT).grid(row=i, column=0, sticky="nw", padx=6, pady=1)
            sv = tk.StringVar(value="-"); self.mon_vars[k] = sv
            tk.Label(box, textvariable=sv, bg=SEC, fg=FG, anchor="w", justify="left", wraplength=250, font=FONT).grid(row=i, column=1, sticky="w", pady=1)
        ch = tk.LabelFrame(fr, text=" Character ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        ch.pack(fill="x", padx=6, pady=4); ch.columnconfigure(1, weight=1)
        self.char_vars = []
        for i in range(7):
            a, b = tk.StringVar(value=""), tk.StringVar(value="")
            tk.Label(ch, textvariable=a, bg=SEC, fg=DIM, anchor="w", font=FONT).grid(row=i, column=0, sticky="w", padx=6, pady=1)
            tk.Label(ch, textvariable=b, bg=CELL, fg=FG, anchor="w", font=FONT).grid(row=i, column=1, sticky="ew", padx=6, pady=1)
            self.char_vars.append((a, b))
        tk.Button(ch, text="Update (st, i, exp)", command=self._update_char, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS).grid(row=7, column=1, sticky="e", padx=6, pady=3)
        st = tk.LabelFrame(fr, text=" Session ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        st.pack(fill="x", padx=6, pady=4); st.columnconfigure(1, weight=1)
        self.stat_vars = []
        for i in range(8):
            a, b = tk.StringVar(value=""), tk.StringVar(value="")
            tk.Label(st, textvariable=a, bg=SEC, fg=DIM, anchor="w", font=FONT).grid(row=i, column=0, sticky="w", padx=6, pady=1)
            tk.Label(st, textvariable=b, bg=CELL, fg=FG, anchor="w", font=FONT).grid(row=i, column=1, sticky="ew", padx=6, pady=1)
            self.stat_vars.append((a, b))
        tk.Button(st, text="Reset", command=self.reset_stats, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS).grid(row=8, column=1, sticky="e", padx=6, pady=3)

    def _update_char(self):
        if not self.app.sock: self.eng.say("Connect first."); return
        self.send("st"); self.send("i"); self.send("exp")
    def reset_stats(self):
        e = self.eng; e.hits = e.misses = e.dmg_done = e.dmg_taken = e.kills = e.exp = e.spell_dmg = 0; e.t0 = None; e.reset_rates(); self.refresh_now()

    def _page_script(self, fr):
        e, lib = self.eng, self.lib
        regions = lib.regions(); self.regions = regions; names = list(regions)
        if not names:
            tk.Label(fr, text="No .mp files found.\nPut them in the Default folder next to ApexForge.py.", bg=BG, fg=FG, justify="left").pack(padx=8, pady=12)
            return
        top = tk.Frame(fr, bg=BG); top.pack(fill="x", padx=6, pady=(4, 2))
        tk.Label(top, text="Region", bg=BG, fg=FG, font=FONT).pack(side="left")
        self.reg_var = tk.StringVar(value=names[0])
        rc = ttk.Combobox(top, textvariable=self.reg_var, values=names, state="readonly", width=24); rc.pack(side="left", padx=4)
        top2 = tk.Frame(fr, bg=BG); top2.pack(fill="x", padx=6, pady=2)
        self.kind_var = tk.StringVar(value="All")
        kc = ttk.Combobox(top2, textvariable=self.kind_var, values=["All", "Hunt loops", "Travel paths"], state="readonly", width=12); kc.pack(side="left", padx=(0, 4))
        kc.bind("<<ComboboxSelected>>", lambda _e: self._refill())
        tk.Label(top2, text="Filter", bg=BG, fg=FG, font=FONT).pack(side="left")
        self.flt_var = tk.StringVar()
        tk.Entry(top2, textvariable=self.flt_var, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left", fill="x", expand=True, padx=4)
        mid = tk.Frame(fr, bg=BG); mid.pack(fill="both", expand=True, padx=6, pady=2)
        self.lb = tk.Listbox(mid, exportselection=False, height=11, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        sb = tk.Scrollbar(mid, command=self.lb.yview); self.lb.config(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        self.shown = []
        self.detail = tk.Label(fr, text="Click a script to see what it does.", bg=SEC, fg=FG, justify="left", anchor="nw", wraplength=330, font=FONTS)
        self.detail.pack(fill="x", padx=6, pady=3, ipady=3)
        r1 = tk.Frame(fr, bg=BG); r1.pack(fill="x", padx=6, pady=2)
        tk.Label(r1, text="Starting room (optional)", bg=BG, fg=FG, font=FONT).pack(side="left")
        self.here_var = tk.StringVar(value="(find my place automatically)")
        self.here = ttk.Combobox(r1, textvariable=self.here_var, state="readonly", width=30); self.here.pack(side="left", padx=4)
        self.roomids = {}
        r2 = tk.Frame(fr, bg=BG); r2.pack(fill="x", padx=6, pady=2)
        self.force_var, self.loop_var = tk.BooleanVar(value=False), tk.BooleanVar(value=True)
        for text, var in (("Force start", self.force_var), ("Repeat loops", self.loop_var)):
            tk.Checkbutton(r2, text=text, variable=var, bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG, font=FONTS).pack(side="left", padx=4)
        tg = tk.Frame(fr, bg=BG); tg.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(tg, text="Teleport (sys goto)", bg=BG, fg=DIM if "DIM" in globals() else FG, font=FONTS).pack(anchor="w")
        tr = tk.Frame(tg, bg=BG); tr.pack(fill="x")
        for i, nm in enumerate(("NEWHAVEN", "SILVERMERE", "RHUDAUR", "KHAZARAD", "LOSTCITY", "SUPPORT")):
            tk.Button(tr, text=nm.title(), command=lambda n=nm: self.send("sys goto " + n.lower()), bg=CELL, fg=FG, relief="flat", bd=0, font=FONTS, padx=4).grid(row=i // 3, column=i % 3, sticky="ew", padx=1, pady=1)
            tr.grid_columnconfigure(i % 3, weight=1)
        tk.Button(fr, text="\u25B6  RUN THIS SCRIPT  (finds where you are, walks there, then loops)", command=self.run_current, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTB, pady=6).pack(fill="x", padx=6, pady=(6, 2))
        self.run_note = tk.Label(fr, text="Works from any room the maps know. If two rooms share a name it takes a step or two to tell which one you are in.", bg=BG, fg=FG, justify="left", anchor="w", wraplength=330, font=FONTS); self.run_note.pack(fill="x", padx=6)
        tk.Button(fr, text="Just select it (don't start)", command=self.select_current, bg=AMBER, fg="black", relief="flat", bd=0, font=FONTS, pady=2).pack(fill="x", padx=6, pady=(2, 2))
        gb = tk.Frame(fr, bg=BG); gb.pack(fill="x", padx=6, pady=2)
        tk.Button(gb, text="Go there & hunt", command=lambda: self._go("hunt"), bg=GREEN, fg="white", relief="flat", bd=0, font=FONTB, pady=3).pack(side="left", fill="x", expand=True, padx=1)
        tk.Button(gb, text="Travel to end", command=lambda: self._go("travel"), bg=BLUE, fg="white", relief="flat", bd=0, font=FONTB, pady=3).pack(side="left", fill="x", expand=True, padx=1)
        tk.Button(gb, text="I am here", command=self._anchor, bg=CELL, fg=FG, relief="flat", bd=0, font=FONTS, pady=3, padx=6).pack(side="left", padx=1)
        gn = tk.Frame(fr, bg=BG); gn.pack(fill="x", padx=6, pady=2)
        tk.Label(gn, text="Go to room named", bg=BG, fg=FG, font=FONT).pack(side="left")
        self.goname = tk.StringVar()
        ge = tk.Entry(gn, textvariable=self.goname, bg=CELL, fg="white", insertbackground="white", relief="flat"); ge.pack(side="left", fill="x", expand=True, padx=4)
        ge.bind("<Return>", lambda _e: self._go("named"))
        tk.Button(gn, text="Go", command=lambda: self._go("named"), bg=BLUE, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left")
        self._start_args = lambda: dict(current=self.roomids.get(self.here_var.get()), loop=self.loop_var.get(), force=self.force_var.get())
        rc.bind("<<ComboboxSelected>>", lambda _e: (self._refill(), self._fill_rooms()))
        self.flt_var.trace_add("write", lambda *_a: self._refill())
        self.lb.bind("<<ListboxSelect>>", lambda _e: self._show_detail())
        self.lb.bind("<Double-Button-1>", lambda _e: self.select_current())
        self._refill(); self._fill_rooms()

    def _refill(self):
        self.lb.delete(0, "end"); self.shown = []
        f = self.flt_var.get().lower()
        for pf in self.regions.get(self.reg_var.get(), []):
            start = pf.start_hdr[2] if pf.start_hdr and len(pf.start_hdr) > 2 else ""
            if f and f not in pf.label.lower() and f not in start.lower(): continue
            k = self.kind_var.get()
            if (k == "Hunt loops" and not pf.is_loop) or (k == "Travel paths" and pf.is_loop): continue
            self.shown.append(pf)
            self.lb.insert("end", "%s %s   %s" % ("↻" if pf.is_loop else "→", pf.label, AP.clean_name(start)))
    def _fill_rooms(self):
        self.roomids = {}; items = ["(find my place automatically)"]
        for r in self.lib.rooms.values():
            if r.region == self.reg_var.get(): items.append(AP.clean_name(r.name)); self.roomids[AP.clean_name(r.name)] = r.rid
        self.here["values"] = items; self.here_var.set(items[0])
    def _current(self):
        sel = self.lb.curselection()
        return self.shown[sel[0]] if sel else None
    def _show_detail(self):
        pf = self._current()
        if not pf: return
        d = AP.describe(self.lib, pf); extra = []
        if d["specials"]: extra.append("%d special step(s) (doors, levers, searches, commands)" % d["specials"])
        if d["party"]: extra.append("%d party command(s), run solo" % d["party"])
        self.detail.config(text="%s\nFrom: %s\nTo: %s\n%s, %d steps%s%s" % (
            pf.label, d["start"], d["end"], "LOOP - repeats forever" if d["loop"] else "ONE-WAY - stops at the end", d["steps"],
            ("\n" + "; ".join(extra)) if extra else "", ("\nYou must carry: " + d["items"]) if d["items"] else ""))
    def _go(self, what):
        e = self.eng
        if not self.app.sock: e.say("Connect first."); return
        pf = self._current() or e.selected
        try:
            if what == "named": ok = e.go_named(self.goname.get())
            elif pf is None: e.say("Pick a script first."); return
            elif what == "hunt": e.select(pf); ok = e.go_hunt(pf)
            else: ok = e.go_travel(pf)
            if ok is False: e.say("Could not start that trip (see the Log page).")
        except Exception as ex: e.say("Travel error: %s" % ex)
        self.refresh_now()
    def _anchor(self):
        rid = self.roomids.get(self.here_var.get())
        if rid: self.eng.set_anchor(rid)
        else: self.eng.say("Pick the room you are standing in from the 'I am in' list first.")
        self.refresh_now()
    def select_current(self):
        pf = self._current()
        if pf: self.eng.select(pf); self.refresh_now()

    def _page_loot(self, fr):
        self._form(fr, "Loot & search", LOOT_FIELDS)
        box = tk.LabelFrame(fr, text=" Loot sites (rooms with something left behind) ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        self.site_lb = tk.Listbox(box, exportselection=False, height=9, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        self.site_lb.pack(fill="both", expand=True, padx=6, pady=4)
        tk.Button(box, text="Clear list", command=self._clear_sites, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(anchor="e", padx=6, pady=(0, 4))
        self._site_keys = None; self._fill_sites()
    def _page_party(self, fr):
        tk.Label(fr, text="Which spells heal teammates, and at what HP, is set on the Healing page (heal spell table).", bg=BG, fg=DIM, font=FONTS, wraplength=340, justify="left", anchor="w").pack(fill="x", padx=8, pady=(6, 0))
        self._form(fr, "Party", PARTY_FIELDS)
        box = tk.LabelFrame(fr, text=" Party (from the game's 'par' list) ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        self.party_state = tk.Label(box, text="", bg=SEC, fg=AMBER, font=FONTS, wraplength=330, justify="left", anchor="w")
        self.party_state.pack(fill="x", padx=6, pady=(4, 0))
        self.party_lb = tk.Listbox(box, exportselection=False, height=6, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        self.party_lb.pack(fill="both", expand=True, padx=6, pady=4)
        row = tk.Frame(box, bg=SEC); row.pack(fill="x", padx=6, pady=(0, 4))
        self.invite_var = tk.StringVar()
        tk.Entry(row, textvariable=self.invite_var, width=12, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left", padx=2)
        tk.Button(row, text="Invite", command=self._invite, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left", padx=2)
        tk.Button(row, text="Refresh (par)", command=lambda: self.send("par"), bg=BLUE, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="right", padx=2)
        self.reinv = tk.LabelFrame(fr, text=" Left the party? Click to invite them back ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        self.reinv.pack(fill="x", padx=6, pady=4)
        self._reinv_keys = None; self._party_rows = None; self._fill_party()
    def _invite(self):
        n = self.invite_var.get().strip()
        if n: self.send("invite " + n); self.invite_var.set("")
    def _fill_party(self):
        p = getattr(self.eng, "party", None)
        try: self.party_state.config(text=p.status(self.eng.now()) if p is not None else "Party module not loaded.")
        except Exception: pass
        rows = []
        if p is not None:
            t = self.eng.now()
            stale = "" if p.fresh(t) else "   (list is old: turn Party support ON or press Refresh)"
            rows = ["%-22s %-8s HP %3d%%  MP %3d%%  %s %s" % (n[:22], c[:8], h, m, r, g) for (n, c, h, m, r, g) in p.rows(t)]
            if rows and stale: rows.append(stale)
        try: self._fill_reinvite()
        except Exception as ex: self.eng.say("panel: %s" % ex)
        if rows == self._party_rows: return
        self._party_rows = rows; self.party_lb.delete(0, "end")
        for r in rows or ["No party list yet. Type 'par' in the game."]: self.party_lb.insert("end", r)
    def _fill_reinvite(self):
        p = getattr(self.eng, "party", None)
        miss = p.missing(self.eng.now()) if p is not None else []
        keys = [k for k, _f in miss]
        if keys == self._reinv_keys: return
        self._reinv_keys = keys
        for w in self.reinv.winfo_children(): w.destroy()
        if not miss:
            tk.Label(self.reinv, text="Nobody to re-invite right now (shows people you have partied with who are in this room but not in your party).", bg=SEC, fg=DIM, font=FONTS, wraplength=320, justify="left").pack(anchor="w", padx=6, pady=4)
            return
        for k, full in miss:
            tk.Button(self.reinv, text="Invite %s" % full.split()[0], command=lambda n=k: p.invite(n, self.eng.now()), bg=GREEN, fg="white", relief="flat", bd=0, font=FONTS, padx=8, pady=2).pack(side="left", padx=4, pady=4)
    def _page_outfit(self, fr):
        try: import apex_outfit as OF
        except Exception as ex:
            tk.Label(fr, text="apex_outfit.py / apex_itemdb.py not found next to the client (%s)." % ex, bg=BG, fg=FG, wraplength=340, justify="left").pack(padx=8, pady=12); return
        self._OF = OF
        box = tk.LabelFrame(fr, text=" Outfitter: best gear from your game data (suggests only, never sends anything) ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4)
        ch = getattr(self.eng, "char", {}) or {}
        self.of_class = tk.StringVar(value=ch.get("class") if ch.get("class") in OF.CLASS_RULES else "Cleric")
        self.of_level = tk.StringVar(value=str(ch.get("level", "")))
        self.of_str = tk.StringVar(value="")
        self.of_goal = tk.StringVar(value=OF.GOALS[0])
        for i, (label, var, vals) in enumerate((("Class", self.of_class, list(OF.CLASS_RULES)), ("Level", self.of_level, None),
                                                ("Strength", self.of_str, None), ("Weapon goal", self.of_goal, list(OF.GOALS)))):
            tk.Label(box, text=label, bg=SEC, fg=FG, font=FONT).grid(row=i, column=0, sticky="w", padx=6, pady=2)
            if vals: ttk.Combobox(box, textvariable=var, values=vals, state="readonly", width=20).grid(row=i, column=1, sticky="w", padx=4, pady=2)
            else: tk.Entry(box, textvariable=var, width=8, bg=CELL, fg="white", insertbackground="white", relief="flat").grid(row=i, column=1, sticky="w", padx=4, pady=2)
        tk.Label(box, text="Level and Strength may be left empty (= no limit). Class and level fill in from `st` when known.", bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left").grid(row=4, column=0, columnspan=2, sticky="w", padx=6)
        tk.Button(box, text="Find best gear", command=self._outfit_go, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTS, padx=10, pady=3).grid(row=5, column=0, columnspan=2, sticky="w", padx=6, pady=6)
        out = tk.Frame(fr, bg=BG); out.pack(fill="both", expand=True, padx=6, pady=4)
        self.of_text = tk.Text(out, height=18, wrap="word", bg=CELL, fg=FG, relief="flat", font=FONTS)
        sb = tk.Scrollbar(out, command=self.of_text.yview); self.of_text.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.of_text.pack(side="left", fill="both", expand=True)
        self._of_db = None
    def _outfit_go(self):
        OF = self._OF; e = self.eng
        def say(msg):
            self.of_text.config(state="normal"); self.of_text.delete("1.0", "end"); self.of_text.insert("end", msg); self.of_text.config(state="normal")
        try:
            if self._of_db is None:
                import apex_itemdb as ID
                root = getattr(e, "default_root", "") or ""
                path = OF.find_items_md(root, getattr(e, "world_profile", "stock")) if root else ""
                if not path: say("Items.md not found. Put it in the Default\\stock folder next to ApexForge.py."); return
                self._of_db = OF.clean_shops(ID.load(path)); self._of_path = path
            num = lambda v: int(v.strip()) if v.strip().isdigit() else 0
            say(OF.report(self._of_db, self.of_class.get(), num(self.of_level.get()), num(self.of_str.get()), self.of_goal.get()))
        except Exception as ex:
            say("Outfitter error: %s" % ex)
    def _page_map(self, fr):
        box = tk.LabelFrame(fr, text=" Map pop-out ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4)
        tk.Label(box, text="Opens a separate window with the map around you. It follows you room to room while you walk or run a script. Click a room and press Go there to travel; drag to pan, +/- to zoom. Gold B = bank, green S = shop, orange $ = a loot site you collected.",
                 bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left").pack(anchor="w", padx=6, pady=4)
        tk.Button(box, text="Open map window", command=self._open_map, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTB, padx=10, pady=4).pack(anchor="w", padx=6, pady=6)
        self.map_note = tk.Label(box, text="", bg=SEC, fg=AMBER, font=FONTS, wraplength=330, justify="left"); self.map_note.pack(anchor="w", padx=6, pady=(0, 6))
    def _open_map(self):
        try:
            import apex_map
            apex_map.open_map(self.eng, self.winfo_toplevel()); self.map_note.config(text="")
        except Exception as ex: self.map_note.config(text="Could not open the map: %s" % ex)
    def _page_chat(self, fr):
        box = tk.LabelFrame(fr, text=" Chat window ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="x", padx=6, pady=4)
        tk.Label(box, text="A separate window that collects tells, says, gossips, yells and broadcasts in one place, with its own input line. What you type there is only ever sent as chat, so it can't disturb a running script, and combat text can't push messages out of sight.",
                 bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left").pack(anchor="w", padx=6, pady=4)
        tk.Button(box, text="Open chat window", command=self._open_chat, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTB, padx=10, pady=4).pack(anchor="w", padx=6, pady=6)
        self.chat_note = tk.Label(box, text="", bg=SEC, fg=AMBER, font=FONTS, wraplength=330, justify="left"); self.chat_note.pack(anchor="w", padx=6, pady=(0, 6))
    def _open_chat(self):
        try:
            import apex_chat
            apex_chat.open_chat(self.eng, self.winfo_toplevel()); self.chat_note.config(text="")
        except Exception as ex: self.chat_note.config(text="Could not open chat: %s" % ex)
    def _page_quests(self, fr):
        box = tk.LabelFrame(fr, text=" Quest journal ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        row = tk.Frame(box, bg=SEC); row.pack(fill="x", padx=6, pady=(4, 2))
        self.q_all = tk.IntVar(value=0)
        tk.Checkbutton(row, text="Show every quest (not just ones for your level and class)", variable=self.q_all, command=self._fill_quests, bg=SEC, fg=FG, selectcolor=CELL, activebackground=SEC, font=FONTS).pack(side="left")
        self.q_lb = tk.Listbox(box, exportselection=False, height=9, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        self.q_lb.pack(fill="x", padx=6, pady=2)
        try: self.q_lb.bind("<<ListboxSelect>>", lambda _e: self._show_quest())
        except Exception: pass
        row2 = tk.Frame(box, bg=SEC); row2.pack(fill="x", padx=6, pady=2)
        for label, st, col in (("To do", "todo", GREY), ("In progress", "doing", AMBER), ("Done", "done", GREEN)):
            tk.Button(row2, text=label, command=lambda s_=st: self._set_quest(s_), bg=col, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left", padx=2)
        self.q_text = tk.Text(box, height=11, wrap="word", bg=CELL, fg=FG, relief="flat", font=FONTS)
        self.q_text.pack(fill="both", expand=True, padx=6, pady=4)
        self._q_ids = []; self._fill_quests()
    def _fill_quests(self):
        e = self.eng; qs = getattr(e, "quests", None)
        self.q_lb.delete(0, "end"); self._q_ids = []
        if qs is None: self.q_text.delete("1.0", "end"); self.q_text.insert("end", "The quest journal (apex_quests.py) is not loaded."); return
        lvl = int(e.char.get("level") or 0); cls = e.char.get("class") or ""
        for q in qs.all():
            if not self.q_all.get() and lvl and not qs.eligible(q, lvl, cls): continue
            mark = {"done": "DONE ", "doing": "...  ", "todo": "     "}[qs.status(q["id"])]
            self.q_lb.insert("end", "%s L%-2s %s" % (mark, q["level"], q["name"])); self._q_ids.append(q["id"])
    def _show_quest(self):
        qs = getattr(self.eng, "quests", None); sel = self.q_lb.curselection()
        if qs is None or not sel: return
        q = qs.get(self._q_ids[sel[0]])
        self.q_text.delete("1.0", "end"); self.q_text.insert("end", qs.describe(q) if q else "")
    def _set_quest(self, st):
        qs = getattr(self.eng, "quests", None); sel = self.q_lb.curselection()
        if qs is None or not sel: return
        qs.set(self._q_ids[sel[0]], st); i = sel[0]; self._fill_quests(); self.q_lb.selection_set(i); self._show_quest()
    def _page_why(self, fr):
        box = tk.LabelFrame(fr, text=" Why didn't it attack...? ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        tk.Label(box, text="Type part of a monster's name and press Ask. It tells you the exact rule that kept it from being attacked.", bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left").pack(anchor="w", padx=6, pady=(4, 2))
        row = tk.Frame(box, bg=SEC); row.pack(fill="x", padx=6, pady=2)
        self.why_var = tk.StringVar()
        ent = tk.Entry(row, textvariable=self.why_var, width=22, bg=CELL, fg="white", insertbackground="white", relief="flat"); ent.pack(side="left", padx=2)
        tk.Button(row, text="Ask", command=self._why_go, bg=GREEN, fg="white", relief="flat", bd=0, font=FONTS, padx=10).pack(side="left", padx=4)
        tk.Button(row, text="Show all skipped", command=lambda: self._why_go(True), bg=BLUE, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left", padx=2)
        try: ent.bind("<Return>", lambda _e: self._why_go())
        except Exception: pass
        self.why_text = tk.Text(box, height=16, wrap="word", bg=CELL, fg=FG, relief="flat", font=FONTS)
        self.why_text.pack(fill="both", expand=True, padx=6, pady=4)
    def _why_go(self, everything=False):
        e = self.eng
        try:
            if everything:
                t = e.now(); lines = ["%s: %s (%d s ago)" % (k, w, t - tt) for k, (w, tt) in sorted(e.skips.items(), key=lambda kv: -kv[1][1])] or ["Nothing has been skipped yet."]
            else: lines = e.why_not(self.why_var.get())
        except Exception as ex: lines = ["error: %s" % ex]
        self.why_text.delete("1.0", "end"); self.why_text.insert("end", "\n\n".join(lines))
    def _page_items(self, fr):
        self._form(fr, "Items: take / sell / leave", ITEM_FIELDS)
        self._bank_pick_box(fr)
        box = tk.LabelFrame(fr, text=" Items you have seen (rule, name) ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        self.item_lb = tk.Listbox(box, exportselection=False, selectmode="extended", height=12, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        self.item_lb.pack(fill="both", expand=True, padx=6, pady=4)
        row = tk.Frame(box, bg=SEC); row.pack(fill="x", padx=6, pady=(0, 4))
        for label, rule, col in (("Take", "take", GREEN), ("Sell", "sell", AMBER), ("Leave", "leave", RED), ("Default", "", GREY)):
            tk.Button(row, text=label, command=lambda r=rule: self._set_item_rule(r), bg=col, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left", padx=2)
        tk.Button(row, text="Sell now", command=self._sell_now, bg=BLUE, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="right", padx=2)
        tk.Button(row, text="Bank now", command=self._bank_now, bg=BLUE, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="right", padx=2)
        self._item_rows = None; self._fill_items()
    AUTO_BANK_TXT = "(nearest bank - automatic)"
    def _bank_titles(self):
        e = self.eng; out = []
        try:
            if e.nav():
                for n in e.net.find_named("bank", limit=0):
                    nm = e.net.name(n) or ""
                    if re.search(r"\bbank\b", nm.lower()) and nm not in out: out.append(nm)
        except Exception: pass
        return sorted(out, key=str.lower)
    def _bank_pick_box(self, fr):
        from tkinter import ttk
        box = tk.LabelFrame(fr, text=" Choose the bank ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); box.pack(fill="x", padx=6, pady=4)
        row = tk.Frame(box, bg=SEC); row.pack(fill="x", padx=6, pady=4)
        self._bank_cb = ttk.Combobox(row, state="readonly", width=34); self._bank_cb.pack(side="left")
        tk.Button(row, text="Refresh list", command=self._bank_fill, bg=GREY, fg="white", relief="flat", bd=0, font=FONTS, padx=8).pack(side="left", padx=4)
        self._bank_cb.bind("<<ComboboxSelected>>", lambda _e: self._bank_chosen())
        tk.Label(box, text="Every room on the map with 'bank' in its name. Pick one to always use it, or the first entry to let the client choose the nearest.", bg=SEC, fg=DIM, font=FONTS, wraplength=320, justify="left").pack(anchor="w", padx=6, pady=(0, 4))
        self._bank_fill()
    def _bank_fill(self):
        vals = [self.AUTO_BANK_TXT] + self._bank_titles(); self._bank_cb.config(values=vals)
        cur = (self.eng.bank_name or "").strip(); self._bank_cb.set(cur if cur in vals else (self.AUTO_BANK_TXT if not cur else cur))
    def _bank_chosen(self):
        v = self._bank_cb.get(); name = "" if v == self.AUTO_BANK_TXT else v
        self._set("bank_name", name)
        try: self.vars["bank_name"][0].set(name)
        except Exception: pass
        self.eng.say("Bank: %s." % (name or "the nearest bank on the map (automatic)"))
    def _fill_items(self):
        rows = sorted(self.eng.items.items())
        if rows == self._item_rows: return
        self._item_rows = rows; sel = {self.item_lb.get(i) for i in self.item_lb.curselection()}
        self.item_lb.delete(0, "end")
        for k, r in rows: self.item_lb.insert("end", "%-7s %s" % ((r or "default").upper(), k))
    def _set_item_rule(self, rule):
        for i in self.item_lb.curselection():
            name = self.item_lb.get(i)[8:]
            if name in self.eng.items: self.eng.items[name] = rule
        self.save(); self._item_rows = None; self._fill_items()
    def _bank_now(self):
        self.eng.bank_now = True; self.eng.say("Bank now: will go to %s at the next quiet moment (needs a script walking and Auto-bank ON)." % (self.eng.bank_name or "the bank"))
    def _sell_now(self):
        self.eng.sell_now = True; self.eng.say("Sell now: will go to %s at the next quiet moment (needs a script walking and Auto-sell ON)." % self.eng.sell_shop)
    def _fill_sites(self):
        rows = ["%s: %s" % (room, "; ".join("%s (%s)" % kv for kv in items.items())) for room, items in sorted(self.eng.sites.items())]
        if rows == self._site_keys: return
        self._site_keys = rows; self.site_lb.delete(0, "end")
        for r in rows: self.site_lb.insert("end", r)
    def _clear_sites(self):
        self.eng.sites.clear(); self.eng.on_sites(); self._fill_sites()

    # ---- Servers: the saved BBS list and the scripted logins
    def rebuild_script_page(self, lib):
        """Another server's map pack was loaded: rebuild the Script page (and the Map page's room list) from it."""
        self.lib = lib
        fr = self.pages["script"]
        for w in fr.winfo_children(): w.destroy()
        try: self._page_script(fr)
        except Exception as ex: tk.Label(fr, text="This page failed to build: %s" % ex, bg=BG, fg=RED, wraplength=340).pack(padx=8, pady=12)

    def _servers_changed(self):
        try: self._sv_fill(); self._sv_status()
        except Exception: pass
        try: self.on_servers()
        except Exception: pass

    def _page_servers(self, fr):
        import apex_servers as SV
        mgr = self.servers
        if mgr is None:
            tk.Label(fr, text="The server list could not be loaded (apex_servers.py missing?).", bg=BG, fg=RED, wraplength=340).pack(padx=8, pady=12); return
        book = mgr.book; self.sv_i = None
        self.sv_state = tk.Label(fr, text="", bg=SEC, fg=FG, anchor="w", justify="left", wraplength=350, font=FONTS, pady=3); self.sv_state.pack(side="bottom", fill="x", padx=6, pady=(2, 4))
        nb = ttk.Notebook(fr); nb.pack(fill="both", expand=True, padx=4, pady=4)
        t1, t2 = tk.Frame(nb, bg=BG), tk.Frame(nb, bg=BG); nb.add(t1, text="  Servers  "); nb.add(t2, text="  Character slots  "); self.sv_nb = nb
        def entry(parent, var, width=None, show=None):
            e_ = tk.Entry(parent, textvariable=var, bg=CELL, fg="white", insertbackground="white", relief="flat", show=show or "")
            if width: e_.config(width=width)
            return e_
        def row(parent, label):
            r = tk.Frame(parent, bg=BG); r.pack(fill="x", padx=6, pady=2)
            tk.Label(r, text=label, bg=BG, fg=FG, font=FONT, width=11, anchor="w").pack(side="left"); return r
        # --- tab 1: servers
        tk.Label(t1, text="Servers / BBSs you play on", bg=BG, fg=FG, font=FONTB, anchor="w").pack(fill="x", padx=6, pady=(6, 2))
        self.sv_lb = tk.Listbox(t1, exportselection=False, height=6, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT); self.sv_lb.pack(fill="x", padx=6)
        self.sv_lb.bind("<<ListboxSelect>>", lambda _e: self._sv_pick())
        b = tk.Frame(t1, bg=BG); b.pack(fill="x", padx=6, pady=4)
        tk.Button(b, text="+ New server", command=self._sv_new, bg=GREEN, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left")
        tk.Button(b, text="Delete", command=self._sv_delete, bg=OFF, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left", padx=4)
        self.sv_name, self.sv_host, self.sv_port, self.sv_prof = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar()
        entry(row(t1, "Name"), self.sv_name).pack(side="left", fill="x", expand=True)
        r = row(t1, "Host / IP"); entry(r, self.sv_host).pack(side="left", fill="x", expand=True)
        r = row(t1, "Port"); entry(r, self.sv_port, 8).pack(side="left")
        r = row(t1, "Is this a"); pc = ttk.Combobox(r, textvariable=self.sv_prof, values=[l for _k, l in SV.PROFILES], state="readonly", width=34); pc.pack(side="left")
        tk.Label(t1, text="The type loads the right maps, scripts, items and messages for that server, and keeps its learned rooms in a separate file so servers never mix.",
                 bg=BG, fg=DIM, font=FONTS, wraplength=340, justify="left", anchor="w").pack(fill="x", padx=6, pady=2)
        self.sv_learned = tk.Label(t1, text="", bg=BG, fg=DIM, font=FONTS, anchor="w"); self.sv_learned.pack(fill="x", padx=6)
        tk.Button(t1, text="Save server", command=self._sv_save, bg=AMBER, fg="black", relief="flat", bd=0, font=FONTB, pady=3).pack(fill="x", padx=6, pady=6)
        # --- tab 2: character slots
        # the slot form is taller than the panel: it scrolls, and the buttons stay pinned at the bottom
        bb = tk.Frame(t2, bg=BG); bb.pack(side="bottom", fill="x", padx=6, pady=6)
        tk.Button(bb, text="Save slot", command=self._sl_save, bg=AMBER, fg="black", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left")
        tk.Button(bb, text="▶ Connect", command=lambda: self._sl_connect(False), bg=GREEN, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left", padx=4)
        tk.Button(bb, text="Test login", command=lambda: self._sl_connect(True), bg=BLUE, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left")
        tk.Button(bb, text="■ Stop", command=lambda: mgr.cancel("stopped by you"), bg=OFF, fg="white", relief="flat", bd=0, padx=8, font=FONTB).pack(side="left", padx=4)
        cv = tk.Canvas(t2, bg=BG, highlightthickness=0); sbv = tk.Scrollbar(t2, command=cv.yview); cv.configure(yscrollcommand=sbv.set)
        sbv.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        t2s = tk.Frame(cv, bg=BG); cwin = cv.create_window((0, 0), window=t2s, anchor="nw")
        t2s.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all"))); cv.bind("<Configure>", lambda e: cv.itemconfig(cwin, width=e.width))
        def wheel(e): cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        cv.bind("<Enter>", lambda _e: cv.bind_all("<MouseWheel>", wheel)); cv.bind("<Leave>", lambda _e: cv.unbind_all("<MouseWheel>"))
        self.sl_head = tk.Label(t2s, text="Pick a server on the first tab.", bg=BG, fg=FG, font=FONTB, anchor="w"); self.sl_head.pack(fill="x", padx=6, pady=(6, 2))
        self.sl_var = tk.StringVar(); self.sl_cb = ttk.Combobox(t2s, textvariable=self.sl_var, state="readonly", width=42); self.sl_cb.pack(padx=6, pady=2, anchor="w")
        self.sl_cb.bind("<<ComboboxSelected>>", lambda _e: self._sl_load())
        self.sl_label, self.sl_user, self.sl_pass, self.sl_char = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.StringVar()
        entry(row(t2s, "Slot name"), self.sl_label).pack(side="left", fill="x", expand=True)
        entry(row(t2s, "BBS user"), self.sl_user).pack(side="left", fill="x", expand=True)
        r = row(t2s, "Password"); self.sl_pw_e = entry(r, self.sl_pass, show="*"); self.sl_pw_e.pack(side="left", fill="x", expand=True)
        self.sl_show = tk.BooleanVar(value=False)
        tk.Checkbutton(r, text="show", variable=self.sl_show, command=lambda: self.sl_pw_e.config(show="" if self.sl_show.get() else "*"), bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG, font=FONTS).pack(side="left", padx=2)
        entry(row(t2s, "Character"), self.sl_char).pack(side="left", fill="x", expand=True)
        tr = tk.Frame(t2s, bg=BG); tr.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(tr, text="Login script", bg=BG, fg=FG, font=FONTB).pack(side="left")
        self.tpl_var = tk.StringVar(value=SV.TEMPLATES[0][0])
        ttk.Combobox(tr, textvariable=self.tpl_var, values=[n for n, _t in SV.TEMPLATES], state="readonly", width=22).pack(side="left", padx=4)
        tk.Button(tr, text="Load", command=self._sl_template, bg=OFF, fg="white", relief="flat", bd=0, padx=6, font=FONTS).pack(side="left")
        self.sl_steps = tk.Text(t2s, height=9, bg=CELL, fg=FG, insertbackground="white", relief="flat", font=("Consolas", 9), wrap="none", undo=True); self.sl_steps.pack(fill="x", padx=6, pady=2)
        tk.Label(t2s, text="wait <text> | wait re:<regex> | send <text> | enter | pause <secs> | timeout <secs>.   {user} {pass} {char} are filled in.", bg=BG, fg=DIM, font=FONTS, wraplength=340, justify="left", anchor="w").pack(fill="x", padx=6)
        tk.Label(t2s, text="After login, run (one per line, e.g.  /loop Orcmloop):", bg=BG, fg=FG, font=FONT, anchor="w").pack(fill="x", padx=6, pady=(4, 0))
        self.sl_start = tk.Text(t2s, height=2, bg=CELL, fg=FG, insertbackground="white", relief="flat", font=("Consolas", 9)); self.sl_start.pack(fill="x", padx=6, pady=2)
        self.sl_flags, self.sl_rc, self.sl_rcw = tk.StringVar(), tk.BooleanVar(value=True), tk.StringVar(value="10")
        entry(row(t2s, "Turn on"), self.sl_flags).pack(side="left", fill="x", expand=True)
        tk.Label(t2s, text="attack heal buff loot search move", bg=BG, fg=DIM, font=FONTS).pack(anchor="w", padx=6)
        tk.Checkbutton(t2s, text="Reconnect and log in again if the connection drops ('[Connection closed by remote host.]')", variable=self.sl_rc, bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG, font=FONTS).pack(anchor="w", padx=6)
        rw = tk.Frame(t2s, bg=BG); rw.pack(anchor="w", padx=6, pady=2)
        tk.Label(rw, text="Wait this many minutes first:", bg=BG, fg=FG, font=FONTS).pack(side="left")
        tk.Entry(rw, textvariable=self.sl_rcw, width=5, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left", padx=4)
        self._sv_fill()
        if book.servers: self.sv_lb.selection_set(0); self._sv_pick()

    def _sv_fill(self):
        import apex_servers as SV
        lb = self.sv_lb; keep = lb.curselection(); lb.delete(0, "end")
        for x in self.servers.book.servers:
            used = sum(1 for q in x["slots"] if SV.slot_used(q))
            lb.insert("end", "%s   %s:%s   [%s, %d char%s]" % (x["name"], x["host"], x["port"], x["profile"], used, "" if used == 1 else "s"))
        if keep and keep[0] < lb.size(): lb.selection_set(keep[0])
    def _sv_sel(self):
        sel = self.sv_lb.curselection()
        return sel[0] if sel else None
    def _sv_pick(self):
        import apex_servers as SV
        i = self._sv_sel()
        if i is None: return
        self.sv_i = i; x = self.servers.book.servers[i]
        self.sv_name.set(x["name"]); self.sv_host.set(x["host"]); self.sv_port.set(str(x["port"])); self.sv_prof.set(SV.PROFILE_LABEL[x["profile"]])
        self.sv_learned.config(text="Learned rooms for this server: %s" % x["learned"])
        self.sl_head.config(text="%s  (%s:%s)" % (x["name"], x["host"], x["port"]))
        vals = ["%d   %s" % (n + 1, SV.slot_name(q, n) if SV.slot_used(q) else "(empty)") for n, q in enumerate(x["slots"])]
        keep = self.sl_cb.current(); self.sl_cb["values"] = vals; self.sl_cb.current(keep if 0 <= keep < len(vals) else 0); self._sl_load()
    def _sv_new(self):
        i = self.servers.book.add("New server", "", 23, "stock"); self._sv_fill(); self.sv_lb.selection_clear(0, "end"); self.sv_lb.selection_set(i); self._sv_pick(); self._servers_changed()
    def _sv_delete(self):
        i = self._sv_sel()
        if i is None: return
        x = self.servers.book.servers[i]
        if messagebox.askyesno("Delete server", "Delete '%s' and all its character slots?\n(Its learned-map file stays on disk.)" % x["name"], parent=self):
            self.servers.book.delete(i); self.sv_i = None; self._sv_fill(); self._servers_changed()
    def _sv_save(self):
        import apex_servers as SV
        i = self._sv_sel()
        if i is None: self.eng.say("Pick a server first (or press + New server)."); return
        try: port = int(self.sv_port.get().strip() or 23)
        except ValueError: messagebox.showerror("Server", "The port must be a number.", parent=self); return
        x = self.servers.book.servers[i]
        x["name"] = self.sv_name.get().strip() or "Server"; x["host"] = self.sv_host.get().strip(); x["port"] = port
        lab = self.sv_prof.get(); x["profile"] = next((k for k, l in SV.PROFILES if l == lab), x["profile"])
        self.servers.book.save(); self._sv_fill(); self._sv_pick(); self._servers_changed(); self.eng.say("Saved server '%s'." % x["name"])
    def _sl_idx(self):
        n = self.sl_cb.current(); return n if n >= 0 else 0
    def _sl_load(self):
        if self.sv_i is None: return
        q = self.servers.book.servers[self.sv_i]["slots"][self._sl_idx()]
        self.sl_label.set(q["label"]); self.sl_user.set(q["user"]); self.sl_pass.set(q["password"]); self.sl_char.set(q["char"])
        self.sl_steps.delete("1.0", "end"); self.sl_steps.insert("1.0", q["steps"]); self.sl_start.delete("1.0", "end"); self.sl_start.insert("1.0", q["start"])
        self.sl_flags.set(q["flags"]); self.sl_rc.set(bool(q["reconnect"])); self.sl_rcw.set(str(q.get("reconnect_wait", 10)))
    def _rc_minutes(self):
        try: return max(0.1, float(self.sl_rcw.get()))
        except ValueError: return 10
    def _sl_template(self):
        import apex_servers as SV
        txt = next((t for n, t in SV.TEMPLATES if n == self.tpl_var.get()), "")
        self.sl_steps.delete("1.0", "end"); self.sl_steps.insert("1.0", txt)
    def _sl_save(self):
        import apex_servers as SV
        if self.sv_i is None: self.eng.say("Pick a server first."); return False
        n = self._sl_idx(); q = self.servers.book.servers[self.sv_i]["slots"][n]
        q.update(label=self.sl_label.get().strip(), user=self.sl_user.get().strip(), password=self.sl_pass.get(), char=self.sl_char.get().strip(),
                 steps=self.sl_steps.get("1.0", "end").rstrip() + "\n", start=self.sl_start.get("1.0", "end").strip(), flags=self.sl_flags.get().strip(), reconnect=bool(self.sl_rc.get()), reconnect_wait=self._rc_minutes())
        _st, bad = SV.parse_script(q["steps"])
        if bad: messagebox.showwarning("Login script", "Saved, but fix this before connecting:\n\n" + "\n".join(bad), parent=self)
        self.servers.book.save(); self._sv_pick(); self.sl_cb.current(n); self._sl_load(); self._servers_changed(); self.eng.say("Saved slot %d." % (n + 1)); return True
    def _sl_connect(self, test):
        if self.sv_i is None: self.eng.say("Pick a server first."); return
        if not self._sl_save(): return
        if self.sv_i is not None and self.servers.connect_slot(self.sv_i, self._sl_idx(), test=test):
            self.eng.say("Watch the Log page for each login step." if test else "Logging in ...")
    def _sv_status(self):
        import apex_servers as SV
        m = self.servers
        if m is None or not hasattr(self, "sv_state"): return
        if m.active is None: txt = {"failed": "Last login FAILED. See the Log page for what the game printed."}.get(m.state, "Not connected through a saved slot.")
        else:
            x = m.book.servers[m.active[0]]; nm = SV.slot_name(x["slots"][m.active[1]], m.active[1])
            txt = {"login": "Logging in to %s as %s ..." % (x["name"], nm), "in": "Logged in: %s as %s." % (x["name"], nm),
                   "waiting": "%s: connection lost. Reconnecting ..." % x["name"]}.get(m.state, "%s / %s" % (x["name"], nm))
        self.sv_state.config(text=txt)

    def _mon_status(self):
        n = len(getattr(self.eng, "db", {}) or {}); p = getattr(self.eng, "mon_path", "") or "Default\\monsters.txt"
        self.mon_info_lbl.config(text="%d monster names loaded from %s" % (n, p) if n else "No monster table loaded (%s). Import a file to create it." % p)
    def _import_monsters(self):
        from tkinter import filedialog
        import apex_monimport as MI
        src = filedialog.askopenfilename(parent=self, title="Import monsters", filetypes=[("Monster lists", "*.csv *.tsv *.txt"), ("All files", "*.*")])
        if not src: return
        dest = getattr(self.eng, "mon_path", "") or os.path.join(self.eng.default_root or "Default", "monsters.txt")
        de = self.mon_defexp.get().strip(); de = int(de) if de.isdigit() else None
        rep = MI.import_file(src, dest, default_exp=de)
        msg = MI.summary(rep); self.eng.say(msg)
        if rep.get("error"): messagebox.showinfo("Import monsters", msg, parent=self); return
        self.eng.mon_path = dest; self.eng.load_monsters(dest); self._mon_status(); messagebox.showinfo("Import monsters", msg + "\n\nThe new table is loaded now.", parent=self)
    def _page_tools(self, fr):
        e = self.eng
        self._form(fr, "Typing shortcuts", INPUT_FIELDS)
        self._form(fr, "Travel", TRAVEL_FIELDS)
        self._form(fr, "Macros", MACRO_FIELDS)
        wb = tk.LabelFrame(fr, text=" World / module ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); wb.pack(fill="x", padx=6, pady=4)
        self.world_var = tk.StringVar(value=getattr(e, "world_profile", "all"))
        wc = ttk.Combobox(wb, textvariable=self.world_var, values=list(AP.PROFILES), state="readonly", width=22); wc.pack(side="left", padx=6, pady=4)
        tk.Label(wb, text="Which map packs to load. Takes effect after restarting the client.\nall = everything found (default).", bg=SEC, fg=DIM, font=FONTS, justify="left").pack(side="left")
        wc.bind("<<ComboboxSelected>>", lambda _e: (self._set("world_profile", self.world_var.get()), self.eng.say("World '%s' saved - restart the client to load it." % self.world_var.get())))
        mb = tk.LabelFrame(fr, text=" Monster table ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); mb.pack(fill="x", padx=6, pady=4)
        self.mon_info_lbl = tk.Label(mb, text="", bg=SEC, fg=FG, anchor="w", justify="left", wraplength=330, font=FONTS); self.mon_info_lbl.pack(fill="x", padx=6, pady=(4, 0))
        tk.Label(mb, text="Add or update monsters from a CSV / TSV / monsters.txt file (columns: Name, Exp, Hps, AC, MR, Regen, Magical, Immunity, Notes, Drops; any order, with a header row). Blank cells never erase what you have; your old table is kept as a .bak file.",
                 bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left", anchor="w").pack(fill="x", padx=6)
        mr = tk.Frame(mb, bg=SEC); mr.pack(fill="x", padx=6, pady=4)
        tk.Button(mr, text="Import file ...", command=self._import_monsters, bg=BLUE, fg="white", relief="flat", bd=0, font=FONTB, padx=8).pack(side="left")
        tk.Label(mr, text="Exp for rows that have none:", bg=SEC, fg=FG, font=FONTS).pack(side="left", padx=(8, 2))
        self.mon_defexp = tk.StringVar(value=""); tk.Entry(mr, textvariable=self.mon_defexp, width=6, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left")
        self._mon_status()
        box = tk.LabelFrame(fr, text=" Route recorder ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove")
        box.pack(fill="both", expand=True, padx=6, pady=4)
        tk.Label(box, text="Records every command you type (moves, doors, 'sys goto ...'), then replays it as a walk.\nUse it to get from a town to a script's start room.",
                 bg=SEC, fg=DIM, font=FONTS, justify="left", anchor="w", wraplength=340).pack(fill="x", padx=6, pady=(4, 2))
        r = tk.Frame(box, bg=SEC); r.pack(fill="x", padx=6, pady=2)
        tk.Label(r, text="Name", bg=SEC, fg=FG, font=FONT).pack(side="left")
        self.route_name = tk.StringVar()
        tk.Entry(r, textvariable=self.route_name, bg=CELL, fg="white", insertbackground="white", relief="flat").pack(side="left", fill="x", expand=True, padx=4)
        self.rec_btn = tk.Button(box, text="● Start recording", command=self._toggle_rec, bg=OFF, fg="white", relief="flat", bd=0, font=FONTB, pady=3)
        self.rec_btn.pack(fill="x", padx=6, pady=2)
        self.rec_lbl = tk.Label(box, text="", bg=SEC, fg=DIM, font=FONTS, anchor="w", justify="left", wraplength=340)
        self.rec_lbl.pack(fill="x", padx=6)
        self.route_lb = tk.Listbox(box, exportselection=False, height=6, bg=CELL, fg=FG, selectbackground=BLUE, relief="flat", font=FONT)
        self.route_lb.pack(fill="both", expand=True, padx=6, pady=3)
        self.route_info = tk.Label(box, text="", bg=SEC, fg=FG, font=FONTS, anchor="w", justify="left", wraplength=340)
        self.route_info.pack(fill="x", padx=6)
        b = tk.Frame(box, bg=SEC); b.pack(fill="x", padx=6, pady=(2, 6))
        for text, cmd, col in (("Run", self._run_route, GREEN), ("Run, then start script", lambda: self._run_route(True), AMBER), ("Delete", self._del_route, OFF)):
            tk.Button(b, text=text, command=cmd, bg=col, fg="white" if col != AMBER else "black", relief="flat", bd=0, font=FONTS, padx=6, pady=2).pack(side="left", padx=1)
        self.route_lb.bind("<<ListboxSelect>>", lambda _e: self._route_detail())
        self._route_keys = None; self._fill_routes()
    def _fill_routes(self):
        keys = sorted(self.eng.routes)
        if keys == self._route_keys: return
        self._route_keys = keys; self.route_lb.delete(0, "end")
        for k in keys: self.route_lb.insert("end", "%s   (%d)" % (k, len(self.eng.routes[k])))
    def _route_sel(self):
        sel = self.route_lb.curselection()
        return self._route_keys[sel[0]] if sel else None
    def _route_detail(self):
        k = self._route_sel()
        self.route_info.config(text=("; ".join(self.eng.routes[k])[:300]) if k else "")
    def _toggle_rec(self):
        e = self.eng
        if e.recording is None: e.start_recording()
        else:
            name = self.route_name.get().strip()
            if not name and e.selected: name = e.selected.label + " start"
            e.stop_recording(name); self._fill_routes()
        self.refresh_now()
    def _run_route(self, then=False):
        k = self._route_sel()
        if not k: self.eng.say("Pick a saved route first."); return
        if not self.app.sock: self.eng.say("Connect first."); return
        if then and not self.eng.selected: self.eng.say("Select a script first (Script page)."); return
        self.eng.run_route(k, self.eng.selected if then else None); self.refresh_now()
    def _del_route(self):
        k = self._route_sel()
        if k: self.eng.delete_route(k); self._fill_routes(); self.route_info.config(text="")

    PAD = [("nw", 0, 0), ("n", 0, 1), ("ne", 0, 2), ("w", 1, 0), ("e", 1, 2), ("sw", 2, 0), ("s", 2, 1), ("se", 2, 2)]
    def _page_pad(self, fr):
        self.pad_btns = {}
        box = tk.LabelFrame(fr, text=" Compass pad ", bg=SEC, fg=FG, font=FONTB, bd=1, relief="groove"); box.pack(fill="x", padx=6, pady=6)
        g = tk.Frame(box, bg=SEC); g.pack(pady=6)
        for d, r, c in self.PAD:
            b = tk.Button(g, text=d.upper(), width=5, height=2, command=lambda x=d: self._pad_go(x), relief="flat", bd=0, bg=OFF, fg="white", font=FONTB)
            b.grid(row=r, column=c, padx=2, pady=2); self.pad_btns[d] = b
        tk.Label(g, text="·", bg=SEC, fg=DIM).grid(row=1, column=1)
        ud = tk.Frame(box, bg=SEC); ud.pack(pady=(0, 6))
        for d, lab in (("u", "UP"), ("d", "DOWN")):
            b = tk.Button(ud, text=lab, width=8, command=lambda x=d: self._pad_go(x), relief="flat", bd=0, bg=OFF, fg="white", font=FONTB)
            b.pack(side="left", padx=4); self.pad_btns[d] = b
        tk.Label(box, text="Lit = an exit the game shows.  Amber = closed door (click opens it).  Grey = no exit.", bg=SEC, fg=DIM, font=FONTS, wraplength=330, justify="left").pack(padx=6, pady=(0, 4))
        self.pad_info = tk.Label(fr, text="", bg=BG, fg=FG, font=FONT, anchor="w", justify="left", wraplength=350); self.pad_info.pack(fill="x", padx=8)
    def _pad_go(self, d):
        if not self.app.sock: self.eng.say("Connect first."); return
        try: st = self._exit_states().get(d)
        except Exception: st = None
        self.send(("open " + d) if st == "closed" else d)
        try: self.refresh_now()
        except Exception: pass
    def _exit_states(self):
        out = {}
        for m in re.finditer(r"(closed |open )?(door |gate )?(northeast|northwest|southeast|southwest|north|south|east|west|up|down)\b", self.eng.exits or ""):
            out[PADSHORT[m.group(3)]] = "closed" if m.group(1) == "closed " else "open"
        return out
    def _refresh_pad(self):
        st = self._exit_states()
        for d, b in self.pad_btns.items():
            b.config(bg=(AMBER if st[d] == "closed" else GREEN) if d in st else OFF, fg="black" if st.get(d) == "closed" else "white")
        try: here = self.eng.where_text()
        except Exception: here = "?"
        self.pad_info.config(text="Room: %s\nExits: %s\nWhere: %s" % (self.eng.title or "?", self.eng.exits or "?", here))
    def _page_comms(self, fr):
        self._form(fr, "Comms catcher", COMMS_FIELDS)
        r = tk.Frame(fr, bg=BG); r.pack(fill="x", padx=6, pady=2)
        tk.Button(r, text="Clear", command=self._clear_comms, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left")
        self.comm_txt = tk.Text(fr, height=16, bg=CELL, fg="#ff99ff", relief="flat", font=("Consolas", 8), wrap="word", state="disabled")
        self.comm_txt.pack(fill="both", expand=True, padx=6, pady=2); self.comm_seen = 0
    def _clear_comms(self):
        ui = getattr(self, "ui", None)
        if ui: ui.comms.clear()
        self.comm_seen = 0; self.comm_txt.config(state="normal"); self.comm_txt.delete("1.0", "end"); self.comm_txt.config(state="disabled")
    def _refresh_comms(self):
        ui = getattr(self, "ui", None)
        if not ui: return
        if ui.comm_total != self.comm_seen:
            self.comm_txt.config(state="normal"); self.comm_txt.delete("1.0", "end")
            for t, ln in ui.comms[-200:]: self.comm_txt.insert("end", "%s  %s\n" % (time.strftime("%H:%M:%S", time.localtime(t)), ln))
            self.comm_txt.see("end"); self.comm_txt.config(state="disabled"); self.comm_seen = ui.comm_total
    def _page_log(self, fr):
        r = tk.Frame(fr, bg=BG); r.pack(fill="x", padx=6, pady=4)
        self.cap_btn = tk.Button(r, text="Record game text (F10)", command=self._cap, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6)
        self.cap_btn.pack(side="left")
        tk.Button(r, text="Clear", command=self._clear_log, bg=OFF, fg="white", relief="flat", bd=0, font=FONTS, padx=6).pack(side="left", padx=4)
        self.log_txt = tk.Text(fr, height=22, bg=CELL, fg=FG, relief="flat", font=("Consolas", 8), wrap="word", state="disabled")
        self.log_txt.pack(fill="both", expand=True, padx=6, pady=2)
    def _cap(self): self.toggle_capture(); self.refresh_now()
    def _clear_log(self):
        self.log_txt.config(state="normal"); self.log_txt.delete("1.0", "end"); self.log_txt.config(state="disabled")

    # ---- refresh (twice a second; also right after any click)
    def refresh_now(self):
        try: self._refresh_body()
        except Exception as ex: self.eng.say("panel: %s" % ex)
    def refresh(self):
        try: idle = self.winfo_toplevel().state() == "iconic"          # minimised: nothing to look at
        except Exception: idle = False
        if not idle: self.refresh_now()
        self.after(1500 if idle else 500, self.refresh)
    def _fill_bar(self, bar, cur, mx, color_by_pct):
        c, rect, txt = bar
        try: w = max(int(c.winfo_width()), 10)
        except Exception: w = 200
        frac = 0 if not mx else max(0.0, min(1.0, float(cur) / mx))
        col = GREEN if frac > 0.6 else AMBER if frac > 0.3 else RED
        c.coords(rect, 0, 0, int(w * frac), 16); c.itemconfig(rect, fill=col if color_by_pct else BLUE)
        c.itemconfig(txt, text="  %d / %d" % (cur, mx) if mx else "  ?")
    def _refresh_body(self):
        e = self.eng
        code, text = e.state()
        self.badge.config(text=text, bg=STATE_COLOR[code])
        pf = e.selected
        if pf is None: self.sc_name.config(text="Pick one on the Script page"); self.sc_info.config(text="")
        else:
            i, n, laps = e.progress()
            self.sc_name.config(text=pf.label)
            self.sc_info.config(text=("step %d of %d%s" % (i, n, ("   lap %d" % (laps + 1)) if e.loop_steps else "")) if e.auto_move else
                                ("loop, %d steps" % n if pf.is_loop else "one-way, %d steps" % len(pf.steps)))
        try: w = max(int(self.bar.winfo_width()), 10)
        except Exception: w = 200
        i, n, _l = e.progress()
        self.bar.coords(self.bar_fill, 0, 0, int(w * (i / n)) if (e.auto_move and n) else 0, 8)
        for flag, b in self.flag_btns.items():
            on = bool(getattr(e, flag)) if flag != "auto_move" else bool(e.auto_move)
            b.config(bg=GREEN if on else OFF)
        if self.page == "monitor":
            hp, mx, mana = e.vitals()
            self._fill_bar(self.hp_bar, hp, mx, True)
            self._fill_bar(self.mp_bar, mana, max(mana, getattr(self, "_maxmana", 0)), False)
            self._maxmana = max(getattr(self, "_maxmana", 0), mana)
            try: self.mon_vars["where"].set(e.where_text())
            except Exception: self.mon_vars["where"].set("?")
            self.mon_vars["room"].set(e.title or "?"); self.mon_vars["exits"].set(e.exits or "?")
            self.mon_vars["mons"].set(", ".join(e.mon_info(m) for m in e.monsters) or "none")
            flags = [n for n, f in (("attack", e.auto_attack), ("heal", e.auto_heal), ("buff", e.auto_buff), ("loot", e.auto_loot), ("search", e.auto_search), ("walk", e.auto_move)) if f]
            self.mon_vars["mode"].set(("auto: " + ", ".join(flags)) if flags else "manual (all automation off)")
            for (a, b), (label, val) in zip(self.stat_vars, e.stat_rows()): a.set(label); b.set(val)
            for (a, b), (label, val) in zip(self.char_vars, e.char_rows()): a.set(label); b.set(val)
        X.refresh(self)
        if self.page == "pad": self._refresh_pad()
        if self.page == "comms": self._refresh_comms()
        if self.page == "combat": self._sync_script_ignore()
        if self.page == "loot": self._fill_sites()
        if self.page == "items": self._fill_items()
        if self.page == "party": self._fill_party()
        if self.page == "tools":
            rec = e.recording
            self.rec_btn.config(bg=RED if rec is not None else OFF, text="■ Stop & save" if rec is not None else "● Start recording")
            self.rec_lbl.config(text=("Recording: %d command(s): %s" % (len(rec), ", ".join(rec[-6:]))) if rec is not None else "")
            self._fill_routes()
        if self.page == "log":
            if self.eng.event_total != self.log_seen:
                new = min(self.eng.event_total - self.log_seen, len(self.eng.events))
                self.log_txt.config(state="normal")
                for t, msg in list(self.eng.events)[-new:]:
                    self.log_txt.insert("end", "%s  %s\n" % (time.strftime("%H:%M:%S", time.localtime(t)), msg))
                self.log_txt.see("end"); self.log_txt.config(state="disabled")
                self.log_seen = self.eng.event_total
            self.cap_btn.config(bg=RED if self.capturing() else OFF, text="Recording... (F10 stops)" if self.capturing() else "Record game text (F10)")
        self._sync_forms()
        try: self._heal_sync()
        except Exception: pass
        try: self._sv_status()
        except Exception: pass


def install(app, eng, lib, save, toggle_capture, capturing, send, servers=None):
    """Swap the client's Stats box for the ApexForge panel and add the ApexForge menu."""
    old = app.stats_panel
    parent = old.master
    visible = bool(old.winfo_manager())
    dock = Dock(parent, app, eng, lib, save, toggle_capture, capturing, send, servers=servers)
    old.pack_forget()
    app.stats_panel = dock
    app.update_titles()
    if visible: dock.pack(side="right", fill="y", before=app.term_area)
    def open_page(key):
        if not app.stats_var.get(): app.stats_var.set(True); app.toggle_stats()
        dock.show(key)
    menubar = app.nametowidget(app.cget("menu"))
    sub = tk.Menu(menubar, tearoff=0)
    for n_, (key, label) in enumerate([p for p in PAGES if p[0] in PLAY_KEYS]):              # the panel's tabs, in the same order; a dot marks the open one
        if n_ and n_ % TAB_COLS == 0: sub.add_separator()                  # a line wherever the panel's tab rows break
        sub.add_radiobutton(label=label + ("      F9" if key == "script" else ""), variable=dock.page_var, value=key, command=lambda k=key: open_page(k))
    sub.add_separator()
    conn = tk.Menu(sub, tearoff=0)
    def build_connect():
        import apex_servers as SV
        conn.delete(0, "end")
        if servers is None: return
        any_ = False
        for si, x in enumerate(servers.book.servers):
            m_ = tk.Menu(conn, tearoff=0); used = [(sj, q) for sj, q in enumerate(x["slots"]) if SV.slot_used(q)]
            for sj, q in used: m_.add_command(label="%d   %s" % (sj + 1, SV.slot_name(q, sj)), command=lambda a=si, b=sj: servers.connect_slot(a, b))
            if not used: m_.add_command(label="(no character slots yet)", state="disabled")
            conn.add_cascade(label="%s  [%s]" % (x["name"], x["profile"]), menu=m_); any_ = True
        if not any_: conn.add_command(label="(no servers saved yet)", state="disabled")
        conn.add_separator(); conn.add_command(label="Edit servers and logins ...", command=lambda: open_page("servers"))
    build_connect(); dock.on_servers = build_connect
    sub.add_cascade(label="Connect to saved server", menu=conn)
    sub.add_separator()
    sub.add_command(label="Record game text on/off  (F10)", command=toggle_capture)
    sub.add_command(label="Stop all automation", command=dock.all_off)
    try: menubar.insert_cascade(menubar.index("Help"), label="ApexForge", menu=sub, underline=0)      # before Help, not after it
    except Exception: menubar.add_cascade(label="ApexForge", menu=sub)
    setm = tk.Menu(menubar, tearoff=0); labels = dict(PAGES)
    for grp, keys in SETTINGS_MENU:                                        # all settings live here, grouped; none of them has a tab
        g = tk.Menu(setm, tearoff=0)
        for k in keys: g.add_radiobutton(label=labels.get(k, k), variable=dock.page_var, value=k, command=lambda k=k: open_page(k))
        setm.add_cascade(label=grp, menu=g)
    try: menubar.insert_cascade(menubar.index("Help"), label="Settings", menu=setm, underline=0)
    except Exception: menubar.add_cascade(label="Settings", menu=setm)
    try:
        import apex_chars; apex_chars.install_menu(app, menubar, dock, eng)                      # menu bar > Characters
    except Exception as ex:
        try: eng.say("Characters menu not loaded: %s" % ex)
        except Exception: pass
    app.bind("<F9>", lambda _e: open_page("script"))
    app.bind("<F10>", lambda _e: (toggle_capture(), dock.refresh_now()))
    return dock
