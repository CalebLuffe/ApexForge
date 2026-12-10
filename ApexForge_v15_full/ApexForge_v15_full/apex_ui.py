"""Client-level extras that need no copy of ApexForge.py: clickable exits, word highlights, a comms catcher and a round-timer bar.
Installed by apex_auto.attach(); every hook swallows its own errors so the client keeps working if one fails."""
import re, time
import tkinter as tk

SHORT = {"northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw", "north": "n", "south": "s",
         "east": "e", "west": "w", "up": "u", "down": "d"}
TOKEN_RE = re.compile(r"(closed |open )?(door |gate )?(northeast|northwest|southeast|southwest|north|south|east|west|up|down)\b")
MYHIT_RE = re.compile(r"^You \w+ .+ for \d+ damage|^You (?:swing|swipe|miss)")
HL_COLORS = {"red": "#ff5555", "green": "#55ff55", "yellow": "#ffff55", "blue": "#5599ff", "magenta": "#ff55ff", "cyan": "#55ffff", "white": "#ffffff", "orange": "#ffaa00"}


def parse_exits(line):
    """'Obvious exits: north, closed door west' -> [(start, end, short, state)], offsets inside `line`."""
    i = line.find("Obvious exits:")
    if i < 0: return []
    out = []
    for m in TOKEN_RE.finditer(line, i + 14):
        out.append((m.start(), m.end(), SHORT[m.group(3)], "closed" if m.group(1) == "closed " else "open" if m.group(1) == "open " else ""))
    return out


class UI:
    def __init__(s, app, eng):
        s.app, s.eng = app, eng
        s.comms = []; s.comm_total = 0
        s.round_t = 0.0; s.last_hit = 0.0
        s._re_cache = (None, None)
        s.install_links(); s.install_comms(); s.install_round_bar()

    # ---------------------------------------------------------------- clickable exits + highlights
    def install_links(s):
        a = s.app; t = a.text
        t.tag_configure("exitlink", underline=True, foreground="#55ffff")
        t.tag_bind("exitlink", "<Enter>", lambda e: t.config(cursor="hand2"))
        t.tag_bind("exitlink", "<Leave>", lambda e: t.config(cursor="arrow"))
        t.tag_bind("exitlink", "<Button-1>", s.click)
        orig = a.refresh_view
        def refresh_view():
            orig()
            try: s.decorate()
            except Exception: pass
        a.refresh_view = refresh_view
        a.after(500, s.tick_decorate)
    def tick_decorate(s):
        try: s.decorate()
        except Exception: pass
        s.app.after(600, s.tick_decorate)
    def visible_lines(s):
        t = s.app.text
        first = int(t.index("@0,0").split(".")[0]); last = int(t.index("@0,%d" % max(t.winfo_height() - 1, 1)).split(".")[0])
        return first, last
    def highlight_pairs(s):
        raw = getattr(s.eng, "highlights", "") or ""
        if raw == s._re_cache[0]: return s._re_cache[1]
        pairs = []
        for part in raw.split(","):
            w, _, c = part.partition(":")
            w = w.strip()
            if w: pairs.append((w, HL_COLORS.get(c.strip().lower(), c.strip() or "#ffff55")))
        s._re_cache = (raw, pairs); return pairs
    def decorate(s):
        t = s.app.text; first, last = s.visible_lines()
        t.tag_remove("exitlink", "%d.0" % first, "%d.end" % last)
        for ln in range(first, last + 1):
            line = t.get("%d.0" % ln, "%d.end" % ln)
            if "Obvious exits:" in line:
                for st, en, _d, _s in parse_exits(line): t.tag_add("exitlink", "%d.%d" % (ln, st), "%d.%d" % (ln, en))
        pairs = s.highlight_pairs()
        for i, (w, col) in enumerate(pairs):
            tag = "hl%d" % i; t.tag_configure(tag, foreground=col)
            t.tag_remove(tag, "%d.0" % first, "%d.end" % last)
            pos = "%d.0" % first; end = "%d.end" % last
            while True:
                pos = t.search(w, pos, stopindex=end, nocase=True)
                if not pos: break
                nxt = "%s+%dc" % (pos, len(w)); t.tag_add(tag, pos, nxt); pos = nxt
            t.tag_raise(tag)
        t.tag_raise("exitlink"); t.tag_raise("sel")
    def click(s, e):
        t = s.app.text
        idx = t.index("@%d,%d" % (e.x, e.y)); rng = t.tag_prevrange("exitlink", idx + "+1c")
        if not rng: return
        ln = int(rng[0].split(".")[0]); line = t.get("%d.0" % ln, "%d.end" % ln); col = int(idx.split(".")[1])
        for st, en, d, state in parse_exits(line):
            if st <= col < en:
                if not s.app.sock: return
                s.app.send_raw(("open " + d) if state == "closed" else d)
                return "break"

    # ---------------------------------------------------------------- comms catcher
    def install_comms(s):
        a = s.app; orig = a.track
        def track(plain):
            orig(plain)
            try: s.scan_comms(plain)
            except Exception: pass
        a.track = track
    def comms_re(s):
        pat = getattr(s.eng, "comms_pattern", "") or ""
        try: return re.compile(pat, re.I)
        except re.error: return None
    def scan_comms(s, plain):
        rx = getattr(s, "_crx", None)
        pat = getattr(s.eng, "comms_pattern", "") or ""
        if rx is None or getattr(s, "_cpat", None) != pat: rx = s._crx = s.comms_re(); s._cpat = pat
        if rx is None: return
        for ln in plain.replace("\r", "").split("\n"):
            ln = ln.strip()
            if ln and not ln.startswith(("[HP=", "[Auto]")) and rx.search(ln):
                s.comms.append((time.time(), ln)); s.comm_total += 1
                if len(s.comms) > 400: del s.comms[:100]
                if getattr(s.eng, "comms_beep", False):
                    try: s.app.bell()
                    except Exception: pass

    # ---------------------------------------------------------------- round timer bar
    def install_round_bar(s):
        a = s.app
        try: bar = a.lbl_moves.master
        except Exception: return
        s.canvas = tk.Canvas(bar, width=70, height=14, bg="#000000", highlightthickness=1, highlightbackground="#808080")
        s.canvas.pack(side="left", padx=6)
        s.fill = s.canvas.create_rectangle(0, 0, 0, 14, fill="#3399ff", outline="")
        s.canvas.create_text(35, 7, text="round", fill="#ffffff", font=("Segoe UI", 7))
        orig = a.track
        def track(plain):
            orig(plain)
            try:
                if s.eng.combat:
                    for ln in plain.split("\n"):
                        if MYHIT_RE.match(ln.strip()) and time.time() - s.last_hit > 0.6 * s.eng.round_secs:
                            s.round_t = s.last_hit = time.time()
            except Exception: pass
        a.track = track
        a.after(150, s.tick_round)
    def tick_round(s):
        try:
            rl = max(float(getattr(s.eng, "round_secs", 5.0)), 1.0)
            if s.eng.combat and s.round_t:
                f = ((time.time() - s.round_t) % rl) / rl
                s.canvas.coords(s.fill, 0, 0, int(70 * f), 14)
            else: s.canvas.coords(s.fill, 0, 0, 0, 14)
        except Exception: pass
        s.app.after(150, s.tick_round)


def attach_ui(app, eng):
    try: return UI(app, eng)
    except Exception as e:
        try: eng.say("UI extras not loaded: %s" % e)
        except Exception: pass
        return None
