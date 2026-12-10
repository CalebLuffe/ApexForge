"""Reference maps: turns the community ASCII town maps (the Winterhawk PDFs) into a room graph.
Each letter/symbol on those maps is ONE room; '-' '|' '+' join rooms east-west / north-south, '\\' '/' are diagonals.
convert_pdf() needs `pdftotext` (poppler) once; the client itself only reads the small .json files it writes."""
import json, os, re, subprocess, html, collections

CW, LH = 6.012, 11.48                     # Courier New 10pt cell size in the PDFs (points)
DIRS = {"n": (-2, 0), "s": (2, 0), "e": (0, 2), "w": (0, -2), "ne": (-2, 2), "nw": (-2, -2), "se": (2, 2), "sw": (2, -2)}
OPP = {"n": "s", "s": "n", "e": "w", "w": "e", "ne": "sw", "sw": "ne", "nw": "se", "se": "nw"}
CONNECT = set("-|+\\/:.")                  # characters that draw a link, not a room


def pdf_to_cells(path):
    """{(row, col): char} from a monospaced PDF page, using exact glyph positions."""
    out = subprocess.run(["pdftotext", "-bbox-layout", path, "-"], capture_output=True, text=True, check=True).stdout
    words = re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="[\d.]+">(.*?)</word>', out)
    y0 = min(float(w[1]) for w in words) if words else 0.0
    cells = {}
    for x, y, t in words:
        r = round((float(y) - y0) / LH); c = round(float(x) / CW)
        for i, ch in enumerate(html.unescape(t)): cells[(r, c + i)] = ch
    return cells


def build(cells):
    """Room graph from the character grid.
    Rooms = single symbols (letters, digits, * $ # @ ...). Words of 2+ letters in a row are labels, not rooms.
    Links: '-' ':' '.' between rooms side by side; '|' between rooms above/below; '+' joins whichever opposite sides hold rooms;
    '\\' and '/' are diagonals; two rooms stacked directly on each other are joined too (the maps use both styles)."""
    def ch(r, c): return cells.get((r, c), " ")
    LINK = set("-|\\/+:.()")
    rooms = {}
    for (r, c), v in cells.items():
        if v == " " or v in LINK: continue
        left, right = ch(r, c - 1), ch(r, c + 1)
        if (left.isalnum() or right.isalnum()) and not (left in LINK or right in LINK) and (left.isalnum() or right.isalnum()): continue   # inside a word: a label
        rooms[(r, c)] = v
    # a run like "S-I-L-V" has '-' between letters so those stay rooms; a bare run like "Island" was dropped above
    edges = collections.defaultdict(dict)
    def link(a, d, b):
        if a != b: edges[a][d] = b; edges[b][OPP[d]] = a
    for (r, c), v in rooms.items():
        if ch(r, c + 1) in "-:.+(" and (r, c + 2) in rooms: link((r, c), "e", (r, c + 2))
        if ch(r + 1, c) in "|+" and (r + 2, c) in rooms: link((r, c), "s", (r + 2, c))
        if (r + 1, c) in rooms: link((r, c), "s", (r + 1, c))
        if ch(r + 1, c + 1) == "\\" and (r + 2, c + 2) in rooms: link((r, c), "se", (r + 2, c + 2))
        if ch(r + 1, c - 1) == "/" and (r + 2, c - 2) in rooms: link((r, c), "sw", (r + 2, c - 2))
    return rooms, edges, 0


def legend(cells):
    """'$:Bank of Godfrey' style lines at the left edge."""
    out = {}
    rows = collections.defaultdict(dict)
    for (r, c), v in cells.items(): rows[r][c] = v
    for r, d in rows.items():
        line = "".join(d.get(c, " ") for c in range(0, 28))
        m = re.match(r"^\s*(\S):\s*(.+?)\s*$", line)
        if m: out.setdefault(m.group(1), []).append(m.group(2))
    return out


def convert_pdf(pdf, out_json=None):
    cells = pdf_to_cells(pdf); rooms, edges, par = build(cells)
    data = {"source": os.path.basename(pdf), "rooms": [[r, c, v] for (r, c), v in sorted(rooms.items())],
            "edges": [[a[0], a[1], d, b[0], b[1]] for a, ex in edges.items() for d, b in ex.items() if d in ("e", "s", "se", "sw")],
            "legend": legend(cells), "row_parity": par}
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f: json.dump(data, f)
    return data


NEED_WORDS = re.compile(r"\b(required|must|ticket|search|manhole|portal|key|talisman|amulet|rope|grapple|harness|skiff|boat|raft|canoe|torch|lantern|pass|ticket|boots|mask|ring|hold up|go [a-z]+)\b", re.I)


def convert_text(path, out_json=None):
    """Plain-text ASCII maps (the mudinfo.net kind): a legend block ('R - Main Road') in the top-left, then the map, where '*' and letters are rooms."""
    with open(path, encoding="utf-8", errors="replace") as f: lines = f.read().replace("\r", "").split("\n")
    leg, cells, legend_cols = {}, {}, 0
    body = [l for l in lines if re.search(r"\S - \S", l) and not re.match(r"^\S - ", l)]
    spaced = len(body) > 5 and sum(len(re.findall(r"\S - \S", l)) for l in body) > sum(len(re.findall(r"[*A-Za-z#$%&@!?]-[*A-Za-z#$%&@!?]", l)) for l in lines)
    if spaced:                                    # the 'Silvermere' style: rooms four columns apart ('* - *') in a box, legend underneath
        for l in lines:
            m = re.match(r"^(\S) - (.+?)\s*$", l)
            if m: leg[m.group(1)] = m.group(2).strip()
        for r, l in enumerate(lines):
            if re.match(r"^\S - ", l) or l.startswith(("+-", "==")): continue
            l = l.rstrip()
            if l.startswith("|"): l = " " + l[1:]
            if l.endswith("|"): l = l[:-1] + " "
            for c, ch in enumerate(l):
                if ch != " ": cells[(r, c // 2)] = ch
        rooms, edges, par = build(cells)
        data = {"source": os.path.basename(path), "rooms": [[r, c, v] for (r, c), v in sorted(rooms.items())],
                "edges": [[a[0], a[1], d, b[0], b[1]] for a, ex in edges.items() for d, b in ex.items() if d in ("e", "s", "se", "sw")],
                "legend": {k: [v] for k, v in leg.items()}, "row_parity": par, "needs": {k: v for k, v in leg.items() if NEED_WORDS.search(v)}, "style": "spaced"}
        if out_json:
            with open(out_json, "w", encoding="utf-8") as f: json.dump(data, f)
        return data
    for r, l in enumerate(lines[:40]):
        m = re.match(r"^\s{1,4}(\S) - (.+?)(?:\s{3,}|$)", l)
        if m: leg[m.group(1)] = m.group(2).strip(); legend_cols = max(legend_cols, l.find(m.group(2)) + len(m.group(2)))
    for r, l in enumerate(lines):
        if l.startswith("=="): continue
        for c, ch in enumerate(l):
            if ch != " " and not (r < 40 and c < legend_cols + 3 and leg): cells[(r, c)] = ch
    rooms, edges, par = build(cells)
    data = {"source": os.path.basename(path), "rooms": [[r, c, v] for (r, c), v in sorted(rooms.items())],
            "edges": [[a[0], a[1], d, b[0], b[1]] for a, ex in edges.items() for d, b in ex.items() if d in ("e", "s", "se", "sw")],
            "legend": {k: [v] for k, v in leg.items()}, "row_parity": par,
            "needs": {k: v for k, v in leg.items() if NEED_WORDS.search(v)}}          # legend lines that name something you must carry or do
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f: json.dump(data, f)
    return data


class RefMap:
    def __init__(s, data):
        s.rooms = {(r, c): v for r, c, v in data["rooms"]}; s.legend = data.get("legend", {}); s.edges = collections.defaultdict(dict)
        for r, c, d, r2, c2 in data["edges"]:
            a, b = (r, c), (r2, c2); s.edges[a][d] = b; s.edges[b][OPP[d]] = a
    @staticmethod
    def load(path):
        with open(path, encoding="utf-8") as f: return RefMap(json.load(f))
    def exits(s, pos): return set(s.edges.get(pos, {}))
    def walk(s, pos, cmds):
        """Follow commands on the map. Returns (final position, index of the first step the map doesn't have or None)."""
        for i, c in enumerate(cmds):
            nxt = s.edges.get(pos, {}).get(c)
            if nxt is None: return pos, i
            pos = nxt
        return pos, None
    def route(s, a, b):
        import heapq
        dist = {a: 0}; prev = {}; h = [(0, a)]
        while h:
            d, u = heapq.heappop(h)
            if u == b:
                out = []
                while u in prev: u, c = prev[u]; out.append(c)
                return out[::-1]
            if d > dist.get(u, 1e9): continue
            for c, v in s.edges.get(u, {}).items():
                if d + 1 < dist.get(v, 1e9): dist[v] = d + 1; prev[v] = (u, c); heapq.heappush(h, (d + 1, v))
        return None
    def find(s, ch): return [p for p, v in s.rooms.items() if v == ch]


# ---------------------------------------------------------------- aligning a real walk (from a captured log) onto a reference map
CARD = {"north": "n", "south": "s", "east": "e", "west": "w", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw"}
MOVES = {"n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west", "northeast", "northwest", "southeast", "southwest"}
MOVE_SHORT = dict(CARD); MOVE_SHORT.update({k: k for k in ("n", "s", "e", "w", "ne", "nw", "se", "sw")})
PROMPT = re.compile(r"^\[HP=-?\d+(?:/MA=\d+)?\]:\s*(.*)$")


def exits_set(text):
    out = set()
    for part in text.replace(".", "").split(","):
        w = part.strip().lower().split()
        if w and w[-1] in CARD: out.add(CARD[w[-1]])
        elif w and w[-1] in MOVE_SHORT and w[-1] in DIRS: out.add(w[-1])
    return out


def parse_walk(text):
    """[(title, exits_set, move_used_to_get_here or None)] from a captured game log. Looks (`l n`) are skipped; any other command breaks the chain."""
    lines = text.replace("\r", "").split("\n")
    rooms = []; last_cmd = None; block = []; after = False
    JUNK = ("You ", "Your ", "The room", "There ", "A ", "An ", "It ", "[HP", "Also here", "Exp:", "Wealth", "Encumbrance", "Name:")
    def cmd_of(ln):
        s_ = ln.strip().lower()
        return s_ if (0 < len(s_) <= 14 and re.fullmatch(r"[a-z0-9 ]+", s_) and ln == ln.lstrip()) else None
    for ln in lines:
        pm = PROMPT.match(ln)
        if pm:                                   # "[HP=..]:cmd" : a prompt, possibly with the typed command after it
            c = pm.group(1).strip().lower()
            if c: last_cmd = c
            block = []; after = False; continue
        if not ln.strip(): block = []; after = False; continue
        if ln.startswith("Obvious exits:"):
            title = None
            for cand in block:
                t = cand.strip()
                if t and cand == cand.lstrip() and not t.startswith(JUNK) and t[0].isupper() and len(t) <= 50 and not t.endswith("!"):
                    title = t; break
            peek = bool(last_cmd) and last_cmd.split()[0] in ("l", "look")
            if title and not peek: rooms.append((title, exits_set(ln[14:]), MOVE_SHORT.get(last_cmd) if last_cmd else None))
            block = []; last_cmd = None if not peek else last_cmd; after = True; continue
        if after: 
            c = cmd_of(ln)
            if c is not None and (c in MOVES or c.split()[0] in ("l", "look", "i", "sea", "bash", "open", "use", "sys", "u", "d")): after = False; last_cmd = c; block = []
            continue
        c = cmd_of(ln)
        if c is not None and not block: last_cmd = c; continue
        block.append(ln)
    return rooms


def runs_from(rooms, min_len=4):
    out, cur = [], []
    for t, ex, mv in rooms:
        if mv in MOVE_SHORT.values() and cur: cur.append((t, ex, mv))
        else:
            if len(cur) >= min_len: out.append(cur)
            cur = [(t, ex, None)]
    if len(cur) >= min_len: out.append(cur)
    return out


def align(refmap, run, strict=True):
    """All placements of a walk (list of (title, exits, move)) on the map: [[pos...]]."""
    found = []
    def ok(pos, ex):
        mine = refmap.exits(pos) & set(DIRS)
        return mine == ex if strict else (mine <= ex and len(ex - mine) <= 1)
    def go(i, pos, path):
        if len(found) > 20: return
        if i == len(run): found.append(path); return
        _t, ex, mv = run[i]
        if not ok(pos, ex): return
        if i + 1 < len(run):
            nxt = refmap.edges.get(pos, {}).get(run[i + 1][2])
            if nxt is not None: go(i + 1, nxt, path + [nxt])
        else: found.append(path)
    for p in refmap.rooms:
        if ok(p, run[0][1]): go(0, p, [p])
    return found
