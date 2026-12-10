"""apex_errands: auto-bank and auto-sell for ApexForge (rebuilt).

While a script runs and you are quiet (nothing to fight, not healing), this can leave the script, walk to the shop and/or the bank
on the merged map, sell, deposit, walk back to the exact room it left, and carry on with the rest of the script.

  Bank:  'i' (reads Wealth)  ->  'dep <wealth minus what you keep>'      (the bank turns the copper back into big coins)
  Sell:  'i' (reads what you carry)  ->  'sell <item>' for each item you marked Sell on the Items page that is not worn
  Also:  Auto-bank's "Deposit whenever I'm in the bank" works anywhere you happen to be standing in the bank room.

Written from your logs ('i' -> 'Wealth: N copper farthings', 'dep N' -> 'You deposit ...'). The shop's own replies are not in any log yet,
so a sell step just waits for the game's next prompt and then checks what is still in your pack with another 'i'.
"""
import re, time
import apex_paths as AP

COIN_WORDS = re.compile(r"^(?:\d[\d,]*\s+)?(?:runic|platinum|gold|silver|copper)\b", re.I)
GAP_INV = 25.0                    # least seconds between our own 'i' commands
WANDER_MAX = 30                   # most steps taken while looking for a room the map knows
LOST_MAX = 150.0                  # seconds before giving up on getting un-lost
COOLDOWN = 300.0                  # after a failed errand (no route, wrong room ...) wait this long before trying again
JOB_MAX = 900.0                   # an errand that takes longer than this is abandoned


def parse_inventory(parts):
    """'You are carrying ...' text (the wrapped lines already joined) -> (coin_text, [carried item names], [worn item names])."""
    text = " ".join(x.strip() for x in parts).strip().rstrip(".")
    carried, worn, coins = [], [], []
    depth, cur = 0, ""
    chunks = []
    for ch in text:                                           # split on commas that are outside brackets
        if ch == "(": depth += 1
        elif ch == ")": depth = max(0, depth - 1)
        if ch == "," and depth == 0: chunks.append(cur); cur = ""
        else: cur += ch
    if cur.strip(): chunks.append(cur)
    for c in chunks:
        c = " ".join(c.split())
        if not c: continue
        if COIN_WORDS.match(c): coins.append(c); continue
        if c.endswith(")"): worn.append(re.sub(r"\s*\([^)]*\)$", "", c).lower()); continue
        carried.append(re.sub(r"^(?:a|an|the)\s+", "", c, flags=re.I).lower())
    return ", ".join(coins), carried, worn


def parse_keys(parts):
    """'rusty iron key, black star key, 2 black serpent keys.' (wrapped lines joined) -> ['rusty iron key', 'black star key', 'black serpent key']"""
    text = " ".join(x.strip() for x in parts).strip().rstrip(".")
    out = []
    for c in text.split(","):
        c = " ".join(c.split()).lower()
        if not c: continue
        c = re.sub(r"^(?:\d+|a|an|the)\s+", "", c)
        c = re.sub(r"\bkeys$", "key", c)
        out.append(c)
    return out


class Errands:
    def __init__(s, eng):
        s.e = eng; s.job = None; s.cool = {}; s.rd = None; s.carried = []; s.worn = []; s.keys = []; s.kd = None; s.inv_t = -1e9; s.want_inv = False
        s.lost = None; s.sell_fail = set(); s.sent_inv_t = -1e9; s.wealth_t = -1e9; s.bank_seq = -1; s.dep_t = -1e9

    # ------------------------------------------------------------ text from the game
    def feed(s, ln, t):
        e = s.e
        s.line_hit(ln)
        if ln.startswith("You are too heavy to move"): s.heavy_t = t; s.want_inv = True; s.sent_inv_t = min(s.sent_inv_t, t - GAP_INV)       # read the pack (and Wealth) now
        if ln.startswith("You are carrying "):
            s.rd = [ln[len("You are carrying "):]]; return
        if s.kd is not None:                                      # the key list wraps like the item list and ends with a full stop
            s.kd.append(ln)
            if ln.rstrip().endswith("."): s.keys = parse_keys(s.kd); s.kd = None
            return
        if ln.startswith("You have the following keys"):
            if s.rd is not None: _coins, s.carried, s.worn = parse_inventory(s.rd); s.rd = None; s.inv_t = t
            first = ln.split(":", 1)[1] if ":" in ln else ""
            if first.rstrip().endswith("."): s.keys = parse_keys([first])
            else: s.kd = [first]
            return
        if ln.startswith("You have no keys"): s.keys = []; return
        if s.rd is not None:
            if ln.startswith(("Wealth:", "Encumbrance:")):
                _coins, s.carried, s.worn = parse_inventory(s.rd); s.rd = None; s.inv_t = t; s.keys = []         # no key line came: none carried
            else: s.rd.append(ln); return
        if ln.startswith("You are carrying nothing"): s.carried, s.worn, s.inv_t = [], [], t; return
        if ln.startswith("Wealth:"): s.wealth_t = t; return
        if ln.startswith("You deposit"):
            s.dep_t = t; e.wealth_now = max(0, int(e.bank_keep or 0)); s.want_inv = True; return

    def note_get(s):
        """We picked something up: the coins/weight changed, so read your pack again soon (only when banking or selling is on)."""
        if s.e.auto_bank or s.e.auto_sell: s.want_inv = True

    # ------------------------------------------------------------ what is worth a trip
    def sellable(s):
        e = s.e
        return [x for x in s.carried if e.items.get(x) == "sell" and x not in s.sell_fail]
    def enc(s): return (s.e.char.get("enc") or (0, 0, "", 0))[3]
    def heavy(s):
        """The game calls me Heavy (Encumbrance: .. - Heavy [..%]) or just told me I am too heavy to move."""
        e = s.e; enc = e.char.get("enc") or (0, 0, "", 0)
        if str(enc[2]).lower() in ("heavy", "overloaded", "burdened", "encumbered") or enc[3] >= 100: return True
        return e.now() - getattr(s, "heavy_t", -1e9) < 180.0
    def bank_room(s, title):
        n = (s.e.bank_name or "").strip().lower()
        if n: return n in (title or "").lower()
        return bool(re.search(r"\bbank\b", (title or "").lower()))
    def nearest_bank(s, t=None):
        """The bank to use: the room named in Settings, or (when that is blank or not on the map) the cheapest-to-reach room with 'bank' in its name.
           -> (name, nodes) or None. Cached for a minute per starting room."""
        e = s.e
        if not e.nav(): return None
        t = time.time() if t is None else t
        here = e._here_node(); key = (here, e.bank_name)
        c = getattr(s, "_bank_c", None)
        if c and c[0] == key and t - c[1] < 60.0: return c[2]
        res = None
        named = (e.bank_name or "").strip()
        if named:
            nodes = set(e.net.find_named(named))
            if nodes: res = (named, nodes)
        if res is None and not named:
            cands = {n for n in e.net.find_named("bank", limit=0) if re.search(r"\bbank\b", (e.net.name(n) or "").lower())}
            if cands:
                best = None
                if here is not None:
                    try: best = e.net.route(here, cands)
                    except Exception: best = None
                if best: res = (e.net.name(best[2]), {n for n in cands if e.net.name(n) == e.net.name(best[2])})
                else:
                    nm = e.net.name(sorted(cands, key=str)[0]); res = (nm, {n for n in cands if e.net.name(n) == nm})
        s._bank_c = (key, t, res); return res
    def bank_due(s):
        e = s.e
        if not (e.auto_bank and (e.bank_name or s.nearest_bank())): return False
        spare = e.wealth_now - int(e.bank_keep or 0)
        if spare <= 0: return False
        if getattr(e, "bank_now", False): return True
        if e.bank_min_copper and spare >= e.bank_min_copper: return True
        if getattr(e, "bank_when_heavy", True) and s.heavy() and spare >= max(1, int(e.bank_here_min or 1)): return True          # Heavy and carrying coins: unload at the bank
        return bool(e.bank_enc_pct and s.enc() >= e.bank_enc_pct and spare >= max(1, int(e.bank_here_min or 1)))
    def sell_due(s):
        e = s.e
        if not (e.auto_sell and e.sell_shop and s.sellable()): return False
        return bool(getattr(e, "sell_now", False) or (e.sell_enc_pct and s.enc() >= e.sell_enc_pct))

    def quiet(s, t):
        e = s.e
        return e.last_prompt > e.last_send and t - e.last_text >= e.g_quiet and t - e.last_send >= e.g_send

    def step_done(s, t):
        """The script's last step has finished (the new room has printed): the walker is between two steps."""
        e = s.e
        if not e.waiting: return True
        return e.room_seq != e.wait_seq or (e.last_text > e.last_send and t - e.last_text >= e.settle and e.last_prompt > e.last_send)

    def hold(s):
        """True while we are standing at the bank / shop doing business: the script must not walk on."""
        return bool(s.job and s.job["phase"] == "act")

    # ------------------------------------------------------------ the heartbeat; returns True when it used this tick
    def tick(s, t, fight, att, mana):
        e = s.e
        if s.lost is not None: return s._lost_run(t, fight, att)
        if s.job is not None: return s._run(t, fight, att)
        if not (e.auto_bank or e.auto_sell): return False
        if fight or att or e.resting or e.need_look or e.holding(t) or e.cmdq or not s.quiet(t): return False
        if t - e.last_manual < e.manual_hold: return False
        if t - max(s.inv_t, s.sent_inv_t) > 600.0 and (e.auto_move or e.auto_attack): s.want_inv = True            # read your pack when switched on, then every 10 minutes
        if s.want_inv and t - s.sent_inv_t >= GAP_INV and not (e.auto_move and e.queue and not s.step_done(t)):
            s.want_inv = False; s.sent_inv_t = t; e.send("i"); return True
        # standing in the bank room: deposit (leading a party, following one, or alone)
        if e.auto_bank and e.bank_here and s.bank_room(e.title) and e.room_seq != s.bank_seq and t >= s.cool.get("bank", 0):
            s.bank_seq = e.room_seq
            s.job = s._new("bank_here", ["bank"], None, None); j = s.job; j["phase"] = "act"; j["cur"] = "bank"; j["acts"] = s._acts("bank")
            e.say("In the bank: checking what you carry."); return True
        if not (e.auto_move and e.queue) or not s.step_done(t): return False
        stops = []
        if s.sell_due() and t >= s.cool.get("sell", 0): stops.append("sell")
        if (s.bank_due() or (stops and e.auto_bank and (e.bank_name or s.nearest_bank()))) and t >= s.cool.get("bank", 0): stops.append("bank")
        if stops: return s.start(stops, t)
        return False

    # ------------------------------------------------------------ starting, running, finishing
    def _new(s, kind, stops, saved, origin):
        return {"kind": kind, "stops": list(stops), "saved": saved, "origin": origin, "phase": "go", "t0": s.e.now(), "idx": 0, "acts": [], "t_act": 0.0, "cur": None, "cmd_t": None, "pat": None, "hit": False, "moved": False}

    def start(s, stops, t):
        e = s.e
        if not e.nav(): e.say("Errand: the map isn't loaded, so I can't walk to the %s." % stops[0]); s.cool[stops[0]] = t + COOLDOWN; return False
        here = e._here_node(); origin = {here} if here is not None else set(e.loc.cands if e.loc else [])
        if not origin or len(origin) > 4:
            e.say("Errand: I can't tell which room you are in, so I won't leave the script. Take a step so the map can place you."); s.cool[stops[0]] = t + 60.0; return False
        saved = dict(queue=list(e.queue), loop_steps=list(e.loop_steps) if e.loop_steps else None, name=e.name, plan_len=e.plan_len, laps=e.laps, selected=e.selected)
        s.job = s._new("trip", stops, saved, origin)
        e.sell_now = False
        if not s._go(stops[0], t): return False
        e.say("Errand: %s." % " then ".join(stops)); return True

    def _dest(s, kind):
        if kind == "sell": return s.e.sell_shop
        nb = s.nearest_bank(); return nb[0] if nb else s.e.bank_name
    def _go(s, kind, t):
        e = s.e; name = s._dest(kind); j = s.job
        nodes = set(e.net.find_named(name)) if e.nav() and name else set()
        if kind == "bank" and e.nav():
            nb = s.nearest_bank(t)
            if nb: nodes = nb[1]; name = nb[0]
        if not nodes:
            e.say("Errand: no room called '%s' on the map (check the name in Settings: it must match the room title)." % name); return s._abort(kind, t, "no such room")
        e.waiting = False
        if not e.go_to(nodes, name): return s._abort(kind, t, "no route")
        j["phase"] = "go"; j["cur"] = kind; j["t_go"] = t; j["moved"] = True; return True

    def _abort(s, kind, t, why):
        """Give up on this errand. If we already left the script's room, try to walk back to it first."""
        e = s.e; j = s.job; s.cool[kind] = t + COOLDOWN
        if kind == "bank": e.bank_now = False
        if why not in ("no route", "no such room") or (j and j.get("moved")): e.say("Errand cancelled (%s). Trying again in %d min." % (why, COOLDOWN // 60))
        if j is None or j["saved"] is None or not j.get("moved"): s.job = None; return False
        j["stops"] = []; j["phase"] = "back"
        if e.go_to(j["origin"], "where I left the script"): return True
        e.stop("Errand cancelled and I can't find the way back: the script is stopped."); s.job = None; return False

    def _restore(s):
        e = s.e; j = s.job; sv = j["saved"]
        if not sv: return
        e.queue = list(sv["queue"]); e.loop_steps = list(sv["loop_steps"]) if sv["loop_steps"] else None; e.name = sv["name"]; e.plan_len = sv["plan_len"]; e.laps = sv["laps"]
        e.selected = sv["selected"]; e.auto_move = True; e.waiting = False; e.goal = None

    def _acts(s, kind):
        """The commands to run at the bank / shop. Each is (command or function returning one, regex that ends the wait or None, timeout)."""
        e = s.e
        if kind == "bank":
            def dep():
                spare = e.wealth_now - int(e.bank_keep or 0)
                if spare <= 0 or (spare < int(e.bank_here_min or 0) and s.job["kind"] == "bank_here"): e.say("Nothing worth depositing (%d copper)." % e.wealth_now); return None
                return (e.bank_dep_cmd or "dep {amt}").replace("{amt}", str(spare))
            return [("i", r"^Wealth:", 6.0), (dep, r"^You deposit|^You (?:have|do not have|don't have) (?:no|enough|any)|^The bank", 6.0)]
        def sell_next():                                        # one 'sell' per item marked Sell that is in the pack and not worn; the list is made after the first 'i'
            j = s.job
            if "todo" not in j: j["todo"] = s.sellable()[:30]
            if not j["todo"]: return None
            nm = j["todo"].pop(0)
            if j["todo"]: j["acts"].insert(j["idx"] + 1, (sell_next, None, 4.0))
            return "sell " + nm
        return [("i", r"^Wealth:", 6.0), (sell_next, None, 4.0), ("i", r"^Wealth:", 6.0)]

    def _run(s, t, fight, att):
        e = s.e; j = s.job
        if t - j["t0"] > JOB_MAX: e.say("Errand took too long: back to the script."); return s._finish(t, False)
        if j["phase"] == "go":
            if fight or att: return False                                   # the normal fight logic runs; the walk resumes by itself afterwards
            if e.queue or e.auto_move or not s.quiet(t): return False
            if j["cur"] == "bank" and not s.bank_room(e.title):
                e.say("Errand: expected to be at the bank but this is '%s'. Cancelled." % e.title); return s._abort("bank", t, "wrong room")
            if j["cur"] == "sell" and e.sell_shop and e.sell_shop.strip().lower() not in (e.title or "").lower():
                e.say("Errand: expected to be at '%s' but this is '%s'. Cancelled." % (e.sell_shop, e.title)); return s._abort("sell", t, "wrong room")
            j["phase"] = "act"; j["acts"] = s._acts(j["cur"]); j["idx"] = 0; j["t_act"] = t; j["cmd_t"] = None; j.pop("todo", None); return True
        if j["phase"] == "act":
            if fight or att: return False
            if j["cmd_t"] is not None:                                      # waiting for the reply to the last command
                done = bool(j["pat"] and j["hit"]) or (not j["pat"] and s.quiet(t) and t - j["cmd_t"] >= 0.5)
                if not done and t - j["cmd_t"] < j["tmo"]: return False
                j["cmd_t"] = None; j["idx"] += 1
            if j["idx"] >= len(j["acts"]): return s._after_act(t)
            if not s.quiet(t): return False
            cmd, pat, tmo = j["acts"][j["idx"]]
            if callable(cmd):
                cmd = cmd()
                if cmd is None: j["idx"] += 1; return True
            j["pat"], j["tmo"], j["hit"], j["cmd_t"] = pat, tmo, False, t
            if pat: j["rx"] = re.compile(pat)
            e.send(cmd); return True
        if j["phase"] == "back":
            if e.queue or e.auto_move or not s.quiet(t): return False
            return s._finish(t, True)
        return False

    def _after_act(s, t):
        e = s.e; j = s.job
        kind = j["cur"] or j["kind"]
        if kind == "sell":                                                  # what is still in the pack after selling is not wanted by this shop: leave it alone from now on
            for x in s.sellable(): s.sell_fail.add(x)
        if j["kind"] == "bank_here": s.job = None; e.bank_now = False; return True
        j["stops"].pop(0)
        if j["stops"]:
            nxt = j["stops"][0]
            if nxt == "bank" and e.wealth_now - int(e.bank_keep or 0) < max(1, int(e.bank_here_min or 1)):
                j["stops"].pop(0)
            if j["stops"]: return s._go(j["stops"][0], t) or True
        if kind == "bank": e.bank_now = False
        j["phase"] = "back"
        if not e.go_to(j["origin"], "where I left the script"):
            e.say("Errand done, but I can't find the way back. The script is stopped: walk it back to its route and press Start."); return s._finish(t, False)
        return True

    def _finish(s, t, ok):
        e = s.e; j = s.job; s.job = None
        if j and j["saved"] is not None:
            if ok: s._job_restore(j)
            else: e.stop("Errand ended.")
        if ok: e.say("Back on the script.")
        return True

    def _job_restore(s, j):
        s.job = j; s._restore(); s.job = None

    def line_hit(s, ln):
        """Called for every game line while an act step is waiting for its reply."""
        j = s.job
        if j is not None and j["phase"] == "act" and j.get("cmd_t") is not None and j.get("pat") and j["rx"].search(ln): j["hit"] = True

    # ------------------------------------------------------------ lost: wander / teleport until the map knows where we are, then carry on with the trip
    def recover(s, nodes, label, then):
        """The engine could not place you on the map for a trip. With Wander / Teleport on, get un-lost first. True = recovery started."""
        e = s.e
        if not (e.wander_ok or e.teleport_ok or getattr(e, 'orient_ok', True)) or s.job is not None or s.lost is not None: return False
        s.lost = dict(nodes=set(nodes), label=label, then=then, t0=e.now(), steps=0, tp=False, seen=set(), last=None, wait_seq=-1, wait_t=0.0)
        e.say("I can't tell where I am. %s" % ("Teleporting to a known town first (%s)." % e.teleport_cmd if e.teleport_ok and e.teleport_cmd else "Looking around: I will walk open exits until I recognise a room."))
        return True

    def _lost_end(s, ok, why=""):
        e = s.e; L = s.lost; s.lost = None
        if ok:
            e.say("Found my place on the map (%s)." % (e.title or "?"))
            e.go_to(L["nodes"], L["label"], then=L["then"], recovered=True)
        else:
            e.say("Still lost: %s. Take a step or two yourself, then press Go again." % why)
        return True

    def _pick_exit(s, L):
        e = s.e; opts = []
        for x in re.split(r",\s*", e.exits or ""):
            x = x.strip().lower()
            if not x or x.startswith("closed"): continue                      # never through a closed door or gate
            d = x.split()[-1]; d = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw"}.get(d, d)
            if d in AP.OPP: opts.append(d)
        if not opts: return None
        key = (e.title or "") + "|" + (e.exits or "")
        fresh = [o for o in opts if (key, o) not in L["seen"]] or opts
        back = AP.OPP.get(L["last"]); nb = [o for o in fresh if o != back] or fresh
        d = nb[L["steps"] % len(nb)]; L["seen"].add((key, d)); return d

    def _lost_run(s, t, fight, att):
        e = s.e; L = s.lost
        if e._here_node() is not None and L["steps"] + (1 if L["tp"] else 0) > 0: return s._lost_end(True)
        if fight or att: return False
        if t - L["t0"] > LOST_MAX or L["steps"] >= WANDER_MAX: return s._lost_end(False, "gave up after %d steps" % L["steps"])
        if L["wait_seq"] == e.room_seq and t - L["wait_t"] < 4.0: return False       # the last move's room has not printed yet
        if not s.quiet(t) and L["wait_seq"] != -1 and t - L["wait_t"] < 4.0: return False
        if not s.quiet(t): return False
        if e.teleport_ok and e.teleport_cmd and not L["tp"]:
            L["tp"] = True; L["wait_seq"] = e.room_seq; L["wait_t"] = t; e.send(e.teleport_cmd); return True
        if not (e.wander_ok or getattr(e, 'orient_ok', True)): return s._lost_end(False, "teleporting did not help and finding my place is off")
        d = s._pick_exit(L)
        if d is None: return s._lost_end(False, "no open exit to walk")
        L["steps"] += 1; L["last"] = d; L["wait_seq"] = e.room_seq; L["wait_t"] = t; e.send(d); return True
