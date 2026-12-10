"""apex_who: the Who's-online list.

Sends 'who' (or catches it when you type it), keeps what the game printed, and picks the player names out of it. The real `who` layout has
not been logged yet, so the reading is forgiving: any line that starts with a capitalised name followed by a gap of 2+ spaces (optionally after an
alignment word) is a player; everything the game printed is also kept as 'raw' so the page can show it as it came. Send me one `who` capture
and I will tune the columns.  Login / logout messages are caught with a pattern you can change (setting who_notice).
"""
import collections, re

ALIGN = {"saint", "good", "neutral", "evil", "fiend", "seedy", "villain", "criminal", "outlaw", "lawful", "chaotic", "wicked", "benevolent"}
SKIP_RE = re.compile(r"^\s*(?:current|adventurers|alignment|name\b|title\b|total|there (?:are|is)|players?\b|in the realm|users? online|=+|-+|\*+)", re.I)
NAME_RE = re.compile(r"^\s*(?P<name>[A-Z][\w'`-]*(?: [\w'`-]+)?)(?P<rest>(?:\s{2,}.*)?)$")
TOTAL_RE = re.compile(r"\b(\d+)\s+(?:adventurers?|players?|people|characters?|users?)\b", re.I)
DEFAULT_NOTICE = (r"^(?P<n>[A-Z][\w'` -]{1,30}?) (?:has )?(?:just )?(?:(?P<in>entered|joined|logged (?:on|in)|arrived in) (?:the )?(?:Realm|game|MajorMUD)"
                  r"|(?P<out>left|exited|departed|logged (?:off|out))(?: (?:the )?(?:Realm|game|MajorMUD))?)\W*$")
MIN_GAP = 20.0


# The real BirdEnuf / MajorMUD `who` layout (from a logged capture):
#          Current Adventurers
#          ===================
#     Good Eeter hearthnbubble   -  Defender
#   Lawful MuLeFaCe              -  Elementalist
#          Shryken Nightstalker  -  Nightblade
STRICT_RE = re.compile(r"^\s+(?:(?P<al>[A-Za-z]+)\s+)?(?P<name>[A-Z][\w'`]*(?: [A-Za-z][\w'`]*)?)\s+-(?:\s+(?P<title>.*?))?\s*$")
HEAD_RE = re.compile(r"^\s*(?:current adventurers|=+\s*$|-{5,}\s*$|name\b.*title|alignment\b)", re.I)


def _entry(name, rest, line):
    return {"name": name, "first": name.split()[0].lower(), "rest": rest, "line": line.strip()}


def parse(lines):
    """-> (entries, total). entry = {'name', 'first', 'rest', 'line'}
    1. The real layout: an indented line with ' - ' after the name (alignment word optional). Only these lines count, so room titles, exits,
       monster text and anything else that arrives while 'who' is being captured can never become a 'player'.
    2. Only when no line has that shape: lines AFTER a list header (Current Adventurers / ====) with a 2+ space gap (other servers' layouts)."""
    lines = [ln.rstrip("\r\n") for ln in lines]; total = None; out = []
    for ln in lines:
        m = TOTAL_RE.search(ln)
        if m and total is None and SKIP_RE.match(ln): total = int(m.group(1))
    for ln in lines:
        if not ln.strip() or SKIP_RE.match(ln) or HEAD_RE.match(ln): continue
        m = STRICT_RE.match(ln)
        if not m: continue
        name = m.group("name"); al = (m.group("al") or "")
        if al and al.lower() not in ALIGN:                                  # 'Shryken Nightstalker' - the first word is part of the name, not an alignment
            m2 = re.match(r"^\s+([A-Z][\w'`]*(?: [A-Za-z][\w'`]*)?)\s+-(?:\s+(.*?))?\s*$", ln)
            if not m2: continue
            name = m2.group(1); title = m2.group(2) or ""
        else: title = m.group("title") or ""
        if len(name) < 2 or name.lower() in ("you", "the", "a", "an"): continue
        out.append(_entry(name, title.strip(), ln))
    if out: return out, total
    seen_head = False
    for ln in lines:
        if HEAD_RE.match(ln) and ln.strip(): seen_head = True; continue
        if not seen_head or not ln.strip() or SKIP_RE.match(ln): continue
        words = ln.split()
        ln2 = ln.strip()[len(words[0]):].lstrip() if words and words[0].lower() in ALIGN and len(words) > 1 else ln
        m = NAME_RE.match(ln2)
        if not m or not m.group("rest").strip(): continue                  # a bare capitalised line is a room title, not a player
        name = m.group("name").strip()
        if len(name) < 2 or name.lower() in ("you", "the", "a", "an"): continue
        out.append(_entry(name, re.sub(r"\s{2,}", "  ", m.group("rest").strip()), ln))
    return out, total


class Who:
    def __init__(s, eng):
        s.e = eng; s.entries = []; s.total = None; s.raw = []; s.when = None; s.cap = None; s.last_req = -1e9
        s.notices = collections.deque(maxlen=40); s.version = 0; s._notice_re = None; s._notice_src = None

    # ------------------------------------------------------------ asking
    def request(s, t=None, by_user=False):
        e = s.e; t = e.now() if t is None else t
        if s.cap is not None and t - s.cap["t"] < 10.0: return False
        s.cap = {"t": t, "lines": [], "last": t}; s.last_req = t
        if not by_user: e.send("who")
        return True

    def on_user_command(s, line):
        if line.strip().lower() in ("who", "who all", "who a"): s.request(by_user=True)

    # ------------------------------------------------------------ reading
    def _notice(s):
        src = getattr(s.e, "who_notice", "") or DEFAULT_NOTICE
        if src != s._notice_src:
            s._notice_src = src
            try: s._notice_re = re.compile(src)
            except re.error: s._notice_re = re.compile(DEFAULT_NOTICE)
        return s._notice_re

    def feed(s, ln, t):
        c = s.cap
        if c is not None:
            if ln.strip().lower() in ("who", "who all", "who a"): return                  # the echo of the command itself
            if t - c["t"] > 0.05: c["lines"].append(ln); c["last"] = t
            return
        if not ln or ln[0].islower(): return
        m = s._notice().match(ln.strip())
        if m:
            n = m.group("n").strip(); came = bool(m.groupdict().get("in"))
            s.notices.append((t, n, came)); s.version += 1
            fr = s.is_friend(n)
            s.e.say("Who: %s %s the realm%s." % (n, "entered" if came else "left", "  (friend)" if fr else ""))
            if fr:
                try: s.e.chime()
                except Exception: pass
            if s.entries:
                first = n.split()[0].lower()
                if came and not any(x["first"] == first for x in s.entries): s.entries.append({"name": n, "first": first, "rest": "", "line": n})
                elif not came: s.entries = [x for x in s.entries if x["first"] != first]

    def tick(s, t):
        e = s.e; c = s.cap
        if c is not None:
            if (e.last_prompt > c["last"] and t - c["last"] >= 0.6 and c["lines"]) or t - c["t"] > 8.0:
                s.raw = list(c["lines"]); s.entries, s.total = parse(s.raw); s.when = t; s.cap = None; s.version += 1
                if not s.entries and s.raw: e.say("Who: I could not pick player names out of that list (%d line(s)). The raw text is on the Who page: send it to me." % len(s.raw))
            return False
        every = int(getattr(e, "who_every", 0) or 0)
        if every and t - s.last_req >= max(30, every):
            if e.last_prompt > e.last_send and t - e.last_text >= e.g_quiet and not e.fighting() and not e.monsters and t - e.last_manual > e.manual_hold:
                if s.request(t): return True
        return False

    # ------------------------------------------------------------ friends
    def friend_set(s):
        e = s.e; out = set()
        try:
            out |= {str(k).split()[0].lower() for k in (getattr(e, "party_friends", {}) or {})}
            if e.party is not None: out |= {str(k).split()[0].lower() for k in e.party.members}
        except Exception: pass
        try:                                                                   # ranks set on the Players page
            pd = getattr(e, "pdir", None)
            if pd is not None: out |= {k for k, r in pd.recs.items() if r.get("rank") in ("friend", "trusted")}
        except Exception: pass
        return out

    def is_friend(s, name): return (name or "").split()[0].lower() in s.friend_set() if name else False

    def rows(s, only_friends=False):
        fr = s.friend_set(); me = ((s.e.char.get("name") or "").split(" ")[0] or "").lower()
        out = []
        for x in s.entries:
            f = x["first"] in fr
            if only_friends and not f: continue
            out.append(("★ " if f else ("• " if x["first"] == me else "  ")) + x["name"] + (("   " + x["rest"]) if x["rest"] else ""))
        return out

    def summary(s):
        if s.when is None: return "No list yet. Press Refresh (sends 'who')."
        n = len(s.entries); fr = sum(1 for x in s.entries if x["first"] in s.friend_set())
        return "%d player%s%s%s" % (n, "" if n == 1 else "s", (" (%d friend%s)" % (fr, "" if fr == 1 else "s")) if fr else "", (", game says %d" % s.total) if s.total not in (None, n) else "")
