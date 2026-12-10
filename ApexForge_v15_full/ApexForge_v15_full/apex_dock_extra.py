"""apex_dock_extra: the Stats, Roam, Who and Triggers pages of the ApexForge panel (kept out of apex_dock.py so that file stays manageable).
Each build_* function takes the Dock and the frame to build into; refresh(dock) is called by the Dock's 500 ms heartbeat for the visible page."""
import os, time
import tkinter as tk
from tkinter import filedialog, messagebox

STATS_FIELDS = [("stats_exp_every", "Refresh 'exp' every (seconds, 0 = never)", "Keeps 'Exp to next level' right: sends the game's 'exp' command when the room is quiet. 900 = every 15 minutes.")]
ROAM_FIELDS = [
    ("roam_radius", "Stay within this many rooms of the start", "Counted in steps from the room where you press Start (the anchor). 5 is a good first try."),
    ("roam_style", "Style: hunt or explore", "hunt = go back to rooms where you found or killed monsters. explore = always the least-visited room."),
    ("roam_avoid", "Never enter rooms whose name contains", "Comma list, e.g. temple, shop, guild. A room is only recognised by name once it has been seen, so it may step in once and then back out."),
    ("roam_rest_room", "Rest in this room (blank = where you stand)", "Exact room title from the map, e.g. Temple, Halls of the Dead. Needs the map to find the way."),
    ("roam_return_hp", "Go and rest when HP is below %", "Resting ends when HP reaches the 'Heal / rest ... resume' level on the Healing page."),
    ("roam_mana_below", "...or when mana is below %", "A cleric usually wants this higher (30-40)."),
    ("roam_mana_resume", "Carry on when mana is back to %", ""),
    ("roam_dwell", "Wait this many seconds in each room", "0 = keep moving. A few seconds lets wandering monsters come to you.")]
WHO_FIELDS = [
    ("who_every", "Refresh the list every (seconds, 0 = only by hand)", "Sends 'who' when the room is quiet. At least 30 seconds apart."),
    ("who_notice", "Login / logout message pattern (regex, blank = default)", "Must have a group named n (the name) and either in or out. Leave blank unless the game words it differently.")]


def _D():
    import apex_dock as D
    return D


def _btn(parent, text, cmd, color=None, **kw):
    D = _D()
    return tk.Button(parent, text=text, command=cmd, bg=color or D.OFF, fg="white", relief="flat", bd=0, font=D.FONTS, padx=8, pady=2, **kw)


def _entry(parent, var, width=16):
    D = _D()
    return tk.Entry(parent, textvariable=var, width=width, bg=D.CELL, fg="white", insertbackground="white", relief="flat")


# ====================================================================== Stats
def build_stats(dock, fr):
    D = _D(); e = dock.eng
    dock._st_rows = []; dock._st_life = []
    box = tk.LabelFrame(fr, text=" This session ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); box.pack(fill="x", padx=6, pady=4); box.columnconfigure(1, weight=1)
    dock._st_box = box
    bar = tk.Frame(fr, bg=D.BG); bar.pack(fill="x", padx=6)
    _btn(bar, "Reset session", lambda: _st_reset(dock), D.RED).pack(side="left", padx=2)
    _btn(bar, "Copy summary", lambda: _st_copy(dock)).pack(side="left", padx=2)
    _btn(bar, "Update (exp)", lambda: dock.eng.send("exp") if dock.app.sock else dock.eng.say("Connect first.")).pack(side="left", padx=2)
    life = tk.LabelFrame(fr, text=" All sessions ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); life.pack(fill="x", padx=6, pady=4); life.columnconfigure(1, weight=1)
    dock._st_lifebox = life
    top = tk.LabelFrame(fr, text=" Best monsters this session (kills, exp) ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); top.pack(fill="x", padx=6, pady=4)
    dock._st_top = tk.Text(top, height=9, width=44, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", state="disabled", wrap="none")
    dock._st_top.pack(fill="x", padx=4, pady=4)
    tk.Label(fr, text="Kills are counted from 'You gain N experience'. Time asleep or disconnected (15+ minutes of silence) is not counted. Totals for all sessions are kept in apex_stats.json.",
             bg=D.BG, fg=D.DIM, font=D.FONTS, wraplength=350, justify="left").pack(fill="x", padx=8, pady=2)
    dock._form(fr, "Stats", STATS_FIELDS)


def _fill_rows(box, holder, rows):
    D = _D()
    if len(holder) != len(rows):
        for a, b in holder: a.destroy(); b.destroy()
        holder[:] = []
        for i, (k, v) in enumerate(rows):
            a = tk.Label(box, text=k, bg=D.SEC, fg=D.DIM, anchor="w", font=D.FONTS); a.grid(row=i, column=0, sticky="w", padx=6)
            b = tk.Label(box, text=v, bg=D.SEC, fg=D.FG, anchor="w", font=D.FONTB); b.grid(row=i, column=1, sticky="w", padx=6)
            holder.append((a, b))
    for (a, b), (k, v) in zip(holder, rows):
        if a.cget("text") != k: a.config(text=k)
        if b.cget("text") != v: b.config(text=v)


def refresh_stats(dock):
    st = dock.eng.stats
    if st is None:
        for w in dock._st_box.winfo_children(): w.destroy()
        tk.Label(dock._st_box, text="The stats module is not loaded.", bg=_D().SEC, fg=_D().RED).pack(padx=6, pady=6); return
    _fill_rows(dock._st_box, dock._st_rows, st.rows()); _fill_rows(dock._st_lifebox, dock._st_life, st.life_rows())
    lines = ["%-26s %5s %10s %8s" % ("monster", "kills", "exp", "avg")] + ["%-26s %5d %10s %8s" % (n[:26], k, "{:,}".format(x), "{:,}".format(a)) for n, k, x, a in st.top(8)]
    txt = "\n".join(lines) if st.kills else "No kills yet this session."
    t = dock._st_top
    if getattr(dock, "_st_top_last", None) != txt:
        dock._st_top_last = txt; t.config(state="normal"); t.delete("1.0", "end"); t.insert("end", txt); t.config(state="disabled")


def _st_reset(dock):
    if messagebox.askyesno("Reset session", "Start a new session? The current one is added to the all-sessions totals.", parent=dock):
        dock.eng.stats.reset(); dock.eng.stats.save(); dock.eng.say("Stats: new session.")


def _st_copy(dock):
    txt = dock.eng.stats.summary()
    try: dock.clipboard_clear(); dock.clipboard_append(txt)
    except Exception: pass
    dock.eng.say("Copied: " + txt)


# ====================================================================== Roam
def build_roam(dock, fr):
    D = _D(); e = dock.eng
    box = tk.LabelFrame(fr, text=" Hunt and roam ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); box.pack(fill="x", padx=6, pady=4)
    dock._ro_badge = tk.Label(box, text="OFF", bg=D.GREY, fg="white", font=("Segoe UI", 11, "bold"), pady=4); dock._ro_badge.pack(fill="x", padx=6, pady=(6, 2))
    dock._ro_info = tk.Label(box, text="", bg=D.SEC, fg=D.FG, anchor="w", justify="left", font=D.FONTS, wraplength=340); dock._ro_info.pack(fill="x", padx=8)
    row = tk.Frame(box, bg=D.SEC); row.pack(fill="x", padx=6, pady=6)
    _btn(row, "▶ Roam here", lambda: _ro_start(dock), D.GREEN).pack(side="left", padx=2)
    _btn(row, "■ Stop", lambda: e.roam.stop("Roam OFF.") if e.roam else None).pack(side="left", padx=2)
    _btn(row, "Anchor here", lambda: e.roam.set_anchor_here() if e.roam else None).pack(side="left", padx=2)
    tk.Label(box, text="Walks around by itself within the radius below, fighting what it meets (turn ATTACK, HEAL and LOOT on). It pauses for fights, resting, your own typing and scripts, and stops on panic or ALL OFF.",
             bg=D.SEC, fg=D.DIM, font=D.FONTS, wraplength=340, justify="left").pack(fill="x", padx=8, pady=(0, 6))
    lb = tk.LabelFrame(fr, text=" What the map is learning ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); lb.pack(fill="x", padx=6, pady=4)
    dock._ro_learn = tk.Label(lb, text="", bg=D.SEC, fg=D.FG, anchor="w", justify="left", font=D.FONTS, wraplength=340); dock._ro_learn.pack(fill="x", padx=8, pady=(6, 2))
    tk.Label(lb, text="Every room you walk through is remembered, whether you walk it yourself, follow a party leader, run a script or roam: which exit leads where (apex_learned.json) and what was there (apex_intel.json).",
             bg=D.SEC, fg=D.DIM, font=D.FONTS, wraplength=340, justify="left").pack(fill="x", padx=8)
    _btn(lb, "Check the selected script", lambda: _ro_check(dock), D.BLUE).pack(anchor="w", padx=8, pady=4)
    dock._ro_check = tk.Text(lb, height=12, width=44, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", wrap="word", state="disabled"); dock._ro_check.pack(fill="x", padx=6, pady=(0, 6))
    dock._form(fr, "Roam settings", ROAM_FIELDS)


def _ro_check(dock):
    e = dock.eng; t = dock._ro_check
    try: txt = "\n".join(e.intel.check(e.selected)) if (e.intel is not None and e.selected is not None) else "Pick a script on the Script page first."
    except Exception as ex: txt = "Could not check: %s" % ex
    t.config(state="normal"); t.delete("1.0", "end"); t.insert("end", txt); t.config(state="disabled")


def _ro_learn_text(e):
    parts = []
    lm = e.lm
    if lm is not None: parts.append("Learned map: %d rooms, %d links%s" % (len(lm.titles), sum(len(v) for v in lm.edges.values()), (", %d unreliable" % len(lm.bad)) if lm.bad else ""))
    if e.intel is not None:
        c = e.intel.counts(); parts.append("Room notes: %d rooms, %d visits, %d kills, %d with refused exits" % (c["rooms"], c["visits"], c["kills"], c["blocked"]))
        h = e.intel.hot(3)
        if h: parts.append("Best rooms: " + "; ".join("%s (%d exp/kill)" % (n, a) for n, k, x, a in h))
        if c["jobs"]: parts.append("Found: " + ", ".join("%s %d" % kv for kv in sorted(c["jobs"].items())))
    return "\n".join(parts) or "Nothing learned yet."


def _ro_start(dock):
    e = dock.eng
    if e.roam is None: e.say("The roam module is not loaded."); return
    if not dock.app.sock: e.say("Connect first."); return
    if e.auto_move and e.queue: e.say("A script is walking: stop it first (or let it finish), then start roaming."); return
    e.roam.start()


def refresh_roam(dock):
    D = _D(); r = dock.eng.roam
    try:
        txt = _ro_learn_text(dock.eng)
        if dock._ro_learn.cget("text") != txt: dock._ro_learn.config(text=txt)
    except Exception: pass
    if r is None: dock._ro_info.config(text="The roam module is not loaded."); return
    dock._ro_badge.config(text=("ROAMING" if r.on else "OFF"), bg=D.GREEN if r.on else D.GREY)
    if not r.anchor: dock._ro_info.config(text="Stand in the room you want to hunt around and press Roam here."); return
    i = r.info()
    best = ", ".join("%s (%d)" % (n, k) for n, k in i["best"]) or "none yet"
    dock._ro_info.config(text="State: %s\nAnchor: %s (radius %d, farthest so far %d)\nRooms known: %d   Steps taken: %d\nBest rooms: %s" % (i["status"], i["anchor"], i["radius"], i["far"], i["rooms"], i["moves"], best))


# ====================================================================== Who
def build_who(dock, fr):
    D = _D(); e = dock.eng
    top = tk.Frame(fr, bg=D.BG); top.pack(fill="x", padx=6, pady=(6, 2))
    dock._wh_sum = tk.Label(top, text="", bg=D.BG, fg=D.FG, font=D.FONTB, anchor="w"); dock._wh_sum.pack(side="left")
    bar = tk.Frame(fr, bg=D.BG); bar.pack(fill="x", padx=6)
    _btn(bar, "Refresh (who)", lambda: _wh_refresh(dock), D.BLUE).pack(side="left", padx=2)
    _btn(bar, "Copy list", lambda: _wh_copy(dock)).pack(side="left", padx=2)
    dock._wh_only = tk.BooleanVar(value=False)
    tk.Checkbutton(bar, text="friends only", variable=dock._wh_only, bg=D.BG, fg=D.FG, selectcolor=D.CELL, activebackground=D.BG, activeforeground=D.FG, font=D.FONTS).pack(side="left", padx=6)
    lb = tk.Frame(fr, bg=D.BG); lb.pack(fill="both", expand=True, padx=6, pady=4)
    dock._wh_lb = tk.Listbox(lb, height=14, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
    sb = tk.Scrollbar(lb, command=dock._wh_lb.yview); dock._wh_lb.config(yscrollcommand=sb.set); sb.pack(side="right", fill="y"); dock._wh_lb.pack(side="left", fill="both", expand=True)
    dock._wh_note = tk.Label(fr, text="", bg=D.BG, fg=D.DIM, font=D.FONTS, anchor="w", justify="left", wraplength=350); dock._wh_note.pack(fill="x", padx=8)
    dock._wh_raw_on = tk.BooleanVar(value=False)
    tk.Checkbutton(fr, text="show the game's raw text", variable=dock._wh_raw_on, bg=D.BG, fg=D.FG, selectcolor=D.CELL, activebackground=D.BG, activeforeground=D.FG, font=D.FONTS,
                   command=lambda: dock._wh_last.__setitem__(0, None)).pack(anchor="w", padx=8)
    dock._wh_last = [None]
    tk.Label(fr, text="★ = a friend or party member   • = you.  The list is read from whatever the game prints for 'who' (type it yourself and it is picked up too).", bg=D.BG, fg=D.DIM, font=D.FONTS, wraplength=350, justify="left").pack(fill="x", padx=8, pady=2)
    dock._form(fr, "Who", WHO_FIELDS)


def _wh_refresh(dock):
    e = dock.eng
    if e.who is None: e.say("The who module is not loaded."); return
    if not dock.app.sock: e.say("Connect first."); return
    e.who.request()


def _wh_copy(dock):
    w = dock.eng.who
    if w is None: return
    txt = "\n".join(w.rows(dock._wh_only.get())) or "\n".join(w.raw)
    try: dock.clipboard_clear(); dock.clipboard_append(txt)
    except Exception: pass
    dock.eng.say("Copied the who list (%d line(s))." % len(txt.splitlines()))


def refresh_who(dock):
    w = dock.eng.who
    if w is None: dock._wh_sum.config(text="The who module is not loaded."); return
    key = (w.version, dock._wh_only.get(), dock._wh_raw_on.get(), tuple(sorted(w.friend_set())))
    dock._wh_sum.config(text=w.summary())
    if dock._wh_last[0] != key:
        dock._wh_last[0] = key; lb = dock._wh_lb; lb.delete(0, "end")
        rows = list(w.raw) if (dock._wh_raw_on.get() or (not w.entries and w.raw)) else w.rows(dock._wh_only.get())
        for r in rows: lb.insert("end", r)
        for i, r in enumerate(rows):
            if r.startswith("★"): lb.itemconfig(i, fg=_D().GREEN)
        recent = list(w.notices)[-3:]
        dock._wh_note.config(text="Recent: " + "; ".join("%s %s" % (n, "entered" if c else "left") for _t, n, c in recent) if recent else "")


# ====================================================================== Triggers
TRIGGER_SPECS = [("name", "Name", "entry", None), ("kind", "Match type", "combo", ("contains", "starts with", "exact", "regex")), ("match", "When the game says", "entry", None),
                 ("send", "Then send", "entry", None), ("cooldown", "Not again for (secs)", "entry", None), ("beep", "Beep", "check", None), ("on", "Enabled", "check", None)]
ALIAS_SPECS = [("name", "Name", "entry", None), ("word", "When I type", "entry", None), ("send", "Send", "entry", None), ("on", "Enabled", "check", None)]
TIMER_SPECS = [("name", "Name", "entry", None), ("every", "Every (secs, 5+)", "entry", None), ("send", "Send", "entry", None), ("only_quiet", "Only when not fighting", "check", None), ("on", "Enabled", "check", None)]


class RuleTab:
    def __init__(s, dock, parent, kind, specs, blank, line_fn):
        D = _D(); s.dock, s.kind, s.specs, s.blank, s.line_fn = dock, kind, specs, blank, line_fn; s.sel = None
        s.lb = tk.Listbox(parent, height=6, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
        s.lb.pack(fill="x", padx=4, pady=4); s.lb.bind("<<ListboxSelect>>", lambda _e: s.pick())
        form = tk.Frame(parent, bg=D.SEC); form.pack(fill="x", padx=4); form.columnconfigure(1, weight=1)
        s.vars = {}
        for i, (key, label, typ, ch) in enumerate(specs):
            tk.Label(form, text=label, bg=D.SEC, fg=D.FG, anchor="w", font=D.FONTS).grid(row=i, column=0, sticky="w", padx=4, pady=1)
            if typ == "check": v = tk.BooleanVar(value=False); w = tk.Checkbutton(form, variable=v, bg=D.SEC, selectcolor=D.CELL, activebackground=D.SEC)
            elif typ == "combo":
                from tkinter import ttk
                v = tk.StringVar(value=ch[0]); w = ttk.Combobox(form, textvariable=v, values=ch, state="readonly", width=14)
            else: v = tk.StringVar(); w = _entry(form, v, 28)
            w.grid(row=i, column=1, sticky="ew" if typ == "entry" else "w", padx=4, pady=1); s.vars[key] = v
        row = tk.Frame(parent, bg=D.BG); row.pack(fill="x", padx=4, pady=4)
        _btn(row, "New", s.new, D.BLUE).pack(side="left", padx=2); _btn(row, "Save", s.save, D.GREEN).pack(side="left", padx=2)
        _btn(row, "Duplicate", s.dup).pack(side="left", padx=2); _btn(row, "Delete", s.delete, D.RED).pack(side="left", padx=2)
        s.msg = tk.Label(parent, text="", bg=D.BG, fg=D.AMBER, font=D.FONTS, anchor="w", justify="left", wraplength=340); s.msg.pack(fill="x", padx=6)
        s.refill()

    def rules(s): return s.dock.eng.triggers.data[s.kind]
    def refill(s, select=None):
        tr = s.dock.eng.triggers; s.lb.delete(0, "end")
        for r in s.rules(): s.lb.insert("end", s.line_fn(r, tr))
        if select is not None and 0 <= select < len(s.rules()): s.lb.selection_set(select); s.sel = select; s.load(s.rules()[select])
    def pick(s):
        c = s.lb.curselection()
        if c: s.sel = c[0]; s.load(s.rules()[s.sel]); s.msg.config(text="")
    def load(s, r):
        for key, v in s.vars.items():
            val = r.get(key, "")
            try: v.set(bool(val) if isinstance(v, tk.BooleanVar) else str(val))
            except Exception: pass
    def read(s):
        r = {}
        for key, label, typ, ch in s.specs:
            v = s.vars[key].get()
            if typ == "check": r[key] = bool(v)
            elif key in ("cooldown", "every"):
                try: r[key] = float(str(v).strip() or 0)
                except ValueError: raise ValueError("'%s' must be a number" % label)
            else: r[key] = str(v).strip()
        return r
    def new(s):
        s.rules().append(dict(s.blank)); s.dock.eng.triggers.clean(); s.refill(len(s.rules()) - 1); s.msg.config(text="New rule: fill it in and press Save.")
    def dup(s):
        if s.sel is None: return
        r = dict(s.rules()[s.sel]); r["name"] = r.get("name", "") + " copy"; s.rules().append(r); s.dock.eng.triggers.clean(); s.dock.eng.triggers.save(); s.refill(len(s.rules()) - 1)
    def delete(s):
        if s.sel is None: return
        del s.rules()[s.sel]; s.sel = None; tr = s.dock.eng.triggers; tr.clean(); tr.save(); s.refill(); s.msg.config(text="Deleted.")
    def save(s):
        tr = s.dock.eng.triggers
        if s.sel is None: s.msg.config(text="Pick a rule in the list, or press New."); return
        try: r = s.read()
        except ValueError as ex: s.msg.config(text=str(ex)); return
        if s.kind == "aliases":
            r["word"] = r["word"].lower().replace(" ", "")
            if not r["word"]: s.msg.config(text="An alias needs the word you will type."); return
        elif s.kind == "triggers" and not r["match"]: s.msg.config(text="A trigger needs text to match."); return
        s.rules()[s.sel] = r; tr.clean(); tr.save()
        err = tr.errors.get(r.get("name"))
        s.refill(s.sel); s.msg.config(text=("Saved, but: %s (it will not fire)." % err) if err else "Saved.")


def _trig_line(r, tr):
    return "%s %-18s %s" % ("✔" if r["on"] else "·", r["name"][:18], ("%s: %s" % (r["kind"][:5], r["match"])) if "match" in r else "")[:60] + "  → " + r["send"][:24]
def _alias_line(r, tr): return "%s %-10s %-10s → %s" % ("✔" if r["on"] else "·", r["name"][:10], r["word"][:10], r["send"][:30])
def _timer_line(r, tr): return "%s %-14s every %-5g → %s" % ("✔" if r["on"] else "·", r["name"][:14], r["every"], r["send"][:26])


def build_triggers(dock, fr):
    from tkinter import ttk
    D = _D(); e = dock.eng
    if e.triggers is None:
        tk.Label(fr, text="The triggers module is not loaded.", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    tk.Label(fr, text="Your own rules. Commands are separated by ;   Words: %0 whole line, %1.. regex groups (alias: typed words), %* rest, %me %hp %mp %last.   "
             "# commands: #say #alert #beep #wait N #stop #on/#off attack|heal|buff|loot|search|move.", bg=D.BG, fg=D.DIM, font=D.FONTS, wraplength=350, justify="left").pack(fill="x", padx=8, pady=(6, 2))
    nb = ttk.Notebook(fr); nb.pack(fill="x", padx=4, pady=2)
    tabs = {}
    for kind, label, specs, blank, fn in (
            ("triggers", "Triggers", TRIGGER_SPECS, {"name": "new trigger", "on": True, "kind": "contains", "match": "", "send": "", "cooldown": 1.0, "beep": False}, _trig_line),
            ("aliases", "Aliases", ALIAS_SPECS, {"name": "new alias", "on": True, "word": "", "send": ""}, _alias_line),
            ("timers", "Timers", TIMER_SPECS, {"name": "new timer", "on": True, "every": 60.0, "send": "", "only_quiet": True}, _timer_line)):
        f = tk.Frame(nb, bg=D.BG); nb.add(f, text=label); tabs[kind] = RuleTab(dock, f, kind, specs, blank, fn)
    dock._tr_tabs = tabs
    tb = tk.LabelFrame(fr, text=" Try it (nothing is sent) ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); tb.pack(fill="x", padx=6, pady=4)
    dock._tr_test = tk.StringVar(); en = _entry(tb, dock._tr_test, 34); en.pack(fill="x", padx=6, pady=(6, 2))
    en.bind("<Return>", lambda _e: _tr_try(dock))
    _btn(tb, "Test a game line / typed command", lambda: _tr_try(dock), D.BLUE).pack(anchor="w", padx=6, pady=2)
    dock._tr_out = tk.Label(tb, text="", bg=D.SEC, fg=D.FG, font=D.FONTS, anchor="w", justify="left", wraplength=330); dock._tr_out.pack(fill="x", padx=6, pady=(0, 6))
    fired = tk.LabelFrame(fr, text=" Last fired ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); fired.pack(fill="x", padx=6, pady=4)
    dock._tr_fired = tk.Label(fired, text="nothing yet", bg=D.SEC, fg=D.DIM, font=D.FONTS, anchor="w", justify="left", wraplength=330); dock._tr_fired.pack(fill="x", padx=6, pady=4)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=6, pady=4)
    _btn(row, "Export rules...", lambda: _tr_export(dock)).pack(side="left", padx=2); _btn(row, "Import rules...", lambda: _tr_import(dock)).pack(side="left", padx=2)
    dock._tr_sig = None


def _tr_try(dock):
    tr = dock.eng.triggers; line = dock._tr_test.get()
    if not line.strip(): dock._tr_out.config(text="Type a line the game might print, or a command you might type."); return
    out = []
    for name, cmds in tr.test(line): out.append("trigger '%s' would send: %s" % (name, " ; ".join(cmds) or "(nothing)"))
    a = tr.test_alias(line)
    if a: out.append("alias '%s' would send: %s" % (a[0], " ; ".join(a[1])))
    dock._tr_out.config(text="\n".join(out) if out else "No rule matches that.")


def _tr_export(dock):
    p = filedialog.asksaveasfilename(parent=dock, defaultextension=".json", initialfile="apex_rules.json", filetypes=[("Rules", "*.json")])
    if not p: return
    try:
        with open(p, "w", encoding="utf-8") as fh: fh.write(dock.eng.triggers.export_text())
        dock.eng.say("Exported your rules to %s." % p)
    except Exception as ex: messagebox.showerror("Export", str(ex), parent=dock)


def _tr_import(dock):
    p = filedialog.askopenfilename(parent=dock, filetypes=[("Rules", "*.json"), ("All files", "*.*")])
    if not p: return
    try:
        with open(p, encoding="utf-8") as fh: a, sk = dock.eng.triggers.import_text(fh.read())
        for t in dock._tr_tabs.values(): t.refill()
        dock.eng.say("Imported %d rule(s) (%d already there)." % (a, sk))
    except Exception as ex: messagebox.showerror("Import", "Could not read that file: %s" % ex, parent=dock)


def refresh_triggers(dock):
    tr = dock.eng.triggers
    if tr is None: return
    f = list(tr.fired)[-5:]
    txt = "\n".join("%s  %s  →  %s" % (time.strftime("%H:%M:%S", time.localtime(t)), n, w[:40]) for t, n, w in f) if f else "nothing yet"
    if txt != dock._tr_sig: dock._tr_sig = txt; dock._tr_fired.config(text=txt, fg=_D().FG if f else _D().DIM)
    for kind, tab in dock._tr_tabs.items():                                            # a rule switched off by the loop guard shows up here
        want = [tab.line_fn(r, tr) for r in tab.rules()]
        if list(tab.lb.get(0, "end")) != want:
            sel = tab.sel; tab.refill(sel)


# ====================================================================== Players
PLAYER_FIELDS = [
    ("players_track", "Track players", "Keeps a directory of every character seen, per server (who list, rooms, descriptions, gear)."),
    ("players_look_auto", "Look at players who share my room", "Sends 'look <name>' when the room is quiet, to record the description and gear."),
    ("players_look_hours", "Look again after (hours)", "How long before the same player is looked at again."),
    ("players_remote", "Answer @status / @monitor / @remote", "Friends and trusted only. Anyone without a rank is ignored."),
    ("players_kos_attack", "Attack 'attack on sight' players", "Off = only warn. The game may have PVP switched off.")]


def build_players(dock, fr):
    D = _D()
    top = tk.Frame(fr, bg=D.BG); top.pack(fill="x", padx=6, pady=(6, 2))
    dock._pl_sum = tk.Label(top, text="", bg=D.BG, fg=D.FG, font=D.FONTB, anchor="w"); dock._pl_sum.pack(side="left")
    bar = tk.Frame(fr, bg=D.BG); bar.pack(fill="x", padx=6)
    dock._pl_q = tk.StringVar(); _entry(bar, dock._pl_q, 14).pack(side="left", padx=2)
    dock._pl_on = tk.BooleanVar(value=False)
    tk.Checkbutton(bar, text="online", variable=dock._pl_on, bg=D.BG, fg=D.FG, selectcolor=D.CELL, activebackground=D.BG, activeforeground=D.FG, font=D.FONTS).pack(side="left")
    _btn(bar, "Who", lambda: dock.eng.who and dock.eng.who.request(), D.BLUE).pack(side="left", padx=2)
    _btn(bar, "Look", lambda: _pl_look(dock)).pack(side="left", padx=2)
    _btn(bar, "Clean junk", lambda: _pl_clean(dock)).pack(side="left", padx=2)
    lb = tk.Frame(fr, bg=D.BG); lb.pack(fill="both", expand=True, padx=6, pady=4)
    dock._pl_lb = tk.Listbox(lb, height=10, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
    sb = tk.Scrollbar(lb, command=dock._pl_lb.yview); dock._pl_lb.config(yscrollcommand=sb.set); sb.pack(side="right", fill="y"); dock._pl_lb.pack(side="left", fill="both", expand=True)
    dock._pl_keys = []; dock._pl_ver = None
    rb = tk.Frame(fr, bg=D.BG); rb.pack(fill="x", padx=6)
    for label, rank, col in (("Neutral", "neutral", None), ("Friend", "friend", D.GREEN), ("Trusted", "trusted", D.BLUE), ("Attack on sight", "attack on sight", "#a33")):
        _btn(rb, label, lambda r=rank: _pl_rank(dock, r), col).pack(side="left", padx=2)
    ib = tk.Frame(fr, bg=D.BG); ib.pack(fill="x", padx=6, pady=2)
    _btn(ib, "Invite on sight on/off", lambda: _pl_inv(dock)).pack(side="left", padx=2)
    dock._pl_note = tk.StringVar(); _entry(ib, dock._pl_note, 18).pack(side="left", padx=2)
    _btn(ib, "Save note", lambda: _pl_savenote(dock)).pack(side="left", padx=2)
    dock._pl_txt = tk.Text(fr, height=12, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", wrap="word"); dock._pl_txt.pack(fill="both", expand=True, padx=6, pady=4)
    dock._pl_txt.bind("<Key>", lambda ev: "break" if ev.keysym not in ("Left", "Right", "Up", "Down", "Prior", "Next") and not (ev.state & 4) else None)
    dock._pl_lb.bind("<<ListboxSelect>>", lambda ev: _pl_show(dock))
    tk.Label(fr, text="Friends / trusted can telepath me @status or @monitor. Trusted can also use @remote <order>. The GUESS is a guess from the description.", bg=D.BG, fg=D.DIM, font=D.FONTS, wraplength=350, justify="left").pack(fill="x", padx=8)
    dock._form(fr, "Players", PLAYER_FIELDS)


def _pl_clean(dock):
    P = dock.eng.pdir
    if P is None: return
    n = P.purge_junk(); dock._pl_ver = None; dock.eng.say("Players: removed %d entr%s that were never real players (no sighting, no title, no rank)." % (n, "y" if n == 1 else "ies"))


def _pl_sel(dock):
    i = dock._pl_lb.curselection()
    return dock._pl_keys[i[0]] if i and i[0] < len(dock._pl_keys) else None


def _pl_rank(dock, rank):
    k = _pl_sel(dock); P = dock.eng.pdir
    if not k: dock.eng.say("Players: click a name in the list first, then press %s." % rank); return
    if P and P.set_rank(k, rank): dock._pl_ver = None; dock.eng.say("%s is now: %s." % (P.recs[k]["full"], rank))


def _pl_inv(dock):
    k = _pl_sel(dock); P = dock.eng.pdir
    if not k: dock.eng.say("Players: click a name in the list first."); return
    if P: P.recs[k]["invite"] = not P.recs[k].get("invite"); P.dirty = True; dock._pl_ver = None; dock.eng.say("%s: invite on sight %s." % (P.recs[k]["full"], "ON" if P.recs[k]["invite"] else "off"))


def _pl_savenote(dock):
    k = _pl_sel(dock); P = dock.eng.pdir
    if k and P: P.recs[k]["note"] = dock._pl_note.get(); P.dirty = True; _pl_show(dock)


def _pl_look(dock):
    k = _pl_sel(dock); P = dock.eng.pdir
    if k and P and dock.app.sock: P.request_look(k)
    elif not dock.app.sock: dock.eng.say("Connect first.")


def _pl_show(dock):
    k = _pl_sel(dock); P = dock.eng.pdir
    if not (k and P): return
    dock._pl_note.set(P.recs[k].get("note", ""))
    dock._pl_txt.delete("1.0", "end"); dock._pl_txt.insert("1.0", P.details(k))


def refresh_players(dock):
    P = dock.eng.pdir
    if P is None: dock._pl_sum.config(text="The players module is not loaded."); return
    rows = P.rows(dock._pl_q.get(), None, dock._pl_on.get())
    key = (tuple((k, r["rank"], r.get("online"), r.get("invite")) for k, r in rows), P.key)
    n = len(P.recs); on = sum(1 for r in P.recs.values() if r.get("online"))
    dock._pl_sum.config(text="%d known, %d online  (%s)" % (n, on, P.key or "no server"))
    if key == dock._pl_ver: return
    dock._pl_ver = key; sel = _pl_sel(dock)
    dock._pl_lb.delete(0, "end"); dock._pl_keys = [k for k, _r in rows]
    for k, r in rows:
        mark = {"friend": "★", "trusted": "✪", "attack on sight": "⚔"}.get(r["rank"], " ")
        dock._pl_lb.insert("end", "%s %s %-12s %-10s %s%s" % (mark, "●" if r.get("online") else "○", r["full"][:12], (r.get("cls") or "")[:10], ("L%d" % r["level"]) if r.get("level") else "", " +inv" if r.get("invite") else ""))
    if sel in dock._pl_keys: dock._pl_lb.selection_set(dock._pl_keys.index(sel))


# ====================================================================== Sounds
def build_sounds(dock, fr):
    import apex_sound as SND
    D = _D(); e = dock.eng
    if e.sounds is None:
        tk.Label(fr, text="The sound module is not loaded.", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    S = e.sounds; dock._sn_vars = {}
    top = tk.LabelFrame(fr, text=" Sounds ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); top.pack(fill="x", padx=6, pady=4)
    dock._sn_on = tk.BooleanVar(value=S.on)
    tk.Checkbutton(top, text="Sounds on (master switch)", variable=dock._sn_on, bg=D.SEC, fg=D.FG, selectcolor=D.CELL, activebackground=D.SEC, activeforeground=D.FG, font=D.FONTS,
                   command=lambda: (setattr(S, "on", dock._sn_on.get()), S.save())).pack(anchor="w", padx=6, pady=2)
    row = tk.Frame(top, bg=D.SEC); row.pack(fill="x", padx=6)
    tk.Label(row, text="Volume (built-in sounds)", bg=D.SEC, fg=D.FG, font=D.FONTS).pack(side="left")
    dock._sn_vol = tk.Scale(row, from_=0, to=100, orient="horizontal", length=140, bg=D.SEC, fg=D.FG, highlightthickness=0, troughcolor=D.CELL, showvalue=True,
                            command=lambda v: (setattr(S, "volume", int(v) / 100.0), S.save()))
    dock._sn_vol.set(int(S.volume * 100)); dock._sn_vol.pack(side="left", padx=6)
    row = tk.Frame(top, bg=D.SEC); row.pack(fill="x", padx=6, pady=2)
    tk.Label(row, text="Low HP warning below %", bg=D.SEC, fg=D.FG, font=D.FONTS).pack(side="left")
    dock._sn_low = tk.StringVar(value=str(S.low_hp)); en = _entry(row, dock._sn_low, 5); en.pack(side="left", padx=6)
    def _low(*_a):
        try: S.low_hp = max(1, min(95, int(dock._sn_low.get()))); S.save()
        except ValueError: pass
    dock._sn_low.trace_add("write", _low)
    ev = tk.LabelFrame(fr, text=" Events ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); ev.pack(fill="x", padx=6, pady=4)
    names = ", ".join(sorted(SND.TONES))
    tk.Label(ev, text="Sound = a built-in name (%s) or the path of a .wav file." % names, bg=D.SEC, fg=D.DIM, font=D.FONTS, wraplength=330, justify="left").pack(anchor="w", padx=6)
    for k in SND.EVENTS:
        r = tk.Frame(ev, bg=D.SEC); r.pack(fill="x", padx=6, pady=1)
        on = tk.BooleanVar(value=S.events[k]["on"]); snd = tk.StringVar(value=S.events[k]["sound"])
        def _chg(k=k, on=on, snd=snd): S.events[k] = {"on": on.get(), "sound": snd.get()}; S.save()
        tk.Checkbutton(r, text=k, width=10, anchor="w", variable=on, command=_chg, bg=D.SEC, fg=D.FG, selectcolor=D.CELL, activebackground=D.SEC, activeforeground=D.FG, font=D.FONTS).pack(side="left")
        en = _entry(r, snd, 18); en.pack(side="left", padx=2); snd.trace_add("write", lambda *_a, f=_chg: f())
        _btn(r, "Test", lambda snd=snd: S.test(snd.get())).pack(side="left", padx=2)
        dock._sn_vars[k] = (on, snd)
    ru = tk.LabelFrame(fr, text=" Sound triggers (game line -> sound) ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); ru.pack(fill="x", padx=6, pady=4)
    dock._sn_lb = tk.Listbox(ru, height=6, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
    dock._sn_lb.pack(fill="x", padx=6, pady=4); dock._sn_lb.bind("<<ListboxSelect>>", lambda _e: _sn_pick(dock))
    f = {}
    for key, label, w in (("name", "Name", 18), ("match", "Text to match", 28), ("sound", "Sound", 18), ("cooldown", "Cooldown (s)", 6)):
        r = tk.Frame(ru, bg=D.SEC); r.pack(fill="x", padx=6, pady=1); tk.Label(r, text=label, width=12, anchor="w", bg=D.SEC, fg=D.FG, font=D.FONTS).pack(side="left")
        f[key] = tk.StringVar(); _entry(r, f[key], w).pack(side="left")
    r = tk.Frame(ru, bg=D.SEC); r.pack(fill="x", padx=6, pady=1); tk.Label(r, text="Match kind", width=12, anchor="w", bg=D.SEC, fg=D.FG, font=D.FONTS).pack(side="left")
    f["kind"] = tk.StringVar(value="contains")
    from tkinter import ttk
    ttk.Combobox(r, textvariable=f["kind"], values=SND.KINDS, width=14, state="readonly").pack(side="left")
    f["on"] = tk.BooleanVar(value=True)
    tk.Checkbutton(r, text="on", variable=f["on"], bg=D.SEC, fg=D.FG, selectcolor=D.CELL, activebackground=D.SEC, activeforeground=D.FG, font=D.FONTS).pack(side="left", padx=8)
    dock._sn_f = f; dock._sn_ver = None
    b = tk.Frame(ru, bg=D.SEC); b.pack(fill="x", padx=6, pady=4)
    for txt, fn in (("New", lambda: _sn_new(dock)), ("Save", lambda: _sn_save(dock)), ("Delete", lambda: _sn_del(dock)), ("Test sound", lambda: S.test(f["sound"].get())), ("Browse .wav", lambda: _sn_browse(dock))):
        _btn(b, txt, fn).pack(side="left", padx=2)
    tk.Label(ru, text="Also usable in any trigger, alias or timer: the command  #sound <name or file>.", bg=D.SEC, fg=D.DIM, font=D.FONTS, wraplength=330, justify="left").pack(anchor="w", padx=6, pady=(0, 4))
    hist = tk.LabelFrame(fr, text=" Last played ", bg=D.SEC, fg=D.FG, font=D.FONTB, bd=1, relief="groove"); hist.pack(fill="x", padx=6, pady=4)
    dock._sn_hist = tk.Label(hist, text="nothing yet", bg=D.SEC, fg=D.DIM, font=D.FONTS, anchor="w", justify="left", wraplength=330); dock._sn_hist.pack(fill="x", padx=6, pady=4)
    _sn_fill(dock)


def _sn_fill(dock):
    S = dock.eng.sounds; sel = dock._sn_lb.curselection()
    dock._sn_lb.delete(0, "end")
    for r in S.rules: dock._sn_lb.insert("end", "%s %-16s %s -> %s" % ("✔" if r["on"] else "·", r["name"][:16], r["match"][:22], r["sound"][:16]))
    if sel and sel[0] < len(S.rules): dock._sn_lb.selection_set(sel[0])


def _sn_pick(dock):
    S = dock.eng.sounds; i = dock._sn_lb.curselection()
    if not i or i[0] >= len(S.rules): return
    r = S.rules[i[0]]
    for k, v in dock._sn_f.items(): v.set(r[k])


def _sn_new(dock):
    S = dock.eng.sounds; S.rules.append(S.clean({"name": "new sound rule", "match": "", "sound": "chime"})); S.save(); _sn_fill(dock)
    dock._sn_lb.selection_clear(0, "end"); dock._sn_lb.selection_set("end"); _sn_pick(dock)


def _sn_save(dock):
    S = dock.eng.sounds; i = dock._sn_lb.curselection()
    if not i: _sn_new(dock); i = dock._sn_lb.curselection()
    try: cd = float(dock._sn_f["cooldown"].get() or 0)
    except ValueError: cd = 2.0
    S.rules[i[0]] = S.clean({k: (cd if k == "cooldown" else v.get()) for k, v in dock._sn_f.items()}); S.save(); _sn_fill(dock)


def _sn_del(dock):
    S = dock.eng.sounds; i = dock._sn_lb.curselection()
    if i and i[0] < len(S.rules): del S.rules[i[0]]; S.save(); _sn_fill(dock)


def _sn_browse(dock):
    from tkinter import filedialog
    p = filedialog.askopenfilename(parent=dock, title="Pick a .wav file", filetypes=[("WAV sound", "*.wav"), ("All files", "*.*")])
    if p: dock._sn_f["sound"].set(p)


def refresh_sounds(dock):
    S = dock.eng.sounds
    if S is None or not hasattr(dock, "_sn_hist"): return
    if dock._sn_ver != S.version:
        dock._sn_ver = S.version
        dock._sn_hist.config(text="\n".join("%s  %s  %s" % (time.strftime("%H:%M:%S", time.localtime(a)), b, os.path.basename(c)) for a, b, c in reversed(S.history[-5:])) or "nothing yet")


def refresh(dock):
    p = dock.page
    try:
        if p == "stats": refresh_stats(dock)
        elif p == "roam": refresh_roam(dock)
        elif p == "who": refresh_who(dock)
        elif p == "players": refresh_players(dock)
        elif p == "sounds": refresh_sounds(dock)
        elif p == "code": refresh_code(dock)
        elif p == "edit": refresh_edit(dock)
        elif p == "needs": refresh_needs(dock)
        elif p == "where": refresh_where(dock)
        elif p == "triggers": refresh_triggers(dock)
    except Exception as ex: dock.eng.say("panel (%s): %s" % (p, ex))


# the Code and Edit pages live in apex_edit_ui; re-exported here so the panel builds every page from one place
from apex_where_ui import build_where, refresh_where
from apex_edit_ui import build_code, build_edit, refresh_code, refresh_edit, build_needs, refresh_needs
