"""apex_sound: sound triggers and event sounds.

SOUNDS   a built-in name (beep chime ding alarm low high siren tada click) or the path of a .wav file. Built-in sounds are tiny tones made on the fly, so
         nothing needs installing. On Windows they play through winsound; elsewhere through aplay / paplay / afplay if one exists, otherwise the terminal bell.
RULES    'when a game line matches X, play sound Y'  (kind: contains / starts with / exact / regex, per-rule cooldown). Any trigger, alias or timer can also use
         the command   #sound <name or file>   in its action.
EVENTS   alert (any ApexForge alert), lowhp (HP under the limit), disconnect (game dropped), tell (telepath / whisper / tell), invite (someone invited you),
         level (a new level), death, kos (an attack-on-sight player is here). Each has its own sound and on/off.
SAFETY   one master switch, a global gap (no machine-gun beeps), a per-rule cooldown, and nothing plays while the client is muted.
"""
import io, json, math, os, re, shutil, struct, subprocess, sys, tempfile, threading, time, wave

TONES = {"beep": [(880, 120)], "chime": [(1047, 120), (1319, 180)], "ding": [(1568, 160)], "alarm": [(880, 150), (660, 150), (880, 150), (660, 150), (880, 200)],
         "low": [(220, 250)], "high": [(1760, 140)], "siren": [(600, 200), (900, 200), (600, 200), (900, 200)], "tada": [(523, 110), (659, 110), (784, 110), (1047, 300)],
         "click": [(2000, 25)]}
KINDS = ("contains", "starts with", "exact", "regex")
EVENTS = ("alert", "lowhp", "disconnect", "tell", "invite", "level", "death", "kos")
EVENT_PATTERNS = {"tell": r"^\w+ (?:telepaths?|whispers?)\b|^\w+ tells you\b", "invite": r"\bhas invited you to (?:follow|join)\b", "level": r"\b(?:you have (?:reached|advanced to|gained) (?:a )?level|welcome to level|you are now level)\b",
                  "death": r"\b(?:you (?:have )?(?:died|been slain)|you are dead|you die\b)"}
DEFAULT_EVENTS = {"alert": {"on": True, "sound": "chime"}, "lowhp": {"on": True, "sound": "alarm"}, "disconnect": {"on": True, "sound": "low"}, "tell": {"on": True, "sound": "ding"},
                  "invite": {"on": True, "sound": "ding"}, "level": {"on": True, "sound": "tada"}, "death": {"on": True, "sound": "siren"}, "kos": {"on": True, "sound": "siren"}}
GLOBAL_GAP = 0.35
_cache = {}


def tone_wav(name, volume=0.6):
    """-> WAV bytes for a built-in sound (mono, 16-bit, 22 kHz)."""
    key = (name, round(volume, 2))
    if key in _cache: return _cache[key]
    rate = 22050; frames = bytearray()
    for freq, ms in TONES.get(name, TONES["beep"]):
        n = int(rate * ms / 1000.0)
        for i in range(n):
            env = min(1.0, i / 120.0, (n - i) / 200.0)                         # short fade in/out: no clicks
            frames += struct.pack("<h", int(32767 * max(0.0, min(1.0, volume)) * 0.6 * env * math.sin(2 * math.pi * freq * i / rate)))
        frames += b"\x00\x00" * int(rate * 0.015)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))
    _cache[key] = buf.getvalue(); return _cache[key]


class Player:
    """Plays a name or a file. Never raises."""
    def __init__(s): s.last = None; s.tmp = None; s.log = []
    def play(s, what, volume=0.6, bell=None):
        what = (what or "").strip()
        if not what: return False
        s.last = what
        try:
            if sys.platform.startswith("win"):
                import winsound
                if what.lower() in TONES or not os.path.isfile(what): winsound.PlaySound(tone_wav(what.lower(), volume), winsound.SND_MEMORY | winsound.SND_ASYNC)
                else: winsound.PlaySound(what, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return True
            path = what
            if what.lower() in TONES or not os.path.isfile(what):
                if s.tmp is None: s.tmp = tempfile.mkdtemp(prefix="apexsnd_")
                path = os.path.join(s.tmp, "%s_%d.wav" % (what.lower(), int(volume * 100)))
                if not os.path.isfile(path):
                    with open(path, "wb") as fh: fh.write(tone_wav(what.lower(), volume))
            for exe in ("paplay", "aplay", "afplay"):
                p = shutil.which(exe)
                if p:
                    subprocess.Popen([p, "-q", path] if exe == "aplay" else [p, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); return True
        except Exception as ex: s.log.append(str(ex))
        if bell:
            try: bell()
            except Exception: pass
        return False


class Sounds:
    def __init__(s, eng, path, player=None):
        s.e = eng; s.path = path; s.player = player or Player(); s.now = (eng.now if eng is not None else time.time)
        s.on = True; s.volume = 0.6; s.events = json.loads(json.dumps(DEFAULT_EVENTS)); s.rules = []; s.low_hp = 25
        s.last_play = -1e9; s.cool = {}; s.lowhp_armed = True; s.history = []; s.version = 0; s.dirty = False; s._rx = {}
        s.load()

    # ------------------------------------------------------------ settings
    def load(s):
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
        except Exception: return
        s.on = bool(d.get("on", True)); s.volume = max(0.0, min(1.0, float(d.get("volume", 0.6)))); s.low_hp = int(d.get("low_hp", 25))
        for k, v in (d.get("events") or {}).items():
            if k in s.events and isinstance(v, dict): s.events[k] = {"on": bool(v.get("on", True)), "sound": str(v.get("sound", s.events[k]["sound"]))}
        s.rules = [s.clean(r) for r in d.get("rules", []) if isinstance(r, dict)]

    @staticmethod
    def clean(r):
        k = r.get("kind", "contains")
        return {"name": str(r.get("name", "sound rule")), "on": bool(r.get("on", True)), "kind": k if k in KINDS else "contains", "match": str(r.get("match", "")),
                "sound": str(r.get("sound", "beep")), "cooldown": max(0.0, float(r.get("cooldown", 2.0) or 0))}

    def save(s):
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"on": s.on, "volume": s.volume, "low_hp": s.low_hp, "events": s.events, "rules": s.rules}, fh, indent=1)
            os.replace(tmp, s.path); s.dirty = False
        except Exception: pass

    # ------------------------------------------------------------ playing
    def play(s, what, force=False, why=""):
        t = s.now()
        if not force:
            if not s.on: return False
            if t - s.last_play < GLOBAL_GAP: return False
        s.last_play = t; s.history.append((time.time(), why or "play", what)); del s.history[:-30]; s.version += 1
        return s.player.play(what, s.volume, bell=(s.e.bell if s.e is not None else None))

    def fire(s, event):
        ev = s.events.get(event)
        if ev and ev["on"]: return s.play(ev["sound"], why="event " + event)
        return False

    def test(s, what): return s.play(what, force=True, why="test")

    def feed(s, ln, t):
        if not s.on or not ln: return
        for ev, rx in EVENT_PATTERNS.items():
            e = s.events.get(ev)
            if e and e["on"]:
                r = s._rx.get(ev) or s._rx.setdefault(ev, re.compile(rx, re.I))
                if r.search(ln.strip()) and t - s.cool.get(("ev", ev), -1e9) > 2.0:
                    s.cool[("ev", ev)] = t; s.play(e["sound"], why="event " + ev); break
        for r in s.rules:
            if not r["on"] or not r["match"]: continue
            if t - s.cool.get(id(r), -1e9) < r["cooldown"]: continue
            if s._hit(r, ln):
                s.cool[id(r)] = t; s.play(r["sound"], why="rule " + r["name"])

    def _hit(s, r, ln):
        m = r["match"]; k = r["kind"]; low = ln.strip().lower()
        if k == "contains": return m.lower() in low
        if k == "starts with": return low.startswith(m.lower())
        if k == "exact": return low == m.lower()
        try: return re.search(m, ln, re.I) is not None
        except re.error: return False

    def tick(s, hp_pct):
        """Called from the engine heartbeat: a low-HP warning once per dip."""
        if hp_pct < s.low_hp and s.lowhp_armed: s.lowhp_armed = False; s.fire("lowhp")
        elif hp_pct >= min(100, s.low_hp + 15): s.lowhp_armed = True
