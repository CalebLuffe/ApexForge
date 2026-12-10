"""apex_chars: one profile per character, like MegaMUD.

A character is a folder   characters/<Name>/   that holds everything that is HIS: settings, stats, triggers, variables, scripts, sounds, players, quests.
Shared by every character (and every tab): the server list with the logins, and the learned maps (what one character walks, they all know).
The list of characters is apex_characters.json next to ApexForge.py:  [{name, server, slot, folder, cls, race, level, built, last}]

Menu bar > Characters:
    New character...        name + BBS user-id + password + server -> a login slot, an empty profile folder, a tab, and the login runs
    Build profile           reads  st, spells, i, exp  from the game and fills in what the character can do (heal / buff spells, skills, class), then saves it
    Run profile             switches the profile's automation on and walks to the script's start and runs it (the script it last ran)
    Save this tab as a character...   copies a tab's current settings (e.g. tab 1) into a new character folder
    <each character>        Open (log in) / Open and run / Rebuild / Show folder / Remove from list
Pure logic is at the top (no tkinter), the menu and dialogs below."""
import json, os, re, shutil, time

FILE = "apex_characters.json"
SEED = ("apex_settings.json", "apex_triggers.json", "apex_vars.json", "apex_scripts.json", "apex_sounds.json", "apex_rules.json", "apex_requirements.json")   # what 'copy settings from' brings over
RUN_FLAGS = ("attack", "heal", "buff", "loot", "move")


def slug(s): return re.sub(r"[^A-Za-z0-9_-]+", "_", (s or "").strip()).strip("_")[:30] or "character"


class CharBook:
    def __init__(s, shared):
        s.shared = shared; s.path = os.path.join(shared, FILE); s.dir = os.path.join(shared, "characters"); s.chars = []; s.load()

    def load(s):
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            s.chars = [x for x in d.get("characters", []) if isinstance(x, dict) and x.get("name")]
        except (OSError, ValueError): s.chars = []

    def save(s):
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"characters": s.chars}, fh, indent=1)
            os.replace(tmp, s.path); return True
        except OSError: return False

    def get(s, name):
        n = (name or "").strip().lower()
        for c in s.chars:
            if c["name"].lower() == n or c["name"].lower().split()[0] == n.split()[0] if n else False: return c
        return None

    def add(s, name, server="", slot=0, folder=""):
        c = s.get(name)
        if c: return c
        c = {"name": name.strip(), "server": server, "slot": int(slot), "folder": folder or os.path.join("characters", slug(name)), "cls": "", "race": "", "level": 0, "built": "", "last": ""}
        s.chars.append(c); s.save(); return c

    def path_of(s, c): return os.path.join(s.shared, c["folder"])

    def make_folder(s, c, copy_from=None):
        d = s.path_of(c); os.makedirs(d, exist_ok=True)
        if copy_from and os.path.isdir(copy_from):
            for f in SEED:
                if os.path.isfile(os.path.join(copy_from, f)) and not os.path.isfile(os.path.join(d, f)):
                    try: shutil.copy2(os.path.join(copy_from, f), os.path.join(d, f))
                    except OSError: pass
        return d

    def remove(s, c):
        if c in s.chars: s.chars.remove(c); s.save()

    def note(s, name, **kw):
        c = s.get(name)
        if c: c.update({k: v for k, v in kw.items() if v not in (None, "")}); s.save()


def sync_slots(book, servers):
    """Every login slot that names a character becomes a list entry too (so the characters you already set up on the Servers page show up here)."""
    n = 0
    for si, sv in enumerate(servers.servers):
        for sj, sl in enumerate(sv.get("slots", [])):
            nm = (sl.get("char") or sl.get("label") or "").strip()
            if nm and not book.get(nm): book.add(nm, sv.get("name", ""), sj); book.get(nm)["si"] = si; n += 1
    if n: book.save()
    return n


def find_slot(servers, name, server=""):
    """-> (server index, slot index) of the login slot for this character, or None."""
    n = (name or "").strip().lower()
    for si, sv in enumerate(servers.servers):
        if server and sv.get("name") != server: continue
        for sj, sl in enumerate(sv.get("slots", [])):
            if n and n in ((sl.get("char") or "").lower(), (sl.get("label") or "").lower()): return si, sj
    return None


def make_slot(servers, si, name, user, password, steps):
    """Put a new login into the first unused slot of server si. -> slot index or None."""
    import apex_servers as SV
    sv = servers.servers[si]
    for sj, sl in enumerate(sv["slots"]):
        if not SV.slot_used(sl):
            sl.update({"label": name, "user": user, "password": password, "char": name, "steps": steps}); servers.save(); return sj
    return None


def default_steps(servers, si):
    import apex_servers as SV
    host = (servers.servers[si].get("host") or "").lower()
    for nm, txt in SV.TEMPLATES:
        if "birdenuf" in host and nm.startswith("BirdEnuf"): return txt
    return SV.TEMPLATES[0][1]


# ------------------------------------------------------------------ build / run (engine side)
def apply_profile(eng):
    """After st / spells / i have been read: fill in what is still blank, from what the character really has. Never overwrites a choice the player made."""
    notes = []; ch = eng.char or {}
    cls, race = (ch.get("class") or "?"), (ch.get("race") or "?")
    ab = getattr(eng, "abil", None)
    if ab is not None and ab.known(): notes.append(ab.describe())
    if eng.spells:
        eng.learn_spells()                                                         # heal / buff / attack spell codes from the spell list, only where blank
        notes.append("%d spell(s): heal=%s buff=%s" % (len(eng.spells), eng.heal_cmd or "-", eng.buff_cmd or "-"))
    if eng.heal_cmd and not eng.party_major: eng.party_major = eng.heal_cmd
    if eng.buff_cmd and not eng.party_buffs: eng.party_buffs = eng.buff_cmd
    if ab is not None and ab.can_stealth(): notes.append("can hide/sneak: switch 'Auto-hide' / 'Auto-sneak' on in Settings if you want them")
    eng._extra["profile"] = {"built": time.strftime("%Y-%m-%d %H:%M"), "class": cls, "race": race, "level": ch.get("level", 0), "notes": notes}
    eng.settings_dirty = True
    try: eng.save()
    except Exception: pass
    return cls, race, ch.get("level", 0), notes


def best_dialog(app, eng):
    """A table of where to script at a level (from witnessed kills), with a button that goes there and runs it."""
    import tkinter as tk
    from tkinter import ttk
    import apex_best
    w = tk.Toplevel(app); w.title("Best spots"); w.geometry("980x520"); w.configure(bg="#1e1e1e")
    top = tk.Frame(w, bg="#1e1e1e"); top.pack(fill="x", padx=8, pady=6)
    tk.Label(top, text="Character level", bg="#1e1e1e", fg="#f0f0f0").pack(side="left")
    lv = tk.IntVar(value=int((eng.char or {}).get("level") or 1)); tk.Spinbox(top, from_=1, to=100, textvariable=lv, width=5).pack(side="left", padx=6)
    pool = tk.BooleanVar(value=True); tk.Checkbutton(top, text="Pool characters on this server", variable=pool, bg="#1e1e1e", fg="#f0f0f0", selectcolor="#333", activebackground="#1e1e1e", activeforeground="#f0f0f0").pack(side="left", padx=10)
    cols = ("script", "region", "rate", "epk", "kills", "evidence", "rooms", "hint")
    tv = ttk.Treeview(w, columns=cols, show="headings", height=14)
    for c_, wd in zip(cols, (200, 150, 130, 80, 60, 90, 80, 70)): tv.heading(c_, text=c_.replace("epk", "exp/kill").replace("rate", "exp/hour")); tv.column(c_, width=wd, anchor="w")
    tv.pack(fill="both", expand=True, padx=8); rows = {}
    note = tk.Label(w, text="", bg="#1e1e1e", fg="#aaa", justify="left", anchor="w", wraplength=940); note.pack(fill="x", padx=8, pady=4)
    def fill(*_):
        tv.delete(*tv.get_children()); rows.clear()
        try: proven, tryn = apex_best.rank(eng, lv.get(), pool.get(), top=25)
        except Exception as ex: note.config(text="Could not rank: %s" % ex); return
        for r in proven + tryn:
            rate = ("{:,.0f}{}".format(r["eph"], "" if r["timed"] else " est") if r["eph"] else "-")
            iid = tv.insert("", "end", values=(r["label"], r["region"], rate, "{:,}".format(r["epk"]) if r["kills"] else "-", r["kills"], r["basis"], "%d/%d" % (r["known"], r["rooms"]), ("%d-%d" % r["hint"]) if r["hint"] else "-")); rows[iid] = r
        rooms = apex_best.best_rooms(eng, lv.get(), pool.get(), top=4)
        note.config(text=("Peak rooms: " + "; ".join("%s (%s exp/kill, %d kills)" % (x["room"], "{:,}".format(x["epk"]), x["kills"]) for x in rooms)) if rooms else "No room has 3+ witnessed kills yet: run scripts or follow a party and this fills in. 'hint only' rows come from the script file's own Level a-b header.")
    def go():
        sel = tv.selection()
        if not sel: return
        pf = rows[sel[0]]["pf"]; eng.select(pf); eng.say("Best spots: starting '%s' (walks there from wherever you are)." % pf.label); eng.start(pf); w.destroy()
    tk.Button(top, text="Refresh", command=fill).pack(side="left", padx=4); tk.Button(top, text="Go there and run the selected", command=go).pack(side="right")
    lv.trace_add("write", lambda *_: w.after(300, fill)); pool.trace_add("write", fill); fill()


def run_profile(eng, say=None):
    """Turn the profile's automation on, walk to the start of the script it last ran, and run it."""
    say = say or eng.say
    lab = getattr(eng, "profile_script", "")
    if not lab: say("This profile has no script yet. Pick one on the Where to? page and press Start once; the profile remembers it."); return False
    hits = eng.find_script(lab) or []
    pf = next((p for p in hits if p.label == lab), hits[0] if hits else None)
    if pf is None: say("The profile's script '%s' is not in the loaded map data." % lab); return False
    on = []
    for nm in RUN_FLAGS:
        f = "auto_" + nm
        if isinstance(getattr(eng, f, None), bool) and not getattr(eng, f): setattr(eng, f, True); on.append(nm)
    if on: say("Profile: turned on %s." % ", ".join(on))
    eng.select(pf); eng.settings_dirty = True
    say("Profile: running '%s' (from wherever the character is)." % pf.label)
    return bool(eng.start(pf))


# ------------------------------------------------------------------ menu and dialogs
def install_menu(app, menubar, dock, eng, mgr_getter=None):
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk
    import apex_servers as SV
    host = getattr(app, "host", None)
    shared = os.path.dirname(os.path.abspath(getattr(eng, "default_root", "") or "."))
    book = CharBook(shared)

    def servers_book():
        return SV.ServerBook(os.path.join(shared, "apex_servers.json"))

    def refresh_all():
        for s in (getattr(host, "sessions", None) or [app]):
            try:
                d = getattr(s, "stats_panel", None); m = getattr(d, "servers", None)
                if m is not None: m.book.load(); m.on_change()
            except Exception: pass

    def say(m):
        try: eng.say(m)
        except Exception: print(m)

    def tab_for(c):
        d = os.path.normcase(os.path.abspath(book.path_of(c)))
        for s in (getattr(host, "sessions", None) or []):
            if s.data_dir and os.path.normcase(os.path.abspath(s.data_dir)) == d: return s
        return None

    def open_char(c, run=False):
        if host is None: say("Characters need the tabbed window (start with ApexForgeAuto.py)."); return
        sb = servers_book(); slot = find_slot(sb, c["name"], c.get("server", ""))
        if slot is None: messagebox.showinfo("Characters", "No login slot for %s yet. Open Settings > Connection > Servers and fill one in (or use New character)." % c["name"], parent=app); return
        s = tab_for(c)
        if s is None:
            d = book.make_folder(c); s = host.add_session(c["name"], d, copy=False)
            book.note(c["name"], last=time.strftime("%Y-%m-%d %H:%M"))
        else: host.select(s)
        m = getattr(getattr(s, "stats_panel", None), "servers", None)
        if m is None: say("That tab has no server manager."); return
        m.book.load()
        if not s.sock: m.connect_slot(slot[0], slot[1])
        if run: s.after(1500, lambda: wait_ready(s, c, time.time()))

    def wait_ready(s, c, t0):
        e = s.eng
        if e is None: return
        if e.last_prompt > e.conn_t and e.last_prompt > 0 and s.sock:
            s.after(2500, lambda: (build(s) if not (c.get("built")) else None, s.after(12000 if not c.get("built") else 500, lambda: run_profile(e)))); return
        if time.time() - t0 < 180: s.after(1000, lambda: wait_ready(s, c, t0))
        else: e.say("Open and run: the character never reached the game prompt, so the profile was not run.")

    def build(s=None):
        s = s or app; e = s.eng if getattr(s, "eng", None) is not None else eng
        if not s.sock or e.last_prompt <= e.conn_t: messagebox.showinfo("Build profile", "Log in and get into the game first, then build the profile.", parent=s); return
        e.say("Building the profile: reading st, spells, inventory and exp from the game ...")
        for i, cmd in enumerate(("st", "spells", "i", "exp")): s.after(1200 + i * 2300, lambda c=cmd: e.send(c))
        def done():
            cls, race, lv, notes = apply_profile(e)
            name = (e.char or {}).get("name", "")
            if name:
                c = book.get(name) or book.add(name.split()[0] if name.split() else name)
                book.note(c["name"], cls=cls, race=race, level=lv, built=time.strftime("%Y-%m-%d %H:%M"))
            e.say("Profile built: %s %s, level %s. %s" % (race, cls, lv, " | ".join(notes) or "nothing more to fill in yet."))
            refresh_menu()
        s.after(1200 + 4 * 2300 + 800, done)

    def new_character():
        if host is None: say("Characters need the tabbed window (start with ApexForgeAuto.py)."); return
        sb = servers_book()
        if not sb.servers: messagebox.showinfo("New character", "Add a server first: Settings > Connection > Servers.", parent=app); return
        w = tk.Toplevel(app); w.title("New character"); w.transient(app); w.configure(bg="#1e1e1e")
        vars_ = {k: tk.StringVar() for k in ("name", "user", "pw", "server", "copy")}
        vars_["server"].set(sb.servers[0]["name"]); vars_["copy"].set("(start clean)")
        rows = (("Character name", "name", None), ("BBS user-id", "user", None), ("Password", "pw", "*"), ("Server", "server", [x["name"] for x in sb.servers]),
                ("Copy settings from", "copy", ["(start clean)"] + [c["name"] for c in book.chars]))
        for i, (lab, k, extra) in enumerate(rows):
            tk.Label(w, text=lab, bg="#1e1e1e", fg="#f0f0f0", anchor="w").grid(row=i, column=0, sticky="w", padx=8, pady=3)
            if isinstance(extra, list): ttk.Combobox(w, textvariable=vars_[k], values=extra, state="readonly", width=28).grid(row=i, column=1, padx=8, pady=3)
            else: tk.Entry(w, textvariable=vars_[k], show=extra or "", width=31).grid(row=i, column=1, padx=8, pady=3)
        tk.Label(w, text="A login slot, a profile folder and a tab are made, and the login runs.\nThen use Characters > Build profile once you are in the game.", bg="#1e1e1e", fg="#aaa", justify="left").grid(row=len(rows), column=0, columnspan=2, padx=8, pady=6)
        def ok():
            nm, us, pw = vars_["name"].get().strip(), vars_["user"].get().strip(), vars_["pw"].get()
            if not nm or not us or not pw: messagebox.showinfo("New character", "Name, user-id and password are all needed.", parent=w); return
            sb2 = servers_book(); si = next((i for i, x in enumerate(sb2.servers) if x["name"] == vars_["server"].get()), 0)
            sj = make_slot(sb2, si, nm, us, pw, default_steps(sb2, si))
            if sj is None: messagebox.showinfo("New character", "That server has no free login slot.", parent=w); return
            c = book.add(nm, sb2.servers[si]["name"], sj)
            src = vars_["copy"].get(); other = book.get(src) if src and not src.startswith("(") else None
            book.make_folder(c, book.path_of(other) if other else None)
            refresh_all(); w.destroy(); open_char(c); refresh_menu()
        bf = tk.Frame(w, bg="#1e1e1e"); bf.grid(row=len(rows) + 1, column=0, columnspan=2, pady=8)
        tk.Button(bf, text="Create and log in", command=ok).pack(side="left", padx=6); tk.Button(bf, text="Cancel", command=w.destroy).pack(side="left", padx=6)

    def save_tab_as():
        name = (eng.char or {}).get("name", "").split(" ")[0] if eng.char else ""
        nm = simpledialog.askstring("Save as character", "Character name for this tab's settings:", initialvalue=name, parent=app)
        if not nm: return
        c = book.add(nm.strip()); d = book.make_folder(c, getattr(app, "data_dir", "") or shared)
        for f in ("apex_stats.json", "apex_players.json", "apex_quests.json"):                # this character's own history comes along too
            src = os.path.join(getattr(app, "data_dir", "") or shared, f)
            if os.path.isfile(src) and not os.path.isfile(os.path.join(d, f)):
                try: shutil.copy2(src, os.path.join(d, f))
                except OSError: pass
        say("Saved this tab's settings as character '%s' (%s). Use Characters > %s > Open to run it in its own tab." % (c["name"], d, c["name"])); refresh_menu()

    def remove(c):
        if messagebox.askyesno("Remove", "Remove %s from the list?\n(The folder %s and its files stay on disk.)" % (c["name"], c["folder"]), parent=app): book.remove(c); refresh_menu()

    def show_folder(c):
        d = book.path_of(c); os.makedirs(d, exist_ok=True)
        try:
            if os.name == "nt": os.startfile(d)
            else: import subprocess; subprocess.Popen(["xdg-open", d])
        except Exception: say("Folder: " + d)

    m = tk.Menu(menubar, tearoff=0)
    def refresh_menu():
        m.delete(0, "end"); book.load()
        try: sync_slots(book, servers_book())
        except Exception: pass
        m.add_command(label="New character...", command=new_character)
        m.add_command(label="Build profile for this tab's character", command=lambda: build(app))
        m.add_command(label="Run profile  (turn on, go to the script, start)", command=lambda: run_profile(eng))
        m.add_command(label="Save this tab's settings as a character...", command=save_tab_as)
        m.add_command(label="Best spots for this character's level...", command=lambda: best_dialog(app, eng))
        m.add_separator()
        if not book.chars: m.add_command(label="(no characters yet)", state="disabled")
        for c in book.chars:
            sub = tk.Menu(m, tearoff=0); info = " ".join(x for x in (c.get("race", ""), c.get("cls", ""), ("L%s" % c["level"]) if c.get("level") else "") if x)
            sub.add_command(label="Open (log in)", command=lambda c=c: open_char(c))
            sub.add_command(label="Open and run its script", command=lambda c=c: open_char(c, run=True))
            sub.add_command(label="Show folder", command=lambda c=c: show_folder(c))
            sub.add_command(label="Remove from list", command=lambda c=c: remove(c))
            tag = ("   [open]" if tab_for(c) else "") + (("   " + info) if info else "")
            m.add_cascade(label=c["name"] + tag, menu=sub)
    m.configure(postcommand=refresh_menu); refresh_menu()
    try: menubar.insert_cascade(menubar.index("Help"), label="Characters", menu=m, underline=0)
    except Exception: menubar.add_cascade(label="Characters", menu=m)
    dock.char_book = book; dock.char_build = lambda: build(app); dock.char_run = lambda: run_profile(eng)
    # keep the list's class / race / level current whenever the character's own screen is read
    try:
        prev = eng.log_hook
    except Exception: prev = None
    return book
