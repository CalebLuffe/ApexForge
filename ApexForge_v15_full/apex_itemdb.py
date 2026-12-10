"""apex_itemdb.py - reads MegaMUD's binary Items.md (MDB2) for any profile. Read-only; touches nothing else.
VERIFIED against MegaMUD screenshots: id, name, weight, price (copper), AC, damage reduction (DR), class list, armour type (5/7 seen), slot code.
Weapons verified (4 screenshots): required strength, min/max damage, speed, accuracy, game max, 1H/2H blunt/sharp.   Properties (min level, magical, quality, stealth, mana, crit, backstab...) are tagged id/value pairs: verified on screenshots and MudCentral rows.   NOT DECODED: alignment, race limits, shop name, strength for armour."""
import re, struct, json, os
CLASSES = {1:"Warrior",2:"Witchunter",3:"Paladin",4:"Cleric",5:"Priest",6:"Missionary",7:"Ninja",8:"Thief",9:"Bard",10:"Gypsy",11:"Warlock",12:"Mage",13:"Druid",14:"Ranger",15:"Mystic"}  # 3-6 verified
SLOTS = {0:"weapon/other",2:"head",3:"hands",4:"finger",5:"feet",6:"arms",7:"back",8:"neck",9:"legs",10:"waist",11:"torso",12:"shield/held",14:"wrist",15:"ears/face",16:"emblem"}  # from item names
WTYPES = {0:"1-Handed Blunt",1:"2-Handed Blunt",2:"1-Handed Sharp",3:"2-Handed Sharp"}  # 0-2 verified; 3 assumed
PROPS = {135:"min_level",28:"magical",142:"hit_magical",86:"quality",116:"alter_bs",58:"crit",69:"mana",145:"mana_regen",
         43:"one_time_cast",27:"stealth",137:"shockshield_msg",72:"damaging_shield",34:"dodge",70:"spell_casting",118:"bs_dmg"}  # all seen on screenshots or MudCentral rows
_REC = re.compile(rb"([\x00-\xff]{2})(\d{1,5})\x00\x00\x00\x00\x00\x80")
def load(path):
    b = open(path, "rb").read(); out = {}
    for m in _REC.finditer(b):
        idn = int(m.group(2)); p = m.end() + 2
        if struct.unpack_from("<H", b, m.end())[0] != idn: continue
        e = b.find(b"\x00", p)
        if e < 0 or e - p > 40: continue
        n = b[p:e].decode("latin1")
        if not re.match(r"^[A-Za-z][A-Za-z' ,\-\.]{2,}$", n): continue
        u = lambda o, t="<H": struct.unpack_from(t, b, p + o)[0]
        cl = []
        for o in range(172, 190):
            v = b[p + o]
            if v == 0 or v > 15: break
            cl.append(v)
        r = dict(id=idn, name=n, weight=u(91), price=u(93, "<I"), ac=u(115) / 10, dr=u(117) / 10,
                 armour_type=b[p + 160], slot=b[p + 161], classes=cl)
        pr = {}
        for k in range(10):                      # tagged properties: ids at p+119, values at p+139
            pid = u(119 + 2 * k)
            if pid == 0: break
            pr[PROPS.get(pid, "p%d" % pid)] = u(139 + 2 * k, "<h")
        r["props"] = pr; r["level"] = pr.get("min_level", 0)
        r["shop"] = ""                           # shop that sells it (text right after the name field); blank = not sold
        sraw = b[p + 30:p + 70].split(b"\x00")[0]               # fixed 30-byte name field, then the shop name (NUL-terminated)
        if len(sraw) >= 4 and re.match(rb"^[A-Za-z][\x20-\x7e]+$", sraw): r["shop"] = sraw.decode("latin1").strip()
        r["game_max"] = b[p + 101]
        if b[p + 103:p + 105] == b"\xff\xff" and u(109) >= u(107) > 0 and r["slot"] == 0:
            r["weapon"] = dict(req_str=u(105), dmg_min=u(107), dmg_max=u(109), speed=b[p + 114], speed_raw=u(113), accuracy=u(111, "<h"),
                               wtype=WTYPES.get(b[p + 159], "?"))   # all verified on 4 screenshot weapons
        if r["ac"] > 200: r["ac"] = r["dr"] = 0          # space-padded junk
        out[idn] = r
    return out
def usable(it, cls_id): return not it["classes"] or cls_id in it["classes"]
def best(db, cls_id, slot, key="ac", n=5, level=99):
    c = [i for i in db.values() if i["slot"] == slot and usable(i, cls_id) and i["ac"] < 100 and i.get("level", 0) <= level]
    return sorted(c, key=lambda i: (-i[key], i["weight"]))[:n]
if __name__ == "__main__":
    import sys; d = load(sys.argv[1]); json.dump(d, open(sys.argv[2], "w")); print(len(d))
