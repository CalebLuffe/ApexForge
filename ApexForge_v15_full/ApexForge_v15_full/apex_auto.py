"""apex_auto (REBUILT): the ApexForge engine. Plugs into the client from OUTSIDE (see ApexForgeAuto.py); every hook
swallows its own errors so a fault here can never break the telnet client. All automation starts OFF.

This file was rebuilt from what apex_dock / apex_party / apex_chat / apex_ui / apex_map call on the engine, and from real
BirdEnuf log text. Rebuilt and working: settings, script walking/looping, travel (hunt / travel / go to room), route recorder,
auto-attack (full names + Default\\monsters.txt), the "Why?" page, heal / rest / buffs / cures, panic + group retreat, party,
chat, coin + item pickup, search, anti-idle, macros, speedwalk.
Auto-bank, auto-sell, wander-when-lost and teleport-when-lost live in apex_errands.py.
Saved settings: apex_settings.json next to ApexForge.py (same file and keys as before)."""
import concurrent.futures
import collections, json, os, queue, re, time
import apex_paths as AP
try: import apex_io
except Exception: apex_io = None
try: import apex_deobf as _DEOBF
except Exception: _DEOBF = None
import apex_nav as AN
import apex_heals as AH
try: import apex_guard as _GUARD
except Exception: _GUARD = None

DEFAULTS = dict(
    needs_guard=True, needs_roam_strict=True, flood_guard=True, flood_max=60, mem_warn_mb=600, mem_trim_mb=900,
    attack_cmd="a {last}", ignore="cat, dog, merchant, shopkeeper", skip_colors="blue", max_hps=0, max_room_mobs=0, skip_antimagic=False,
    group_retreat=3, group_retreat_hp=60,
    heal_cmd="", heal_mana_min=0, rest_cmd="rest", rest_below=50, resume_at=90, combat_heal_below=40, cast_gap=4.0,
    buff_cmd="", buff_mana_min=0, buff_every=300, extra_buffs="",
    cure_blind_cmd="", cure_poison_cmd="", cure_disease_cmd="", anti_idle_secs=0, script_resync=True, editor_guard=True, triggers_on_chat=False, idle_cmd="exp", macros="", session_log=True, players_track=True, players_remote=True, players_look_auto=True, players_look_hours=12, players_kos_attack=False, hotkeys="",
    profile_script="", auto_bank=True, auto_hide=False, auto_sneak=False, protect_party=True, auto_doors=True, door_pick=True, door_bash=True, door_pick_tries=5, door_bash_tries=8, door_bash_hp=50, bank_min_copper=50000, bank_enc_pct=70, bank_name="", bank_dep_cmd="dep {amt}",
    round_secs=5.0, highlights="telepath:magenta, whisper:yellow, gossip:cyan",
    comms_pattern=r"\b(telepaths?|gossips?|broadcasts?|whispers?|yells?|tells you|pages?)\b", comms_beep=False,
    panic_hp_below=20, flee_cmd="", manual_hold=3.0, step_gap=0.7, stack_input=True,
    loot_items=False, loot_skip="gravestone, sign, bulletin, statue, fountain, board, bench", max_enc_pct=80, search_cmd="search",
    auto_party=False, party_poll=15, party_minor="", party_major="", party_minor_at=50, party_major_at=20, party_rain_min=0,
    party_mana_keep=6, party_buffs="", party_wait_below=0, party_say_wait=False, party_left_behind=True, party_rejoin=True, party_rejoin_chan="auto", party_held_pattern="", party_held_end="", party_auto_invite=True, party_mana_wait=20,
    roam_radius=5, roam_avoid="", roam_rest_room="", roam_return_hp=35, roam_mana_below=15, roam_mana_resume=70, roam_style="hunt", roam_dwell=0.0,
    who_every=0, who_notice="", stats_exp_every=900,
    party_mana_ok=60, party_wait_max=2, party_ignore_wait=False, party_ignore_panic=False, party_auto_join=False, party_join_from="",
    bank_here=True, bank_here_min=1000, bank_keep=2000, atk_weapon_between=False, look_after_fight=True, loop_forever=True, avoid_deadly=True, danger_hp_mult=8, assist_leader=True, bank_when_heavy=True, party_share=False, party_heavy_give=False, party_share_min=5000,
    auto_sell=False, sell_shop="", sell_enc_pct=60, item_default="leave", teleport_ok=False, wander_ok=False, orient_ok=True, world_profile="all", fight_back=True, attacker_secs=8.0, fast=True, search_every=5,
    teleport_cmd="sys goto silvermere", atk_spell_on=False, atk_spells="", atk_cmd="{spell} {last}", atk_mana_floor=30, atk_max_casts=0, atk_min_hps=0, buff_in_fight=False)

DIRS = set(AP.OPP) | {"north", "south", "east", "west", "up", "down", "northeast", "northwest", "southeast", "southwest"}
MOVE_SHORT = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw"}
MOVE_SHORT.update({k: k for k in AP.OPP})
def apex_code_show(v):
    try:
        import apex_code; return apex_code.show(v)
    except Exception: return str(v)


class Step(str):
    """A script step that remembers the map room (rid) it is performed in, so the walker can tell when it has been moved off the route."""
    rid = None; region = None
    def __new__(cls, text, rid=None, region=None):
        o = str.__new__(cls, text); o.rid = rid; o.region = region; return o


STEP_RE = re.compile(r"^(\w+)\[(.*)\]$")                      # 'e[open e]' = send the bracket first, then the move
PROMPT_FRAG = re.compile(r"^\[HP=-?\d+(?:/MA=\d+)?\]?:?")       # a whole prompt or a cut-off one: '[HP=171' '[HP=171/MA=12]:'
PROMPT_RE = re.compile(r"^\[HP=-?\d+(?:/MA=\d+)?\]:\s*(.*)$")
JUNK = ("You ", "Your ", "The ", "There ", "A ", "An ", "It ", "As ", "Also here", "Obvious", "Exp:", "Wealth", "Encumbrance", "Name:", "*", "[")
COIN_RE = re.compile(r"(\d[\d,]*)\s+(platinum|gold|silver|copper|runic)\b", re.I)
HIT_ME_RE = re.compile(r"^(?:The )?(\S.*?) (\S+) you for (\d+) damage")                 # The large elite orc guard slashes you for 11 damage!
SPECIAL_RE = re.compile(r"^(?:go|enter|climb|crawl|jump|swim|dive|squeeze|slide|descend|ascend|board|cross)\b")                 # commands that can move you without a compass direction
LEADER_ENTERS_RE = re.compile(r"^(?P<who>[A-Z]\w+) enters (?:a|an|the) (?P<what>[a-z][a-z ]*?)(?: in the \w+)?!$")       # Eeter enters a manhole in the ground!
FOLLOW_RE = re.compile(r"^-- Following your Party leader (\w+) --")                                                        # -- Following your Party leader east --
LEADER_VERBS = r"(?:moves to attack|swings at|lunges at|thrusts at|(?:smashes|clobbers|slams|hits|bashes|slashes|pierces|stabs|crushes|strikes|punches|kicks|bites|pummels|thumps|whacks|bludgeons|smites|chops|slices|pounds|backstabs|batters|cleaves|gores|claws|mauls|impales|skewers|shatters|wallops|thwacks))"
ATTACK_OTHER_RE = re.compile(r"^(?:The )?(?P<n>[a-z][a-z' -]*?) (?:all-out |critically |viciously )?\w+ (?:at )?(?P<who>[A-Z][a-z]+)(?: [A-Z][a-z]+)?(?: for \d+ damage|, but| with |!|\.)")   # The nasty orc rogue lunges at Eeter with their shortsword!
ATTACKER_RE = re.compile(r"^(?:The )?(?P<n>[a-z][a-z' -]*?) (?:all-out |critically |viciously )?\w+ (?:at )?you(?: for \d+ damage|, but| with |!|\.)")   # The nasty orc rogue lunges at you with their shortsword!
TARGET_NAME_RE = re.compile(r"^You (?:critically |viciously )?\w+ (?P<n>[a-z][a-z' -]*?) for \d+ damage")                     # You slam fierce elite orc guard for 16 damage!
ARRIVE_RE = re.compile(r"^(?:An? )?(?P<n>[a-z][a-z' -]*?) \w+ into the room from the \w+")                                  # small elite orc guard moves into the room from the north.
LEFT_RE = re.compile(r"^(?:An? )?(?P<n>[a-z][a-z' -]*?) just left to the \w+")                                              # fierce guardsman just left to the west.
SPELL_DMG_RE = re.compile(r"^You cast \S.*? (?:at|on) .+? for (\d+) damage")
HIT_BY_ME_RE = re.compile(r"^You (?!are |have |can|cast|attempt|feel)\S.*? for (\d+) damage")   # You critically smash orc rogue for 55 damage!
OFFENSIVE = {"harm", "spiritual hammer", "agony", "holy force", "fire bolt", "lightning bolt", "ice bolt", "magic missile", "fireball", "shockwave", "wrath", "smite", "blast"}
HARD_SKIP = {"guardsman", "guardsmen", "templar", "templars", "messenger", "messengers", "townsfolk", "townsman", "townsmen", "townswoman",
             "shopkeeper", "shopkeepers", "storekeeper", "storekeepers", "storeowner", "shopowner", "shopkeep", "innkeeper", "innkeepers", "innkeep", "clerk", "vendor", "banker", "teller",
             "peddler", "stablemaster", "librarian", "apothecary", "armourer", "armorer", "weaponsmith", "jeweler", "jeweller", "trainer", "trainers", "barkeep", "barmaid", "bartender"}      # town folk: never attacked, whatever monsters.txt says
SOFT_SKIP = {"healer", "healers", "priest", "priests"}                                                    # skipped by their plain name; 'dark priest' etc. are real monsters
COLOR_THREAT = {"red": 5, "magenta": 5, "yellow": 3, "green": 2, "cyan": 1, "white": 1, "grey": 0, "blue": 0}      # name colour -> how dangerous (pink/red worst, grey/blue weakest)
COLOR_NAMES = {1: "red", 2: "green", 3: "yellow", 4: "blue", 5: "magenta", 6: "cyan"}
CHAT_VERBS = ("say ", "gossip ", "telepath ", "yell ", "broadcast ", "whisper ", "shout ")


def _words(csv):
    return [w.strip().lower() for w in (csv or "").split(",") if w.strip()]


def _has(name, entry):
    """whole-word / whole-phrase match: 'guard' is in 'elite orc guard' but not in 'guardian'."""
    return re.search(r"(?<![a-z'])" + re.escape(entry) + r"(?![a-z'])", name) is not None


def color_of(attr):
    """(fg, bg, bold, rev) cell attribute -> the colour name used in the 'Never attack names in colour' setting."""
    try: fg, _bg, bold, _rev = attr
    except Exception: return "grey"
    if fg is None or fg == 0: return "grey" if not bold else "grey"
    if fg == 7: return "white" if bold else "grey"
    return COLOR_NAMES.get(fg, "grey")


class Engine:
    """Pure logic (no tkinter, no sockets). attach() gives it the callables it needs."""
    def __init__(s, lib, send, now=time.time, path="", vitals=lambda: (0, 0, 0)):
        s.lib, s._send, s.now, s.path, s._vit = lib, send, now, path, vitals
        for k, v in DEFAULTS.items(): setattr(s, k, v)
        s.auto_attack = s.auto_heal = s.auto_buff = s.auto_loot = s.auto_search = s.auto_move = False
        s.script_ignore = {}; s.items = {}; s.routes = {}; s.route_start = {}; s.waypoints = {}; s.sites = {}; s.party_friends = {}; s.party_friends_by = {}; s.server_key = ""; s.heal_book = []
        s.events = collections.deque(maxlen=600); s.event_total = 0; s._flood = collections.deque(maxlen=400); s.flood_until = 0.0; s.flood_trips = 0; s._plan = None; s._resync_job = None
        s.queue = []; s.loop_steps = None; s.selected = None; s.plan_len = 0; s.laps = 0; s.name = ""; s.goal = None; s.anchor = None
        s.waiting = False; s.wait_seq = 0; s.last_send = 0.0; s.last_text = 0.0; s.timeout = 4.0; s.settle = 0.4; s.move_timeout = 9.0; s.wait_move = False; s.move_fail_t = -1e9; s._node_off_key = None
        s.last_manual = -1e9; s.last_move = None; s.safety = None; s.abil = None; s.protect = {}; s.assist = None; s.verify_at = 0.0; s.kill_look = False; s.last_step = None; s.doors = None; s.doors_re = re.compile(r'(?!)'); s.pause_reason = ""; s._own = False
        s.title = ""; s.exits = ""; s.monsters = []; s.players = []; s.room_seq = 0; s.room_t = 0.0; s.block = []; s.prev_sig = None
        s.shown_colors = {}; s.color_fn = None; s.skips = {}
        s.engaged = False; s.engaged_t = -1e9; s.last_hit_t = -1e9; s.last_dealt_t = -1e9; s.last_attack = -1e9; s.last_attack_cmd = ""; s.fight_dealt = 0
        s.hits = s.misses = s.dmg_done = s.dmg_taken = s.kills = s.exp = s.spell_dmg = 0; s.t0 = None; s.exp0 = None
        s.hit_log = collections.deque(maxlen=12)
        s.recording = None; s.cmdq = []; s.need_look = False
        s.last_heal = -1e9; s.last_buff = {}; s.last_rest = -1e9; s.resting = False; s.is_resting = False; s.game_resting = False; s.healing = False
        s.gate = lambda: True; s.editor = False; s.editor_t = -1e9; s.editor_key_t = -1e9; s.conn_t = 0.0; s.lost_t = -1e9; s.flee_tries = 0; s.flee_t = -1e9; s.tele_t = -1e9
        s.last_cure = -1e9; s.last_panic = -1e9; s.last_idle = 0.0; s.last_prompt = 0.0; s.last_save = 0.0
        s.spells = []; s.spells_asked = -1e9; s.char = {}; s.wealth_now = 0; s.tail = ""
        s.settings_dirty = False; s.default_root = ""; s.dm = {}; s.db = {}
        s.party = s.chat = s.status = s.quests = s.net = s._net = s.loc = s.lm = None; s.lm_path = ""; s.bell = lambda: None; s.alert_hook = lambda m: None
        s.mon_alias = {}
        s.search_rooms = {}; s.search_key = ""; s.search_seq = -1; s.last_search_t = -1e9; s.special = {}; s.special_bad = set(); s.special_ver = 0; s.special_dirty = False; s.pending_special = None; s.followed = False; s.follow_steps = 0; s.follow_learned = 0; s.attackers = {}; s.last_target = ""; s.last_attack_name = ""; s.hold_until = 0.0; s.last_cast = ("", -1e9); s.buff_self = False; s.last_noexit = -1e9
        s.needs = None; s.needs_ignore_until = 0.0; s.trace_on = False; s.rawcap_until = 0.0; s.trace_buf = []; s.stats = None; s.triggers = None; s.roam = None; s.who = None; s.intel = None; s.pdir = None; s.sounds = None; s.code = None; s.mapedit = None; s.save_learned = lambda: None; s.extras = None; s.recent_cmds = collections.deque(maxlen=10)
        s.errands = None; s.bank_now = False; s.sell_now = False; s.mon_path = ""
        s.last_atk_cast = -1e9; s.atk_name = ""; s.atk_target = ""; s.cast_n = 0; s.expired = {}; s.no_mana_until = -1e9; s.max_mana = 0
        s.load()
        try: s.migrate_old_sites()
        except Exception: pass

    # ------------------------------------------------------------ settings
    def migrate_old_sites(s):
        """Older versions kept the loot sites in apex_sites.json. Merge it once into the settings (never overwriting what is there; coin amounts are left out because they differ every time) and set the old file aside."""
        old = os.path.join(os.path.dirname(os.path.abspath(s.path)), "apex_sites.json")
        if not os.path.isfile(old): return
        if apex_io is not None: d, _src = apex_io.read_json(old)
        else:
            with open(old, encoding="utf-8") as fh: d = json.load(fh)
        if not isinstance(d, dict): return
        coin = re.compile(r"^\d+\s+(copper|silver|gold|platinum|runic)\b", re.I); added = 0
        for room, items in d.items():
            if not isinstance(items, dict): continue
            for item, note in items.items():
                if coin.match(str(item)): continue
                if item not in s.sites.setdefault(room, {}): s.sites[room][item] = str(note); added += 1
        s.sites = {k: v for k, v in s.sites.items() if v}
        os.replace(old, old + ".migrated"); s.settings_dirty = True
        s.migrated_sites = added

    def load(s):
        try:
            if apex_io is not None:
                d, src = apex_io.read_json(s.path)
                if d is None: return
                if src == "backup": s.say("Your settings file was damaged; the last good copy (.bak) was loaded instead.")
            else:
                with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
        except Exception: return
        for k, dv in DEFAULTS.items():
            if k not in d: continue
            v = d[k]
            try:
                if isinstance(dv, bool): v = bool(v)
                elif isinstance(dv, int): v = int(float(v))
                elif isinstance(dv, float): v = float(v)
                else: v = str(v)
            except (TypeError, ValueError): continue
            setattr(s, k, v)
        s.heal_book = AH.clean_book(d.get("heal_book"))
        s.script_ignore = dict(d.get("script_ignore", {})); s.items = dict(d.get("item_rules", {}))
        s.routes = {k: list(v) for k, v in d.get("routes", {}).items()}; s.route_start = dict(d.get("route_start", {})); s.waypoints = {k: dict(v) for k, v in (d.get("waypoints") or {}).items() if isinstance(v, dict)}; s.party_friends = dict(d.get("party_friends", {})); s.party_friends_by = {k: dict(v) for k, v in (d.get("party_friends_by") or {}).items() if isinstance(v, dict)}
        s.sites = {k: dict(v) for k, v in d.get("loot_sites", {}).items()}
        s.search_rooms = {k: [int(v[0]), int(v[1])] for k, v in d.get("search_rooms", {}).items() if isinstance(v, (list, tuple)) and len(v) == 2}
        s._extra = {k: v for k, v in d.items() if k not in DEFAULTS and k not in ("script_ignore", "item_rules", "routes", "party_friends", "party_friends_by", "loot_sites", "search_rooms", "heal_book")}

    def _friends_by(s):
        by = {k: dict(v) for k, v in s.party_friends_by.items()}
        if s.server_key: by[s.server_key] = dict(s.party.friends if s.party is not None else by.get(s.server_key, {}))
        return by

    def set_server(s, key):
        """Names belong to ONE server: a player called X here is somebody else on another server. The remembered party members are kept per server,
        and everything learned about the party (leader, my own name, spells) is dropped when the server or character may have changed."""
        key = (key or "").lower()
        if s.party is not None and s.server_key: s.party_friends_by[s.server_key] = dict(s.party.friends)
        changed = key != s.server_key
        if key not in s.party_friends_by:
            s.party_friends_by[key] = dict(s.party_friends) if (s.party_friends and not s.server_key) else {}      # the old single list belonged to the server used so far
            if not s.server_key: s.party_friends = {}
        s.server_key = key
        P = s.party
        if P is not None:
            P.friends = dict(s.party_friends_by[key]); P.members = {}; P.read_at = -1e9; P.leader = ""; P.me = ""; P.here = {}; P.new = None
            P.behind = None; P.left_pending = None; P.i_waited = False; P.held = False; P.heal_req = {}; P.skip_until = {}; P.invited_at = {}
            if changed: P.last_leader = None; P.rejoin = None
        s.spells = []; s.spells_asked = -1e9; s.char = {}
        if s.pdir is not None and changed: s.pdir.set_server(key)
        if changed and s.path: s.save()

    def save(s):
        if not s.path: return
        d = dict(getattr(s, "_extra", {}))
        d.update({k: getattr(s, k) for k in DEFAULTS})
        d.update(heal_book=s.heal_book, script_ignore=s.script_ignore, item_rules=s.items, routes=s.routes, route_start=s.route_start, waypoints=s.waypoints, loot_sites=s.sites, search_rooms=s.search_rooms,
                 party_friends=({} if s.server_key else (s.party.friends if s.party is not None else s.party_friends)), party_friends_by=s._friends_by())
        try:
            if apex_io is not None: apex_io.write_json(s.path, d, indent=2)
            else:
                tmp = s.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh: json.dump(d, fh, indent=2)
                os.replace(tmp, s.path)
            s.settings_dirty = False
        except Exception as ex: s.say("could not save settings: %s" % ex)

    # ------------------------------------------------------------ messages / io
    def say(s, msg):
        s.events.append((s.now(), msg)); s.event_total += 1
        try: s.log_hook(msg)
        except Exception: pass
    def log_hook(s, msg): pass
    def alert(s, msg):
        s.say("! " + msg); s.alert_hook(msg)
        if s.sounds is not None:
            try: s.sounds.fire("alert")
            except Exception: pass
    def chime(s): s.bell()
    # ------------------------------------------------------------ equipment the places on the way need (apex_needs)
    def needs_active(s):
        return bool(s.needs_guard and s.needs is not None and s.now() >= s.needs_ignore_until)
    def needs_ok(s, pf, label=""):
        """Before a script or trip starts: does the character carry what the path needs? Missing 'block' items refuse the start and say where to buy."""
        if not s.needs_active() or pf is None: return True
        N = s.needs; needs = N.for_path(pf); have, known = N.inventory()
        if not needs: return True
        if not known:
            N.refresh_inventory(); s.say("%s needs %s. Your pack has not been read yet; reading it now. The walker will stop at the first step it cannot do." % (label or getattr(pf, "label", "This"), ", ".join(n["label"] for n in needs))); return True
        bad = N.missing(needs, "block"); warn = N.missing(needs, "warn")
        for n in warn: s.say("Careful: %s" % N.explain([n])[0])
        if bad:
            s.alert("Not going: %s" % "; ".join(N.explain(bad)))
            s.say("(Get it, or type /needs ignore to go anyway for 10 minutes.)"); return False
        return True
    def needs_step_ok(s, action):
        """Just before a step is sent: stop if it needs something the character does not carry. True = go ahead."""
        if not s.needs_active(): return True
        N = s.needs; needs = N.for_step(action)
        if not needs: return True
        have, known = N.inventory()
        if not known: N.refresh_inventory(); return True
        bad = N.missing(needs, "block")
        for n in N.missing(needs, "warn"):
            k = ("w", n["id"])
            if s.now() - N.warned.get(k, -1e9) > 120.0: N.warned[k] = s.now(); s.say("Careful: %s" % N.explain([n])[0])
        if bad:
            s.stop("Stopped before '%s': %s" % (action.strip()[:30], "; ".join(N.explain(bad)))); s.alert("Missing equipment: %s" % bad[0]["label"]); return False
        return True
    def flood_ok(s):
        """A runaway script, trigger loop or bug must never type hundreds of commands: more than flood_max automatic commands in 10 s stops everything
        automatic, and nothing automatic is sent for the next 5 s."""
        t = s.now(); fl = s._flood
        if t < s.flood_until: return False
        fl.append(t)
        while fl and t - fl[0] > 10.0: fl.popleft()
        if len(fl) > max(10, int(s.flood_max)):
            s.flood_until = t + 5.0; fl.clear(); s.flood_trips += 1
            try:
                if s.code is not None: s.code.stop_all()
            except Exception: pass
            s._plan = None; s._resync_job = None; s.queue = []; s.loop_steps = None; s.auto_move = False; s.waiting = False; s.cmdq = []
            s.alert("Too many automatic commands (over %d in 10 seconds): scripts and walking stopped. Check your triggers and scripts for a loop." % int(s.flood_max))
            return False
        return True
    def on_lost(s):
        """The connection dropped: forget searches and scripts that were waiting on the game."""
        s._plan = None; s._resync_job = None
        try:
            if s.code is not None: s.code.stop_all()
        except Exception: pass
    def send(s, cmd):
        """Everything the engine sends goes through here (so it is never mistaken for you typing)."""
        if not s.gate(): return False                       # not in the game yet (login screens / reconnecting): nothing of ours may be typed
        if s.flood_guard and not s.flood_ok(): return False
        s._own = True; s.recent_cmds.append((cmd.strip().lower(), s.now()))
        try:
            if s.extras is not None: s.extras.log_sent(cmd)
        except Exception: pass
        try: ok = s._send(cmd)
        finally: s._own = False
        s.last_send = s.now()
        mv = MOVE_SHORT.get(cmd.strip().lower())
        if cmd.strip().lower().startswith("sys goto") or (s.flee_cmd and cmd.strip() == s.flee_cmd.strip()):
            s.tele_t = s.now(); s.attackers = {}; s.monsters = []; s.need_look = True          # the game prints no room after a teleport: forget the old room (monsters, who is here) and look
            if s.party is not None:
                try: s.party.here = {}
                except Exception: pass
        if mv: s.last_move = mv; s.drop_loot()
        else:
            s.note_special_cmd(cmd, s.now())
            if s.errands is not None and cmd.startswith("get "): s.errands.note_get()
        return ok is not False
    @property
    def g_send(s): return 0.25 if s.fast else 0.45          # least gap between any two things we send
    @property
    def g_cmd(s): return 0.35 if s.fast else 0.6            # gap between queued search / get commands
    @property
    def g_step(s): return min(s.step_gap, 0.3) if s.fast else s.step_gap
    @property
    def g_quiet(s): return 0.12 if s.fast else 0.18          # how long the game must be silent before we type
    def holding(s, t):
        """Waiting for the answer to a search / look: ends as soon as the reply and the prompt are in."""
        return t < s.hold_until and not (s.last_prompt > s.last_send and t - s.last_text >= s.g_quiet)
    def drop_loot(s):
        """We are leaving the room: 'get ...' commands queued for it would only say 'You don't see ...' in the next one."""
        s.cmdq = [c for c in s.cmdq if not c.startswith("get ")]
    def on_user_command(s, cmd):
        """You typed something (not the engine): hold off walking for a moment, feed the recorder."""
        s.last_manual = s.now(); c = cmd.strip(); s.recent_cmds.append((c.lower(), s.last_manual))
        if s.who is not None: s.who.on_user_command(c)
        mv = MOVE_SHORT.get(c.lower())
        if mv: s.last_move = mv; s.drop_loot()
        else: s.note_special_cmd(c, s.now())
        if s.recording is not None and c and not c.lower().startswith(CHAT_VERBS): s.recording.append(c)
    EDITOR_CMD = re.compile(r"^\s*(?:train\s+(?:stat|stats|s)|reroll|set\s+suicide)\b", re.I)
    EDITOR_OPEN = re.compile(r"Character Creation|Point Cost Chart|CP Left:")
    EDITOR_EXIT = re.compile(r"^Name:\s.*Lives/CP|SET SUICIDE command|^To prevent accidental suicide")
    def enter_editor(s, why=""):
        """The game's character editor (train stats: surname, stats) takes every key you type as an answer. From now on NOTHING of ours is sent, no alias,
        macro, speedwalk, hotkey or keypad-move touches your typing, until the editor is left."""
        if not s.editor_guard or s.editor: return
        s.editor = True; s.editor_t = s.now(); s.editor_key_t = s.now()
        s.say("Character editor: everything automatic is paused and your typing goes to the game exactly as typed (%s). It resumes when you leave the editor (or /editoroff)." % (why or "train stats"))
    def leave_editor(s, why=""):
        if s.editor:
            s.editor = False; s.say("Character editor closed%s: automation can send again." % ((" (" + why + ")") if why else ""))
            s.hold_until = max(s.hold_until, s.now() + 2.0)
    def chat_send(s, cmd, channel, text):
        ok = s.send(cmd)
        if ok and s.chat is not None: s.chat.add_mine({"telepath": "tell"}.get(channel, channel), text, s.now())
        return ok
    def vitals(s):
        try: hp, mx, mana = s._vit(); return int(hp), int(mx), int(mana)
        except Exception: return 0, 0, 0
    def frac(s):
        hp, mx, _m = s.vitals(); return (100.0 * hp / mx) if mx else 100.0

    # ------------------------------------------------------------ the monster table
    def load_monsters(s, path):
        try:
            import apex_monsters
            s.db = apex_monsters.load(path)
        except Exception as ex: s.db = {}; s.say("monsters.txt not loaded: %s" % ex)
        return len(s.db)
    def find_mon(s, name):
        """'large elite orc guard' -> ('elite orc guard', [rows]) by whole-word suffix, longest first. (None, None) if unknown."""
        w = re.findall(r"[a-z'\-]+", (name or "").lower())
        for i in range(len(w)):
            k = " ".join(w[i:])
            if k in s.db: return k, s.db[k]
        return None, None
    @staticmethod
    def worst(rows):
        """Several rows can share a name; judge by the toughest."""
        return max(rows, key=lambda m: (m.hps, m.exp)) if rows else None
    def mon_info(s, shown):
        k, rows = s.find_mon(shown); m = s.worst(rows)
        return "%s (%d hp)" % (shown, m.hps) if m else shown

    # ------------------------------------------------------------ the attack decision (one place, so Why? can explain it)
    def judge(s, shown, color=None, hostile=False):
        """-> (attack?, reason, key).  Order: capital letter, this script's list, your list, built-in town folk, colour, monsters.txt."""
        name = (shown or "").strip().lower()
        if not name: return False, "empty name", None
        if shown.strip()[0].isupper(): return False, "starts with a capital letter: a player or a named NPC", None
        key, rows = s.find_mon(name); m = s.worst(rows)
        sid = s.script_ignore.get(s.selected.label, "") if s.selected else ""
        for w in ([] if hostile else _words(sid)):                                    # something that is hitting us is fought even if its name is on a never-attack list (a wild dog vs. the town dogs)
            if _has(name, w): return False, 'this script\'s "never attack" list has "%s" (Combat page, bottom box)' % w, key
        for w in ([] if hostile else _words(s.ignore)):
            if _has(name, w): return False, 'your "Never attack (words)" list has "%s" (matches the whole word)' % w, key
        bw = next((w for w in sorted(HARD_SKIP) if _has(name, w)), None) or ("old man" if _has(name, "old man") else None)
        if bw: return False, 'built-in town-folk rule: "%s" (guardsmen, templars, shopkeepers, trainers, messengers, townsfolk and the old man are never attacked)' % bw, key
        sw = next((w for w in sorted(SOFT_SKIP) if _has(name, w)), None)
        if sw and not hostile and not (m and key not in SOFT_SKIP and m.exp > 5): return False, 'built-in rule: a plain "%s" is a town NPC (a qualified one like "dark priest" would be attacked)' % sw, key
        if color and color in _words(s.skip_colors): return False, 'its name is shown in %s, and "Never attack names in colour" has %s' % (color, color), key
        if m:
            if m.peaceful: return False, "monsters.txt: peaceful NPC (exp %d, hp %d)" % (m.exp, m.hps), key
            if m.exp <= 5: return False, "monsters.txt: gives only %d exp: a town NPC, quest creature, guardian or spirit" % m.exp, key
            if s.max_hps and m.hps > s.max_hps: return False, "monsters.txt: %d hp is over your limit of %d" % (m.hps, s.max_hps), key
            if s.skip_antimagic and m.antimagic: return False, "monsters.txt: AntiMagic and you skip those", key
            return True, "monsters.txt: %s, %d hp, %d exp" % (key, m.hps, m.exp), key
        return True, "not in monsters.txt, so it is attacked by its name", key
    def attack_text(s, shown, key):
        full = key or " ".join(re.findall(r"[a-z'\-]+", shown.lower()))
        last = (full.split() or ["?"])[-1]
        return s.attack_cmd.replace("{name}", full).replace("{last}", last)
    def why_not(s, text):
        t = (text or "").strip().lower()
        if not t: return ["Type part of a monster's name first."]
        out = []
        here = [m for m in s.monsters if t in m.lower()]
        for m in here:
            ok, why, key = s.judge(m, s.shown_colors.get(m.lower()))
            out.append("IN THIS ROOM: %s\n%s: %s\nColour seen: %s\n%s" % (m, "WILL ATTACK" if ok else "SKIPPED", why, s.shown_colors.get(m.lower(), "not read"),
                                                                           ("Command: " + s.attack_text(m, key)) if ok else ""))
        names = sorted(k for k in s.db if t in k)[:8]
        for k in names:
            ok, why, _k = s.judge(k)
            mm = s.worst(s.db[k]); st = ("%d hp, %d exp, AC %s, MR %d" % (mm.hps, mm.exp, mm.ac, mm.mr)) if mm else ""
            out.append("monsters.txt: %s (%s)\n%s: %s%s" % (k, st, "WOULD ATTACK" if ok else "WOULD SKIP", why, ("\nCommand: " + s.attack_text(k, k)) if ok else ""))
        if not out:
            ok, why, key = s.judge(t)
            out.append("'%s' is not in monsters.txt and not in this room.\n%s: %s" % (t, "WOULD ATTACK" if ok else "WOULD SKIP", why))
        out.append("(Colours are read from the screen; a capital letter, your lists and monsters.txt decide the rest.)")
        return out

    # ------------------------------------------------------------ plan / control
    def select(s, pf):
        s.selected = pf; s.say("Selected %s." % pf.label)
    def safe_to_run(s, pf):
        """Refuse a script whose own path crosses a room that has killed this character or holds a monster far beyond it (type /unsafe on to override for 30 minutes)."""
        try: bad = s.safety.check_script(pf)
        except Exception: return True
        if not bad: return True
        for nm, why in bad[:6]: s.say("DANGER on %s: %s - %s" % (getattr(pf, "label", "script"), nm, why))
        s.alert("Not starting %s: it passes rooms you probably cannot survive. /unsafe on overrides." % getattr(pf, "label", "script"))
        return False
    def loop_plan(s, pf, steps):
        """-> (steps, loops, note). MegaMUD paths are mostly NOT closed circuits (about 9 in 10 end in a different room than they start in), so on their own they run
        once and stop. With 'loop_forever' on, such a path is closed here: after its last step the character walks from the end room back to the start
        (the merged map's shortest known route; failing that, the recorded path backwards) and goes round again until you press Stop."""
        if s.safety is not None: s.safety.apply()
        if getattr(pf, "is_loop", False): return steps, True, ""
        if not getattr(s, "loop_forever", True) or not steps or not getattr(pf, "start", None) or not getattr(pf, "end", None): return steps, bool(getattr(pf, "is_loop", False)), ""
        back = None; how = ""
        try:
            if s.nav():
                a = s.net.canon(pf.end, getattr(pf, "region", None)); b = s.net.canon(pf.start, getattr(pf, "region", None))
                r = s.net.route(a, {b}) if a is not None and b is not None else None
                cap = max(60, 2 * len(steps) + 20)
                if r is not None and len(r[0]) > cap: return steps, False, "the way back from the end to the start is %d steps (a travel path, not a hunting loop), so it runs once" % len(r[0])
                if r is not None: back = list(r[0]); how = "the map's shortest way back" + (" that avoids dangerous rooms" if getattr(s.net, "danger_nodes", None) else "")
            if back is None and not getattr(s.net, "danger_nodes", None):
                r = s.lib.route(pf.end, pf.start)
                if r is not None and len(r) <= max(60, 2 * len(steps) + 20): back = list(r); how = "the known way back"
        except Exception as ex: s.say("loop: could not plan the way back (%s)" % ex)
        if back is None:                                                      # no route on the map: walk the recorded path backwards (plain moves only)
            mv = [str(x).strip() for x in steps]
            if mv and all(x.lower() in AP.OPP for x in mv): back = [AP.OPP[x.lower()] for x in reversed(mv)]; how = "the recorded path backwards"
        if back is None: return steps, False, "no way back from the end of this path to its start is known, so it will run once"
        return list(steps) + [Step(c) for c in back], True, "%d step(s) %s from the end to the start, so it repeats" % (len(back), how)
    def _begin(s, walk, steps, label, loop):
        s.queue = list(walk) + list(steps); s.plan_len = len(s.queue); s.laps = 0
        s.loop_steps = list(steps) if (loop and steps) else None
        s.name = label; s.auto_move = True; s.waiting = False
    def start(s, pf=None, current=None, loop=True, force=False):
        pf = pf or s.selected
        if pf is None: s.say("Pick a script first."); return False
        if not s.needs_ok(pf): return False
        if s.safety is not None and not s.safe_to_run(pf): return False
        s.selected = pf; walk = []
        if getattr(pf, "label", "") and s.profile_script != pf.label: s.profile_script = pf.label; s.settings_dirty = True      # 'Run profile' starts this again
        cur = current or (None if force else s.anchor)
        if not force and s.nav():
            # start from ANYWHERE: the live position tracker + the whole merged map decide (not just a room you typed in)
            here = s._here_node(); starts = s.net.canon_all(pf.start)
            if here is not None and here in starts: cur = pf.start; current = None
            elif not (current and current != pf.start and s.lib.route(current, pf.start)):
                s._then_loop = loop
                return s.go_hunt(pf)                           # route to the script's start across every known path, walk it, then run the script
        if cur and cur != pf.start and not force:
            w = s.lib.route(cur, pf.start)
            if w is None:
                s.say("No known route from that room to the start of %s. Stand at its start, or use Go there & hunt." % pf.label); return False
            walk = w
        steps = [Step(a, r_, pf.region) for (r_, _f, a) in pf.steps]
        steps, looped, note = s.loop_plan(pf, steps) if loop else (steps, False, "")
        s._begin(walk, steps, pf.label, loop and looped)
        s.say("%s: %d step(s) to reach the start, %d in the script%s." % (pf.label, len(walk), len(steps), " (repeats)" if s.loop_steps else ""))
        if note: s.say("Loop: " + note + ".")
        return True
    def stop(s, msg="Stopped."):
        if s.roam is not None: s.roam.on_stop(msg)
        s._plan = None; s._resync_job = None
        s.queue = []; s.loop_steps = None; s.auto_move = False; s.waiting = False; s.goal = None; s.pause_reason = ""; s.say(msg)
    def all_off(s):
        s.auto_attack = s.auto_heal = s.auto_buff = s.auto_loot = s.auto_search = False
        if s.code is not None: s.code.stop_all()
        s.stop("All automation off.")
    def progress(s):
        n = s.plan_len; return (max(0, min(n, n - len(s.queue))), n, s.laps)
    def state(s):
        if s.selected is None and not (s.auto_move and s.queue): return ("none", "NO SCRIPT SELECTED")
        if s.auto_move and s.queue: return ("paused", "PAUSED: " + s.pause_reason) if s.pause_reason else ("active", "SCRIPT ACTIVE")
        return ("selected", "SCRIPT SELECTED")
    def set_anchor(s, rid):
        s.anchor = rid
        try:
            if s.loc is not None and s.net is not None: s.loc.cands = set(s.net.canon_all(rid)); s.loc.seeded = 0
        except Exception: pass
        s.say("Noted: you are in room %s." % rid)
    def nav(s): return bool(s.net)
    def _here_node(s):
        try:
            st = s.loc.state() if s.loc else {"kind": "unknown"}
            if st["kind"] == "here": return st["node"]
        except Exception: pass
        return None
    def go_to(s, nodes, label="", then=None, recovered=False):
        """Walk to any room in `nodes` using the merged map (apex_nav). then = a script to start on arrival.
        The search runs on a worker thread; if it is not finished within 50 ms the window carries on and the trip starts when it is (see poll_plans)."""
        if not s.nav(): s.say("The map isn't loaded (no Rooms.md / .mp files)."); return False
        if s.safety is not None:
            try: s.safety.apply()
            except Exception as ex: s.say("safety: %s" % ex)
        nodes = set(nodes)
        if not nodes: s.say("No room called '%s' on the map." % label); return False
        if then is not None and not s.needs_ok(then, label): return False
        src = s._here_node(); cands = set()
        if src is not None:
            try: cands = set(s.net.candidates_for_title(s.title) or []) - {src}
            except Exception: cands = set()
        else:
            cands = set(s.loc.cands) if s.loc else set()
        job = s.net.plan_async(src, cands, nodes); ctx = (nodes, label, then, recovered, src, cands)
        try: res = job.result(timeout=0.05)
        except concurrent.futures.TimeoutError:
            s._plan = (job, ctx); s.say("Working out the way%s..." % ((" to " + label) if label else "")); return True
        except Exception as ex: s.say("Route search failed: %s" % ex); return False
        s._plan = None
        return s._go_finish(ctx, res)
    def poll_plans(s):
        """Called every tick: finish a trip or a re-plan whose search was still running when it was asked for."""
        p = getattr(s, "_plan", None)
        if p is not None and p[0].done():
            s._plan = None
            try: res = p[0].result()
            except Exception as ex: s.say("Route search failed: %s" % ex); res = None
            if res is not None: s._go_finish(p[1], res)
        q = getattr(s, "_resync_job", None)
        if q is not None and q[0].done():
            s._resync_job = None
            try: res = q[0].result()
            except Exception: res = None
            if res is not None and s.queue and id(s.queue[0]) == q[1]: s._resync_apply(q[2], res)
    def _go_finish(s, ctx, res):
        nodes, label, then, recovered, src, cands = ctx
        r, many = res
        if r is None:
            if not cands:
                if src is None and not recovered and s.errands is not None and s.errands.recover(nodes, label, then): return True
                if src is None: s.say("I can't tell which room you are in ('%s' is not on the map yet). Take one step and look, or use 'I am in' + 'I am here' in the panel." % (s.title or "?"))
                else: s.say("No known route to %s from '%s' (map room %s) and no other room of that name has one." % (label or "there", s.net.name(src), src))
                return False
            groups = {}                                                       # several rooms fit: route from each; if they mostly agree, go
            for c, rr in many.items(): groups.setdefault(tuple(rr[0]), []).append((c, rr))
            if not groups:
                s.say("%d room(s) fit '%s' and none has a known route to %s." % (len(cands), s.title, label or "there")); return False
            best = max(groups, key=lambda k: len(groups[k]))
            if len(groups[best]) * 2 <= len(cands) and len(groups) > 1:
                if not recovered and s.errands is not None and s.errands.recover(nodes, label, then): return True
                s.say("%d rooms fit '%s' and their routes differ. Take one step so I can tell which one you are in, then press Go again." % (len(cands), s.title)); return False
            src, r = groups[best][0]
            s.say("%d room(s) fit '%s'; %d take the same way, so I'm going with it." % (len(cands), s.title, len(groups[best])))
        cmds, _cost, _dst = r
        steps = []
        loops = False
        if then is not None:
            steps = [Step(a, r_, getattr(then, 'region', None)) for (r_, _f, a) in then.steps]
            if getattr(s, '_then_loop', True):
                steps, loops, note = s.loop_plan(then, steps)
                if note: s.say("Loop: " + note + ".")
        s._begin(cmds, steps, label or "trip", bool(then is not None and loops)); s._then_loop = True
        s.goal = label; s.say("Going to %s: %d step(s)%s." % (label or "there", len(cmds), (", then " + then.label) if then is not None else ""))
        return True
    def go_hunt(s, pf):
        if not s.nav(): return s.start(pf, current=s.anchor)
        return s.go_to({s.net.canon(pf.start, pf.region)}, AP.clean_name(pf.start_hdr[2]) if pf.start_hdr and len(pf.start_hdr) > 2 else "the start", then=pf)
    def go_travel(s, pf):
        return s.go_to({s.net.canon(pf.end, pf.region)} if s.nav() else set(), AP.clean_name(pf.end_hdr[2]) if pf.end_hdr and len(pf.end_hdr) > 2 else "the end")
    # ------------------------------------------------------------ go anywhere: waypoints, shortcuts, rooms by name, scripts by name
    SHORTCUTS = (("bank", "bank_name"), ("shop", "sell_shop"), ("sell", "sell_shop"))
    def set_waypoint(s, name):
        n = s._here_node() if s.nav() else None
        if n is None: s.say("I can't tell which room this is on the map yet. Take a step and look, then try again."); return False
        s.waypoints[name.strip().lower()] = {"node": AN.node_key(n), "title": s.title or s.net.name(n)}; s.save()
        s.say("Waypoint '%s' saved: %s." % (name.strip().lower(), s.title or s.net.name(n))); return True
    def find_places(s, text):
        """-> (label, set(nodes)): a waypoint, then a shortcut (bank / shop), then any room whose name contains the text."""
        q = (text or "").strip().lower()
        if not q or not s.nav(): return q, set()
        for k, w in s.waypoints.items():
            if k == q:
                n = AN.key_node(w.get("node", ""))
                if n is not None and s.net.known(n): return k, {n}
                return k, set(s.net.find_named(w.get("title", "")))
        pre = [k for k in s.waypoints if k.startswith(q)]
        if len(pre) == 1: return s.find_places(pre[0])
        for word, attr in s.SHORTCUTS:
            if q == word and getattr(s, attr, ""): return getattr(s, attr), set(s.net.find_named(getattr(s, attr)))
        return q, set(s.net.find_named(q))
    def find_script(s, text):
        q = (text or "").strip().lower(); out = []
        for pf in s.lib.paths.values():
            try:
                lab = pf.label.lower()
                if q and (q == lab or q in lab or q in pf.fname.lower()): out.append(pf)
            except Exception: pass
        out.sort(key=lambda p: (p.label.lower() != q, len(p.label))); return out
    def goto(s, text, then_script=""):
        if not s.nav(): s.say("The map isn't loaded."); return False
        label, nodes = s.find_places(text)
        if not nodes: s.say("No waypoint or room called '%s'. Try /rooms %s, or /wp add <name> to save the room you are in." % (text, text)); return False
        pf = None
        if then_script:
            found = s.find_script(then_script)
            if not found: s.say("No script matching '%s' (see /scripts)." % then_script); return False
            pf = found[0]; s.select(pf)
        return s.go_to(nodes, label, then=pf)
    def go_named(s, name):
        if not s.nav(): s.say("The map isn't loaded."); return False
        return s.go_to(set(s.net.find_named(name)), name)
    # route recorder
    def start_recording(s):
        s.recording = []; s.rec_from = s._here_node() if s.nav() else None; s.say("Recording your commands%s." % (" (starting at '%s')" % s.title if s.rec_from is not None else ""))
    def stop_recording(s, name=""):
        rec, s.recording = (s.recording or []), None
        if not rec: s.say("Nothing was recorded."); return
        name = name or "route %d" % (len(s.routes) + 1); s.routes[name] = rec
        rf = getattr(s, "rec_from", None); s.rec_from = None
        if rf is not None: s.route_start[name] = {"node": AN.node_key(rf), "title": s.net.name(rf) if s.nav() else ""}
        s.save(); s.say("Saved route '%s' (%d commands)." % (name, len(rec)))
    def delete_route(s, name): s.routes.pop(name, None); s.save()
    def run_route(s, name, pf=None, loop=False, travel=True):
        cmds = list(s.routes.get(name, []))
        if not cmds: s.say("That route is empty."); return
        st = s.route_start.get(name)
        if travel and st and pf is None and s.nav():                           # a route recorded from a known room: walk there first, from wherever you are, then run it
            n0 = AN.key_node(st.get("node", "")); here = s._here_node()
            if n0 is not None and n0 in s.net.out_nodes() and here != n0:
                class _PF: pass
                p = _PF(); p.steps = [(0, 0, c) for c in cmds]; p.is_loop = bool(loop); p.label = "route " + name
                if s.go_to({n0}, st.get("title") or "the route start", then=p, recovered=True): return
        if loop and pf is None: s._begin([], cmds, name, True); s.say("Looping route '%s' (%d commands)." % (name, len(cmds))); return
        steps = [a for (_r, _f, a) in pf.steps] if pf is not None else []
        if pf is not None: s.selected = pf
        s._begin(cmds, steps, name, bool(pf is not None and pf.is_loop)); s.say("Running route '%s' (%d commands)%s." % (name, len(cmds), (", then " + pf.label) if pf else ""))
    def on_sites(s): s.save()

    # ------------------------------------------------------------ text from the game
    def on_text(s, plain):
        t = s.now(); s.last_text = t
        if s.t0 is None: s.t0 = t
        data = s.tail + plain
        if "\b" in data:                                        # the game overstrikes letters ('nW<bs>orth'): keep what is left on screen
            while True:
                d2 = re.sub(r"[^\n\x08]\x08", "", data)
                if d2 == data: break
                data = d2
            data = data.replace("\x08", "")
        if not data.islower(): data = _DEOBF.fix_text(data) if _DEOBF is not None else data      # 'nUorth' -> 'north' whatever way the game scrambled it
        lines = data.split("\n"); s.tail = lines[-1]
        if PROMPT_RE.match(s.tail.strip() or "x") or re.search(r"\[HP=\d+", s.tail):
            s.last_prompt = t; s.game_resting = "(Resting)" in s.tail                  # the game shows '(Resting)' in the prompt while you sit
        for raw in lines[:-1]:
            ln = raw.replace("\r", "").rstrip()                  # leading spaces kept: the party list rows need them
            if not ln.strip(): s.block = []; continue
            rest = ln.strip(); npro = 0
            while True:                                           # the game redraws its prompt over itself, leaving '[HP=171You gain 1875 experience.' or '[HP=171[HP=171/MA=12]:Eeter swings at you': strip every prompt fragment
                m = PROMPT_FRAG.match(rest)
                if not m: break
                rest = rest[m.end():].lstrip(); npro += 1
            if npro:
                s.last_prompt = t; s.block = []; s.game_resting = "(Resting)" in rest
                if getattr(s, "spells_open", False) and s.spells_new: s.finish_spells()
                ln = rest                                         # the game prints its next line right after the prompt: keep it
                if not ln.strip(): continue
            try: s.line(ln, t)
            except Exception as ex: s.say("text error: %s" % ex)

    LOST_RE = re.compile(r"^(?:Connection terminated because of|Returning to BBS\b|Make your selection \(or \?|Applications \(APPLICATIONS\)|\[Connection closed by remote host)", re.I)
    TOLL_RE = re.compile(r"You do not have enough to cover the toll of (\d+) (\w+)", re.I)

    def line(s, raw, t):
        if _GUARD is not None and _GUARD.is_chat(raw.strip()):          # other players decide what chat says: it never acts like a server message (no needs learning, triggers, scripts, combat or room parsing)
            for mod in (s.party, s.chat, s.pdir, s.sounds):              # only the party's @-requests, the chat log, the players' remote orders (all rank-checked) and your sound rules see it
                if mod is not None:
                    try: mod.feed(raw if mod in (s.chat, s.party) else raw.strip(), t)
                    except Exception as ex: s.say("%s error: %s" % (type(mod).__name__.lower(), ex))
            if getattr(s, "triggers_on_chat", False):                    # off by default: anyone can type text that matches your trigger. Turn on only for triggers about chat itself.
                for mod in (s.triggers, s.code):
                    if mod is not None:
                        try: mod.feed(raw.strip(), t)
                        except Exception: pass
            return
        if s.needs is not None and s.needs_guard and ("need" in raw or "must" in raw) and s.title and s.recent_cmds and t - s.recent_cmds[-1][1] < 6.0:
            try:
                rec = s.needs.learn_from_line(raw.strip(), s.title, s.recent_cmds[-1][0])
                if rec:
                    s.say("The game says you need '%s' to '%s' from '%s'. Remembered: that move is avoided until you carry it (/needs lists them)." % (rec["item"], rec["cmd"], rec["title"]))
                    s.needs.refresh_inventory()
                    if s.auto_move and s.queue: s.stop("Stopped: the game says you need '%s' here." % rec["item"])
            except Exception as ex: s.say("needs: %s" % ex)
        for mod in (s.status, s.party, s.chat):
            if mod is not None:
                try: mod.feed(raw, t)
                except Exception as ex: s.say("module error: %s" % ex)
        if s.LOST_RE.match(raw.strip()) and s.gate() and s.last_prompt > s.lost_t and t - s.lost_t > 5.0:       # the game dropped us back to the BBS: typing 'par' / 'bles' there wanders through BBS menus
            s.editor = False; s.lost_t = t; s.all_off(); s.say("The game connection was lost (the BBS menu is showing). Everything is OFF and nothing more will be typed until the game prompt is back.")
            if s.sounds is not None: s.sounds.fire("disconnect")
            try: s.alert("Game connection lost"); s.chime()
            except Exception: pass
        mt = s.TOLL_RE.match(raw.strip())
        if mt and t - getattr(s, "toll_t", -1e9) > 60.0:                                  # a toll gate and not enough coins: say so plainly (the usual cause is a bank visit that kept nothing back)
            s.toll_t = t; s.say("Toll gate: it wants %s %s and you do not have enough. Withdraw some money first (the bank errand keeps 'Keep this much copper' back so this does not happen)." % (mt.group(1), mt.group(2)))
            try: s.alert("Toll: %s %s needed" % (mt.group(1), mt.group(2))); s.chime()
            except Exception: pass
        ln = raw.strip()
        if s.safety is not None:
            try: s.safety.feed(ln, t)
            except Exception as ex: s.say("safety text error: %s" % ex)
        if s.abil is not None:
            try: s.abil.feed(ln, t)
            except Exception as ex: s.say("ability text error: %s" % ex)
        if s.doors is not None:
            try: s.doors.feed(ln, t)
            except Exception as ex: s.say("door text error: %s" % ex)
        if s.errands is not None:
            try: s.errands.feed(ln, t)
            except Exception as ex: s.say("errand text error: %s" % ex)
        if s.editor_guard:
            if not s.editor and s.EDITOR_OPEN.search(ln): s.enter_editor("the game's character screen opened")
            elif s.editor and t - s.editor_t > 1.0 and (s.EDITOR_EXIT.search(ln) or (ln.startswith("Obvious exits:") and t - s.editor_t > 3.0)): s.leave_editor("the game left it")
        if s.intel is not None: s.intel.on_line(ln)
        if s.pdir is not None:
            try: s.pdir.feed(ln, t)
            except Exception as ex: s.say("players error: %s" % ex)
        for mod in (s.stats, s.who, s.triggers, s.sounds, s.code):
            if mod is not None:
                try: mod.feed(ln, t)
                except Exception as ex: s.say("%s error: %s" % (type(mod).__name__.lower(), ex))
        if ln.startswith("Obvious exits:"): s.room_done(ln, t); return
        lm_ = LEADER_ENTERS_RE.match(ln)
        if lm_: s.pending_special = ("go " + lm_.group('what').split()[-1], t)
        fm = FOLLOW_RE.match(ln)
        if fm:                                                         # the game moved us after the party leader: that is a step we walked, so the map should learn it
            mv = MOVE_SHORT.get(fm.group(1).lower())
            if mv:
                s.last_move = mv; s.followed = True; s.drop_loot()                      # the 'get' orders were for the room we just left
                if s.recording is not None: s.recording.append(mv)
            return
        s.block.append(ln)
        if ln.startswith("*Combat Engaged*"):
            s.engaged = True; s.engaged_t = s.now()
            if s.abil is not None: s.abil.combat_started()
            return
        if ln.startswith("*Combat Off*"):
            s.engaged = False; s.fight_dealt = 0
            if s.look_after_fight and not s.fast: s.need_look = True
            return
        m = re.match(r"^You gain (\d[\d,]*) experience", ln)
        if m:
            s.exp += int(m.group(1).replace(",", "")); s.kills += 1                                  # one 'You gain N experience' = one kill (combat-off lines fire many times per kill)
            if s.roam is not None: s.roam.note_kill()
            if s.intel is not None: s.intel.kill(int(m.group(1).replace(",", "")), s.char.get("level", 0))
            if s.intel is not None and s.selected is not None and s.auto_move and s.loop_steps: s.intel.run_kill(getattr(s.selected, "label", ""), s.char.get("level", 0), int(m.group(1).replace(",", "")))
            if s.last_target and s.forget(s.last_target): pass
            else: s.monsters = []; s.attackers = {}                                                       # could not tell which one died: start again from a look
            s.need_look = True; s.kill_look = True                                                        # EVERY kill is followed by a look (even in fast mode): that is how the next enemy in the room is found and engaged
            if s.assist and s.now() - s.assist[1] < 20.0: s.assist = None                                 # the leader's target (probably this one) is dead
            s.cast_n = 0; s.last_target = ""; s.last_attack = -1e9                                  # keep the others, look again, and go straight on to the next one
            return
        if ln.startswith('You say "') and t - s.last_attack < 8.0 and ln[9:-1] == s.last_attack_cmd:        # the game did not know the target: it just said our attack out loud
            if not s.forget(s.last_attack_name): s.monsters = []; s.attackers = {}
            s.need_look = True; s.last_attack = t; return
        if ln.startswith("You may not be in autocombat"):                     # 'sys goto' is refused while fighting: try the escape again in a few seconds (3 times)
            if t - s.flee_t > 120.0: s.flee_tries = 0
            s.flee_t = t
            if s.flee_tries < 3 and s.flee_cmd: s.flee_tries += 1; s.last_panic = t - 14.0; s.say("The game won't teleport you in combat: trying again in 6 s (%d/3)." % s.flee_tries)
            else: s.alert("Could not leave: '%s' is refused in combat. Fight on, or flee by hand." % s.flee_cmd)
            return
        if ln.startswith(("There is no exit in that direction", "You can't go", "You cannot go", "You can't move", "You are too ", "The way is blocked", "You must ")) or re.match(r"^The .{1,40} (?:is|are) (?:closed|locked)\b", ln):
            s.move_fail_t = t
            if s.doors is not None and not s.doors.job and s.doors_re.search(ln):
                try: s.doors.on_blocked(ln, t)
                except Exception as ex: s.say("door error: %s" % ex)
        if ln.startswith("There is no exit in that direction"):
            if s.auto_move and s.queue and s.last_move and t - s.last_manual > 5.0 and t - s.last_noexit > 3.0:
                s.last_noexit = t; s.last_move = None
                pf = s.selected
                if t - getattr(s, "_noexit_t0", -1e9) > 600.0: s._noexit_t0 = t; s._noexit_n = 0
                s._noexit_n = getattr(s, "_noexit_n", 0) + 1
                if pf is not None and s.nav() and s._noexit_n <= 3 and s.needs_ok(pf):            # self-heal: work out where I really am and route back to the script (3 tries per 10 min)
                    s.stop("the game says there is no exit that way - I lost my place on the script. Finding it again (try %d/3)." % s._noexit_n)
                    s._then_loop = True; s.go_hunt(pf)
                    return
                s.stop("the game says there is no exit that way - the script is off course (a step was probably lost).")
                s.alert("Script stopped: 'There is no exit in that direction!' Go back to a start room and press Start again."); s.chime()
            return
        if ln.startswith("You do not see ") and ln.endswith(" here!") and t - s.last_atk_cast < 3.0:          # an attack spell went at a monster that is gone: forget it (never retried on yourself)
            if not s.forget(s.atk_name): s.monsters = []; s.attackers = {}
            s.need_look = True; s.last_atk_cast = -1e9; return
        if re.match(r"^You (?:do not|don't) have enough (?:mana|magic)", ln): s.no_mana_until = t + 20.0; s.say("Not enough mana: melee only for a bit."); return
        wm = re.match(r"^The effects of (.+?) wear off", ln)
        if wm: s.expired[wm.group(1).strip().lower()] = t; return
        if (ln.startswith("Why would you want to cast a spell on that") or (ln.startswith("You do not see ") and ln.endswith(" here!"))) and t - s.last_cast[1] < 3.0 and s.last_cast[0]:
            nm = (s.char.get("name") or "").split(" ")[0]
            if nm and not s.buff_self: s.buff_self = True; s.say("Spell went at a stale target - casting buffs on '%s' from now on." % nm)
            if nm: code = s.last_cast[0].split(" ")[0]; s.last_cast = ("", -1e9); s.send("%s %s" % (code, nm))
            return
        am = ATTACKER_RE.match(ln)
        if am: s.note_attacker(am.group('n'), t)
        am = ARRIVE_RE.match(ln)
        if am and not ln.startswith("You "):
            nm = am.group('n')
            s.monsters.append(nm)
            ok, why, _k = s.judge(nm, None)
            if not ok: s.skips[nm.lower()] = (why, t)
            return
        am = LEFT_RE.match(ln)
        if am: s.forget(am.group('n')); return
        m = HIT_BY_ME_RE.match(ln)
        if m:
            tn = TARGET_NAME_RE.match(ln)
            if tn: s.last_target = tn.group('n').strip().lower()
        if m: n = int(m.group(1)); s.hits += 1; s.dmg_done += n; s.fight_dealt += n; s.last_dealt_t = t; s.engaged = True; return
        m = SPELL_DMG_RE.match(ln)
        if m: n = int(m.group(1)); s.dmg_done += n; s.fight_dealt += n; s.spell_dmg += n; s.last_dealt_t = t; s.engaged = True; return          # 'You cast holy force at gnoll scout for 37 damage!'
        if re.match(r"^You (?:miss|swing|swipe|lunge)", ln): s.misses += 1; s.last_dealt_t = t; return
        try:
            if s.note_leader_attack(ln, t): pass
        except Exception: pass
        if s.protect_party and s.note_party_attack(ln, t): return
        m = HIT_ME_RE.match(ln)
        if m: n = int(m.group(3)); s.dmg_taken += n; s.last_hit_t = t; s.hit_log.append((t, n)); return
        if ln.startswith("You attempt to cast") and ln.rstrip(".!").endswith("fail"): return          # a failed cast still uses the round: no instant retry
        if ln.startswith("You have already cast a spell this round"): s.last_heal = max(s.last_heal, t - s.cast_gap + 1.3); return
        m = re.match(r"^Name:\s+(.+?)\s{2,}", ln)
        if m: s.char["name"] = m.group(1).strip(); return
        m = re.match(r"^Race:\s+(\w+).*?Exp:\s+(\d+)", ln)
        if m: s.char["race"] = m.group(1); s.char["exp"] = int(m.group(2)); s.char["exp_at"] = s.exp; return
        m = re.match(r"^Class:\s+(\w+)\s+Level:\s+(\d+)", ln)
        if m: s.char["class"] = m.group(1); s.char["level"] = int(m.group(2)); return
        m = re.match(r"^Exp:\s+(\d+)\s+Level:\s+(\d+)\s+Exp needed for next level:\s+(\d+)", ln)
        if m: s.char["exp"] = int(m.group(1)); s.char["exp_at"] = s.exp; s.char["level"] = int(m.group(2)); s.char["need"] = int(m.group(3)); return
        m = re.match(r"^Wealth:\s+(\d+)", ln)
        if m: s.wealth_now = int(m.group(1)); s.char["wealth"] = s.wealth_now; return
        m = re.match(r"^Encumbrance:\s+(\d+)/(\d+)\s+-\s+(\w+)\s+\[(\d+)%\]", ln)
        if m: s.char["enc"] = (int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4))); s.check_inventory(); return
        if ln.startswith("You have the following spells"): s.spells_open = True; s.spells_new = []; return
        m = re.match(r"^\s*(\d+)\s+(\d+)\s+(\w+)\s+(.+?)\s*$", ln)
        if m and getattr(s, "spells_open", False): s.spells_new.append((int(m.group(1)), int(m.group(2)), m.group(3), m.group(4).strip())); return
        if getattr(s, "spells_open", False) and s.spells_new and not ln.startswith("Level"): s.finish_spells()
        m = re.match(r"^You notice (.+) here\.$", ln)
        if m:
            if t - s.last_search_t < 4.0 and s.search_seq == s.room_seq and s.search_key in s.search_rooms:
                rec = s.search_rooms[s.search_key]
                if rec[1] < 50: rec[1] += 1; s.settings_dirty = True          # this room had something hidden: keep searching it
            s.on_notice(m.group(1)); return
        m = re.match(r"^(\d[\d,]*) (platinum|gold|silver|copper|runic)\b.* drops? to the ground", ln)
        if m: s.queue_loot_coins([(m.group(1), m.group(2))])
    def finish_spells(s):
        s.spells_open = False
        if s.spells_new: s.spells = s.spells_new; s.say("Read %d spell(s)." % len(s.spells)); s.learn_spells()
    def learn_spells(s):
        byname = {x[3].lower(): x for x in s.spells}
        if not s.heal_cmd:
            x = byname.get("major healing") or byname.get("minor healing")
            if x: s.heal_cmd = x[2]; s.settings_dirty = True
        if not s.buff_cmd and "bless" in byname: s.buff_cmd = byname["bless"][2]; s.settings_dirty = True
        s.book()
        if not s.atk_spells:                                      # suggest your offensive spells, strongest first (it stays OFF until you tick Cast attack spells)
            got = [x for x in sorted(s.spells, key=lambda x: -x[1]) if x[3].lower() in OFFENSIVE]
            if got: s.atk_spells = ", ".join(x[2] for x in got); s.settings_dirty = True; s.say("Offensive spells found: %s (Combat page > Cast attack spells)." % s.atk_spells)
    def cost(s, code):
        return next((x[1] for x in s.spells if x[2].lower() == (code or "").lower().split(" ")[0]), 0)
    def check_inventory(s): pass

    def room_done(s, ln, t):
        block = s.block; s.block = []
        title = None
        for cand in block:
            c = cand.strip()
            if c and c[0].isupper() and not c.startswith(JUNK) and len(c) <= 50 and not c.endswith(("!", ".")): title = c; break
        if not title: return
        s.need_look = False                                   # a room print answers any pending 'look'
        s.title = title; s.exits = ln[len("Obvious exits:"):].strip().rstrip("."); s.room_seq += 1; s.room_t = t
        s.monsters = []; s.players = []
        for cand in block:
            if cand.startswith("Also here:"):
                for nm in re.split(r",\s*", cand[len("Also here:"):].strip().rstrip(".")):
                    nm = nm.strip()
                    if not nm: continue
                    (s.players if nm[0].isupper() else s.monsters).append(nm)
        s.shown_colors = {}
        if s.monsters and s.color_fn:
            try: s.shown_colors = s.color_fn([m.lower() for m in s.monsters]) or {}
            except Exception: s.shown_colors = {}
        for m in s.monsters:
            ok, why, _k = s.judge(m, s.shown_colors.get(m.lower()))
            if not ok: s.skips[m.lower()] = (why, t)
        move = s.last_move; s.last_move = None
        if move or t - s.tele_t < 15.0: s.attackers = {}; s.drop_loot()          # a step or a teleport: whoever was hitting us in the last room is not here
        if s.loc is not None:
            try: s.loc.update(title, s.exits, move, s._expected_nodes(move))
            except Exception as ex: s.say("locator: %s" % ex)
        try:
            if s.lm is not None:
                import apex_nav as AN
                v0 = s.lm.ver; sig = AN.sig_of(title, s.exits); s.lm.observe(s.prev_sig, move, sig, title)
                if s.intel is not None and (move or sig != s.prev_sig): s.intel.arrive(sig, title, s.monsters, move)
                elif s.intel is not None: s.intel.cur = sig
                ps = s.pending_special; s.pending_special = None
                if ps and not move and s.prev_sig and sig != s.prev_sig and t - ps[1] < 6.0: s.learn_special(s.prev_sig, ps[0], sig, title)
                s.prev_sig = sig
                if s.followed and move:
                    s.follow_steps += 1; s.follow_learned += (1 if s.lm.ver != v0 else 0)
                    if s.follow_steps % 25 == 0: s.say("Following the party leader: %d steps walked, %d new map link(s) learned so far." % (s.follow_steps, s.follow_learned))
        except Exception: pass
        s.followed = False
        if move:
            s.search_key = (title.lower() + "|" + s.exits.lower()); rec = s.search_rooms.setdefault(s.search_key, [0, 0]); rec[0] += 1
            worth = (not s.fast) or rec[1] > 0 or rec[0] == 1 or rec[0] % max(1, s.search_every) == 0      # fast: search where it ever paid off, on the first visit, and every few visits
            if worth and s.auto_search and s.auto_move and s.queue and s.search_cmd and s.search_cmd not in s.cmdq: s.cmdq.append(s.search_cmd)

    # ------------------------------------------------------------ loot
    def on_notice(s, text):
        if not s.auto_loot: return
        coins = COIN_RE.findall(text)
        if coins: s.queue_loot_coins(coins)
        rest = COIN_RE.sub("", text)
        for it in [x.strip(" ,") for x in re.split(r",\s*", rest) if x.strip(" ,")]:
            it = re.sub(r"^(?:a|an|the)\s+", "", it, flags=re.I); low = it.lower()
            if not low or re.fullmatch(r"(?:and|)", low): continue
            if any(_has(low, w) for w in _words(s.loot_skip)): continue
            rule = s.items.get(low)
            if rule is None: s.items[low] = ""; s.settings_dirty = True; rule = ""
            rule = rule or s.item_default
            enc = (s.char.get("enc") or (0, 0, "", 0))[3]
            if rule in ("take", "sell") and s.loot_items and enc < s.max_enc_pct: s.cmdq.append("get " + low)
            else: s.sites.setdefault(s.title, {})[low] = rule or "leave"; s.settings_dirty = True
    def queue_loot_coins(s, coins):
        if not s.auto_loot: return
        for n, kind in coins:
            c = "get %s %s" % (n.replace(",", ""), kind.lower())
            if c not in s.cmdq: s.cmdq.append(c)

    # ------------------------------------------------------------ special moves (go manhole, climb rope ...) learned into the map
    def note_special_cmd(s, cmd, t):
        c = (cmd or "").strip().lower()
        if SPECIAL_RE.match(c): s.pending_special = (c, t)
    def learn_special(s, a, cmd, b, title_b):
        key = a + "\t" + cmd
        if key in s.special_bad: return
        d = s.special.setdefault(a, {}); cur = d.get(cmd)
        here = (s.lm.titles.get(a, a) if s.lm else a)
        if cur is None:
            d[cmd] = b; s.special_ver += 1; s.special_dirty = True
            s.say("Learned a special move: '%s' takes you from %s to %s." % (cmd, here, title_b))
        elif cur != b:                                            # the same command from the same-looking room went to two different places: too ambiguous to trust
            s.special_bad.add(key); d.pop(cmd, None); s.special_ver += 1; s.special_dirty = True
            s.say("Special move '%s' from %s led to two different rooms: not trusting it." % (cmd, here))
    def merge_learned(s, path):
        """Bring rooms and links from an older learned-map file (apex_map.json) into the current one. Safe to repeat: nothing is overwritten."""
        if s.lm is None or not os.path.isfile(path): return 0
        try:
            import apex_nav as AN
            with open(path, encoding="utf-8") as fh: old = AN.LearnedMap.from_json(json.load(fh))
        except Exception as ex: s.say("could not read %s: %s" % (os.path.basename(path), ex)); return 0
        n = 0
        for a, ex in old.edges.items():
            for d, b in ex.items():
                if d not in s.lm.edges[a]: s.lm.edges[a][d] = b; n += 1
        for k, v in old.titles.items(): s.lm.titles.setdefault(k, v)
        for k, v in old.node_titles.items(): s.lm.node_titles.setdefault(k, v)
        for k, v in old.teleports.items(): s.lm.teleports.setdefault(k, v)
        for k, v in getattr(old, "doors", {}).items(): s.lm.doors.setdefault(k, v)
        s.lm.bad |= {b for b in old.bad if b not in s.lm.bad and b not in s.lm.edges}
        if n: s.lm.ver += 1; s.lm.dirty = True; s.say("Merged %d link(s) from %s into your learned map." % (n, os.path.basename(path)))
        return n
    def hook_net(s):
        """Make the routing graph include the special moves (go manhole ...) next to the learned compass links."""
        net = s.net
        if net is None or getattr(net, "_spec_hooked", False): return
        try:                                                      # ASCII reference maps (maps_ref/*.json): a position hint, see apex_atlas
            import apex_atlas as _AA
            base = os.path.dirname(os.path.abspath(s.path)) if getattr(s, "path", None) else os.getcwd()
            for d in (os.path.join(base, "maps_ref"), os.path.join(base, "Default", "maps_ref"), os.path.join(os.path.dirname(base), "maps_ref")):
                if os.path.isdir(d):
                    at = _AA.Atlas(d)
                    if at: net.attach_atlas(at); s.atlas = at; break
        except Exception: pass
        net.gate_fn = lambda: (s.needs.gate_state() if s.needs_active() else None)       # route searches avoid what the character cannot do (apex_needs)
        orig = net.sync; net._spec_ver = None; net._spec_hooked = True
        def sync():
            if net._spec_ver != s.special_ver: net._lver = None
            before = getattr(net, '_rebuilds', 0); orig()
            if getattr(net, '_rebuilds', 0) != before or net._spec_ver != s.special_ver:
                for a, d in s.special.items():
                    for cmd, b in d.items():
                        u, v = net.sig_node(a), net.sig_node(b)
                        if u != v:
                            net.ledges[u].append((v, 1.5, [cmd], cmd)); net.touch()
                            net.names.setdefault(u, s.lm.titles.get(a, a)); net.names.setdefault(v, s.lm.titles.get(b, b))
                net._spec_ver = s.special_ver
        net.sync = sync
    def map_report(s):
        """Compare what we learned by walking (compass links and special moves) with the loaded map files. Returns the lines and writes apex_map_report.txt."""
        if s.lm is None or s.net is None: return ["No learned map or map data is loaded."]
        net, lm = s.net, s.lm; net.sync()
        def mapnodes(sig):
            t = sig.split("|")[0]
            return {n for n in (set(net.by_name.get(t, ())) | set(net.candidates_for_title(lm.titles.get(sig, "")) or [])) if n[0] != "L"}
        def nm(nodes): return ", ".join(sorted({net.name(n) for n in list(nodes)[:3]}))
        same, clash, fresh, unk, amb = [], [], [], set(), []
        def check(a, label, b, special=False):
            if a in lm.bad or b in lm.bad: return
            A, B = mapnodes(a), mapnodes(b); ta, tb = lm.titles.get(a, a), lm.titles.get(b, b)
            if not A or not B: unk.add(ta if not A else tb); return
            if len(A) > 1 or len(B) > 1:                                    # several map rooms share this title (Darkwood Forest ...): a title-to-title link proves nothing
                amb.append("%s --%s--> %s   (%d rooms on the map share one of these titles)" % (ta, label, tb, max(len(A), len(B)))); return
            other = set(); ok = False
            for u in A:
                for (v, _c, cmds, lab) in net.edges.get(u, ()):
                    if lab == label or (cmds and cmds[-1] == label):
                        if v in B: ok = True
                        else: other.add(v)
            row = "%s --%s--> %s" % (ta, label, tb)
            if ok: same.append(row)
            elif other: clash.append("%s   (the map says %s leads to: %s)" % (row, label, nm(other)))
            else: fresh.append(row + ("   [special move]" if special else "   [map has both rooms but not this link]"))
        for a, ex in lm.edges.items():
            for d, b in ex.items(): check(a, d, b)
        for a, ex in s.special.items():
            for cmd, b in ex.items(): check(a, cmd, b, True)
        out = ["MAP CHECK: learned links vs your map files",
               "  confirmed by the map: %d | new links (map lacks them): %d | disagree with the map: %d | rooms not on the map: %d | too ambiguous to judge: %d" % (len(same), len(fresh), len(clash), len(unk), len(amb)),
               "  special moves learned: %d" % sum(len(v) for v in s.special.values()), ""]
        for title, rows in (("DISAGREE (check these first)", clash), ("NEW LINKS (safe to add)", fresh), ("ROOMS NOT ON THE MAP", sorted(unk)), ("TOO AMBIGUOUS TO JUDGE (same title on several map rooms)", amb), ("CONFIRMED", same)):
            out.append("== %s (%d)" % (title, len(rows))); out += ["  " + r for r in rows[:150]]; out.append("")
        try:
            base = os.path.dirname(os.path.abspath(s.default_root)) if s.default_root else "."
            with open(os.path.join(base, "apex_map_report.txt"), "w", encoding="utf-8") as fh: fh.write("\n".join(out))
        except Exception: pass
        return out

    # ------------------------------------------------------------ who is hitting us / what to attack next
    def clean_attacker(s, name):
        """'angry dark monk leaps into the air and' -> 'angry dark monk'. ATTACKER_RE cannot tell where the name ends and the verb begins,
        so use the longest start of the text that is a monster we know (monsters.txt or this room), else cut at the first word that looks like a verb."""
        w = re.findall(r"[a-z'\-]+", (name or "").lower())
        if not w: return ""
        here = {m.lower() for m in s.monsters}
        for k in range(len(w), 0, -1):
            pre = " ".join(w[:k])
            if pre in here or s.find_mon(pre)[0]: return pre
        for i in range(1, len(w)):
            if w[i].endswith("s") and not w[i].endswith("ss") and len(w[i]) > 3: return " ".join(w[:i])
        return " ".join(w)
    def note_party_attack(s, ln, t):
        """A monster is hitting a PARTY MEMBER (not me): remember it, so a leader / fighter goes for it first and the leader does not walk off while it lives."""
        if s.party is None or not s.auto_party or not s.protect_party: return False
        m = ATTACK_OTHER_RE.match(ln)
        if not m or m.group("who").lower() == "you": return False
        who = m.group("who").lower()
        try: names = {k.split()[0].lower() for k in s.party.others()}
        except Exception: names = set()
        if who not in names: return False
        n = s.clean_attacker(m.group("n"))
        if not n or s.is_member_name(n): return False
        s.protect[n] = (s.now(), who)
        if not any(x.lower() == n or x.lower().endswith(" " + n) or n.endswith(" " + x.lower()) for x in s.monsters): s.need_look = True
        return True
    def note_leader_attack(s, ln, t):
        """The party LEADER attacks something ('Eeter moves to attack gnoll scout.', 'Eeter smashes gnoll scout for 17 damage!'): remember it so a follower hits the same
        monster, and look if it is not in the room list we have."""
        P = s.party
        if P is None or not s.auto_party or not getattr(s, "assist_leader", True) or not P.leader: return False
        ld = P.leader.split()[0]
        m = re.match(r"^(?:\[HP=[^\]]*\])?%s %s (?:the )?(?P<mob>[a-z][a-z' -]*?)(?: for \d+ damage| but |, but|[!.]|$)" % (re.escape(ld), LEADER_VERBS), ln, re.I)
        if not m: return False
        n = s.clean_attacker(m.group("mob"))
        if not n or s.is_member_name(n): return False
        s.assist = (n, t)
        if not any(x.lower() == n or x.lower().endswith(" " + n) or n.endswith(" " + x.lower()) for x in s.monsters): s.need_look = True
        return True
    def attackers_recent(s, t, secs=1.5):
        return any(t - e[0] < secs for e in s.attackers.values())
    def is_member_name(s, n):
        try: return n.split()[0].lower() in {k.split()[0].lower() for k in s.party.members}
        except Exception: return False
    def note_attacker(s, name, t):
        n = s.clean_attacker(name)
        if not n or n.startswith(("shield spike", "effects")): return
        e = s.attackers.get(n)
        if e: e[0] = t; e[1] += 1
        else:
            s.attackers[n] = [t, 1]
            if not any(m.lower() == n or m.lower().endswith(" " + n) or n.endswith(" " + m.lower()) for m in s.monsters): s.need_look = True       # hit by something the room list does not have: look
    def forget(s, name):
        """Drop one monster (dead, gone, or not there) from the room list and from the attackers."""
        n = (name or "").strip().lower(); gone = False
        if not n: return False
        for k in list(s.attackers):
            if k == n: del s.attackers[k]; gone = True
        if not gone:
            for k in list(s.attackers):
                if k.endswith(" " + n) or n.endswith(" " + k): del s.attackers[k]; gone = True; break
        for i, m in enumerate(s.monsters):
            if m.lower() == n: del s.monsters[i]; return True
        for i, m in enumerate(s.monsters):
            if m.lower().endswith(" " + n) or n.endswith(" " + m.lower()): del s.monsters[i]; return True
        return gone
    def targets(s):
        """Who to attack, in order: whatever hit us in the last few seconds (even if it was never in the room list), then the rest of the room."""
        t = s.now(); cand = {}
        if s.fight_back:
            for n, e in s.attackers.items():
                if t - e[0] > s.attacker_secs: continue
                ok, _why, key = s.judge(n, None, hostile=True)
                if ok: cand[n] = (n, key, True, e[0])
        if s.protect_party and s.protect:
            for n, (pt, _who) in list(s.protect.items()):
                if t - pt > s.attacker_secs + 6.0: del s.protect[n]; continue
                if n in cand: continue
                ok, _why, key = s.judge(n, None, hostile=True)
                if ok: cand[n] = (n, key, True, pt)
        for m, key in s.attackable():
            if m.lower() not in cand: cand[m.lower()] = (m, key, False, 0.0)
        def score(c):
            """Threat, not list order: the name colour first (red / pink worst, grey / blue weakest), then whatever is hitting us, then the tougher monster (more exp), then the most recent hitter."""
            n, key, hit, ht = c
            col = s.shown_colors.get(n.lower()); cr = COLOR_THREAT.get(col, 1) if col else 1
            _k, rows = s.find_mon(n); mm = s.worst(rows)
            return (-(cr * 10 + (6 if hit else 0)), -(mm.exp if mm else 0), -ht)
        ordered = [(n, key) for n, key, _h, _t in sorted(cand.values(), key=score)]
        try:                                                                    # a follower hits what its leader is hitting, before anything else
            P = s.party
            if P is not None and P.leader and s.assist and getattr(s, "assist_leader", True) and t - s.assist[1] < 12.0:
                an = s.assist[0]; hit = [x for x in ordered if x[0].lower() == an or x[0].lower().endswith(" " + an) or an.endswith(" " + x[0].lower())]
                if not hit:
                    ok, _why, key = s.judge(an, None, hostile=True)
                    if ok and any(m.lower() == an or m.lower().endswith(" " + an) or an.endswith(" " + m.lower()) for m in s.monsters): hit = [(an, key)]
                if hit: ordered = hit[:1] + [x for x in ordered if x not in hit]
        except Exception: pass
        return ordered

    # ------------------------------------------------------------ combat helpers
    def fighting(s):
        t = s.now()
        if s.engaged and t - max(s.last_hit_t, s.last_dealt_t, s.engaged_t) > 15.0: s.engaged = False       # never stay 'in combat' forever if *Combat Off* was missed
        return s.engaged or (t - s.last_hit_t < 4.0) or (t - s.last_dealt_t < 4.0)
    @property
    def combat(s): return s.fighting()
    def attackable(s):
        out = []
        for m in s.monsters:
            ok, _why, key = s.judge(m, s.shown_colors.get(m.lower()))
            if ok: out.append((m, key))
        return out
    def dmg_per_round(s):
        t = s.now(); rec = [n for (tt, n) in s.hit_log if t - tt < s.round_secs * 2]
        return int(sum(rec) / max(1.0, 2.0)) if rec else 0

    # ------------------------------------------------------------ heal / buff helpers
    def book(s):
        """The heal spell table (apex_heals). Built from your spell list and the old single-spell settings the first time it is needed."""
        if not s.heal_book and s.spells:
            s.heal_book = AH.default_book(s.spells, s)
            if s.heal_book: s.settings_dirty = True; s.say("Heal table made from your spells: %s (Healing page)." % ", ".join(b["code"] for b in s.heal_book))
        return s.heal_book
    def pick_heal(s, mana, frac=None):
        """The heal spell for YOU right now ('' = none allowed / affordable). Uses the table on the Healing page."""
        frac = s.frac() if frac is None else frac
        b = s.book()
        if b: return AH.self_pick(b, s.spells, mana, frac)
        byname = {x[3].lower(): x for x in s.spells}                       # no table yet (spell list not read): the old way
        major, minor = byname.get("major healing"), byname.get("minor healing")
        if s.heal_cmd and not (major and minor): return s.heal_cmd
        for x in (major, minor):
            if x and mana >= x[1]: return x[2]
        return s.heal_cmd or ""
    def heal_reserve(s, mana):
        """Mana other spells must leave behind so a heal is always possible."""
        b = s.book()
        if b: return AH.self_worst_cost(b, s.spells)
        return s.cost(s.pick_heal(mana))
    def can_heal(s, mana):
        cmd = s.pick_heal(mana)
        return bool(cmd) and mana >= max(s.heal_mana_min, s.cost(cmd)) and s.now() - s.last_heal >= s.cast_gap
    def do_heal(s, mana, why=""):
        cmd = s.pick_heal(mana); s.last_heal = s.now(); s.healing = True; s.send(cmd)
        return True

    def mana_pct(s, mana):
        s.max_mana = max(s.max_mana, mana, int(s.char.get("maxmana", 0) or 0))
        return (100.0 * mana / s.max_mana) if s.max_mana else 100.0
    def atk_choice(s, mana, shown):
        """Which attack spell to cast at this monster right now ('' = hit it with your weapon). Never uses the mana a heal needs."""
        t = s.now()
        if not s.atk_spell_on or not s.spells or t < s.no_mana_until: return ""
        _k, rows = s.find_mon(shown); mon = s.worst(rows)
        if mon is not None and mon.antimagic: return ""
        if s.atk_min_hps and mon is not None and mon.hps < s.atk_min_hps: return ""
        if s.atk_max_casts and s.cast_n >= s.atk_max_casts: return ""
        if s.mana_pct(mana) < s.atk_mana_floor: return ""
        reserve = s.heal_reserve(mana) if s.auto_heal else 0
        known = {x[2].lower() for x in s.spells}
        for code in _words(s.atk_spells):
            code = code.split(" ")[0]
            if code in known and mana - s.cost(code) >= reserve and mana >= s.cost(code): return code
        return ""
    def buff_code_for(s, name):
        x = next((x for x in s.spells if x[3].lower() == name), None)
        if not x: return ""
        plan = {s.buff_cmd} | {p.partition(":")[0].strip() for p in _words(s.extra_buffs)}
        return x[2] if x[2] in plan else ""

    # ------------------------------------------------------------ the heartbeat (about 2.5 times a second)
    def tick(s):
        if s.safety is not None and s.now() - getattr(s, '_safe_t', -1e9) > 30.0:
            s._safe_t = s.now()
            try: s.safety.apply()
            except Exception: pass
        t = s.now()
        if getattr(s, "_plan", None) is not None or getattr(s, "_resync_job", None) is not None: s.poll_plans()
        hp, mx, mana = s.vitals(); frac = (100.0 * hp / mx) if mx else 100.0
        fight = s.fighting(); s.pause_reason = ""
        if not s.gate(): return
        s.healing = (t - s.last_heal < 6.0)
        if s.sounds is not None:
            try: s.sounds.tick(frac)
            except Exception: pass
        if s.settings_dirty and t - s.last_save > 5.0: s.last_save = t; s.save()
        try:                                                                     # time spent HUNTING a script (not the walk to its start), for the best-spots ranking
            dt = t - getattr(s, "_run_t", t); s._run_t = t
            if s.intel is not None and s.selected is not None and s.auto_move and s.loop_steps and not s.pause_reason: s.intel.run_time(getattr(s.selected, "label", ""), s.char.get("level", 0), dt)
        except Exception: pass
        if t - s.last_send < s.g_send: return
        if t - s.last_text < s.g_quiet and t - s.last_send < 3.0: return        # the game is still sending: wait a beat so no letters are lost
        if s.abil is not None and not s.char.get("class") and not s.abil.asked and not fight and not s.editor and t - s.conn_t > 4.0:
            s.abil.asked = True; s.send("st"); return                           # one 'st' per login: fills the Monitor's Character box and the skills (picklocks / stealth)
        att = s.targets() if (s.monsters or s.attackers) else []
        s.mana_pct(mana)
        # 1. panic / group retreat
        thr = s.panic_hp_below
        group = len(att) >= s.group_retreat > 0
        if group: thr = max(thr, s.group_retreat_hp)
        heal_gate = s.combat_heal_below
        if group and s.auto_heal and frac >= s.panic_hp_below and s.pick_heal(mana):          # outnumbered, but a heal is possible: heal first, run only when it is not
            heal_gate = max(heal_gate, thr)
        elif mx and frac < thr and (fight or att) and t - s.last_panic > 20.0 and s.panic_hp_below and (s.auto_attack or s.auto_heal or s.auto_move):
            if not group and s.can_heal(mana): s.do_heal(mana, "panic"); return
            s.last_panic = t; s.stop("PANIC: HP %d%%%s." % (frac, (", %d monsters here" % len(att)) if group else ""))
            s.alert("HP %d%%: %s" % (frac, ("fleeing with '%s'" % s.flee_cmd) if s.flee_cmd else "script stopped (no escape command set)")); s.chime()
            if s.flee_cmd: s.send(s.flee_cmd)
            return
        # 2. heal
        if s.auto_heal:
            hot = bool(att) or (t - s.last_hit_t < s.round_secs + 2.5)         # something is in the room to fight, or hit us a moment ago (a round is 5 s, 'fighting' only looks back 4)
            if fight or hot:
                s.resting = False                                                  # never sit down to rest while it is going on
                if mx and frac < heal_gate and s.can_heal(mana): s.do_heal(mana); return
            else:
                if frac < s.rest_below: s.resting = True
                elif frac >= s.resume_at: s.resting = False
                if s.resting:
                    s.pause_reason = "healing"
                    if s.can_heal(mana): s.do_heal(mana); return
                    if t - s.last_rest > 8.0 and s.rest_cmd and not s.game_resting: s.send(s.rest_cmd); s.last_rest = t; s.is_resting = True; return
            if not s.resting: s.is_resting = False
            if s.status is not None and not fight and t - s.last_cure > 4.0:
                for kind, cmd in (("blind", s.cure_blind_cmd), ("poisoned", s.cure_poison_cmd), ("diseased", s.cure_disease_cmd)):
                    if cmd and s.status.has(kind) and mana >= s.cost(cmd): s.send(cmd); s.last_cure = t; return
        else: s.resting = s.is_resting = False
        # 3. party
        if s.auto_party and s.party is not None:
            try:
                if s.party.tick(t, mana, fight, bool(att) or bool(s.monsters), frac): return
            except Exception as ex: s.say("party error: %s" % ex)
        # 3a0. your scripts (apex_code): one command at a time, only when the game is quiet
        if s.code is not None and s.code.tasks:
            try:
                if s.code.tick(t, ready=not (fight or att)): return
            except Exception as ex: s.say("script error: %s" % ex)
        # 3a. your own triggers / aliases / timers (apex_triggers)
        if s.triggers is not None:
            try:
                if s.triggers.tick(t, quiet=not (fight or att)): return
            except Exception as ex: s.say("trigger error: %s" % ex)
        # 3b. a buff ran out in the middle of a fight (the game says 'The effects of bless wear off!'): put it back
        if s.buff_in_fight and s.auto_buff and (fight or att) and s.expired and t - s.last_heal >= s.cast_gap and frac >= s.combat_heal_below:
            for nm, et in list(s.expired.items()):
                if t - et > 120.0: s.expired.pop(nm, None); continue
                code = s.buff_code_for(nm)
                if code and mana >= s.cost(code) + (s.heal_reserve(mana) if s.auto_heal else 0):
                    s.expired.pop(nm, None); who = (s.char.get('name') or '').split(' ')[0]
                    full = (code + ' ' + who) if (s.buff_self and who) else code
                    s.last_buff[code] = t; s.last_heal = t; s.last_cast = (full, t); s.send(full); s.say("Buff back up mid-fight: %s" % nm); return
                s.expired.pop(nm, None)
        if s.verify_at and t >= s.verify_at:                                      # I sent an attack a moment ago: am I really fighting? If not, look and try again
            s.verify_at = 0.0
            if not s.engaged and not (t - max(s.last_hit_t, s.last_dealt_t) < 3.0): s.need_look = True; s.last_attack = -1e9
        if s.need_look and (not fight or (s.kill_look and t - s.last_hit_t > 1.0 and not s.attackers_recent(t))) and t - s.last_send >= s.g_cmd: s.need_look = False; s.kill_look = False; s.hold_until = t + 1.2; s.send("l"); return
        # 4. attack
        if s.auto_attack and att and not s.resting and frac >= max(5, s.panic_hp_below) and t - s.last_panic > 12.0:      # no new attack right after a retreat
            if s.max_room_mobs and len(s.monsters) > s.max_room_mobs: s.pause_reason = "too many monsters (%d)" % len(s.monsters)
            else:
                shown, key = att[0]
                if s.atk_spell_on and t - s.last_heal >= s.cast_gap:                          # spell first, weapon in between and whenever the spell can't be afforded
                    code = s.atk_choice(mana, shown)
                    if code:
                        if s.atk_target != shown.lower(): s.atk_target = shown.lower(); s.cast_n = 0
                        full_ = key or " ".join(re.findall(r"[a-z'\-]+", shown.lower()))
                        cmd = s.atk_cmd.replace("{spell}", code).replace("{name}", full_).replace("{last}", (full_.split() or ["?"])[-1])
                        s.cast_n += 1; s.last_heal = t; s.last_atk_cast = t; s.atk_name = shown; s.send(cmd); s.say("Cast: %s  (%s)" % (cmd, shown)); return
            spell_round = s.atk_spell_on and not s.atk_weapon_between and t - s.last_atk_cast < s.round_secs + 0.5      # one action per round and the LAST command wins: a plain attack right after a cast cancelled the spell
            if not spell_round and (not s.engaged or t - max(s.last_dealt_t, s.last_hit_t, s.engaged_t, s.last_attack) > 2 * s.round_secs + 1.0) and t - s.last_attack > 2.5 and not (s.max_room_mobs and len(s.monsters) > s.max_room_mobs):
                shown, key = att[0]; cmd = s.attack_text(shown, key)
                s.last_attack = t; s.last_attack_cmd = cmd; s.last_attack_name = shown; s.verify_at = t + 3.0; s.send(cmd); s.say("Attack: %s  (%s)" % (cmd, shown)); return
            if fight or s.engaged: s.pause_reason = "fighting"
        # 5. buffs, one-shot commands, anti-idle
        if s.auto_buff and not fight and not att:
            keep = s.heal_reserve(mana) if s.auto_heal else 0
            plan = [(s.buff_cmd, max(30.0, float(s.buff_every)))] if s.buff_cmd else []
            for part in _words(s.extra_buffs):
                code, _, mins = part.partition(":")
                try: plan.append((code.strip(), float(mins) * 60 if mins.strip() else 300.0))
                except ValueError: pass
            for code, every in plan:
                if t - s.last_buff.get(code, -1e9) >= every and mana >= max(s.buff_mana_min, s.cost(code) + keep) and t - s.last_heal >= s.cast_gap:
                    nm = (s.char.get('name') or '').split(' ')[0]; full = (code + ' ' + nm) if (s.buff_self and nm) else code
                    s.last_buff[code] = t; s.last_heal = t; s.last_cast = (full, t); s.send(full); return
        if s.cmdq and not fight and not (s.auto_attack and att):
            if t - s.last_send >= s.g_cmd and not s.holding(t):
                c = s.cmdq.pop(0); s.send(c)
                if c == s.search_cmd: s.hold_until = t + 1.3; s.last_search_t = t; s.search_seq = s.room_seq          # wait for the 'You notice ...' answer before moving on
            return                                                     # (do not fall through to walking: that left loot behind)
        if not s.spells and (s.auto_heal or s.auto_buff or s.auto_party) and t - s.spells_asked > 60.0:
            s.spells_asked = t; s.send("spells"); s.say("Reading your spell list."); return
        if s.anti_idle_secs and not (s.auto_move and s.queue) and t - max(s.last_send, s.last_manual, s.last_text) >= s.anti_idle_secs and t - s.last_idle > s.anti_idle_secs:
            s.last_idle = t; s.send(s.idle_cmd); return
        # 5a. housekeeping: the who list, the stats panel's 'exp' refresh and autosave
        if s.who is not None:
            try:
                if s.who.tick(t): return
            except Exception as ex: s.say("who error: %s" % ex)
        if s.intel is not None: s.intel.autosave(t)
        if s.code is not None: s.code.autosave(t)
        if s.pdir is not None:
            try:
                s.pdir.autosave(t)
                if s.who is not None and s.who.version != getattr(s, '_pdir_wv', -1) and s.who.entries: s._pdir_wv = s.who.version; s.pdir.seen_who(s.who.entries, t)
                if s.pdir.tick(t, bool(fight or att)): return
            except Exception as ex: s.say("players error: %s" % ex)
        if s.extras is not None: s.extras.poll()
        if s.stats is not None:
            try:
                s.stats.exp_every = int(s.stats_exp_every or 0); s.stats.autosave(t)
                if not (fight or att or s.monsters or s.need_look) and t - s.last_manual > s.manual_hold and s.stats.due(t): s.send("exp"); return
            except Exception as ex: s.say("stats error: %s" % ex)
        # 5b. errands: walk to the bank / shop, deposit, sell, come back
        if s.errands is not None:
            try:
                if s.errands.tick(t, fight, att, mana): return
            except Exception as ex: s.say("errand error: %s" % ex); s.errands.job = None
        # 5b2. doors: open / pick / bash the door in the way
        if s.doors is not None:
            try:
                if s.doors.tick(t, fight, att): return
            except Exception as ex: s.say("door error: %s" % ex); s.doors.job = None
        # 5c. roam: wander the area looking for something to fight (only when nothing else wanted this beat)
        if s.roam is not None and s.roam.on:
            try:
                if s.roam.tick(t, fight, att, mana): return
            except Exception as ex: s.say("roam error: %s" % ex); s.roam.stop()
        # 6. walk
        s.walk(t, fight, att)

    DIRSET = {"n", "s", "e", "w", "ne", "nw", "se", "sw", "u", "d", "north", "south", "east", "west", "up", "down"}
    def script_health(s, pf):
        """Walk the script on the merged map (script files + rooms you walked): -> (steps checked, [problems]). A problem is a step whose move the map
        cannot make from that room, or which leads somewhere other than the next room the script lists, or whose rooms the map does not know."""
        probs = []; checked = 0; steps = pf.steps
        for i, (rid, _f, act) in enumerate(steps):
            m = STEP_RE.match(act.strip()); mv = (m.group(1) if m else act.strip()).lower()
            if mv not in s.DIRSET: continue
            nxt = steps[(i + 1) % len(steps)][0] if (i + 1 < len(steps) or pf.is_loop) else pf.end
            if not nxt: continue
            u = s.net.canon(rid, pf.region); v = s.net.canon(nxt, pf.region); checked += 1
            if not s.net.known(u): probs.append("step %d (%s from %s): this room is not on the map" % (i + 1, mv, s._room_title_of(rid) or rid)); continue
            ab = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d"}.get(mv, mv)
            ends = {w for (w, _c, cmds, lab) in s.net.out(u) if lab == ab or (cmds and cmds[-1] == ab)}
            if not ends: probs.append("step %d: no '%s' exit known from %s" % (i + 1, mv, s._room_title_of(rid) or rid))
            elif v not in ends and u != v: probs.append("step %d: '%s' from %s leads to %s on the map, the script says %s" % (i + 1, mv, s._room_title_of(rid) or rid, ", ".join(sorted({s.net.name(x) for x in ends})[:2]), s._room_title_of(nxt) or nxt))
        return checked, probs
    def script_report(s, query=""):
        pfs = s.find_script(query) if query and query != "all" else list(s.lib.paths.values())
        lines = []; bad = 0
        for pf in pfs:
            n, pr = s.script_health(pf)
            if pr: bad += 1
            lines.append("%s: %d move(s) checked, %s" % (pf.label, n, "OK" if not pr else "%d problem(s)" % len(pr)))
            lines += ["    " + x for x in pr[:12]]
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(s.path)), "apex_script_report.txt"), "w", encoding="utf-8") as fh: fh.write("\n".join(lines) + "\n")
        except Exception: pass
        return pfs, bad, lines
    def _room_title_of(s, rid):
        r = s.lib.rooms.get(rid); n = (r.name if r else "") or ""
        return "" if (not n or re.match(r"^[0-9A-Fa-f]{8}$", n)) else n
    def check_route(s):
        """Before each script step: are we in the room the script says this step is done in? If the map says we were moved off the route (a push, a
        trap, a fled fight, a door that did not open) walk back to it over the merged map (static + learned) and carry on. True = a correction was queued."""
        item = s.queue[0]; rid = getattr(item, "rid", None)
        if not rid or not s.title or s.need_look: return False
        want = s._room_title_of(rid)
        dst = None; here = None; node_off = False
        try:
            dst = s.net.canon(rid, getattr(item, "region", None)); here = s._here_node()
            if here is not None and dst is not None and here != dst and here not in s.net.canon_all(rid):
                k_ = (id(item), s.laps)                                  # the locator can be sure and still wrong: only believe it when it says so twice at the same step
                if s._node_off_key == k_: node_off = True
                s._node_off_key = k_
            else: s._node_off_key = None
        except Exception: pass
        title_ok = (not want) or AN.norm(want) == AN.norm(s.title)
        if not title_ok:                                           # MegaMUD's own test: the room id IS a hash of the game's title (+ exits). The pack's labels ('Trail Crossroad-2 1110') are not titles.
            try:
                if rid in AN.room_ids(s.title, s.exits) or rid[:3].upper() == "%03X" % AN.title_hash(s.title): title_ok = True
                else:
                    nw, nt = AN.norm(want), AN.norm(s.title)
                    if len(nt) >= 8 and (nw.startswith(nt) or nt.startswith(nw)): title_ok = True
            except Exception: pass
        s.trace_step(item, rid, want, here, dst, title_ok and not node_off)
        if title_ok and not node_off: s.resync_n = 0; return False
        if not want: want = s.net.name(dst) if dst is not None else rid
        key = (id(item), s.laps)
        if getattr(s, "resync_key", None) != key: s.resync_key = key; s.resync_n = 0
        if s.resync_n >= 2:
            if s.resync_n == 2: s.resync_n = 3; s.alert("Could not get back on '%s' (this is '%s'). Carrying on with the script from here." % (want, s.title))
            return False
        s.resync_n += 1
        src = here
        cands = set() if src is not None else set((s.loc.cands if s.loc else ()) or ())
        if src is None and not cands: return s._resync_apply(want, (None, {}))
        job = s.net.plan_async(src, cands, {dst})
        try: res = job.result(timeout=0.05)
        except concurrent.futures.TimeoutError:
            s._resync_job = (job, id(item), want); s.waiting = False; return True          # hold the walk until the answer is in (poll_plans)
        except Exception: res = (None, {})
        return s._resync_apply(want, res)
    def _expected_nodes(s, move):
        """The room(s) the running script says this step arrives in (dead reckoning along the path, like MegaMUD)."""
        try:
            if not (move and s.auto_move and s.queue and s.net is not None): return None
            it = s.queue[0]; rid = getattr(it, "rid", None)
            if not rid: return None
            return {s.net.canon(rid, getattr(it, "region", None))} | set(s.net.canon_all(rid))
        except Exception: return None
    def trace_step(s, item, rid, want, here, dst, ok):
        """/trace: one line per script step - what the script expects, what the game shows, what the locator believes."""
        if not s.trace_on: return
        try:
            nm = (lambda n: s.net.name(n) if n is not None else "-")
            s.trace_log("STEP %-18s expects %-10s '%s'  | game shows '%s' exits=%s | locator: %s here=%s | %s" % (str(item)[:18], rid, want or "?", s.title, (s.exits or "")[:30], (s.loc.describe() if s.loc else "none"), nm(here), "ok" if ok else "OFF ROUTE"))
        except Exception as ex: s.trace_log("trace error %s" % ex)
    def trace_log(s, line):
        if not s.trace_on: return
        import time as _t
        line = "%s %s" % (_t.strftime("%H:%M:%S"), line); s.trace_buf.append(line); del s.trace_buf[:-400]
        try:
            fn = os.path.join(os.path.dirname(os.path.abspath(s.path)), "apex_trace.log")
            if apex_io is not None: apex_io.rotate(fn, 2000000)
            with open(fn, "a", encoding="utf-8") as fh: fh.write(line + "\n")
        except Exception: pass
    def _resync_apply(s, want, res):
        r, many = res
        if r is None:
            best = None
            for rr in many.values():
                if best is None or len(rr[0]) < len(best[0]): best = rr
            r = best
        if r is None or not r[0]:
            s.say("Off the script: this is '%s', the script expects '%s', and I know no way back." % (s.title, want)); return False
        s.queue = [Step(c) for c in r[0]] + s.queue
        s.say("Off the script: this is '%s', the script expects '%s'. Walking back (%d step(s))." % (s.title, want, len(r[0])))
        s.waiting = False; return True
    def walk(s, t, fight, att):
        if not s.auto_move or not s.queue: return
        if getattr(s, "_resync_job", None) is not None: s.pause_reason = "working out the way back"; return
        why = ""
        if fight: why = "fighting"
        elif s.need_look or s.holding(t): why = "looking"
        elif s.resting: why = "healing"
        elif t - s.last_manual < s.manual_hold: why = "you are typing"
        elif s.errands is not None and s.errands.hold(): why = "banking / selling"
        elif s.doors is not None and s.doors.hold(): why = "door"
        elif s.auto_attack and att: why = "monsters here"
        elif s.party is not None and s.auto_party and s.party.hold(t): why = "party wait"
        if why: s.pause_reason = why; return
        if s.waiting:
            quiet = s.last_text > s.last_send and t - s.last_text >= s.settle and s.last_prompt > s.last_send
            if s.wait_move and s.room_seq == s.wait_seq and s.move_fail_t < s.last_send: quiet = False        # a move is carried out at the end of the round: combat text and a prompt before the new room are not an arrival
            if not (s.room_seq != s.wait_seq or quiet or t - s.last_send >= (s.move_timeout if s.wait_move else s.timeout)): return
            s.waiting = False
        if t - s.last_send < s.g_step: return
        if not s.queue:
            return
        if s.script_resync and s.nav() and s.check_route(): return
        if not s.needs_step_ok(s.queue[0]): return
        if s.doors is not None and s.queue:
            try:
                if s.doors.before_step(s.queue[0].strip(), t): return
            except Exception as ex: s.say("door error: %s" % ex)
        if s.abil is not None and s.queue:
            try:
                if s.abil.before_step(s.queue[0].strip(), t): return
            except Exception as ex: s.say("stealth error: %s" % ex)
        a = s.queue.pop(0).strip(); s.last_step = a
        if s.abil is not None: s.abil.moved()
        if not s.queue:
            if s.loop_steps:
                if s.selected is not None and s.needs_active() and not s.needs_ok(s.selected, s.name): s.stop("Loop stopped: it needs equipment you no longer have."); return      # lost or used up on the last lap
                s.queue = list(s.loop_steps); s.laps += 1
            else: s.send(a) if (a and not a.startswith("@")) else None; s.stop("%s finished." % (s.name or "Trip")); return
        if not a: return
        if a.startswith("@"): s.say("Skipped MegaMUD-only step: %s" % a); return
        m = STEP_RE.match(a)
        s.wait_seq = s.room_seq; s.wait_move = bool(re.fullmatch(r"(?:n|s|e|w|ne|nw|se|sw|u|d|north|south|east|west|northeast|northwest|southeast|southwest|up|down|go \w+)", (a if not m else m.group(1)).strip(), re.I))
        if m: s.send(m.group(2).strip()); s.send(m.group(1))
        else: s.send(a)
        s.waiting = True

    # ------------------------------------------------------------ numbers for the Monitor page
    def reset_rates(s): s.t0 = None; s.exp0 = None; s.hit_log.clear()
    def stat_rows(s):
        t = s.now(); dur = int(t - s.t0) if s.t0 else 0; hr = dur / 3600.0
        tot = s.hits + s.misses
        return [("Duration", "%02d:%02d:%02d" % (dur // 3600, dur % 3600 // 60, dur % 60)), ("Exp gained", "{:,}".format(s.exp)),
                ("Exp / hour", ("{:,.0f}".format(s.exp / hr)) if hr > 0.01 and s.exp else "?"), ("Kills", str(s.kills)),
                ("Hit / miss", ("%d%% hit" % (100 * s.hits // tot)) if tot else "?"), ("Damage dealt", ("{:,}".format(s.dmg_done) + ((" (%s spells)" % "{:,}".format(s.spell_dmg)) if s.spell_dmg else ""))),
                ("Damage taken", "{:,}".format(s.dmg_taken)), ("Hurting me", ("~%d per round" % s.dmg_per_round()) if s.dmg_per_round() else "-")]
    def char_rows(s):
        c = s.char; enc = c.get("enc")
        return [("Name", c.get("name", "?")), ("Class", ("%s, level %s" % (c.get("class", "?"), c.get("level", "?"))) if c else "?"),
                ("Exp", "{:,}".format(c["exp"] + max(0, s.exp - c.get("exp_at", s.exp))) if "exp" in c else "?"),
                ("Needed", "{:,}".format(max(0, c["need"] - max(0, s.exp - c.get("exp_at", s.exp)))) if "need" in c else "?"),
                ("Wealth", ("{:,} copper".format(s.wealth_now)) if "wealth" in c else "?"), ("Weight", ("%d%% %s" % (enc[3], enc[2])) if enc else "?"), ("Skills", s.abil.describe() if s.abil else "?")]
    def where_text(s):
        return s.loc.describe() if s.loc else "map not loaded"


_LIB_CACHE = {}

def _write_json(path, obj, **kw):
    if apex_io is not None: return apex_io.write_json(path, obj, **kw)
    with open(path, 'w', encoding='utf-8') as fh: json.dump(obj, fh, **kw)


def attach(app, root, data_dir=None):
    """Builds the engine, swaps the Stats box for the ApexForge Dock (apex_dock) and hooks the client. Failures are printed, never raised."""
    import tkinter as tk
    base = os.path.abspath(data_dir) if data_dir else os.path.dirname(os.path.abspath(root)); path = os.path.join(base, "apex_settings.json")
    shared = os.path.dirname(os.path.abspath(root))          # the server list and the learned maps are shared by every character (a character's own folder holds its settings, stats, triggers, players ...)
    def log(m):
        try: app.local("[Auto] " + m)
        except Exception: print("[Auto]", m)
    prof = "all"
    try:
        if apex_io is not None:
            apex_io.rotate_all(base, ("apex_perf.log", "apex_map_report.txt", "apex_script_report.txt"))
            if isinstance(getattr(app, "events", None), queue.Queue) and not isinstance(app.events, apex_io.BudgetQueue) and app.sock is None:
                _q = apex_io.BudgetQueue()
                while True:
                    try: _q.put(app.events.get_nowait())
                    except queue.Empty: break
                app.events = _q
    except Exception as ex: print("[Auto] safety extras not installed:", ex)
    try:
        _d0, _s0 = apex_io.read_json(path) if apex_io is not None else (None, None)
        if _d0 is None:
            with open(path, encoding="utf-8") as fh: _d0 = json.load(fh)
        prof = _d0.get("world_profile", "all")
    except Exception: pass
    lib = _LIB_CACHE.get((os.path.abspath(root), prof))
    if lib is None: lib = _LIB_CACHE[(os.path.abspath(root), prof)] = AP.load_default(root, prof)      # tabs share one loaded map pack (it is only read)
    def vitals():
        try: return int(app.hp), int(app.max_hp), int(app.mana)
        except Exception: return 0, 0, 0
    def send(c):
        try:
            if app.sock: app.send_raw(c); return True
        except Exception as e: log("send failed: %s" % e)
        return False
    eng = Engine(lib, send, vitals=vitals, path=path); eng.default_root = root
    eng.log_hook = lambda m: log(m)        # everything the engine says is shown (a silent failure was the worst part of travel)
    eng.bell = lambda: app.bell()
    # monsters.txt
    for p in (os.path.join(root, "monsters.txt"), os.path.join(root, "stock", "monsters.txt"), os.path.join(base, "monsters.txt")):
        if os.path.isfile(p): eng.mon_path = p; n = eng.load_monsters(p); log("Monster table: %d names from %s" % (n, os.path.basename(os.path.dirname(p)) + "/" + os.path.basename(p))); break
    else: log("No monsters.txt found (put it in the Default folder): monsters are attacked by name only.")
    # optional modules: each one is allowed to fail on its own
    try:
        import apex_needs; eng.needs = apex_needs.Needs(eng, os.path.join(base, apex_needs.FILE))
    except Exception as ex: log("equipment requirements not loaded: %s" % ex)
    try:
        import apex_party; eng.party = apex_party.Party(eng); eng.party.friends = dict(eng.party_friends)
    except Exception as ex: log("party module not loaded: %s" % ex)
    try:
        import apex_errands; eng.errands = apex_errands.Errands(eng)
        import apex_safety as _sf; eng.safety = _sf.Safety(eng); import apex_abilities as _ab; eng.abil = _ab.Abilities(eng); import apex_doors as _d; eng.doors = _d.Doors(eng); eng.doors_re = _d.BLOCK_RE
    except Exception as ex: log("bank/sell module not loaded: %s" % ex)
    try:
        import apex_stats, atexit
        eng.stats = apex_stats.Stats(eng.now, path=os.path.join(base, "apex_stats.json"), char=lambda: eng.char,
                                     target=lambda: (eng.last_target, eng.now() - eng.last_attack), norm=lambda n: (eng.find_mon(n)[0] or n.strip().lower()),
                                     extra=lambda: {"dmg_done": eng.dmg_done, "dmg_taken": eng.dmg_taken})
        atexit.register(lambda: eng.stats.save(final=True))
    except Exception as ex: log("stats module not loaded: %s" % ex)
    try:
        import apex_triggers; eng.triggers = apex_triggers.Triggers(eng, os.path.join(base, "apex_triggers.json"))
    except Exception as ex: log("triggers module not loaded: %s" % ex)
    try:
        import apex_intel, atexit as _ax; eng.intel = apex_intel.Intel(eng, os.path.join(base, "apex_intel.json")); _ax.register(lambda: eng.intel.save(final=True))
    except Exception as ex: log("room-intel module not loaded: %s" % ex)
    try:
        import apex_players, atexit as _ax2; eng.pdir = apex_players.Players(eng, os.path.join(base, "apex_players.json")); _ax2.register(lambda: eng.pdir.save(final=True))
        eng.pdir.key = eng.server_key
    except Exception as ex: log("players module not loaded: %s" % ex)
    try:
        import apex_sound, atexit as _ax3; eng.sounds = apex_sound.Sounds(eng, os.path.join(base, "apex_sounds.json")); _ax3.register(lambda: eng.sounds.save())
    except Exception as ex: log("sound module not loaded: %s" % ex)
    try:
        import apex_code, atexit as _ax4; eng.code = apex_code.Code(eng, os.path.join(base, "apex_scripts.json"), os.path.join(base, "apex_vars.json")); _ax4.register(lambda: eng.code.save(True))
    except Exception as ex: log("scripting module not loaded: %s" % ex)
    try:
        import apex_mapedit; eng.mapedit = apex_mapedit.MapEdit(eng)
    except Exception as ex: log("map editor not loaded: %s" % ex)
    try:
        import apex_roam; eng.roam = apex_roam.Roam(eng)
    except Exception as ex: log("roam module not loaded: %s" % ex)
    try:
        import apex_who; eng.who = apex_who.Who(eng)
    except Exception as ex: log("who module not loaded: %s" % ex)
    try:
        import apex_chat; eng.chat = apex_chat.ChatLog()
    except Exception as ex: log("chat module not loaded: %s" % ex)
    try:
        import apex_status; eng.status = apex_status.Status(apex_status.find_messages(root, prof))
    except Exception as ex: log("status module not loaded: %s" % ex)
    try:
        import apex_quests; eng.quests = apex_quests.Quests(os.path.join(base, "apex_quests.json"))
    except Exception as ex: log("quest journal not loaded: %s" % ex)
    try:
        import apex_nav as AN
        eng.lm_path = os.path.join(shared, "apex_learned.json")
        try:
            if apex_io is not None:
                _d, _src = apex_io.read_json(eng.lm_path)
                if _d is None: raise FileNotFoundError
                if _src == "backup": log("The learned map file was damaged; the last good copy (.bak) was loaded.")
            else:
                with open(eng.lm_path, encoding="utf-8") as fh: _d = json.load(fh)
            eng.lm = AN.LearnedMap.from_json(_d); eng.special = {a: dict(x) for a, x in (_d.get("special") or {}).items()}; eng.special_ver = 1
        except Exception: eng.lm = AN.LearnedMap()
        eng.net = eng._net = AN.Net(lib, eng.lm); eng.loc = AN.Locator(eng.net)
        try: eng._lm_mtime = os.path.getmtime(eng.lm_path)
        except OSError: pass
        eng.hook_net(); eng.merge_learned(os.path.join(base, "apex_map.json"))
    except Exception as ex: log("map/locator not loaded (travel is limited): %s" % ex)
    # ---- saved servers / scripted logins (apex_servers)
    mgr = None
    def save_learned():
        if eng.lm is None or not eng.lm_path: return
        try:
            try:                                                                  # another character's tab may have learned rooms since we last looked: take them in before writing, so neither tab erases the other's
                mt = os.path.getmtime(eng.lm_path)
                if "_lm_mtime" in eng.__dict__ and mt > eng._lm_mtime + 0.5: eng.merge_learned(eng.lm_path)      # only when a file we have not written ourselves changed; the first save just notes the time
            except OSError: pass
            _j = eng.lm.to_json(); _j["special"] = eng.special
            _write_json(eng.lm_path, _j)
            eng.lm.dirty = False; eng.special_dirty = False
            try: eng._lm_mtime = os.path.getmtime(eng.lm_path)
            except OSError: pass
        except Exception as ex: log("could not save the learned map: %s" % ex)
    eng.save_learned = save_learned
    def switch_world(profile, learned):
        """Load another server's map pack and its own learned map without restarting. Does nothing if both are already loaded."""
        learned = learned or "apex_learned.json"; new_path = os.path.join(shared, learned)
        same_world = (profile == getattr(eng, "world_profile", None)); same_lm = (os.path.normcase(new_path) == os.path.normcase(eng.lm_path or ""))
        if same_world and same_lm: return
        eng.stop("Switching to the '%s' maps." % profile); save_learned()
        if not same_world:
            lib2 = AP.load_default(root, profile); eng.lib = lib2; eng.selected = None; eng.world_profile = profile
            try:
                import apex_status; eng.status = apex_status.Status(apex_status.find_messages(root, profile))
            except Exception: pass
            d_ = getattr(eng, "dock", None)
            if d_ is not None:
                try: d_.rebuild_script_page(lib2)
                except Exception as ex: log("script page not refreshed: %s" % ex)
        if not same_lm or not same_world:
            import apex_nav as AN
            try:
                with open(new_path, encoding="utf-8") as fh: _d = json.load(fh)
                eng.lm = AN.LearnedMap.from_json(_d); eng.special = {a: dict(x) for a, x in (_d.get("special") or {}).items()}
            except Exception: eng.lm = AN.LearnedMap(); eng.special = {}
            eng.special_ver = getattr(eng, "special_ver", 0) + 1; eng.lm_path = new_path
            try: eng._lm_mtime = os.path.getmtime(new_path)
            except OSError: eng.__dict__.pop("_lm_mtime", None)
            eng.net = eng._net = AN.Net(eng.lib, eng.lm); eng.loc = AN.Locator(eng.net); eng.hook_net()
            try: import apex_perf; apex_perf.install(eng, app, base)
            except Exception: pass
            if learned == "apex_learned.json": eng.merge_learned(os.path.join(base, "apex_map.json"))
        eng.save(); log("World: %s | learned map: %s | %d paths in %d regions." % (profile, learned, len(eng.lib.paths), len(eng.lib.regions())))
    def set_flags(names):
        for nm in names:
            f = "auto_" + nm.lower().replace("auto_", "")
            if isinstance(getattr(eng, f, None), bool): setattr(eng, f, True); eng.say("Turned %s on." % nm.lower())
            else: log("start flags: don't know '%s' (use attack heal buff loot search move)" % nm)
    try:
        import apex_servers as ASV
        _orig_raw = app.send_raw                                          # the login types through the client directly, so a password never reaches the route recorder
        mgr = ASV.Manager(ASV.ServerBook(os.path.join(shared, "apex_servers.json")), lambda h, p: app.connect(h, p), lambda c: _orig_raw(c), log,
                          lambda c: app.run_command(c), switch_world, set_flags, lambda: bool(app.sock))
        _oc, _od, _ou = app.connect, app.disconnect, app.set_connected_ui
        eng.gate = lambda: (not eng.editor) and (mgr is None or mgr.state not in ("login", "waiting")) and eng.last_prompt > eng.conn_t and eng.last_prompt > eng.lost_t
        def connect_w(host, port):
            eng.conn_t = eng.now(); eng.set_server("%s:%s" % (host, port))
            if eng.abil is not None: eng.abil.asked = False
            if not mgr._opening: mgr.cancel("you connected somewhere else")
            return _oc(host, port)
        def disconnect_w(quiet=False):
            if not mgr._opening: mgr.closed(True)
            return _od(quiet)
        def set_ui_w(on):
            _ou(on)
            if on: eng.conn_t = eng.now()
            if not on:
                try: eng.on_lost()
                except Exception: pass
                try: mgr.closed(False)
                except Exception as ex: log("reconnect error: %s" % ex)
        app.connect, app.disconnect, app.set_connected_ui = connect_w, disconnect_w, set_ui_w
    except Exception as ex: log("Servers list not loaded: %s" % ex); mgr = None
    def colors_of(names):
        """Colour of each monster name as printed on the screen's last 'Also here:' line (best effort)."""
        lines = app.emu.lines; n = len(lines); i = None
        for j in range(n - 1, max(n - 80, -1), -1):
            if "".join(c for c, _a in lines[j]).startswith("Also here:"): i = j; break
        if i is None: return {}
        cells = []
        for j in range(i, min(i + 4, n)):
            t = "".join(c for c, _a in lines[j])
            if j > i and (t.startswith("Obvious") or not t.strip()): break
            cells += lines[j]
        text = "".join(c for c, _a in cells).lower(); out = {}
        for nm in names:
            k = text.find(nm, len("also here:"))
            if k >= 0: out[nm] = color_of(cells[k][1])
        return out
    eng.color_fn = colors_of
    # capture (F10), same as before
    cap = {"f": None}
    def toggle_capture(_e=None):
        try:
            if cap["f"]: cap["f"].close(); log("Capture stopped: %s" % cap["f"].name); cap["f"] = None
            else:
                p = os.path.join(base, "apex_capture_%s.txt" % time.strftime("%Y%m%d_%H%M%S"))
                cap["f"] = open(p, "w", encoding="utf-8", errors="replace"); log("Capturing game text to %s  (F10 again to stop)" % p)
        except Exception as e: log("capture error: %s" % e)
    # the client's text recorder ignores backspaces, but this game draws some words with them ('nW<bs>orth' shows as 'north'): record them too
    try:
        emu = app.emu; _feed = emu.feed
        CURSOR_LEFT = re.compile(r"\x1b\[(\d*)D")
        _guard = _GUARD.Guard() if _GUARD is not None else None
        def feed_bs(text, record=True):
            if _guard is not None:
                try: text = _guard.filter(text)                   # chat can carry escape codes / backspaces: strip them from chat lines before anything draws or reads them
                except Exception: pass
            if eng.rawcap_until > time.time():                 # /rawcap: keep the game's raw bytes (escape codes shown as text) for a minute, to see how words are scrambled
                try:
                    with open(os.path.join(base, "apex_rawcap.txt"), "a", encoding="utf-8") as fh: fh.write(ascii(text) + "\n")
                except Exception: pass
            if "\b" not in text and "\x1b[" not in text: return _feed(text, record)
            for k, piece in enumerate(re.split(r"(\x1b\[\d*D)", text)):
                if k % 2:                                      # cursor-left: the game overstrikes with it as well as with a backspace: record it in the text stream too
                    _feed(piece, record)
                    if record: emu.plain.append("\b" * max(1, min(int(CURSOR_LEFT.match(piece).group(1) or 1), 8)))
                    continue
                for i, part in enumerate(piece.split("\b")):
                    if i:
                        _feed("\b", record)
                        if record: emu.plain.append("\b")
                    if part: _feed(part, record)
        emu.feed = feed_bs
    except Exception as ex: log("backspace fix not installed: %s" % ex)
    # hooks: the client's own code ALWAYS runs first
    orig_track = app.track
    def track(plain):
        orig_track(plain)
        try:
            if cap["f"]: cap["f"].write(plain); cap["f"].flush()
            if eng.extras is not None: eng.extras.log(plain)
            eng.on_text(plain)
        except Exception as e: log("error: %s" % e)
        try:
            if mgr is not None: mgr.feed(plain)
        except Exception as e: log("login error: %s" % e)
    app.track = track
    orig_send = app.send_raw
    def send_raw(line):
        if eng.editor and not eng._own:                                   # you are typing into the game's character editor: pass it through untouched
            eng.editor_key_t = eng.now(); return orig_send(line)
        try:
            if not eng._own: eng.on_user_command(line)
        except Exception: pass
        try:
            if mgr is not None and mgr.rec is not None and not eng._own: mgr.typed(line)
        except Exception: pass
        return orig_send(line)
    app.send_raw = send_raw
    orig_run = app.run_command
    try:
        import apex_extras as _AX; _extras_repeat = _AX.repeat; eng.extras = _AX.Extras(app, eng, base)
        import atexit as _ax2; _ax2.register(lambda: eng.extras.close())
    except Exception as ex: log("extras not loaded: %s" % ex); _extras_repeat = lambda l: None
    def expand(line):
        s_ = line.strip()
        if eng.triggers is not None and not eng._own and s_ and s_[0] not in "/!#":              # your aliases (Triggers page)
            try:
                if eng.triggers.run_alias(s_): return []
            except Exception as ex: eng.say("alias error: %s" % ex)
        rp_ = _extras_repeat(s_)
        if rp_: return rp_
        if s_.lower() in ("/mapcheck", "/mapreport"):
            for r_ in eng.map_report()[:3]: eng.say(r_)
            eng.say("Full report: apex_map_report.txt (next to ApexForge.py)."); return []
        sl_ = s_.lower()
        if sl_.startswith(("/goto ", "/go ")):
            arg = s_.split(None, 1)[1]; where, _, then = arg.partition(" then ")
            eng.goto(where.strip(), then.strip()); return []
        if sl_.startswith("/wp") or sl_.startswith("/waypoint"):
            w = s_.split(None, 2); sub = w[1].lower() if len(w) > 1 else "list"; nm = w[2].strip() if len(w) > 2 else ""
            if sub == "add" and nm: eng.set_waypoint(nm)
            elif sub in ("del", "delete", "rm") and nm: eng.waypoints.pop(nm.lower(), None); eng.save(); eng.say("Waypoint removed.")
            else: eng.say("Waypoints: " + ("; ".join("%s = %s" % (k, v.get("title", "?")) for k, v in sorted(eng.waypoints.items())) or "none") + "   (/wp add <name>, /wp del <name>, /goto <name>)")
            return []
        if sl_ == "/recordlogin":
            if mgr is None: eng.say("The servers module is not loaded."); return []
            mgr.start_record(); return []
        if sl_ == "/rawcap":
            eng.rawcap_until = time.time() + 90.0; eng.say("Recording the game's raw text for 90 seconds into apex_rawcap.txt (next to ApexForge.py). Walk a few rooms, then send me that file.")
            return []
        if sl_ == "/trace" or sl_.startswith("/trace "):
            arg_ = sl_[6:].strip()
            if arg_ in ("on", "off"): eng.trace_on = arg_ == "on"; eng.say("Trace %s. %s" % (arg_, "Every script step is written to apex_trace.log (next to ApexForge.py): what the script expects vs what the game shows." if eng.trace_on else ""))
            elif arg_ == "clear": eng.trace_buf = []; eng.say("Trace cleared.")
            else:
                for l_ in eng.trace_buf[-15:]: eng.say(l_)
                if not eng.trace_buf: eng.say("Nothing traced yet. /trace on, run a script, then /trace to see the last lines.")
            return []
        if sl_ == "/needs" or sl_.startswith("/needs "):
            N_ = eng.needs; arg_ = s_.split(None, 1)[1].strip() if len(s_.split(None, 1)) > 1 else ""
            if N_ is None: eng.say("The equipment module is not loaded.")
            elif arg_.lower() == "refresh": N_.refresh_inventory(); eng.say("Reading your pack ('i') at the next quiet moment.")
            elif arg_.lower() == "ignore": eng.needs_ignore_until = eng.now() + 600.0; eng.say("Equipment checks are off for 10 minutes.")
            elif arg_.lower() in ("on", "off"): eng.needs_guard = arg_.lower() == "on"; eng.needs_ignore_until = 0.0; eng.save(); eng.say("Equipment checks %s." % arg_.lower())
            elif arg_.lower().startswith("forget "):
                try: eng.say("Forgotten." if N_.forget_learned(int(arg_.split()[1]) - 1) else "No such number.")
                except ValueError: eng.say("/needs forget <number from /needs>")
            elif arg_:
                hits = eng.find_script(arg_)
                for pf_ in hits[:3]:
                    for ln_ in N_.report_path(pf_): eng.say(ln_)
                if not hits: eng.say("No script matches '%s'." % arg_)
            else:
                have_, known_ = N_.inventory(); age_ = N_.inv_age()
                eng.say("Pack: %s%s" % (", ".join(sorted(have_)) if known_ else "not read yet (/needs refresh)", ("  (read %d s ago)" % age_) if age_ is not None else ""))
                eng.say("Checks: %s. Rules: %s" % ("on" if eng.needs_active() else "off", "; ".join("%s=%s%s" % (r["id"], r["severity"], "" if (not known_ or N_.have_any(r["any"], have_)) else " (MISSING)") for r in N_.rules if not r.get("learned"))))
                for i_, x_ in enumerate(N_.learned, 1): eng.say("  learned %d: %s from '%s' needs %s" % (i_, x_["cmd"], x_["title"], x_.get("item", "?")))
                eng.say("Edit rules on the Needs page, or in apex_requirements.json. /needs <script> checks one script. /needs ignore = off for 10 minutes.")
            return []
        if sl_ == "/perf" or sl_ == "/perf reset":
            P_ = getattr(eng, "perf", None)
            if P_ is None: eng.say("The performance monitor is not loaded.")
            elif sl_.endswith("reset"): P_.reset(); eng.say("Performance counters reset.")
            else:
                for ln_ in P_.report(app): eng.say(ln_)
            return []
        if sl_.startswith("/rooms "):
            hits = eng.net.find_named(s_.split(None, 1)[1], 12) if eng.nav() else []
            eng.say("Rooms: " + ("; ".join(sorted({eng.net.name(h) for h in hits})) or "none found")); return []
        if eng.code is not None and (sl_.startswith(("/code ", "/set ", "/eval ", "/stopcode")) or sl_ == "/vars" or sl_ == "/code"):
            K_ = eng.code; w_ = s_.split(None, 1); arg_ = w_[1].strip() if len(w_) > 1 else ""
            if sl_.startswith("/code"):
                if not arg_: eng.say("Scripts: " + (", ".join(sorted(K_.scripts)) or "none yet (Code page)") + "   run one with /code <name> <words>")
                else: nm_ = arg_.split(None, 1); K_.run(nm_[0], nm_[1] if len(nm_) > 1 else "")
            elif sl_.startswith("/set"): K_.run_text("set " + arg_, name="/set")
            elif sl_.startswith("/eval"):
                try: eng.say("= %s" % apex_code_show(K_.eval(arg_)))
                except Exception as ex_: eng.say("eval: %s" % ex_)
            elif sl_.startswith("/stopcode"): eng.say("Stopped %d script(s)." % K_.stop(arg_ or None))
            elif sl_ == "/vars": eng.say("Variables: " + ("; ".join("$%s=%s" % (k, apex_code_show(v)) for k, v in sorted(K_.vars.items())[:25]) or "none") + " | remembered: " + ("; ".join("@%s=%s" % (k, apex_code_show(v)) for k, v in sorted(K_.pvars.items())[:25]) or "none"))
            return []
        if sl_.startswith("/scriptcheck"):
            pfs_, bad_, lines_ = eng.script_report(s_[12:].strip())
            eng.say("Script check: %d script(s), %d with problems.%s" % (len(pfs_), bad_, "" if bad_ else " All moves match the map."))
            for l_ in [x for x in lines_ if x.startswith("    ")][:4]: eng.say(l_.strip())
            eng.say("Full report: apex_script_report.txt (next to ApexForge.py)."); return []
        if sl_.startswith("/scripts"):
            q = s_[8:].strip(); lst = eng.find_script(q) if q else list(eng.lib.paths.values())
            eng.say("%d script(s)%s: %s" % (len(lst), (" matching '%s'" % q) if q else "", "; ".join(p.label for p in lst[:14]) + (" ..." if len(lst) > 14 else ""))); return []
        if sl_ == "/danger":
            for r_ in (eng.safety.report() if eng.safety else ["safety is not running"]): eng.say(r_)
            return []
        if sl_.startswith("/unsafe"):
            on_ = sl_[7:].strip() in ("on", "1", "yes")
            if eng.safety: eng.safety.unsafe_until = eng.now() + (1800.0 if on_ else 0.0)
            eng.say("Safety checks are %s." % ("OFF for 30 minutes" if on_ else "back on")); return []
        if sl_ == "/best" or sl_.startswith("/best "):
            try:
                import apex_best
                arg_ = sl_[5:].strip(); lv_ = int(arg_) if arg_.isdigit() else None
                for r_ in apex_best.report(eng, lv_): eng.say(r_)
            except Exception as ex: eng.say("best spots: %s" % ex)
            return []
        if sl_.startswith("/run "):
            f_ = eng.find_script(s_[5:])
            if not f_: eng.say("No script matching '%s' (see /scripts)." % s_[5:].strip())
            else: eng.select(f_[0]); eng.go_hunt(f_[0]); eng.say("Script: %s (%d match(es) in all)." % (f_[0].label, len(f_)))
            return []
        if sl_.startswith("/route "):
            eng.run_route(s_[7:].strip(), None); return []
        if s_.lower().startswith("/loop "):
            eng.run_route(s_[6:].strip(), None, loop=True); return []
        if s_.lower() in ("/targets", "/fight"):
            tg = eng.targets(); eng.say("Targets: " + (", ".join('%s%s' % (n, ' (hitting me)' if n in eng.attackers else '') for n, _k in tg) or "none")); return []
        if s_.lower() in ("/where", "/here"):
            try:
                eng.say("Room: %s | exits: %s | %s" % (eng.title or "?", eng.exits or "?", eng.where_text()))
                if eng.loc is not None and eng.loc.cands: eng.say("Fits: " + "; ".join(sorted(eng.net.name(c) for c in list(eng.loc.cands)[:8])))
                n_ = eng._here_node()
                if n_ is not None: eng.say("Map room id: %s | leads out by: %s" % (n_, ", ".join(sorted({str(l) for (_v, _c, _m, l) in eng.net.out(n_)})[:14]) or "nothing"))
                eng.say("Map: %d paths, %d regions, world '%s'." % (len(lib.paths), len(lib.regions()), prof))
            except Exception as ex: eng.say("where: %s" % ex)
            return []
        if s_.startswith("!") and eng.macros:
            want = s_[1:].strip().lower()
            for part in eng.macros.split("|"):
                nm, _, body = part.partition("=")
                if nm.strip().lower() == want: return [c.strip() for c in body.split(";") if c.strip()]
        if eng.stack_input and s_ and not s_.lower().startswith(CHAT_VERBS):
            toks = s_.split()
            if all(re.fullmatch(r"(\d*)(ne|nw|se|sw|n|s|e|w|u|d)", x.lower()) for x in toks) and any(len(x) > 2 or x[0].isdigit() for x in toks):
                out = []
                for x in toks:
                    m = re.fullmatch(r"(\d*)(\w+)", x.lower()); out += [m.group(2)] * int(m.group(1) or 1)
                return out
            if ";" in s_: return [c.strip() for c in s_.split(";") if c.strip()]
        return [line]
    def run_command(line):
        if eng.editor_guard and not eng._own:
            if eng.editor:
                eng.editor_key_t = eng.now()
                if line.strip().lower() == "/editoroff": eng.leave_editor("you released it"); return
                return orig_run(line)
            if eng.EDITOR_CMD.match(line): eng.enter_editor(line.strip()); return orig_run(line)
        if line.strip().lower() == "/editoroff": eng.leave_editor("you released it"); return
        if line.strip().lower() == "/editoron": eng.enter_editor("you asked for it"); return
        try: cmds = expand(line)
        except Exception: cmds = [line]
        for c in cmds: orig_run(c)
    app.run_command = run_command
    try:                                                                  # numpad digits are digits (not 'north') while the character editor is open
        import ApexForge as _AF
        _orig_key = app.on_key
        def on_key(e):
            if eng.editor:
                eng.editor_key_t = eng.now()
                if e.keysym in getattr(_AF, "KEYPAD", {}) and not (e.state & 0x4):
                    if e.char and e.char.isprintable(): app.set_buf(app.buf + e.char)
                    return "break"
            return _orig_key(e)
        app.on_key = on_key; app.text.bind("<Key>", on_key)
    except Exception as ex: log("key guard not installed: %s" % ex)
    def tick():
        try:
            if eng.editor and eng.now() - eng.editor_key_t > 900.0: eng.leave_editor("no typing for 15 minutes")
            eng.tick()
            if getattr(eng, "perf", None) is not None: eng.perf.sample(app)
            if mgr is not None: mgr.tick(eng.server_key)
            if eng.lm is not None and (eng.lm.dirty or eng.special_dirty) and time.time() - getattr(eng, "_lm_t", 0) > 60:
                eng._lm_t = time.time(); eng.lm.dirty = False; eng.special_dirty = False
                _j = eng.lm.to_json(); _j["special"] = eng.special
                _write_json(eng.lm_path, _j)
        except Exception as e: log("error: %s" % e)
        app.after(100 if eng.fast else 400, tick)
    app.after(1000, tick)
    # the panel
    try:
        import apex_dock
        dock = apex_dock.install(app, eng, lib, eng.save, toggle_capture, lambda: bool(cap["f"]), send, servers=mgr)
        try:
            import apex_ui; dock.ui = apex_ui.attach_ui(app, eng)
        except Exception as ex: log("UI extras not loaded: %s" % ex)
        eng.dock = dock
    except Exception as ex:
        log("The ApexForge panel could not be built: %s" % ex)
        app.bind("<F10>", toggle_capture)
    try: import apex_perf; apex_perf.install(eng, app, base)
    except Exception as ex: log("performance monitor not loaded: %s" % ex)
    log("Engine ready: %d paths in %d regions. Everything is OFF until you switch it on (bottom row of the panel)." % (len(lib.paths), len(lib.regions())))
    return eng
