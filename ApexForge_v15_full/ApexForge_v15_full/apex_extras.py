"""apex_extras: the everyday client features every serious MUD client has.
  Session log   every session is written to logs/<server>_<date>.txt (setting session_log), ANSI-free, with a time stamp at each connect.
  Find          Ctrl+F opens a search bar over the scrollback (Enter = next, Shift+Enter = previous, Esc closes).
  Hotkeys       setting hotkeys:  F5=cast hfor ; Control-F1=rest | KP_8=n   (key = a Tk key name; the command goes through aliases and ;-stacking)
  Repeat        '#5 cast bles' sends the command five times (up to 20)
"""
import os, re, time
import tkinter as tk

REPEAT_RE = re.compile(r"^#(\d{1,2})\s+(\S.*)$")


def repeat(line):
    m = REPEAT_RE.match((line or "").strip())
    if not m: return None
    return [m.group(2).strip()] * max(1, min(20, int(m.group(1))))


def parse_hotkeys(text):
    """'F5=cast hfor ; rest | KP_8=n' -> [(keysym, 'cast hfor ; rest'), ...]. Empty and malformed parts are skipped."""
    out = []
    for part in (text or "").split("|"):
        k, eq, body = part.partition("=")
        k, body = k.strip(), body.strip()
        if k and eq and body: out.append((k, body))
    return out


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s or "server").strip("_") or "server"


class Extras:
    def __init__(s, app, eng, base):
        s.app, s.e, s.dir = app, eng, os.path.join(base, "logs")
        s.fh = None; s.fday = ""; s.fkey = ""; s.bound = {}; s.find_bar = None; s.errors = []
        try: app.bind_all("<Control-f>", lambda ev: s.open_find() or "break", add="+")
        except Exception: pass
        s.apply_hotkeys()

    # ------------------------------------------------------------ log
    def view(s, plain):
        """The text as the client reads it: overstrikes applied (the game hides decoy letters with a backspace) and scrambled direction words mended."""
        p = plain.replace("\r", "")
        if "\x08" in p:
            while True:
                q = re.sub(r"[^\n\x08]\x08", "", p)
                if q == p: break
                p = q
        p = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x08|\x07", "", p)
        try:
            import apex_deobf; p = apex_deobf.fix_text(p)
        except Exception: pass
        return p

    def log_sent(s, cmd):
        """The commands this client sends are not echoed by the game: put them in the log as '>>> cmd' so a session can be replayed exactly."""
        if cmd and cmd.strip(): s.log("\n>>> %s\n" % cmd.strip()[:80])
    def log(s, plain):
        e = s.e
        if not getattr(e, "session_log", True) or not plain: return
        try:
            day = time.strftime("%Y-%m-%d"); key = (getattr(e, "server_key", "") or "local")
            if s.fh is None or day != s.fday or key != s.fkey:
                s.close()
                os.makedirs(s.dir, exist_ok=True)
                s.fh = open(os.path.join(s.dir, "%s_%s.txt" % (safe_name(key.split(":")[0]), day)), "a", encoding="utf-8", errors="replace")
                s.fday, s.fkey = day, key
                s.fh.write("\n===== %s  %s =====\n" % (key, time.strftime("%H:%M:%S")))
            s.fh.write(s.view(plain)); s.fh.flush()
        except Exception as ex:
            if not s.errors: s.errors.append(str(ex)); s.e.say("Session log stopped: %s" % ex)

    def close(s):
        try:
            if s.fh: s.fh.close()
        except Exception: pass
        s.fh = None

    # ------------------------------------------------------------ hotkeys
    def poll(s):
        if getattr(s.e, "hotkeys", "") != getattr(s, "_hk", None): s.apply_hotkeys()

    def apply_hotkeys(s):
        app = s.app; s._hk = getattr(s.e, "hotkeys", "")
        for seq in list(s.bound):
            try: app.unbind_all(seq)
            except Exception: pass
        s.bound = {}; bad = []
        for key, cmd in parse_hotkeys(getattr(s.e, "hotkeys", "")):
            seq = "<%s>" % key.strip("<>")
            try: app.bind_all(seq, (lambda ev, c=cmd: s.press(c) or "break")); s.bound[seq] = cmd
            except tk.TclError: bad.append(key)
        if bad: s.e.say("Hotkeys: not a valid key name: %s (examples: F5, Control-F1, KP_8)." % ", ".join(bad))
        return bad

    def press(s, cmd):
        if getattr(s.e, "editor", False): return                         # the character editor is open: a hotkey must not type into it
        try: s.app.run_command(cmd)
        except Exception as ex: s.e.say("hotkey: %s" % ex)

    # ------------------------------------------------------------ find
    def open_find(s):
        app = s.app
        if s.find_bar is not None and s.find_bar.winfo_exists(): s.find_bar.lift(); s.find_entry.focus_set(); return
        top = tk.Toplevel(app); top.title("Find"); top.transient(app); top.resizable(False, False); s.find_bar = top
        s.find_var = tk.StringVar(); s.find_entry = tk.Entry(top, textvariable=s.find_var, width=34); s.find_entry.pack(side="left", padx=6, pady=6); s.find_entry.focus_set()
        s.find_note = tk.Label(top, text="", width=12, anchor="w"); s.find_note.pack(side="left")
        tk.Button(top, text="Next", command=lambda: s.find(1)).pack(side="left", padx=2)
        tk.Button(top, text="Previous", command=lambda: s.find(-1)).pack(side="left", padx=(2, 6))
        s.find_entry.bind("<Return>", lambda ev: s.find(1) or "break"); s.find_entry.bind("<Shift-Return>", lambda ev: s.find(-1) or "break")
        top.bind("<Escape>", lambda ev: s.close_find()); top.protocol("WM_DELETE_WINDOW", s.close_find)

    def close_find(s):
        try: s.app.text.tag_remove("apexfind", "1.0", "end")
        except Exception: pass
        try: s.find_bar.destroy()
        except Exception: pass
        s.find_bar = None

    def find(s, step=1, text=None):
        w = s.app.text; q = text if text is not None else (s.find_var.get() if s.find_bar is not None else "")
        w.tag_remove("apexfind", "1.0", "end")
        if not q: return 0
        w.tag_configure("apexfind", background="#ffd34d", foreground="#000000")
        hits = []; i = "1.0"
        while True:
            i = w.search(q, i, stopindex="end", nocase=True)
            if not i: break
            hits.append(i); i = "%s+%dc" % (i, len(q))
        if s.find_bar is not None: s.find_note.config(text="%d match%s" % (len(hits), "" if len(hits) == 1 else "es"))
        if not hits: return 0
        cur = getattr(s, "_cur", None); cur_i = hits.index(cur) if cur in hits else (-1 if step > 0 else len(hits))
        pick = hits[(cur_i + step) % len(hits)]; s._cur = pick
        w.tag_add("apexfind", pick, "%s+%dc" % (pick, len(q))); w.see(pick)
        return len(hits)
