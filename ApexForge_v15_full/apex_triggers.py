"""apex_triggers: your own rules. Triggers (when the game says X, do Y), aliases (typing X does Y) and timers (every N seconds do Y).

An action ("send") is a list of commands separated by ';'. Each command is either text for the game or a # command:
    #say <text>     show a note in the ApexForge log              #alert <text>  same, with the alert chime
    #sound <name|file>  play a sound (beep chime ding alarm low high siren tada click, or a .wav path)
    #beep           play the chime                                #wait <secs>   pause before the next command
    #stop           stop the script (like the Stop button)       #on <flag> / #off <flag>   attack heal buff loot search move   (#off all = ALL OFF)
Words you can use in a command:  %0 the whole line | %1..%9 the regex groups (aliases: the words you typed) | %* everything after the alias word
                                 %me your first name | %hp your HP % | %mp your mana % | %last your last target | %% a percent sign

Safety: a rule that fires 6 times in 10 seconds is switched off (and you are told); the queue never holds more than 40 commands; nothing is
sent while the game is not at its prompt (login screens); a line that is just an echo of a command we or you typed is ignored.
"""
import collections, json, os, re

KINDS = ("contains", "starts with", "exact", "regex")
FLAGS = ("attack", "heal", "buff", "loot", "search", "move")
MAX_QUEUE = 40
BURST_N, BURST_SECS = 6, 10.0

STARTER = {
    "triggers": [
        {"name": "Bless wore off", "on": False, "kind": "regex", "match": r"^The effects of bless wear off", "send": "bles", "cooldown": 5.0, "beep": False},
        {"name": "Telepath arrived", "on": False, "kind": "regex", "match": r"^(\w+) telepaths?:", "send": "#say %1 telepathed you", "cooldown": 1.0, "beep": True},
        {"name": "Out of mana", "on": False, "kind": "contains", "match": "not enough mana", "send": "#alert Out of mana", "cooldown": 30.0, "beep": False}],
    "aliases": [
        {"name": "search", "on": True, "word": "ss", "send": "search"},
        {"name": "deposit", "on": True, "word": "dp", "send": "dep %1"},
        {"name": "rest twice", "on": False, "word": "rr", "send": "rest;rest"},
        {"name": "get everything", "on": True, "word": "gg", "send": "get all"}],
    "timers": [
        {"name": "Refresh exp", "on": False, "every": 900.0, "send": "exp", "only_quiet": True}]}


def split_cmds(text):
    return [c.strip() for c in (text or "").split(";") if c.strip()]


def compile_rule(r):
    """-> (matcher or None, error text)."""
    kind, pat = r.get("kind", "contains"), r.get("match", "")
    if not pat: return None, "nothing to match"
    try:
        if kind == "regex": return re.compile(pat, re.I), ""
        if kind == "starts with": return re.compile("^" + re.escape(pat), re.I), ""
        if kind == "exact": return re.compile("^" + re.escape(pat) + "$", re.I), ""
        return re.compile(re.escape(pat), re.I), ""
    except re.error as ex:
        return None, "bad pattern: %s" % ex


class Triggers:
    def __init__(s, eng=None, path=None, now=None):
        s.e, s.path = eng, path
        s.now = now or (eng.now if eng is not None else __import__("time").time)
        s.data = {"triggers": [], "aliases": [], "timers": []}
        s.q = collections.deque()               # (due time, command, rule name)
        s.cool = {}; s.burst = {}; s.due = {}
        s.fired = collections.deque(maxlen=30)  # (time, rule, what)
        s.errors = {}; s._cache = {}
        s.load()

    # ------------------------------------------------------------ storing
    def load(s):
        d = None
        if s.path and os.path.exists(s.path):
            try:
                with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            except Exception: d = None
        if not isinstance(d, dict):
            d = json.loads(json.dumps(STARTER))
            s.data = d; s.clean()
            if s.path: s.save()
            return
        s.data = {k: [r for r in d.get(k, []) if isinstance(r, dict)] for k in ("triggers", "aliases", "timers")}
        s.clean()

    def clean(s):
        for r in s.data["triggers"]:
            r["name"] = str(r.get("name") or r.get("match") or "trigger")[:40]; r["on"] = bool(r.get("on", True)); r["kind"] = r.get("kind") if r.get("kind") in KINDS else "contains"
            r["match"] = str(r.get("match", "")); r["send"] = str(r.get("send", "")); r["beep"] = bool(r.get("beep", False))
            try: r["cooldown"] = max(0.0, float(r.get("cooldown", 1.0)))
            except Exception: r["cooldown"] = 1.0
        for r in s.data["aliases"]:
            r["word"] = re.sub(r"\s+", "", str(r.get("word", ""))).lower(); r["name"] = str(r.get("name") or r["word"] or "alias")[:40]
            r["on"] = bool(r.get("on", True)); r["send"] = str(r.get("send", ""))
        for r in s.data["timers"]:
            r["name"] = str(r.get("name") or "timer")[:40]; r["on"] = bool(r.get("on", True)); r["send"] = str(r.get("send", "")); r["only_quiet"] = bool(r.get("only_quiet", True))
            try: r["every"] = max(5.0, float(r.get("every", 60.0)))
            except Exception: r["every"] = 60.0
        s._cache = {}; s.errors = {}
        for r in s.data["triggers"]:
            m, err = compile_rule(r)
            if err: s.errors[r["name"]] = err
            s._cache[id(r)] = m

    def save(s):
        if not s.path: return False
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump(s.data, fh, indent=1)
            os.replace(tmp, s.path); return True
        except Exception as ex:
            if s.e is not None: s.e.say("could not save triggers: %s" % ex)
            return False

    def export_text(s): return json.dumps(s.data, indent=1)

    def import_text(s, text, replace=False):
        """Merge rules from exported JSON. Returns (added, skipped)."""
        d = json.loads(text)
        if not isinstance(d, dict): raise ValueError("not a rules file")
        added = skipped = 0
        for k in ("triggers", "aliases", "timers"):
            have = {json.dumps(r, sort_keys=True) for r in s.data[k]}
            if replace: s.data[k] = []; have = set()
            for r in d.get(k, []):
                if not isinstance(r, dict): continue
                key = json.dumps(r, sort_keys=True)
                if key in have: skipped += 1; continue
                s.data[k].append(r); have.add(key); added += 1
        s.clean(); s.save(); return added, skipped

    # ------------------------------------------------------------ expanding a command
    def _vars(s, line="", m=None, args=None):
        e = s.e; v = {"0": line or "", "%": "%"}
        if m is not None:
            for i, g in enumerate(m.groups() or (), 1):
                if i <= 9: v[str(i)] = g or ""
        if args is not None:
            for i, a in enumerate(args, 1):
                if i <= 9: v[str(i)] = a
            v["*"] = " ".join(args)
        if e is not None:
            try:
                nm = (e.char.get("name") or "").split(" ")[0]; hp, mx, mana = e.vitals()
                v["me"] = nm; v["hp"] = str(int(100.0 * hp / mx)) if mx else "100"; v["mp"] = str(int(e.mana_pct(mana)))
                v["last"] = e.last_target or ""
            except Exception: pass
        return v

    @staticmethod
    def fill(text, v):
        return re.sub(r"%(\d|me|hp|mp|last|\*|%)", lambda m: v.get(m.group(1), ""), text)

    def expand(s, send, line="", m=None, args=None):
        v = s._vars(line, m, args)
        return [s.fill(c, v) for c in split_cmds(send)]

    # ------------------------------------------------------------ running
    def _enqueue(s, cmds, name):
        t = s.now(); delay = 0.0
        for c in cmds:
            if c.lower().startswith("#wait"):
                try: delay += max(0.0, min(60.0, float(c[5:].strip() or 1)))
                except Exception: pass
                continue
            if len(s.q) >= MAX_QUEUE:
                if s.e is not None: s.e.alert("Trigger queue full: dropped commands from '%s'." % name)
                return
            s.q.append((t + delay, c, name))

    def _burst_ok(s, key, name, t):
        d = s.burst.setdefault(key, collections.deque())
        d.append(t)
        while d and t - d[0] > BURST_SECS: d.popleft()
        if len(d) >= BURST_N:
            for r in s.data["triggers"] + s.data["timers"] + s.data["aliases"]:
                if r.get("name") == name: r["on"] = False
            d.clear(); s.save()
            if s.e is not None: s.e.alert("'%s' fired %d times in %d seconds: switched OFF (check its pattern; it may be matching its own output)." % (name, BURST_N, int(BURST_SECS)))
            return False
        return True

    def feed(s, ln, t):
        if not s.data["triggers"]: return
        e = s.e
        if e is not None:
            try:
                if not e.gate(): return
                low = ln.strip().lower()
                for c, tc in list(getattr(e, "recent_cmds", ())):
                    if t - tc < 3.0 and c == low: return               # the game echoing a command that was just typed
            except Exception: pass
        for r in s.data["triggers"]:
            if not r["on"]: continue
            mt = s._cache.get(id(r))
            if mt is None: continue
            m = mt.search(ln) if r["kind"] != "exact" else mt.match(ln.strip())
            if not m: continue
            if t - s.cool.get(id(r), -1e9) < r["cooldown"]: continue
            if not s._burst_ok(("t", r["name"]), r["name"], t): continue
            s.cool[id(r)] = t
            cmds = s.expand(r["send"], ln, m)
            s.fired.append((t, r["name"], "; ".join(cmds) or "(nothing)"))
            if r["beep"] and e is not None:
                try: e.chime()
                except Exception: pass
            s._enqueue(cmds, r["name"])

    def alias(s, line, depth=0):
        """The commands a typed line stands for, or None when it is not an alias. Aliases may use other aliases (3 levels)."""
        words = (line or "").strip().split()
        if not words or depth > 2: return None
        first = words[0].lower()
        for r in s.data["aliases"]:
            if r["on"] and r["word"] and r["word"] == first and r["send"]:
                args = words[1:]; tpl = r["send"]
                if args and not re.search(r"%(\d|\*)", tpl):
                    cs = split_cmds(tpl); cs[-1] = cs[-1] + " " + " ".join(args); tpl = ";".join(cs)
                out = []
                for c in s.expand(tpl, line, None, args):
                    if c.startswith("#"): out.append(c); continue
                    sub = s.alias(c, depth + 1)
                    out += sub if sub is not None else [c]
                return out
        return None

    def run_alias(s, line):
        """Queue an alias typed by the user. True if it was one."""
        cmds = s.alias(line)
        if cmds is None: return False
        name = line.strip().split()[0]
        if not s._burst_ok(("a", name.lower()), name, s.now()): return True
        s.fired.append((s.now(), "alias " + name, "; ".join(cmds) or "(nothing)")); s._enqueue(cmds, "alias " + name); return True

    def tick(s, t, quiet=True):
        """Called by the engine's heartbeat when it is free to send. Returns True when it sent a game command."""
        e = s.e
        if e is not None:
            try:
                if not e.gate(): s.q.clear(); return False                  # login screens / disconnected: nothing queued may leak into the next session
            except Exception: pass
        for r in s.data["timers"]:
            if not r["on"] or not r["send"]: continue
            due = s.due.setdefault(id(r), t + r["every"])
            if t >= due and (quiet or not r["only_quiet"]):
                s.due[id(r)] = t + r["every"]
                if not s._burst_ok(("m", r["name"]), r["name"], t): continue
                cmds = s.expand(r["send"]); s.fired.append((t, "timer " + r["name"], "; ".join(cmds))); s._enqueue(cmds, "timer " + r["name"])
        sent = False
        while s.q and s.q[0][0] <= t:
            _due, c, name = s.q.popleft()
            if t - _due > 60.0: continue                                      # too old to still make sense
            if c.startswith("#"): s._special(c, name); continue
            if e is not None: e.send(c)
            sent = True; break
        return sent

    def pending(s): return len(s.q)

    def _special(s, c, name):
        e = s.e
        if e is None: return
        parts = c[1:].split(None, 1); cmd = (parts[0] if parts else "").lower(); arg = parts[1].strip() if len(parts) > 1 else ""
        try:
            if cmd == "say": e.say(arg)
            elif cmd == "alert": e.alert(arg)
            elif cmd == "beep": e.chime()
            elif cmd in ("run", "set", "stopcode", "goto", "hunt") and getattr(e, "code", None) is not None:
                e.code.special(c, name)
            elif cmd == "sound":
                if getattr(e, "sounds", None) is not None: e.sounds.play(arg, force=False, why="trigger " + name)
                else: e.chime()
            elif cmd == "stop": e.stop("Stopped by '%s'." % name)
            elif cmd in ("on", "off"):
                if arg.lower() == "all" and cmd == "off": e.all_off()
                elif arg.lower() in FLAGS: setattr(e, "auto_" + arg.lower(), cmd == "on"); e.say("'%s' turned %s %s." % (name, arg.lower(), cmd.upper()))
                else: e.say("'%s': don't know the flag '%s' (use %s)." % (name, arg, " ".join(FLAGS)))
            else: e.say("'%s': don't know the command #%s." % (name, cmd))
        except Exception as ex: e.say("trigger error in '%s': %s" % (name, ex))

    # ------------------------------------------------------------ for the page's tester (no side effects)
    def test(s, line):
        """-> [(trigger name, [commands it would queue])] for a sample game line."""
        out = []
        for r in s.data["triggers"]:
            mt = s._cache.get(id(r))
            if mt is None: continue
            m = mt.search(line) if r["kind"] != "exact" else mt.match(line.strip())
            if m: out.append((r["name"] + ("" if r["on"] else "  (switched off)"), s.expand(r["send"], line, m)))
        return out

    def test_alias(s, line):
        for r in s.data["aliases"]:
            if r["word"] and line.strip().split()[:1] and r["word"] == line.strip().split()[0].lower():
                cmds = s.alias(line) if r["on"] else None
                return (r["name"], cmds if cmds is not None else ["(alias is switched off)"])
        return None
