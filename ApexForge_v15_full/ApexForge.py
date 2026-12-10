"""
ApexForge - a MegaMUD-style Telnet/MUD client for Windows.
Pure Python 3.8+ with tkinter (included in the standard Windows installer).

Run:  python ApexForge.py

Features: real ANSI/VT100 terminal (80x25 grid with cursor positioning, colours,
scrollback), CP437/UTF-8/Latin-1 decoding, telnet negotiation (NAWS, TTYPE,
BINARY, ECHO), inline typing like MegaMUD, docked Stats panel, status bar.
"""
import codecs
import json
import queue
import re
import socket
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog
from tkinter import font as tkfont
from typing import Any, Dict

APP_NAME = "ApexForge v1.1"
CONFIG_FILE = Path.home() / ".ApexForge.json"
COLS, ROWS = 80, 25          # terminal grid reported to the server

# ------------------------------------------------------------ Telnet constants
IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
OPT_BINARY, OPT_ECHO, OPT_SGA, OPT_TTYPE, OPT_NAWS = 0, 1, 3, 24, 31
TTYPE_IS, TTYPE_SEND = 0, 1

# ------------------------------------------------------------ Look and feel
TERM_BG, TERM_FG = "#000000", "#aaaaaa"
VGA_NORMAL = ["#000000", "#aa0000", "#00aa00", "#aa5500",
              "#0000aa", "#aa00aa", "#00aaaa", "#aaaaaa"]
VGA_BRIGHT = ["#555555", "#ff5555", "#55ff55", "#ffff55",
              "#5555ff", "#ff55ff", "#55ffff", "#ffffff"]
PAL = VGA_NORMAL + VGA_BRIGHT
BAR_BG = "#f0f0f0"
S_BG, S_SEC, S_CELL = "#2b2b2b", "#363636", "#1c1c1c"
BTN: Dict[str, Any] = dict(bg="#444444", fg="#ffffff", relief="flat", bd=0, padx=6, pady=0,
                           font=("Segoe UI", 8), activebackground="#666666", activeforeground="#ffffff")

# terminal attribute = (fg 0-7 or None, bg 0-15 or None, bold, reverse)
DEF = (None, None, False, False)
BLANK = (" ", DEF)
A_CYAN, A_RED = (6, None, True, False), (1, None, True, False)
A_YELLOW, A_WHITE = (3, None, True, False), (7, None, True, False)

HP_RE = re.compile(r"\[HP=(\d+)(?:/MA=(\d+))?\]")
DMG_RE = re.compile(r"^You \w+ (?:the )?(.+?) for (\d+) damage")
MISS_RE = re.compile(r"\bYou miss(?:ed)?\b")
EXP_RE = re.compile(r"\bExp:\s+(\d+)")
MAXHP_RE = re.compile(r"\bHits:\s+\d+/(\d+)")
DIRS = {"n", "s", "e", "w", "u", "d", "ne", "nw", "se", "sw",
        "north", "south", "east", "west", "up", "down"}
KEYPAD = {"KP_8": "north", "KP_Up": "north", "KP_2": "south", "KP_Down": "south",
          "KP_4": "west", "KP_Left": "west", "KP_6": "east", "KP_Right": "east",
          "KP_Add": "up", "KP_Subtract": "down"}


# ============================================================ Telnet protocol
class TelnetParser:
    """Stateful byte-stream parser: returns decoded text, answers negotiation."""

    REMOTE_OK = {OPT_BINARY, OPT_ECHO, OPT_SGA}   # things we let the server do
    LOCAL_OK = {OPT_BINARY, OPT_TTYPE, OPT_NAWS}  # things we agree to do

    def __init__(self, sock, events, get_size, encoding="cp437"):
        self.sock, self.events, self.get_size = sock, events, get_size
        self.state, self.cmd, self.sb = "data", None, bytearray()
        self.remote, self.local = set(), set()
        self.set_encoding(encoding)

    def set_encoding(self, enc):
        self.decoder = codecs.getincrementaldecoder(enc)(errors="replace")

    def send(self, *b):
        try:
            self.sock.sendall(bytes(b))
        except OSError:
            pass

    def feed(self, data):
        out = bytearray()
        for b in data:
            s = self.state
            if s == "data":
                if b == IAC:
                    self.state = "iac"
                else:
                    out.append(b)
            elif s == "iac":
                if b == IAC:
                    out.append(IAC)
                    self.state = "data"
                elif b in (DO, DONT, WILL, WONT):
                    self.cmd, self.state = b, "opt"
                elif b == SB:
                    self.sb.clear()
                    self.state = "sb"
                else:
                    self.state = "data"
            elif s == "opt":
                self.negotiate(self.cmd, b)
                self.state = "data"
            elif s == "sb":
                if b == IAC:
                    self.state = "sb_iac"
                else:
                    self.sb.append(b)
            elif s == "sb_iac":
                if b == SE:
                    self.subnegotiate(bytes(self.sb))
                    self.state = "data"
                else:
                    self.sb.append(b)
                    self.state = "sb"
        return self.decoder.decode(bytes(out))

    def negotiate(self, cmd, opt):
        if cmd == WILL:
            if opt in self.REMOTE_OK:
                if opt not in self.remote:
                    self.remote.add(opt)
                    self.send(IAC, DO, opt)
                if opt == OPT_ECHO:
                    self.events.put(("echo", True))   # server echoes -> hide typing
            else:
                self.send(IAC, DONT, opt)
        elif cmd == WONT:
            if opt in self.remote:
                self.remote.discard(opt)
                self.send(IAC, DONT, opt)
            if opt == OPT_ECHO:
                self.events.put(("echo", False))
        elif cmd == DO:
            if opt in self.LOCAL_OK:
                if opt not in self.local:
                    self.local.add(opt)
                    self.send(IAC, WILL, opt)
                    if opt == OPT_NAWS:
                        self.send_naws()
            else:
                self.send(IAC, WONT, opt)
        elif cmd == DONT:
            if opt in self.local:
                self.local.discard(opt)
                self.send(IAC, WONT, opt)

    def subnegotiate(self, data):
        if data[:2] == bytes([OPT_TTYPE, TTYPE_SEND]):
            self.send(IAC, SB, OPT_TTYPE, TTYPE_IS, *b"ANSI", IAC, SE)

    def send_naws(self):
        cols, rows = self.get_size()
        payload = []
        for v in (cols >> 8, cols & 255, rows >> 8, rows & 255):
            payload += [v, IAC] if v == IAC else [v]
        self.send(IAC, SB, OPT_NAWS, *payload, IAC, SE)


# ============================================================ Terminal emulator
class Emulator:
    """ANSI/VT100 screen model. Lines are lists of (char, attr) cells.

    The buffer grows downwards forever (scrollback). The 'screen' is the ROWS
    lines starting at index `top`; cursor-positioning codes are relative to it.
    It is fed text one character at a time, so escape sequences that arrive
    split across network packets are handled correctly.
    """

    def __init__(self, cols=COLS, rows=ROWS, max_lines=5000):
        self.cols, self.rows, self.max_lines = cols, rows, max_lines
        self.reply = None            # callback(bytes) for cursor-position reports
        self.plain = []              # printable text seen (used for stats parsing)
        self.trimmed = 0
        self.clear_all()

    def clear_all(self):
        self.lines = [[]]
        self.top = self.cy = self.cx = 0
        self.attr = DEF
        self.wrap = False
        self.saved = (0, 0)
        self.state, self.params = "n", ""
        self.dirty = {0}

    def take_plain(self):
        s, self.plain = "".join(self.plain), []
        return s

    def ensure(self, idx):
        while len(self.lines) <= idx:
            self.lines.append([])
            self.dirty.add(len(self.lines) - 1)

    # ---------------------------------------------------------- input
    def feed(self, text, record=True):
        for ch in text:
            st = self.state
            if st == "n":
                if ch == "\x1b":
                    self.state = "e"
                elif ch == "\n":
                    self.newline()
                    if record:
                        self.plain.append("\n")
                elif ch == "\r":
                    self.cx, self.wrap = 0, False
                elif ch == "\b":
                    self.cx, self.wrap = max(0, self.cx - 1), False
                elif ch == "\t":
                    self.cx, self.wrap = min(self.cols - 1, (self.cx // 8 + 1) * 8), False
                elif ord(ch) < 32 or ord(ch) == 127:
                    pass                      # other control chars: ignore
                else:
                    self.put(ch)
                    if record:
                        self.plain.append(ch)
            elif st == "e":
                self.state = "n"
                if ch == "[":
                    self.state, self.params = "c", ""
                elif ch in "()*+":
                    self.state = "s"          # charset select: swallow next byte
                elif ch == "]":
                    self.state = "o"          # OSC string
                elif ch == "c":
                    self.clear_screen()
                    self.attr = DEF
                elif ch in "DE":
                    self.newline()
                elif ch == "M":
                    self.cy = max(self.top, self.cy - 1)
                elif ch == "7":
                    self.saved = (self.cy - self.top, self.cx)
                elif ch == "8":
                    self.goto(*self.saved)
            elif st == "c":
                if ch == "\x1b":
                    self.state = "e"
                elif " " <= ch <= "?":
                    self.params += ch
                elif "@" <= ch <= "~":
                    self.state = "n"
                    self.csi(ch, self.params)
                else:
                    self.state = "n"
            elif st == "s":
                self.state = "n"
            elif st == "o":
                if ch == "\x07":
                    self.state = "n"
                elif ch == "\x1b":
                    self.state = "oe"
            elif st == "oe":
                self.state = "n"
        self.trim()

    # ---------------------------------------------------------- primitives
    def put(self, ch):
        if self.wrap:
            self.newline()
        line = self.lines[self.cy]
        if len(line) < self.cx:
            line.extend([BLANK] * (self.cx - len(line)))
        cell = (ch, self.attr)
        if self.cx < len(line):
            line[self.cx] = cell
        else:
            line.append(cell)
        self.dirty.add(self.cy)
        if self.cx >= self.cols - 1:
            self.wrap = True                  # delayed wrap, like real terminals
        else:
            self.cx += 1

    def newline(self):
        self.cx, self.wrap = 0, False
        self.cy += 1
        self.ensure(self.cy)
        if self.cy >= self.top + self.rows:
            self.top = self.cy - self.rows + 1

    def goto(self, row, col):
        self.cy = self.top + max(0, min(self.rows - 1, row))
        self.ensure(self.cy)
        self.cx = max(0, min(self.cols - 1, col))
        self.wrap = False

    def clear_screen(self):
        if any(self.lines[i] for i in range(self.top, len(self.lines))):
            self.top = len(self.lines)        # old screen becomes scrollback
            self.ensure(self.top)
        self.cy, self.cx, self.wrap = self.top, 0, False

    def trim(self):
        extra = len(self.lines) - self.max_lines
        if extra > 200 and self.top >= extra:
            del self.lines[:extra]
            self.top -= extra
            self.cy -= extra
            self.dirty = {d - extra for d in self.dirty if d >= extra}
            self.trimmed += extra

    # ---------------------------------------------------------- CSI handling
    def csi(self, final, params):
        if params and params[0] in "?=<>":
            return                            # private modes: ignore
        try:
            args = [int(p) if p else 0 for p in params.split(";")] if params else []
        except ValueError:
            return
        a0 = args[0] if args else 0
        n = a0 or 1
        line = self.lines[self.cy]
        if final == "m":
            self.sgr(args or [0])
        elif final in "Hf":
            r = (args[0] or 1) if args else 1
            c = (args[1] or 1) if len(args) > 1 else 1
            self.goto(r - 1, c - 1)
        elif final == "A":
            self.cy, self.wrap = max(self.top, self.cy - n), False
        elif final == "B":
            self.cy, self.wrap = min(self.top + self.rows - 1, self.cy + n), False
            self.ensure(self.cy)
        elif final == "C":
            self.cx, self.wrap = min(self.cols - 1, self.cx + n), False
        elif final == "D":
            self.cx, self.wrap = max(0, self.cx - n), False
        elif final == "E":
            self.goto(self.cy - self.top + n, 0)
        elif final == "F":
            self.goto(self.cy - self.top - n, 0)
        elif final == "G":
            self.cx, self.wrap = max(0, min(self.cols - 1, n - 1)), False
        elif final == "d":
            self.goto(n - 1, self.cx)
        elif final == "J":
            if a0 == 0:
                del line[self.cx:]
                self.dirty.add(self.cy)
                for j in range(self.cy + 1, len(self.lines)):
                    self.lines[j] = []
                    self.dirty.add(j)
            elif a0 == 1:
                for j in range(self.top, self.cy):
                    self.lines[j] = []
                    self.dirty.add(j)
                if len(line) < self.cx + 1:
                    line.extend([BLANK] * (self.cx + 1 - len(line)))
                line[:self.cx + 1] = [BLANK] * (self.cx + 1)
                self.dirty.add(self.cy)
            else:
                self.clear_screen()
        elif final == "K":
            if a0 == 0:
                del line[self.cx:]
            elif a0 == 1:
                if len(line) < self.cx + 1:
                    line.extend([BLANK] * (self.cx + 1 - len(line)))
                line[:self.cx + 1] = [BLANK] * (self.cx + 1)
            else:
                line.clear()
            self.dirty.add(self.cy)
        elif final == "P":
            del line[self.cx:self.cx + n]
            self.dirty.add(self.cy)
        elif final == "@":
            if len(line) < self.cx:
                line.extend([BLANK] * (self.cx - len(line)))
            line[self.cx:self.cx] = [BLANK] * n
            del line[self.cols:]
            self.dirty.add(self.cy)
        elif final == "X":
            for k in range(self.cx, min(self.cx + n, len(line))):
                line[k] = BLANK
            self.dirty.add(self.cy)
        elif final == "s":
            self.saved = (self.cy - self.top, self.cx)
        elif final == "u":
            self.goto(*self.saved)
        elif final == "n" and a0 == 6 and self.reply:
            self.reply(f"\x1b[{self.cy - self.top + 1};{self.cx + 1}R".encode("ascii"))

    def sgr(self, args):
        fg, bg, bold, rev = self.attr
        i = 0
        while i < len(args):
            n = args[i]
            if n == 0:
                fg, bg, bold, rev = None, None, False, False
            elif n == 1:
                bold = True
            elif n in (2, 22):
                bold = False
            elif n == 7:
                rev = True
            elif n == 27:
                rev = False
            elif 30 <= n <= 37:
                fg = n - 30
            elif n == 39:
                fg = None
            elif 40 <= n <= 47:
                bg = n - 40
            elif n == 49:
                bg = None
            elif 90 <= n <= 97:
                fg, bold = n - 90, True
            elif 100 <= n <= 107:
                bg = n - 100 + 8
            elif n in (38, 48):               # 256/true colour: skip parameters
                i += 2 if (i + 1 < len(args) and args[i + 1] == 5) else 4
            i += 1
        self.attr = (fg, bg, bold, rev)


# ============================================================ Small widgets
class Tip:
    """Tiny tooltip."""

    def __init__(self, widget, text):
        self.w, self.text, self.tw = widget, text, None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")

    def show(self, _e):
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tw = tk.Toplevel(self.w)
        self.tw.overrideredirect(True)
        self.tw.geometry(f"+{x}+{y}")
        tk.Label(self.tw, text=self.text, bg="#ffffe1", fg="#000000", relief="solid",
                 bd=1, padx=4, font=("Segoe UI", 8)).pack()

    def hide(self, _e):
        if self.tw:
            self.tw.destroy()
            self.tw = None


class StatsPanel(tk.Frame):
    """Dark 'Stats' panel docked on the right, like MegaMUD's floating one."""

    def __init__(self, parent, app):
        super().__init__(parent, bg=S_BG)
        self.app = app
        head = tk.Frame(self, bg=S_BG)
        head.pack(fill="x", pady=(6, 2), padx=8)
        self.title_lbl = tk.Label(head, text="Stats", bg=S_BG, fg="#cfcfcf",
                                  font=("Segoe UI", 9), anchor="w")
        self.title_lbl.pack(side="left")
        tk.Button(head, text="\u00d7", command=app.toggle_stats_menu, **BTN).pack(side="right")
        self.v = {}
        self.section("Experience", [("Duration:", "dur"), ("Exp. made:", "made"),
                                    ("Exp. needed:", "need"), ("Exp. rate:", "rate"),
                                    ("Will level in:", "lvl")])
        self.section("Combat", [("Miss:", "miss"), ("Hit:", "hit"), ("Min-Max:", "minmax"),
                                ("Average:", "avg"), ("Total damage:", "total")],
                     left=("Reset", app.reset_combat), right=("Copy", app.copy_combat))
        self.section("Other", [("Moves:", "moves"), ("Commands sent:", "sent"),
                               ("Lines received:", "lines"), ("HP / Mana:", "hpma")])

    def section(self, title, rows, left=None, right=None):
        f = tk.Frame(self, bg=S_SEC, padx=8, pady=6)
        f.pack(fill="x", padx=6, pady=4)
        f.columnconfigure(1, weight=1)
        tk.Label(f, text=title, bg=S_SEC, fg="#ffffff",
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2)
        if left:
            tk.Button(f, text=left[0], command=left[1], **BTN).grid(row=0, column=0, sticky="w")
        if right:
            tk.Button(f, text=right[0], command=right[1], **BTN).grid(row=0, column=1, sticky="e")
        for i, (label, key) in enumerate(rows, start=1):
            tk.Label(f, text=label, bg=S_SEC, fg="#d0d0d0", anchor="w",
                     font=("Segoe UI", 9)).grid(row=i, column=0, sticky="w", pady=1)
            var = tk.StringVar(value="?")
            self.v[key] = var
            tk.Label(f, textvariable=var, bg=S_CELL, fg="#ffffff", anchor="w", width=14,
                     font=("Segoe UI", 9)).grid(row=i, column=1, sticky="ew", padx=(6, 0), pady=1)

    def update_values(self, values):
        for k, val in values.items():
            if k in self.v:
                self.v[k].set(val)


# ============================================================ Main application
class ApexForge(tk.Tk):
    def __init__(self):
        super().__init__()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1400, int(sw * 0.75))}x{int(sh * 0.8)}+40+40")
        self.configure(bg=TERM_BG)
        self.cfg = self.load_config()

        self.sock = None
        self.parser = None
        self.connected_to = None
        self.events = queue.Queue()

        self.emu = Emulator()
        self.emu.reply = self.send_bytes
        self.tag_cache = {}
        self.overlay_line = None
        self.buf = ""                 # typed but not yet sent
        self.password_mode = False
        self.history, self.hist_pos = [], 0
        self.reset_session()
        self._fit_job = None

        self.font = tkfont.Font(family=self.cfg["font_family"], size=self.cfg["font_size"])
        self.probe = tkfont.Font(family=self.cfg["font_family"], size=20)
        self.fit_var = tk.BooleanVar(value=self.cfg["fit"])
        self.enc_var = tk.StringVar(value=self.cfg["encoding"])
        self.stats_var = tk.BooleanVar(value=True)

        self.build_menu()
        self.build_status()
        self.build_toolbar()
        self.build_body()
        self.update_titles()

        self.bind_all("<Control-n>", lambda e: self.connect_dialog())
        self.bind_all("<Control-d>", lambda e: self.disconnect())
        self.bind_all("<Control-plus>", lambda e: self.change_font(1))
        self.bind_all("<Control-equal>", lambda e: self.change_font(1))
        self.bind_all("<Control-minus>", lambda e: self.change_font(-1))
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(30, self.poll)
        self.after(1000, self.tick)
        self.after(150, self.fit_font)
        self.text.focus_set()
        self.local("Welcome to ApexForge. Use File > Connect (Ctrl+N) to begin.", A_CYAN)
        self.refresh_view()

    # ------------------------------------------------------------ config
    def load_config(self):
        cfg = {"font_family": "Consolas", "font_size": 14, "recent": [], "name": "Adventurer",
               "cls": "Unknown", "fg": TERM_FG, "encoding": "cp437", "fit": True}
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text()))
        except Exception:
            pass
        return cfg

    def save_config(self):
        try:
            CONFIG_FILE.write_text(json.dumps(self.cfg, indent=2))
        except OSError:
            pass

    def update_titles(self):
        where = self.connected_to or "offline"
        who = f"{self.cfg['name']} ({self.cfg['cls']})"
        self.title(f"{who} [{where}] - {APP_NAME}")
        self.lbl_name.config(text=self.cfg["name"])
        if hasattr(self, "stats_panel"):
            self.stats_panel.title_lbl.config(text=f"Stats - {who}")

    # ------------------------------------------------------------ menus
    def build_menu(self):
        bar = tk.Menu(self)

        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="Connect...", accelerator="Ctrl+N", command=self.connect_dialog)
        m.add_command(label="Disconnect", accelerator="Ctrl+D", command=self.disconnect)
        self.recent_menu = tk.Menu(m, tearoff=0)
        m.add_cascade(label="Recent", menu=self.recent_menu)
        m.add_separator()
        m.add_command(label="Save Log...", command=self.save_log)
        m.add_separator()
        m.add_command(label="Exit", command=self.on_close)
        bar.add_cascade(label="File", menu=m, underline=0)

        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="Copy", accelerator="Ctrl+C", command=self.copy_sel)
        m.add_command(label="Paste", accelerator="Ctrl+V", command=self.paste)
        m.add_command(label="Select All", command=lambda: self.text.tag_add("sel", "1.0", "end"))
        m.add_separator()
        m.add_command(label="Clear Screen", command=self.clear)
        bar.add_cascade(label="Edit", menu=m, underline=0)

        m = tk.Menu(bar, tearoff=0)
        m.add_checkbutton(label="Stats Panel", variable=self.stats_var, command=self.toggle_stats)
        m.add_checkbutton(label="Fit Font to Window", variable=self.fit_var,
                          command=self.on_fit_toggle)
        m.add_separator()
        m.add_command(label="Bigger Font", accelerator="Ctrl++", command=lambda: self.change_font(1))
        m.add_command(label="Smaller Font", accelerator="Ctrl+-", command=lambda: self.change_font(-1))
        bar.add_cascade(label="View", menu=m, underline=0)

        m = tk.Menu(bar, tearoff=0)
        for label, cmd in [("Look", "look"), ("Inventory", "i"), ("Stats", "st"),
                           ("Who", "who"), ("Rest", "rest")]:
            m.add_command(label=label, command=lambda c=cmd: self.run_command(c))
        m.add_separator()
        m.add_command(label="Send Command...", command=self.send_dialog)
        bar.add_cascade(label="Action", menu=m, underline=0)

        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="Character...", command=self.character_dialog)
        m.add_command(label="Font...", command=self.font_dialog)
        m.add_command(label="Default Text Colour...", command=self.pick_color)
        enc = tk.Menu(m, tearoff=0)
        for label, val in [("CP437 (BBS / MajorMUD)", "cp437"), ("UTF-8", "utf-8"),
                           ("Latin-1 (Windows)", "cp1252")]:
            enc.add_radiobutton(label=label, value=val, variable=self.enc_var,
                                command=self.set_encoding)
        m.add_cascade(label="Character Encoding", menu=enc)
        bar.add_cascade(label="Options", menu=m, underline=0)

        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="About", command=lambda: messagebox.showinfo(
            "About", "ApexForge v1.15 is created by Ken Myrick.\n\nApexForge is a Tk desktop MUD client with a MegaMUD-style automation engine built in: run scripts and loops from anywhere on the map, fight with threat ordering, heal, buff, loot, bank, open doors, follow and protect a party, learn the map as you play, and keep per-character stats.\n\nIt is plain Python (standard library only, nothing to pip install). Works across Windows and Linux systems."))
        bar.add_cascade(label="Help", menu=m, underline=0)

        self.config(menu=bar)
        self.refresh_recent()

    def refresh_recent(self):
        self.recent_menu.delete(0, "end")
        for host, port in self.cfg["recent"]:
            self.recent_menu.add_command(
                label=f"{host}:{port}", command=lambda h=host, p=port: self.connect(h, p))
        if not self.cfg["recent"]:
            self.recent_menu.add_command(label="(none)", state="disabled")

    # ------------------------------------------------------------ toolbar
    def build_toolbar(self):
        bar = tk.Frame(self, bg=BAR_BG, bd=1, relief="groove")
        bar.pack(side="top", fill="x")
        items = [
            ("\u23fb", "Connect (Ctrl+N)", self.connect_dialog),
            ("\u23f9", "Disconnect (Ctrl+D)", self.disconnect),
            None,
            ("\u29c9", "Copy", self.copy_sel),
            ("\U0001F4CB", "Paste", self.paste),
            ("\U0001F4BE", "Save log", self.save_log),
            ("\U0001F9F9", "Clear screen", self.clear),
            None,
            ("N", "North", lambda: self.run_command("north")),
            ("S", "South", lambda: self.run_command("south")),
            ("E", "East", lambda: self.run_command("east")),
            ("W", "West", lambda: self.run_command("west")),
            ("U", "Up", lambda: self.run_command("up")),
            ("D", "Down", lambda: self.run_command("down")),
            None,
            ("\U0001F441", "Look", lambda: self.run_command("look")),
            ("\U0001F392", "Inventory", lambda: self.run_command("i")),
            ("\U0001F4CA", "Character stats (st)", lambda: self.run_command("st")),
            None,
            ("\U0001FA9F", "Toggle Stats panel", self.toggle_stats_menu),
        ]
        for it in items:
            if it is None:
                tk.Frame(bar, bg="#a0a0a0", width=1).pack(side="left", fill="y", padx=4, pady=3)
                continue
            glyph, tip, cmd = it
            emoji = ord(glyph[0]) > 255
            b = tk.Button(bar, text=glyph, command=cmd, bg=BAR_BG, relief="flat", bd=1,
                          activebackground="#cfe3f7", width=3, takefocus=0,
                          font=("Segoe UI Emoji", 11) if emoji else ("Segoe UI", 10, "bold"))
            b.pack(side="left", padx=1, pady=2)
            Tip(b, tip)

    # ------------------------------------------------------------ body
    def build_body(self):
        body = tk.Frame(self, bg=TERM_BG)
        body.pack(fill="both", expand=True)
        self.stats_panel = StatsPanel(body, self)
        self.stats_panel.pack(side="right", fill="y")
        self.term_area = tk.Frame(body, bg=TERM_BG)
        self.term_area.pack(side="left", fill="both", expand=True)

        holder = tk.Frame(self.term_area, bg=TERM_BG)         # centred 80-column terminal
        holder.place(relx=0.5, rely=0, anchor="n", relheight=1)
        self.text = tk.Text(holder, width=COLS, bg=TERM_BG, fg=self.cfg["fg"], font=self.font,
                            wrap="none", state="disabled", borderwidth=0, padx=4, pady=2,
                            insertwidth=0, spacing1=0, spacing2=0, spacing3=0,
                            selectbackground="#3a6ea5", selectforeground="#ffffff",
                            highlightthickness=0, cursor="arrow")
        sb = tk.Scrollbar(holder, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="y")
        self.text.tag_configure("typed", foreground="#ffffff", background=TERM_BG)
        self.text.bind("<Key>", self.on_key)
        self.text.bind("<Button-1>", lambda e: self.text.focus_set(), add="+")
        self.term_area.bind("<Configure>", self.schedule_fit)

    # ------------------------------------------------------------ font fitting
    def schedule_fit(self, _e=None):
        if self._fit_job:
            self.after_cancel(self._fit_job)
        self._fit_job = self.after(60, self.fit_font)

    def fit_font(self):
        """Pick the largest font that shows the whole 80x25 grid in the window."""
        self._fit_job = None
        if not self.fit_var.get():
            return
        w, h = self.term_area.winfo_width(), self.term_area.winfo_height()
        if w < 150 or h < 100:
            return
        self.probe.configure(family=self.cfg["font_family"], size=20)
        cw, lh = max(1, self.probe.measure("0")), max(1, self.probe.metrics("linespace"))
        size = int(max(8, min(60, 20 * min((w - 40) / (COLS * cw), (h - 8) / (ROWS * lh)))))
        self.font.configure(family=self.cfg["font_family"], size=size)
        while size > 8 and (self.font.measure("0") * COLS > w - 36 or
                            self.font.metrics("linespace") * ROWS > h - 6):
            size -= 1
            self.font.configure(size=size)

    def on_fit_toggle(self):
        self.cfg["fit"] = self.fit_var.get()
        if self.fit_var.get():
            self.fit_font()
        else:
            self.font.configure(size=self.cfg["font_size"])
        self.save_config()

    def change_font(self, delta):
        size = self.font.cget("size") if self.fit_var.get() else self.cfg["font_size"]
        self.cfg["font_size"] = max(6, min(60, int(size) + delta))
        self.fit_var.set(False)
        self.cfg["fit"] = False
        self.font.configure(size=self.cfg["font_size"])
        self.save_config()

    def font_dialog(self):
        fam = simpledialog.askstring(
            "Font", "Font family (e.g. Consolas, Lucida Console, Courier New,\n"
                    "or 'Perfect DOS VGA 437' if you have installed it):",
            initialvalue=self.cfg["font_family"], parent=self)
        if fam:
            self.cfg["font_family"] = fam
            self.font.configure(family=fam)
            self.save_config()
            self.fit_font()

    # ------------------------------------------------------------ rendering
    def tag_for(self, attr):
        if attr == DEF:
            return None
        name = self.tag_cache.get(attr)
        if name is None:
            name = f"a{len(self.tag_cache)}"
            self.tag_cache[attr] = name
            self.configure_tag(attr, name)
        return name

    def configure_tag(self, attr, name):
        fg, bg, bold, rev = attr
        f = (VGA_BRIGHT if bold else VGA_NORMAL)[fg] if fg is not None else \
            ("#ffffff" if bold else self.cfg["fg"])
        b = PAL[bg] if bg is not None else TERM_BG
        if rev:
            f, b = b, f
        self.text.tag_configure(name, foreground=f, background=b)
        self.text.tag_raise("sel")

    def runs(self, cells):
        out = []
        for ch, attr in cells:
            if out and out[-1][1] == attr:
                out[-1][0].append(ch)
            else:
                out.append(([ch], attr))
        return [("".join(chars), attr) for chars, attr in out]

    def render_line(self, i):
        emu = self.emu
        cells = list(emu.lines[i])
        segs = []
        if i == emu.cy and self.buf and not self.password_mode:
            pos = emu.cx + (1 if emu.wrap else 0)
            if len(cells) < pos:
                cells.extend([BLANK] * (pos - len(cells)))
            segs = self.runs(cells[:pos]) + [(self.buf, "typed")] + self.runs(cells[pos:])
        else:
            while cells and cells[-1] == BLANK:
                cells.pop()
            segs = self.runs(cells)
        ln = i + 1
        self.text.delete(f"{ln}.0", f"{ln}.end")
        for chunk, attr in segs:
            tag = "typed" if attr == "typed" else self.tag_for(attr)
            self.text.insert(f"{ln}.end", chunk, tag or ())

    def refresh_view(self):
        """Bring the Text widget in line with the emulator's screen model."""
        emu, text = self.emu, self.text
        at_bottom = text.yview()[1] > 0.995
        text.configure(state="normal")
        if emu.trimmed:
            n, emu.trimmed = emu.trimmed, 0
            text.delete("1.0", f"{n + 1}.0")
            if self.overlay_line is not None:
                self.overlay_line -= n
                if self.overlay_line < 0:
                    self.overlay_line = None
        total = len(emu.lines)
        have = int(text.index("end-1c").split(".")[0])
        if have < total:
            text.insert("end", "\n" * (total - have))
        elif have > total:
            text.delete(f"{total}.end", "end-1c")
        want = emu.cy if (self.buf and not self.password_mode) else None
        dirty = set(emu.dirty)
        emu.dirty.clear()
        if self.overlay_line is not None and self.overlay_line != want:
            dirty.add(self.overlay_line)
        if want is not None:
            dirty.add(want)
        self.overlay_line = want
        for i in dirty:
            if 0 <= i < total:
                self.render_line(i)
        text.configure(state="disabled")
        if at_bottom:
            text.see("end")

    def local(self, msg, attr=A_WHITE):
        """Print a client-side message (not from the server)."""
        prefix = "\r\n" if self.emu.cx > 0 else ""
        saved = self.emu.attr
        self.emu.attr = attr
        self.emu.feed(prefix + msg + "\r\n", record=False)
        self.emu.attr = saved

    # ------------------------------------------------------------ keyboard
    def on_key(self, e):
        ks, ctrl = e.keysym, e.state & 0x4
        if e.state & 0x20000:             # Alt: let menu accelerators work
            return None
        if ctrl:
            if ks.lower() == "v":
                self.paste()
                return "break"
            return None                    # Ctrl+C etc. keep default behaviour
        if ks in KEYPAD and not self.buf:
            self.run_command(KEYPAD[ks])
            return "break"
        if ks in ("Return", "KP_Enter"):
            self.submit()
        elif ks == "BackSpace":
            self.set_buf(self.buf[:-1])
        elif ks == "Escape":
            self.set_buf("")
        elif ks == "Up":
            self.history_nav(-1)
        elif ks == "Down":
            self.history_nav(1)
        elif e.char and e.char.isprintable():
            self.set_buf(self.buf + e.char)
        return "break"

    def set_buf(self, new):
        self.buf = new
        self.refresh_view()
        self.text.see("end")

    def history_nav(self, step):
        if not self.history:
            return
        self.hist_pos = max(0, min(len(self.history), self.hist_pos + step))
        self.set_buf(self.history[self.hist_pos] if self.hist_pos < len(self.history) else "")

    def submit(self):
        line, self.buf = self.buf, ""
        if line.strip() and not self.password_mode:
            self.history.append(line)
        self.hist_pos = len(self.history)
        self.run_command(line)

    def run_command(self, line):
        """Echo a command into the terminal and send it to the server."""
        if not self.sock:
            self.local("[Not connected]", A_RED)
        else:
            saved = self.emu.attr
            self.emu.attr = A_WHITE
            self.emu.feed(("\r\n" if self.password_mode else line + "\r\n"), record=False)
            self.emu.attr = saved
            self.send_raw(line)
        self.refresh_view()
        self.text.see("end")

    def send_bytes(self, data):
        if self.sock:
            try:
                self.sock.sendall(data)
            except OSError:
                pass

    def send_raw(self, line):
        try:
            data = line.encode(self.cfg["encoding"], errors="replace").replace(b"\xff", b"\xff\xff")
            self.sock.sendall(data + b"\r\n")
            self.sent += 1
            if line.strip().lower() in DIRS:
                self.moves += 1
        except OSError as e:
            self.local(f"[Send failed: {e}]", A_RED)

    def send_dialog(self):
        cmd = simpledialog.askstring("Send Command", "Command:", parent=self)
        if cmd:
            self.run_command(cmd)

    # ------------------------------------------------------------ clipboard / misc
    def copy_sel(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.text.get("sel.first", "sel.last"))
        except tk.TclError:
            pass

    def paste(self):
        try:
            data = self.clipboard_get()
        except tk.TclError:
            return
        parts = data.replace("\r\n", "\n").split("\n")
        for part in parts[:-1]:
            self.buf += "".join(c for c in part if c.isprintable())
            self.submit()
        self.set_buf(self.buf + "".join(c for c in parts[-1] if c.isprintable()))

    def clear(self):
        self.emu.clear_all()
        self.overlay_line = None
        self.refresh_view()

    def save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("Text files", "*.txt")])
        if path:
            Path(path).write_text(self.text.get("1.0", "end"), encoding="utf-8")

    def pick_color(self):
        _, hex_color = colorchooser.askcolor(initialcolor=self.cfg["fg"], title="Default text colour")
        if hex_color:
            self.cfg["fg"] = hex_color
            self.text.configure(fg=hex_color)
            for attr, name in self.tag_cache.items():
                self.configure_tag(attr, name)
            self.save_config()

    def character_dialog(self):
        name = simpledialog.askstring("Character", "Character name:",
                                      initialvalue=self.cfg["name"], parent=self)
        if name:
            self.cfg["name"] = name
            cls = simpledialog.askstring("Character", "Class:",
                                         initialvalue=self.cfg["cls"], parent=self)
            if cls:
                self.cfg["cls"] = cls
            self.save_config()
            self.update_titles()

    def set_encoding(self):
        self.cfg["encoding"] = self.enc_var.get()
        if self.parser:
            self.parser.set_encoding(self.cfg["encoding"])
        self.save_config()

    # ------------------------------------------------------------ status bar
    def build_status(self):
        bar = tk.Frame(self, bg=BAR_BG, bd=1, relief="groove")
        bar.pack(side="bottom", fill="x")

        self.ind = tk.Canvas(bar, width=18, height=18, bg=BAR_BG, highlightthickness=0)
        self.ind.pack(side="left", padx=(6, 4), pady=2)
        self.ind_box = self.ind.create_rectangle(3, 3, 15, 15, fill="#cc0000", outline="#600000")

        def seg(width=None, **kw):
            opts: Dict[str, Any] = {"width": width} if width else {}
            return tk.Label(bar, bg=BAR_BG, anchor="w", font=("Segoe UI", 9), padx=6, bd=0,
                            **opts, **kw)

        def sep():
            tk.Frame(bar, bg="#a0a0a0", width=1).pack(side="left", fill="y", pady=3)

        self.lbl_name = seg(12, text="")
        self.lbl_name.pack(side="left")
        sep()
        self.hp_canvas = tk.Canvas(bar, width=90, height=14, bg="#000000",
                                   highlightthickness=1, highlightbackground="#808080")
        self.hp_canvas.pack(side="left", padx=8)
        self.hp_fill = self.hp_canvas.create_rectangle(0, 0, 0, 14, fill="#00c000", outline="")
        sep()
        self.lbl_target = seg(14, text="Nothing")
        self.lbl_target.pack(side="left")
        sep()
        self.lbl_mode = seg(text="Not connected")
        self.lbl_mode.pack(side="left", fill="x", expand=True)
        sep()
        self.lbl_rate = seg(10, text="? k/hr")
        self.lbl_rate.pack(side="left")
        sep()
        self.lbl_moves = seg(7, text="M:0")
        self.lbl_moves.pack(side="left")

    def set_hp_bar(self):
        frac = 0 if not self.max_hp else max(0.0, min(1.0, self.hp / self.max_hp))
        self.hp_canvas.coords(self.hp_fill, 0, 0, int(90 * frac), 14)
        color = "#00c000" if frac > 0.5 else "#d0a000" if frac > 0.25 else "#d00000"
        self.hp_canvas.itemconfig(self.hp_fill, fill=color)

    # ------------------------------------------------------------ stats panel
    def toggle_stats_menu(self):
        self.stats_var.set(not self.stats_var.get())
        self.toggle_stats()

    def toggle_stats(self):
        if self.stats_var.get():
            self.stats_panel.pack(side="right", fill="y", before=self.term_area)
        else:
            self.stats_panel.pack_forget()

    def reset_session(self):
        self.t0 = None
        self.exp_start = self.exp_now = None
        self.hits, self.misses = [], 0
        self.moves = self.sent = self.lines_in = 0
        self.hp = self.max_hp = self.mana = 0
        self.tail = ""
        self.target = "Nothing"

    def reset_combat(self):
        self.hits, self.misses = [], 0
        self.refresh_stats()

    def combat_summary(self):
        n = len(self.hits)
        tot = n + self.misses
        hit_pct = f"{100 * n // tot}%" if tot else "?"
        miss_pct = f"{100 * self.misses // tot}%" if tot else "?"
        minmax = f"{min(self.hits)}-{max(self.hits)}" if n else "?"
        avg = f"{sum(self.hits) / n:.1f}" if n else "?"
        return miss_pct, hit_pct, minmax, avg, sum(self.hits)

    def copy_combat(self):
        miss, hit, minmax, avg, total = self.combat_summary()
        self.clipboard_clear()
        self.clipboard_append(f"Miss {miss} | Hit {hit} | Min-Max {minmax} | Avg {avg} | Total {total}")

    def refresh_stats(self):
        dur = int(time.time() - self.t0) if self.t0 else 0
        made = (self.exp_now - self.exp_start) if self.exp_start is not None else None
        rate = "? k/hr"
        if made and dur >= 30:
            rate = f"{made / (dur / 3600) / 1000:.1f} k/hr"
        miss, hit, minmax, avg, total = self.combat_summary()
        self.stats_panel.update_values({
            "dur": f"{dur // 3600:02d}:{dur % 3600 // 60:02d}:{dur % 60:02d}",
            "made": str(made) if made is not None else "?",
            "rate": rate,
            "miss": miss, "hit": hit, "minmax": minmax, "avg": avg, "total": str(total),
            "moves": str(self.moves), "sent": str(self.sent), "lines": str(self.lines_in),
            "hpma": f"{self.hp} / {self.mana}" if self.max_hp or self.hp else "?",
        })
        self.lbl_rate.config(text=rate)
        self.lbl_moves.config(text=f"M:{self.moves}")
        self.lbl_target.config(text=self.target[:14])
        self.set_hp_bar()

    def tick(self):
        if self.sock:
            self.refresh_stats()
        self.after(1000, self.tick)

    def track(self, plain):
        """Parse incoming text (escape codes already removed) for the stats panel."""
        data = self.tail + plain
        lines = data.split("\n")
        self.tail = lines[-1]
        for ln in lines[:-1]:
            ln = ln.strip()
            self.lines_in += 1
            m = DMG_RE.match(ln)
            if m:
                self.hits.append(int(m.group(2)))
                self.target = m.group(1)
            elif MISS_RE.search(ln):
                self.misses += 1
            elif "Combat Off" in ln:
                self.target = "Nothing"
            m = EXP_RE.search(ln)
            if m:
                self.exp_now = int(m.group(1))
                if self.exp_start is None:
                    self.exp_start = self.exp_now
            m = MAXHP_RE.search(ln)
            if m:
                self.max_hp = max(self.max_hp, int(m.group(1)))
        last = None
        for last in HP_RE.finditer(data):
            pass
        if last:
            self.hp = int(last.group(1))
            self.mana = int(last.group(2) or 0)
            self.max_hp = max(self.max_hp, self.hp)
        self.refresh_stats()

    # ------------------------------------------------------------ networking
    def connect_dialog(self):
        default = "%s:%s" % tuple(self.cfg["recent"][0]) if self.cfg["recent"] else "localhost:23"
        target = simpledialog.askstring("Connect", "Host[:port]", initialvalue=default, parent=self)
        if not target:
            return
        host, _, port = target.strip().partition(":")
        try:
            self.connect(host, int(port or 23))
        except ValueError:
            messagebox.showerror("Connect", "Port must be a number.")

    def connect(self, host, port):
        self.disconnect(quiet=True)
        self.local(f"Connecting to {host}:{port} ...", A_CYAN)
        self.refresh_view()
        self.lbl_mode.config(text=f"Connecting to {host}:{port} ...")
        threading.Thread(target=self.net_thread, args=(host, port), daemon=True).start()

    def net_thread(self, host, port):
        try:
            sock = socket.create_connection((host, port), timeout=10)
            sock.settimeout(None)
        except OSError as e:
            self.events.put(("closed", f"Connection failed: {e}"))
            return
        self.events.put(("connected", (sock, host, port)))
        parser = TelnetParser(sock, self.events, lambda: (COLS, ROWS), self.cfg["encoding"])
        self.events.put(("parser", parser))
        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                text = parser.feed(data)
                if text:
                    self.events.put(("data", text))
        except OSError:
            pass
        self.events.put(("closed", "Connection closed by remote host.", sock))

    def set_connected_ui(self, on):
        self.ind.itemconfig(self.ind_box, fill="#00b000" if on else "#cc0000",
                            outline="#005000" if on else "#600000")
        self.lbl_mode.config(text="MANUAL: Waiting for instructions ..." if on else "Not connected")
        self.update_titles()

    def poll(self):
        changed = False
        try:
            while True:
                ev = self.events.get_nowait()
                kind, val = ev[0], ev[1]
                if kind == "data":
                    self.emu.feed(val)
                    self.track(self.emu.take_plain())
                    changed = True
                elif kind == "connected":
                    self.sock, host, port = val
                    self.connected_to = f"{host}:{port}"
                    self.reset_session()
                    self.t0 = time.time()
                    rec = [host, port]
                    self.cfg["recent"] = ([rec] + [r for r in self.cfg["recent"] if r != rec])[:10]
                    self.save_config()
                    self.refresh_recent()
                    self.set_connected_ui(True)
                elif kind == "parser":
                    self.parser = val
                elif kind == "echo":
                    self.password_mode = val
                    changed = True
                elif kind == "closed":
                    dead = ev[2] if len(ev) > 2 else None
                    if dead is not None and dead is not self.sock:
                        continue              # an old connection we already replaced
                    self.local(f"[{val}]", A_RED)
                    self.sock = self.parser = self.connected_to = None
                    self.password_mode = False
                    self.set_connected_ui(False)
                    changed = True
        except queue.Empty:
            pass
        if changed:
            self.refresh_view()
        self.after(30, self.poll)

    def disconnect(self, quiet=False):
        if self.sock:
            sock, self.sock, self.parser, self.connected_to = self.sock, None, None, None
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
            self.password_mode = False
            self.set_connected_ui(False)
            if not quiet:
                self.local("[Disconnected]", A_YELLOW)
                self.refresh_view()

    def on_close(self):
        self.disconnect(quiet=True)
        self.save_config()
        self.destroy()


if __name__ == "__main__":
    try:                                   # crisp text on high-DPI Windows screens
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    ApexForge().mainloop()
