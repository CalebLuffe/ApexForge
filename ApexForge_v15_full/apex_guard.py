"""apex_guard: other players control what chat lines say, so chat is never allowed to act like a server message.
 * is_chat(line)  - 'Name says "..."', 'Name gossips: ...', telepaths, whispers, yells, shouts, broadcasts.
 * Guard.filter(text) - on the raw byte stream: inside a chat line every control character and every escape sequence except colours is removed,
   so a message cannot move the cursor, erase the speaker's name or redraw an earlier line (fake exits, fake monsters, fake colours).
 The engine uses is_chat() to keep chat out of triggers, scripts' waitfor, errands, stats and combat parsing."""
import re

VERBS = r"(?:says|gossips?|telepaths?|whispers?|yells?|shouts?|broadcasts?|asks|exclaims|tells|pages)"
CHAT_RE = re.compile(r"^\s*(?:\x1b\[[0-9;]*m)*[A-Za-z][\w'\-]*(?: [A-Za-z][\w'\-]*)? " + VERBS + r"\b(?: to you| to the party| to everyone)?[:,]?(?:\s|$)")
ECHO_RE = re.compile(r"^(?:You (?:say|gossip|telepath|whisper|yell|shout|broadcast)\b|--- Telepath Sent)")
CSI_KEEP = re.compile(r"\x1b\[[0-9;]*m")
CSI_ANY = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[@-Z\\-_]|\].*?(?:\x07|\x1b\\))")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1a\x1c-\x1f\x7f]")


def is_chat(ln):
    return bool(CHAT_RE.match(ln or ""))


def scrub(line):
    """One chat line without anything that can act on the screen; colour codes stay."""
    keep = []
    def hold(m): keep.append(m.group(0)); return "\ue000%d\ue001" % (len(keep) - 1)
    t = CSI_KEEP.sub(hold, line)
    t = CSI_ANY.sub("", t)
    t = CTRL.sub("", t).replace("\r", "")
    return re.sub(r"\ue000(\d+)\ue001", lambda m: keep[int(m.group(1))], t)


class Guard:
    def __init__(s): s.in_chat = False; s.n = 0
    def filter(s, text):
        if not text: return text
        if "\x1b" not in text and "\b" not in text and "\r" not in text and not s.in_chat and "\x07" not in text: 
            return text if not _has_chat(text) else s._slow(text)
        return s._slow(text)
    def _slow(s, text):
        out = []; parts = text.split("\n")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            raw = part.rstrip("\r") if not last else part; tail_cr = "\r" if (not last and part.endswith("\r")) else ""
            plain = CSI_KEEP.sub("", raw)
            chat = s.in_chat or is_chat(plain)
            if chat:
                new = scrub(raw)
                if new != raw: s.n += 1
                raw = new
            out.append(raw + tail_cr)
            s.in_chat = chat if last else False                         # a chat line still open at the end of this chunk stays guarded in the next one
        return "\n".join(out)


def _has_chat(text):
    for ln in text.split("\n"):
        if CHAT_RE.match(ln): return True
    return False
