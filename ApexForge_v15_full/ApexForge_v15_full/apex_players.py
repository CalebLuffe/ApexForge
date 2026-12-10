"""apex_players: who else is on this server, what we know about them, and what they may ask of us.

DIRECTORY  Every character seen (the `who` list, the 'Also here:' line of a room, a party list) is kept per server in apex_players.json, with when
           it was first and last seen, where, what the `who` list said about it, its description, what it wears and how that changed. Sightings,
           rank changes and gear changes are also written to logs/players_<server>.txt.
RANKS      neutral (default) | friend | trusted | attack on sight.   Per character: 'invite on sight'.
LOOKING    When a known character shares our room and we are not busy, `look <name>` is sent (at most once per players_look_hours) and the answer is kept:
           description, gear list (anything printed as `item (Slot)`), and a labelled GUESS at race / class / build.
REMOTE     A friend or trusted character can telepath (or say / whisper) us:
              @status    -> the Stats page, a few lines
              @monitor   -> the Monitor page (exp, kills, damage, hurting me, vitals, what is switched on)
           A trusted character can also give a few safe orders:  @remote <order>   (see REMOTE_HELP). Never arbitrary game commands.
Nothing here works on anyone who has not been given a rank. Names are only ever matched inside one server's directory.
The real `who` / `look <player>` layouts have not been logged yet: the reading is forgiving and the raw text is always kept.
"""
import collections, json, os, re, time

RANKS = ("neutral", "friend", "trusted", "attack on sight")
RACES = ("half-elf", "half-orc", "half-ogre", "dark-elf", "human", "dwarf", "elf", "gnome", "halfling", "goblin", "kang", "nekojin", "gaunt", "orc", "ogre")
CLASSES = ("warrior", "witchhunter", "paladin", "cleric", "priest", "missionary", "ninja", "thief", "warlock", "mage", "druid", "ranger", "bard", "mystic", "barbarian", "gypsy")
SLOTS = ("Head", "Ears", "Neck", "Face", "Eyes", "Torso", "Back", "Arms", "Wrist", "Hands", "Finger", "Waist", "Legs", "Feet", "Weapon Hand", "Off-Hand", "Worn", "Shield")
GEAR_RE = re.compile(r"([A-Za-z][\w' -]{1,40}?)\s*\((%s)\)" % "|".join(re.escape(x) for x in SLOTS))
BUILD = {"strength": (("muscular", "burly", "powerful", "brawny", "mighty", "strong", "huge", "massive"), ("frail", "scrawny", "weak", "puny", "thin")),
         "agility": (("agile", "graceful", "nimble", "lithe", "quick", "wiry"), ("clumsy", "awkward", "ungainly")),
         "intellect": (("intelligent", "scholarly", "sharp-eyed", "wise", "learned", "studious"), ("dim", "vacant", "dull")),
         "charm": (("handsome", "beautiful", "charming", "striking", "pretty", "attractive"), ("ugly", "hideous", "repulsive", "grotesque"))}
HEALTH = (("unwounded", 100), ("perfect", 100), ("excellent", 95), ("good", 80), ("healthy", 85), ("scratched", 75), ("hurt", 55), ("wounded", 50), ("injured", 45), ("bleeding", 30), ("badly", 25), ("near death", 5), ("dying", 5))
TELE_RE = re.compile(r"^(\w+) telepaths?: (@\w+)(?:\s+(.*?))?\s*$")
SAYS_RE = re.compile(r'^(\w+) (?:says|whispers)(?: to you)?[:,]?\s+"?(@\w+)(?:\s+([^"]*?))?"?\s*$')
ALSO_RE = re.compile(r"^Also here:\s*(.*?)\.?\s*$")
REMOTE_HELP = ("stop", "alloff", "rest", "attack on|off", "heal on|off", "buff on|off", "loot on|off", "roam on|off", "invite <name>", "join <name>", "who")
MIN_REPLY_GAP = 1.4
MAX_LINE = 72


def first_of(name): return (name or "").split()[0].lower() if (name or "").split() else ""
def safe(s): return re.sub(r"[^A-Za-z0-9_.-]+", "_", s or "server").strip("_") or "server"


def parse_look(lines):
    """-> {'desc': [...], 'gear': {slot: item}, 'raw': [...]}. Forgiving: every `item (Slot)` anywhere is gear, everything else is description."""
    gear = {}; desc = []
    for ln in lines:
        t = ln.strip()
        if not t: continue
        found = []
        for seg in re.split(r"[:,;]\s*", t):
            seg = re.sub(r"^(?:and\s+)?(?:(?:he|she|it|they)\s+)?(?:is\s+)?(?:carries|carrying|wields|wielding|wears|wearing|holds|holding)\s+", "", seg.strip(), flags=re.I)
            found += GEAR_RE.findall(seg)
        if found:
            for item, slot in found: gear[slot] = item.strip(" ,.").lower() if slot not in gear else gear[slot] + " / " + item.strip(" ,.").lower()
        elif not t.startswith(("[HP=", "Obvious exits", "[ ")) and not t.lower().startswith(("it is equipped", "he is equipped", "she is equipped")): desc.append(t)
    return {"desc": desc[:20], "gear": gear, "raw": [l for l in lines][:40]}


def guess(rec):
    """A labelled guess from what the `who` list and the description said. Never a fact."""
    text = " ".join([rec.get("who_rest", "")] + rec.get("desc", [])).lower(); g = {}
    for r in RACES:
        if re.search(r"\b%s\b" % re.escape(r), text): g["race"] = r.title(); break
    for c in CLASSES:
        if re.search(r"\b%s\b" % c, text): g["class"] = c.title(); break
    traits = []
    for stat, (hi, lo) in BUILD.items():
        if any(re.search(r"\b%s\b" % w, text) for w in hi): g[stat] = "high"; traits.append(stat + "+")
        elif any(re.search(r"\b%s\b" % w, text) for w in lo): g[stat] = "low"; traits.append(stat + "-")
    for w, pct in HEALTH:
        if re.search(r"\b%s\b" % w, " ".join(rec.get("desc", [])).lower()): g["health"] = "about %d%%" % pct; break
    if rec.get("level"): g["level"] = rec["level"]
    n = len(rec.get("gear", {})); g["gear_slots"] = n
    return g


class Players:
    def __init__(s, eng, path, now=None):
        s.e = eng; s.path = path; s.now = now or (eng.now if eng is not None else time.time)
        s.all = {}; s.key = ""; s.dirty = False; s.saved_t = 0.0
        s.here = {}; s.cap = None; s.pending = {}; s.npc = set(); s.last_who_ask = -1e9; s.last_look = -1e9; s.invited = {}; s.kos_t = {}
        s.out = collections.deque(); s.next_out = 0.0; s.rate = {}; s.said = {}; s.log_dir = None
        s.load()

    # ------------------------------------------------------------ store
    @property
    def recs(s): return s.all.setdefault(s.key or "local", {})

    def load(s):
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            s.all = {k: v for k, v in (d.get("servers") or {}).items() if isinstance(v, dict)}
        except Exception: s.all = {}
        try:
            n = s.purge_junk(all_servers=True)
            if n: s.dirty = True
        except Exception: pass

    def purge_junk(s, all_servers=False):
        """Remove 'players' that were never real: names an older, over-forgiving who reader took from room titles ('Gnoll Encampment'), monsters and
        other text. A record is only removed if it has no rank, note, invite, gear, description or sighting - nothing you did or the game confirmed."""
        n = 0
        for recs in (s.all.values() if all_servers else [s.recs]):
            for k in list(recs):
                r = recs[k]
                if r.get("rank", "neutral") != "neutral" or r.get("note") or r.get("invite") or r.get("gear") or r.get("desc") or r.get("seen") or r.get("who_rest") or r.get("cls"): continue
                del recs[k]; n += 1
        if n:
            s.dirty = True
            try: s.log("CLEANED %d junk entr%s (no sighting, no title, no rank)" % (n, "y" if n == 1 else "ies"))
            except Exception: pass
        return n

    def save(s, final=False):
        if not (s.dirty or final) or not s.path: return
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"servers": s.all}, fh, separators=(",", ":"))
            os.replace(tmp, s.path); s.dirty = False; s.saved_t = time.time()
        except Exception as ex:
            try: s.e.say("Could not save %s: %s" % (os.path.basename(s.path), ex))
            except Exception: pass

    def autosave(s, t):
        if s.dirty and time.time() - s.saved_t > 60.0: s.save()

    def set_server(s, key):
        s.save(final=True); s.key = (key or "").lower(); s.here = {}; s.cap = None; s.pending = {}; s.npc = set(); s.out.clear(); s.invited = {}

    def log(s, text):
        try:
            d = s.log_dir or os.path.join(os.path.dirname(os.path.abspath(s.path)), "logs"); os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "players_%s.txt" % safe((s.key or "local").split(":")[0])), "a", encoding="utf-8") as fh:
                fh.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
        except Exception: pass

    def get(s, name, create=False, full=None):
        k = first_of(name)
        if not k: return None
        r = s.recs.get(k)
        if r is None and create:
            r = s.recs[k] = {"name": k.title(), "full": full or name, "rank": "neutral", "invite": False, "first": time.time(), "last": time.time(), "seen": 0, "rooms": {},
                             "who_rest": "", "cls": "", "level": 0, "online": False, "desc": [], "desc_t": 0.0, "gear": {}, "gear_log": [], "note": "", "raw": []}
            s.dirty = True; s.log("NEW character: %s" % (full or name))
        if r is not None and full and len(full) > len(r.get("full", "")): r["full"] = full
        return r

    def rank_of(s, name):
        r = s.recs.get(first_of(name)); return r["rank"] if r else "neutral"

    def set_rank(s, name, rank, invite=None):
        r = s.get(name, create=True)
        if r is None or rank not in RANKS: return False
        if r["rank"] != rank: s.log("RANK %s: %s -> %s" % (r["full"], r["rank"], rank)); r["rank"] = rank
        if invite is None: invite = rank in ("friend", "trusted")
        r["invite"] = bool(invite); s.dirty = True
        try:                                                                   # friends and trusted are also the party's remembered members
            P = s.e.party
            if P is not None and rank in ("friend", "trusted"): P.friends.setdefault(first_of(name), r["full"]); s.e.settings_dirty = True
        except Exception: pass
        return True

    # ------------------------------------------------------------ the `who` list and the room
    def seen_who(s, entries, t=None):
        me = first_of((s.e.char or {}).get("name", ""))
        now = time.time(); on = set()
        for x in entries:
            k = x["first"]
            if k == me: continue
            r = s.get(x["name"], create=True, full=x["name"]); on.add(k)
            r["online"] = True; r["last_online"] = now; r["last"] = max(r["last"], now)
            rest = re.sub(r"^[-\s]+", "", x.get("rest", "")).strip()
            if rest: r["who_rest"] = rest; r["title"] = rest
            am = re.match(r"\s*(Good|Neutral|Evil|Saint|Lawful|Chaotic|Villain|Criminal|Seedy|Fiend|Outlaw)\b", x.get("line", ""), re.I)
            if am: r["align"] = am.group(1).title()
            m = re.search(r"\b(\d{1,2})\b", x.get("rest", ""))
            if m: r["level"] = int(m.group(1))
            for c in CLASSES:
                if re.search(r"\b%s\b" % c, (x.get("rest", "") + " " + x.get("line", "")).lower()): r["cls"] = c.title(); break
        for k, r in s.recs.items():
            if k not in on and r.get("online"): r["online"] = False
        for k in list(s.pending):
            if k in s.recs: s.pending.pop(k)
            else: s.npc.add(k); s.pending.pop(k)                                 # asked `who`, it is not a player: never ask again
        s.dirty = True

    def known_player(s, k):
        if k in s.recs: return True
        w = s.e.who
        if w is not None and any(x["first"] == k for x in w.entries): return True
        try:
            if s.e.party is not None and (k in s.e.party.members or k in s.e.party.friends): return True
        except Exception: pass
        return False

    def feed(s, ln, t):
        if s.cap is not None:
            if ln.strip().lower().startswith(("look ", "l ")) and ln.strip().lower().split(None, 1)[1:] == [s.cap["name"].lower()]: return
            if t - s.cap["t"] > 0.05: s.cap["lines"].append(ln); s.cap["last"] = t
            return
        m = ALSO_RE.match(ln.strip())
        if m: s._room(m.group(1), t); return
        for rx in (TELE_RE, SAYS_RE):
            m = rx.match(ln.strip())
            if m and m.group(2).lower() in ("@status", "@monitor", "@remote", "@help"): s.command(m.group(1), m.group(2).lower(), (m.group(3) or "").strip(), t); return

    def _room(s, text, t):
        e = s.e; me = first_of((e.char or {}).get("name", "")); now = {}
        for item in re.split(r",\s*", text):
            item = item.strip()
            if not item or not item[0].isupper(): continue
            k = first_of(item)
            if k == me or k in s.npc: continue
            if s.known_player(k): now[k] = item
            elif k not in s.pending: s.pending[k] = t
        for k, full in now.items():
            r = s.get(k, create=True, full=full)
            if k not in s.here:                                               # arrived (or I did)
                r["seen"] += 1; r["last"] = time.time(); r["rooms"][e.title or "?"] = r["rooms"].get(e.title or "?", 0) + 1; s.dirty = True
                s.log("SEEN %s in '%s' [%s]" % (r["full"], e.title or "?", r["rank"]))
                if r["rank"] == "attack on sight":
                    e.say("Attack on sight: %s is here!" % r["full"]); 
                    try:
                        if getattr(e, "sounds", None) is not None: e.sounds.fire("kos")
                        e.alert("%s (attack on sight) is in the room" % r["full"]); e.chime()
                    except Exception: pass
        s.here = now

    # ------------------------------------------------------------ remote commands
    def command(s, who, word, arg, t):
        e = s.e
        if not getattr(e, "players_remote", True): return
        rank = s.rank_of(who); k = first_of(who)
        if rank not in ("friend", "trusted"):
            if t - s.said.get(k, -1e9) > 300.0: s.said[k] = t; e.say("%s sent %s but has no rank: ignored." % (who, word))
            return
        win = [x for x in s.rate.get(k, []) if t - x < 60.0]
        if len(win) >= 6 or (win and t - win[-1] < 2.0): return
        s.rate[k] = win + [t]
        if word == "@status": s.reply(who, s.status_lines()); s.log("REMOTE %s ran @status" % who); return
        if word == "@monitor": s.reply(who, s.monitor_lines()); s.log("REMOTE %s ran @monitor" % who); return
        if word == "@help": s.reply(who, ["@status  @monitor" + ("  @remote <order>" if rank == "trusted" else "")]); return
        if word == "@remote":
            if rank != "trusted": s.reply(who, ["@remote is for trusted characters only"]); return
            s.reply(who, [s.remote(who, arg, t)]); return

    def status_lines(s):
        e = s.e; out = []
        try:
            if e.stats is not None: out += ["%s: %s" % (a, b) for a, b in e.stats.rows()[:8]]
        except Exception: pass
        return out or ["no stats yet"]

    def monitor_lines(s):
        e = s.e; out = []
        try:
            out += ["%s: %s" % (a, b) for a, b in e.char_rows()]
            out += ["%s: %s" % (a, b) for a, b in e.stat_rows()]
            hp, mx, mana = e.vitals(); out.append("HP %d/%d mana %d  room: %s" % (hp, mx, mana, e.title or "?"))
            on = [n for n, v in (("attack", e.auto_attack), ("heal", e.auto_heal), ("buff", e.auto_buff), ("loot", e.auto_loot), ("party", e.auto_party)) if v]
            out.append("on: " + (", ".join(on) or "nothing"))
        except Exception as ex: out.append("monitor error: %s" % ex)
        return s.pack(out)

    @staticmethod
    def pack(lines):
        """Join short 'a: b' items two or three to a message so a reply is a few lines, not twenty."""
        out = []; cur = ""
        for x in lines:
            if len(cur) + len(x) + 3 > MAX_LINE and cur: out.append(cur); cur = x
            else: cur = (cur + " | " + x) if cur else x
        if cur: out.append(cur)
        return out

    def remote(s, who, arg, t):
        e = s.e; w = arg.split(None, 1); order = (w[0].lower() if w else ""); rest = (w[1].strip() if len(w) > 1 else "")
        onoff = {"on": True, "off": False}.get(rest.lower())
        flags = {"attack": "auto_attack", "heal": "auto_heal", "buff": "auto_buff", "loot": "auto_loot"}
        s.log("REMOTE %s ran @remote %s" % (who, arg))
        e.say("Remote order from %s: %s" % (who, arg or "(none)"))
        if order in flags and onoff is not None: setattr(e, flags[order], onoff); return "%s %s" % (order, rest.lower())
        if order == "stop": e.stop("Stopped by %s (@remote)." % who); return "stopped"
        if order == "alloff": e.all_off(); return "everything off"
        if order == "rest":
            if e.rest_cmd: e.cmdq.append(e.rest_cmd); return "resting"
        if order == "roam" and onoff is not None and e.roam is not None:
            if onoff: e.roam.start()
            else: e.roam.stop("Roam off (@remote).")
            return "roam " + rest.lower()
        if order == "who" and e.who is not None: e.who.request(); return "asking who"
        if order in ("invite", "join") and rest and e.party is not None:
            nm = first_of(rest); r = s.recs.get(nm)
            if r is None or r["rank"] not in ("friend", "trusted"): return "%s is not a friend" % rest
            if order == "invite": e.party.invite(nm, t)
            else: e.cmdq.append("join " + nm)
            return "%s %s" % (order, nm)
        return "unknown order (try: %s)" % ", ".join(REMOTE_HELP)

    def reply(s, who, lines):
        for ln in lines[:6]:
            for i in range(0, len(ln), MAX_LINE): s.out.append("telepath %s %s" % (first_of(who), ln[i:i + MAX_LINE]))

    # ------------------------------------------------------------ looking, inviting, attacking, replying
    def request_look(s, name, t=None, by_user=False):
        t = s.e.now() if t is None else t
        if s.cap is not None and t - s.cap["t"] < 10.0: return False
        s.cap = {"t": t, "name": name, "lines": [], "last": t}; s.last_look = t
        if not by_user: s.e.send("look " + name)
        return True

    def _finish(s, t):
        c, s.cap = s.cap, None
        r = s.get(c["name"], create=True)
        p = parse_look(c["lines"]); old = r.get("gear", {})
        for slot in sorted(set(old) | set(p["gear"])):
            if old.get(slot) != p["gear"].get(slot) and old:
                ch = "%s: %s -> %s" % (slot, old.get(slot, "-"), p["gear"].get(slot, "-")); r["gear_log"].append([time.time(), ch]); s.log("GEAR %s %s" % (r["full"], ch))
        r["gear_log"] = r["gear_log"][-30:]
        r["desc"], r["gear"], r["raw"], r["desc_t"] = p["desc"], p["gear"], p["raw"], time.time(); r["guess"] = guess(r); s.dirty = True
        if r["guess"].get("class") and not r.get("cls"): r["cls"] = r["guess"]["class"]
        if r["guess"].get("race"): r["race"] = r["guess"]["race"]
        s.log("LOOKED at %s: %d description line(s), %d item(s)" % (r["full"], len(p["desc"]), len(p["gear"])))
        s.e.say("Looked at %s: %d item(s) of gear recorded." % (r["full"], len(p["gear"])))

    def tick(s, t, fight):
        e = s.e
        if not getattr(e, "players_track", True): return False
        if s.cap is not None:
            c = s.cap
            if (e.last_prompt > c["last"] and t - c["last"] >= 0.6 and c["lines"]) or t - c["t"] > 8.0:
                if c["lines"]: s._finish(t)
                else: s.cap = None
            return False
        quiet = e.last_prompt > e.last_send and t - e.last_text >= e.g_quiet and not fight and not e.fighting() and t - e.last_manual > e.manual_hold
        if not quiet: return False
        if s.out and t >= s.next_out:
            s.next_out = t + MIN_REPLY_GAP; e.send(s.out.popleft()); return True
        if s.pending and t - s.last_who_ask > 90.0 and e.who is not None:           # unknown capitalised names in the room: is anyone a player? one `who` answers it
            s.last_who_ask = t
            if e.who.request(t): return True
        for k, full in list(s.here.items()):
            r = s.recs.get(k)
            if not r: continue
            if r["rank"] == "attack on sight" and getattr(e, "players_kos_attack", False) and t - s.kos_t.get(k, -1e9) > 10.0:
                s.kos_t[k] = t; e.send("a " + k); e.say("Attack on sight: attacking %s." % r["full"]); return True
            if r.get("invite") and r["rank"] in ("friend", "trusted") and e.auto_party and e.party is not None and not e.party.leader:
                if k not in e.party.members and t - s.invited.get(k, -1e9) > 60.0:
                    s.invited[k] = t; e.party.invite(k, t); return True
        if getattr(e, "players_look_auto", True) and t - s.last_look > 20.0 and not e.monsters:
            hrs = max(0.5, float(getattr(e, "players_look_hours", 12) or 12)) * 3600.0
            for k, full in s.here.items():
                r = s.recs.get(k)
                if r and (not r.get("desc_t") or time.time() - r["desc_t"] > hrs):
                    if s.request_look(k.title() if not r.get("name") else r["name"], t): return True
        return False

    # ------------------------------------------------------------ for the page
    def rows(s, text="", rank=None, online=False):
        q = (text or "").lower(); out = []
        for k, r in sorted(s.recs.items(), key=lambda kv: (-(kv[1].get("last") or 0), kv[0])):
            if rank and r["rank"] != rank: continue
            if online and not r.get("online"): continue
            if q and q not in (r["full"] + " " + r.get("cls", "") + " " + r.get("note", "")).lower(): continue
            out.append((k, r))
        return out

    def details(s, k):
        r = s.recs.get(k)
        if not r: return ""
        g = r.get("guess") or guess(r); L = ["%s   [%s]%s" % (r["full"], r["rank"], "   invite on sight" if r.get("invite") else ""),
             "First seen %s, last %s, seen %d time(s)%s" % (time.strftime("%Y-%m-%d", time.localtime(r["first"])), time.strftime("%Y-%m-%d %H:%M", time.localtime(r["last"])), r["seen"], "   ONLINE" if r.get("online") else "")]
        if r.get("who_rest"): L.append("Who list: %s%s" % (r["who_rest"], ("  (" + r["align"] + ")") if r.get("align") else ""))
        if r.get("note"): L.append("Note: " + r["note"])
        L.append("GUESS: " + (", ".join("%s %s" % (a, b) for a, b in g.items()) or "nothing yet"))
        if r.get("rooms"): L.append("Seen in: " + "; ".join("%s x%d" % kv for kv in sorted(r["rooms"].items(), key=lambda kv: -kv[1])[:5]))
        if r.get("desc"): L += ["", "DESCRIPTION"] + r["desc"]
        if r.get("gear"): L += ["", "GEAR"] + ["  %-12s %s" % (a, b) for a, b in r["gear"].items()]
        if r.get("gear_log"): L += ["", "GEAR CHANGES"] + ["  %s  %s" % (time.strftime("%m-%d %H:%M", time.localtime(a)), b) for a, b in r["gear_log"][-8:]]
        return "\n".join(L)
