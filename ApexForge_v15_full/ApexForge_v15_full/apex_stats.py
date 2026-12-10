"""apex_stats: session and lifetime numbers for the Stats page.

Everything here comes from game lines that are seen in real logs:
    You gain 1375 experience.                         -> one kill that paid you
    You picked up 52 silver nobles                    -> coins
    Eeter gave you 25 platinum                        -> coins from a party member
    You cast major healing on Mofo for 19 healing!    -> healing done
    Exp: 2403441 Level: 16 Exp needed for next level: 499732 (2903173) [82%]   (read by the engine into char['need'])
The tracker never sends anything itself; the engine asks it (due()) when it wants the 'exp' command refreshed.
"""
import json, os, re, time

COPPER = {"copper": 1, "silver": 10, "gold": 100, "platinum": 10000, "runic": 1000000}     # 23 gold + 1220 silver + 864 copper = 15364 copper (seen in the logs)
EXP_RE = re.compile(r"^You gain (\d[\d,]*) experience", re.I)
PICK_RE = re.compile(r"^You picked up (\d[\d,]*) (platinum|gold|silver|copper|runic)\b", re.I)
GAVE_RE = re.compile(r"^(\w[\w' -]*?) gave you (\d[\d,]*) (platinum|gold|silver|copper|runic)\b", re.I)
HEAL_RE = re.compile(r"^You cast (.+?) on (.+?) for (\d+) healing", re.I)
CAST_RE = re.compile(r"^You cast (.+?)(?: on | at | upon |!|\.|$)", re.I)
IDLE_GAP = 900.0          # nothing from the game for 15 minutes (asleep, disconnected): that time is not counted
WINDOW = 600.0            # "recent" rate looks at the last 10 minutes
KEEP_SESSIONS = 30


def fmt_secs(x):
    x = int(max(0, x)); h, m, s = x // 3600, x % 3600 // 60, x % 60
    return "%d:%02d:%02d" % (h, m, s)

def fmt_eta(secs):
    if secs is None: return "?"
    secs = int(secs)
    if secs < 90: return "under 2 min"
    m = secs // 60
    if m < 120: return "%d min" % m
    h = m // 60
    if h < 48: return "%dh %02dm" % (h, m % 60)
    return "%d days" % (h // 24)

def fmt_coins(cp):
    """copper -> '12 pp 3 gp 4 sp 5 cp' (only the parts that are not zero)."""
    cp = int(cp)
    if cp <= 0: return "0"
    out = []
    for n, v in (("pp", 10000), ("gp", 100), ("sp", 10), ("cp", 1)):
        q, cp = divmod(cp, v)
        if q: out.append("%s %s" % ("{:,}".format(q), n))
    return " ".join(out)


class Stats:
    def __init__(s, now=time.time, path=None, char=lambda: {}, target=lambda: ("", 1e9), norm=lambda n: n.lower(), extra=lambda: {}):
        s.now, s.path, s.char_fn, s.target_fn, s.norm, s.extra_fn = now, path, char, target, norm, extra
        s.life = {"exp": 0, "kills": 0, "secs": 0.0, "sessions": 0, "coins": 0, "heal": 0, "best_rate": 0, "mon": {}, "history": []}
        s.dirty = False; s.last_save = 0.0; s.last_exp_cmd = -1e9; s.exp_every = 900.0
        s.load()
        s.reset(count=False)

    # ------------------------------------------------------------ session
    def reset(s, count=True):
        if count and s.exp: s.close_session()
        t = s.now()
        s.t0 = t; s.last_feed = t; s.idle = 0.0
        s.exp = 0; s.kills = 0; s.coins = 0; s.heal = 0; s.heals = 0; s.casts = 0; s.events = []          # events: (time, exp)
        s.mon = {}; s.levels = []; s.last_level = None
        s._need_seen = None; s._need_base = None; s._exp_at_base = 0
        s.banked = {"exp": 0, "kills": 0, "secs": 0.0, "coins": 0, "heal": 0, "mon": {}}                # what of this session is already in s.life
        s.dirty = True

    def elapsed(s):
        t = s.now()
        quiet = max(0.0, t - s.last_feed - IDLE_GAP)
        return max(1.0, t - s.t0 - s.idle - quiet)

    # ------------------------------------------------------------ feeding
    def feed(s, ln, t):
        if s.last_feed and t - s.last_feed > IDLE_GAP: s.idle += t - s.last_feed - 5.0
        s.last_feed = t
        m = EXP_RE.match(ln)
        if m: s._kill(int(m.group(1).replace(",", "")), t); return
        m = PICK_RE.match(ln)
        if m: s._coins(int(m.group(1).replace(",", "")), m.group(2)); return
        m = GAVE_RE.match(ln)
        if m: s._coins(int(m.group(2).replace(",", "")), m.group(3)); return
        m = HEAL_RE.match(ln)
        if m: s.heals += 1; s.heal += int(m.group(3)); s.casts += 1; s.dirty = True; return
        if CAST_RE.match(ln): s.casts += 1

    def _kill(s, n, t):
        s.need_now()                                          # pick up a fresh 'exp' reading BEFORE this kill is added
        s.exp += n; s.kills += 1; s.events.append((t, n)); s.dirty = True
        try: name, age = s.target_fn()
        except Exception: name, age = "", 1e9
        key = s.norm(name) if (name and age < 30.0) else "(party / unknown)"
        r = s.mon.setdefault(key or "(party / unknown)", [0, 0]); r[0] += 1; r[1] += n
        cut = t - WINDOW * 3
        while s.events and s.events[0][0] < cut: s.events.pop(0)

    def _coins(s, n, unit):
        s.coins += n * COPPER.get(unit.lower(), 1); s.dirty = True

    # ------------------------------------------------------------ numbers
    def rate(s):
        h = s.elapsed() / 3600.0
        return s.exp / h if h > 0.0005 else 0.0

    def recent_rate(s):
        t = s.now(); span = min(WINDOW, s.elapsed())
        if span < 60: return None
        got = sum(n for (tt, n) in s.events if t - tt <= WINDOW)
        return got / (span / 3600.0)

    def need_now(s):
        """Exp still needed for the next level: what the game last said, minus what we have gained since then."""
        c = s.char_fn() or {}; need = c.get("need")
        if need is None: return None
        if need != s._need_seen: s._need_seen = need; s._need_base = need; s._exp_at_base = s.exp
        return max(0, s._need_base - (s.exp - s._exp_at_base))

    def eta(s):
        need = s.need_now()
        if need is None: return None
        if need <= 0: return 0
        r = s.recent_rate() or s.rate()
        if r < 1: return None
        return need / r * 3600.0

    def level(s):
        c = s.char_fn() or {}; lv = c.get("level")
        if lv is not None and s.last_level is not None and lv > s.last_level:
            s.levels.append((s.now(), lv))
        if lv is not None: s.last_level = lv
        return lv

    def top(s, n=12):
        rows = sorted(s.mon.items(), key=lambda kv: -kv[1][1])[:n]
        return [(k, v[0], v[1], v[1] // max(1, v[0])) for k, v in rows]

    def rows(s):
        """-> [(label, value)] for the page."""
        el = s.elapsed(); h = el / 3600.0
        rr = s.recent_rate(); lv = s.level(); need = s.need_now(); eta = s.eta()
        ex = s.extra_fn() or {}
        out = [("Session time", fmt_secs(el)), ("Exp gained", "{:,}".format(s.exp)),
               ("Exp / hour (session)", "{:,.0f}".format(s.rate()) if s.exp else "?"),
               ("Exp / hour (last 10 min)", "{:,.0f}".format(rr) if rr else "?"),
               ("Kills", "{:,}".format(s.kills)), ("Kills / hour", "{:,.0f}".format(s.kills / h) if s.kills and h > 0.0005 else "?"),
               ("Average exp per kill", "{:,}".format(s.exp // s.kills) if s.kills else "?"),
               ("Level", str(lv) if lv is not None else "? (press Update (exp) below)"),
               ("Exp to next level", "{:,}".format(need) if need is not None else "?"),
               ("Next level in", ("now" if eta == 0 else fmt_eta(eta)) if eta is not None else "?"),
               ("Coins picked up", fmt_coins(s.coins)), ("Coins / hour", fmt_coins(s.coins / h) if s.coins and h > 0.0005 else "-"),
               ("Healing done", "{:,} in {:,} cast(s)".format(s.heal, s.heals) if s.heals else "-"), ("Spells cast", "{:,}".format(s.casts))]
        if "dmg_done" in ex: out.append(("Damage dealt / taken", "{:,} / {:,}".format(ex.get("dmg_done", 0), ex.get("dmg_taken", 0))))
        if s.levels: out.append(("Levels this session", ", ".join(str(l) for _t, l in s.levels)))
        return out

    def life_rows(s):
        L = s.life; secs = L["secs"] + max(0.0, s.elapsed() - s.banked["secs"]); exp = L["exp"] + s.exp - s.banked["exp"]; kills = L["kills"] + s.kills - s.banked["kills"]
        coins = L["coins"] + s.coins - s.banked["coins"]
        out = [("Time played (all sessions)", fmt_secs(secs)), ("Exp (all sessions)", "{:,}".format(exp)), ("Kills (all sessions)", "{:,}".format(kills)),
               ("Coins (all sessions)", fmt_coins(coins)), ("Sessions", str(L["sessions"] + (1 if s.exp else 0)))]
        if L.get("best_rate"): out.append(("Best session exp / hour", "{:,}".format(L["best_rate"])))
        return out

    def summary(s):
        el = s.elapsed(); eta = s.eta(); lv = s.level()
        t = "ApexForge session %s: +%s exp (%s/h), %s kills" % (fmt_secs(el), "{:,}".format(s.exp), "{:,.0f}".format(s.rate()), "{:,}".format(s.kills))
        if s.kills: t += ", %s exp per kill" % "{:,}".format(s.exp // s.kills)
        if s.coins: t += ", %s picked up" % fmt_coins(s.coins)
        if eta: t += "; level %s in about %s" % ((lv + 1) if lv else "up", fmt_eta(eta))
        return t + "."

    # ------------------------------------------------------------ asking the engine to refresh 'exp'
    def due(s, t):
        """True when it is time to send 'exp' so Exp-to-next-level stays right (the caller checks that the moment is quiet)."""
        if s.exp_every and t - s.last_exp_cmd >= s.exp_every and s.kills: s.last_exp_cmd = t; return True
        return False

    # ------------------------------------------------------------ keeping totals between runs
    def _bank_session(s):
        """Fold what this session added into the lifetime totals (once; later calls add only the new part)."""
        L, b = s.life, s.banked
        el = s.elapsed()
        L["exp"] += s.exp - b["exp"]; L["kills"] += s.kills - b["kills"]; L["secs"] += el - b["secs"]; L["coins"] += s.coins - b["coins"]; L["heal"] += s.heal - b["heal"]
        for k, v in s.mon.items():
            old = b["mon"].get(k, [0, 0]); r = L["mon"].setdefault(k, [0, 0]); r[0] += v[0] - old[0]; r[1] += v[1] - old[1]
        b.update({"exp": s.exp, "kills": s.kills, "secs": el, "coins": s.coins, "heal": s.heal, "mon": {k: list(v) for k, v in s.mon.items()}})

    def close_session(s):
        """The session is over (reset or exit): record a one-line history entry and the best rate."""
        if not s.exp: return
        s._bank_session()
        L = s.life; L["sessions"] += 1
        if s.elapsed() > 600: L["best_rate"] = max(L.get("best_rate", 0), int(s.rate()))
        L["history"] = (L.get("history", []) + [{"when": time.strftime("%Y-%m-%d %H:%M", time.localtime()), "secs": int(s.elapsed()), "exp": s.exp, "kills": s.kills}])[-KEEP_SESSIONS:]

    def save(s, final=False):
        if not s.path: return False
        try:
            if final: s.close_session()
            else: s._bank_session()
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"life": s.life, "v": 1}, fh, indent=1)
            os.replace(tmp, s.path); s.dirty = False; s.last_save = s.now(); return True
        except Exception: return False

    def load(s):
        if not s.path or not os.path.exists(s.path): return
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            L = d.get("life", {})
            for k in ("exp", "kills", "sessions", "coins", "heal", "best_rate"): s.life[k] = int(L.get(k, 0))
            s.life["secs"] = float(L.get("secs", 0.0)); s.life["mon"] = {k: list(v) for k, v in L.get("mon", {}).items() if isinstance(v, list) and len(v) == 2}
            s.life["history"] = list(L.get("history", []))[-KEEP_SESSIONS:]
        except Exception: pass

    def autosave(s, t):
        if s.dirty and t - s.last_save > 120.0: s.save()
