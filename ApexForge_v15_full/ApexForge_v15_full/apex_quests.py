"""Quest journal for MajorMUD: what exists, what suits your character, what you have done.
Known quests come from the kyau.net MajorMUD quest wiki (details only where that page gives them; many are headings so far).
Your own additions and your progress live in apex_quests.json next to the settings. Nothing here sends a command."""
import json, os, re

CLASS_ITEMS = {"Mystic": "clawed gloves", "Bard": "jeweled main gauche", "Witchunter": "mithril cutlass", "Warrior": "golden battleaxe",
               "Warlock": "flametongue", "Ninja": "ebony ninjato", "Missionary": "jeweled scimitar", "Gypsy": "silver rapier",
               "Thief": "crystal shortsword", "Druid": "darkwood staff", "Paladin": "shimmering greatsword", "Ranger": "witchwood spear",
               "Priest": "platinum mace", "Cleric": "black flail", "Mage": "obsidian runestaff"}


def Q(id, name, level, where="", steps=(), reward="", needs=(), classes=None, proof=(), note=""):
    return dict(id=id, name=name, level=level, where=where, steps=list(steps), reward=reward, needs=list(needs), classes=classes,
                proof=[p.lower() for p in proof], note=note)


KNOWN = [
    Q("crypt10", "Level 10 Quest Weapon (crypt)", 10, "Tomb in the graveyard northeast of Silvermere",
      ["Go through the three crypt levels", "Pull two levers", "Find the statue and push its button", "Kill the mummy in the final room (drops the bone key)", "Use the bone key or pick the lock on the final door", "Follow your class's quest path to its spirit"],
      "Your class quest item (only the first of your class to enter) and training to level 11. The tomb closes afterwards.", ["bone key"],
      note="Class items: " + ", ".join("%s: %s" % kv for kv in sorted(CLASS_ITEMS.items()))),
    Q("align1-good", "1st Alignment Quest (Good)", 10, "Wounded messenger, Temple Halls, Silvermere",
      ["Goto wounded messenger (Temple Halls); greet wounded messenger; ask messenger mission",
       "Goto Guildmaster; greet guildmaster; ask guildmaster strangers; ask guildmaster wounded messenger",
       "Goto wounded messenger; ask wounded messenger guildmaster; ask wounded messenger accept (he gives you a letter for Annora; it is not shown in your inventory)",
       "Goto Chancellor Annora; ask Annora letter (she gives you a letter for Commander Markus; not in your inventory)",
       "Goto Commander Markus; greet Commander Markus; ask Markus letter (he gives you a box to take back to Annora; not in your inventory)",
       "Goto Chancellor Annora; ask Annora return"],
      "150K exp and a white gold quest ring (restricted to level 10)", proof=["white gold ring"],
      note="Verified by the player. Commands in order: greet / ask <name> <topic>. The letters and box do not appear in your inventory."),
    Q("align1-neutral", "1st Alignment Quest (Neutral)", 10, "Hooded traveller, Silvermere",
      ["Go through Jorah, the Grey Lord, Markus, Annora, then back to the Grey Lord"], "Black and white serpent ring", proof=["black and white serpent ring"]),
    Q("align1-evil", "1st Alignment Quest (Evil)", 10, "Nasty-looking man, Wailing Hound Tavern",
      ["Pay 100 gold to Balthazar in Rhudaur", "Kill Commander Markus and take his head and box"], "Ruby-eyed skull ring", ["100 gold"], proof=["ruby-eyed skull ring"]),
    Q("ice-sorceress", "Ice Sorceress", 15, "Frozen Caverns (Rocky Trail), then the Tower",
      ["Kill the Yeti for the glass key", "Enter the Tower, work its rooms and levers", "Unlock the door with the glass key", "Kill the Ice Sorceress", "Sit on the throne once the room is cleared"], "750k exp and +1 AC", ["glass key"]),
    Q("high-druid", "High Druid", 15, "Darkwood Forest",
      ["Run the Darkwood Ring loop: one Darkwood Ring per party member", "Pass through the arch in the grove to the tree's center (GO ARCH)", "Clear the room", "TOUCH GEM"], "750k exp and +1 Spellcasting", ["darkwood ring (one per member)"]),
    Q("magebane", "Witchunter Magebane Quest", 15, "Exotic Weapons Shop, Rhudaur",
      ["Ask the dwarven Witchunter about being a Witchunter", "Ask about the sword"], "Magebane sword", classes=["Witchunter"], note="The wiki's step 2 is missing."),
    Q("phoenix", "Phoenix Feather", 15, "Rhudaur, Silvermere, Misty Valley, Ancient Darkwood Tree, Dragon's Teeth Hills, Gnome Village, Silver River, Lava Fields",
      ["Old man in the Asylum: ask about the phoenix and prophecy", "Collect skeleton key, yellowed note (dread mystic), wire key (flesh golem), smudged paper (smuggler boss)",
       "Ask Orfeo, then Morukai, about the phoenix and barrier", "Bring Morukai: quartz (Leo the Quick), acid glands (white jelly), roots from the Earthy Cave (black orc boss), unfertilized eggs (queen ant)",
       "Buy a potion from the gnome alchemist, get a titanium fork from the inventor, take the boat with the leviathan potion, clear the path, kill the necromancer for a golden egg", "Hurl the egg into the Lake of Fire"],
      "750k exp and a phoenix feather", proof=["phoenix feather"]),
    Q("gaunt-sh", "Gaunt One See Hidden Quest", 15, note="Details not yet known."),
    Q("champion-blood", "Champion of Blood", 15, note="Details not yet known."),
    Q("align2-good", "2nd Alignment Quest (Good)", 20, "Chancellor Annora; Ironwood Forest, then the Ancient Ruins",
      ["Finish the 1st Good Quest first", "Goto Chancellor Annora; ask Annora missions (she wants the head of the demon lord Goru-Nezar)",
       "Gather a party: four or five players of level 25 or more", "Fight through the Ironwood Forest into the Ancient Ruins", "Find and kill Goru-Nezar and take his head",
       "Return to Chancellor Annora; ask annora head"],
      "A status increase and 2 million exp (restricted to level 20)", note="Needs the 1st Good Quest done. Marked done by hand: the reward is a status increase, not an item."),
    Q("align3-good", "3rd Alignment Quest (Good): Khazarad demons", 30, "Chancellor Annora; Khazarad (dwarven king Kulgar), Dragon's Teeth crater, gnome enchantress, old crypt, bottom of the mines",
      ["Finish the 2nd Good Quest first", "Goto Chancellor Annora; ask her (she sends you to the dwarven king of Khazarad)",
       "Goto King Kulgar; ask king business; ask king accept",
       "Goto Loremaster Thulgraf (down the stairs, south of the golden doors); greet lore; ask lore permission; ask lore demons",
       "Goto Champion Gudruk (temple); greet gudruk; ask gudruk demon; ask gud mithril",
       "Goto Master Smith Martok (Forge of Khazarad); greet martok; ask martok mithril",
       "Goto the gnome enchantress (Home of the Enchantress); greet ench; ask gnome demon",
       "Goto the crater in the Dragon's Teeth hills; kill the metallic monstrosity; take the meteoric shard it drops back to Khazarad",
       "Goto Martok; ask master forge (he forges a gleaming dagger from the shard)",
       "Goto the gnome enchantress; ask enchantress dagger; ask enchantress enchant (you get the enchanted dagger)",
       "Goto the spectral knight behind the old crypt; kill it with the enchanted dagger in your inventory or held (it becomes the Spirit Dagger of Goijar)",
       "Goto the bottom of the mines; kill the demon Gulgluthra with the Spirit Dagger",
       "Goto King Kulgar; ask king return (you get a chest)", "Goto Chancellor Annora; ask annora success"],
      "7.5 million exp (restricted to level 30), plus a chest from the dwarven king", note="Supplied by the player from play. Not detectable from inventory: mark done by hand. Spellings in the game text differ (Gugluthra / Gulgluthra / Gulgulthra)."),
    Q("align4-good", "4th Alignment Quest (Good): Annora's foe", 30, "Chancellor Annora; Silver River waterfall, Lost City, volcano",
      ["Needs: a flotation device (skiff, silverbark canoe or log raft), golden idol, magma amulet (behemoth hellhound hides drop it), 1 runic, king crab claw, severed dragon claw, red rock key, polished key, feathered key",
       "Goto Chancellor Annora; ask chan missions", "Go through the waterfall at the western end of the Silver River; kill the king crab; dig with the claw",
       "Goto Seher'Sahham; ask Seher'Sahham fee (have 1 runic with you)", "Go through the water portal; pick up the golden idol in the lagoon",
       "Go through the roof in the NW corner of the Lost City; goto the Gaunt One Messenger; greet messenger",
       "Goto Gaunt One Elder; greet elder; ask elder agreed", "Goto the Aged Earth Dragon; kill him", "Goto Gaunt One Elder; ask elder claw",
       "Goto the volcano; kill the red demonling, the lesser efreeti and the dark phoenix", "Goto Chancellor Annora; ask chan foe"],
      "A cloak and 2 million exp", needs=["golden idol", "magma amulet", "runic", "king crab claw", "severed dragon claw", "red rock key", "polished key", "feathered key"],
      note="Supplied by the player. The level was not stated: 30 is a guess. Mark done by hand."),
    Q("align5-good", "5th Alignment Quest (Good): Module 9, the Dark Mage", 50, "Chancellor Annora; Arlysia (Pastor Landor, white oak forest, graveyard, library), Zanthus's lair",
      ["Goto Chancellor Annora; ask chan missions (travel to Arlysia via the gypsy encampment near Orfeo's Inn: the normal road is blocked)",
       "Find Pastor Landor in Arlysia; ask pas annora",
       "Find the Ghost of Justice Darkbane (centre of the white oak forest in the north, reached over the lake); ask gho pastor landor",
       "Kill Ozrinom in the Arlysian graveyard mausoleum (find a statue on each of the first two floors, then the centre of the bottom floor); tip over his coffin to take the gem",
       "Return to Pastor Landor; ask pas gem (he is dying and tells you to take the gem to the hermit)",
       "Find the old hermit in front of the library; ask old gift (he gives you a jagged bone key; ask him again if you lose it)",
       "Open the library; stay out of the Inner Sanctum; kill the Rotting Beholder; grab its eye and tongue",
       "Find the old man Maxmillion; ask old; ask old prophecy; ask old dark fold; ask old portal (it takes you to the dark apprentice's island)",
       "Find the Hideous Face; place eye in socket; place tongue in hole (it becomes a mirror)",
       "Go portal; find the dragon; kill the dragon and the ancient tapestry (it becomes a shredded tapestry); go tapestry when ready for the mage",
       "Kill the Dark Mage (4,000,000 exp). Rest up, enter the yellow portal, kill Zanthus the Lich (4,000,000 exp)",
       "Go portal once more: you see the vision of the dark city and the Timelord, then end up at a Pier with a boatman",
       "Goto Chancellor Annora; ask chan knowledge"],
      "A quest weapon or spells from the vaults (the source text says '175 million'), plus 8,000,000 exp from the two kills (restricted to level 50)", needs=["jagged bone key"],
      note="Supplied by the player from play. Spellings differ in the text (Lander/Landor). Mark done by hand."),
    Q("bishop", "The Bishop's Quest", 20, "The bishop; the Champion of Blood (and the shadowy healer nearby)",
      ["Gather a group of about half a dozen characters of level 20 or so (a level 6 group will not manage it)",
       "Kill the Champion of Blood: when he dies a greater hellion bursts out of his corpse, and you have to kill that too",
       "Take the golden chalice and the glowing red amulet he drops",
       "Return the golden chalice to the bishop",
       "Optional: the glowing red amulet opens a room north of the dark wizard, with a massive chest (lots of cash and some good items)"],
      "750K exp, +3 accuracy, a jade amulet (casts cure poison) and white satin gloves (casts major healing)",
      proof=["jade amulet", "white satin gloves"],
      note="Supplied by the player. Killing the shadowy healer alone does not solve it. Level and bishop location are not stated (20 is the suggested group level)."),
    Q("fungus-entrance", "Entrance to Fungus Forest (secret route)", 1, "Culthouse, lower level (the hellhounds)",
      ["Go to the lower level of the culthouse where the hellhounds are; at the dead end all the way south (only a north exit) type: push stone",
       "Go east 2 rooms; type: push button",
       "Take the staircase down to the room with NE and NW exits (2 rooms back from the gate at the end of the stairs)",
       "Search south here until an exit appears; go south (dark warriors) and pull the lever; search north to get out",
       "Follow the staircase down 2 more rooms to the gate (now open); go through the gate into the Fungus Forest"],
      "Access to the Fungus Forest", note="Supplied by the player. A route, not a reward quest: mark done by hand. Level is not stated."),
    Q("align2-other", "2nd Alignment Quest (Neutral / Evil)", 20, note="Details not yet known."),
    Q("sunstone", "Sunstone Wristband Quest", 20, note="Details not yet known.", proof=["sunstone wristband"]),
    Q("wererat", "Apparatus Quest (Wererat)", 25, note="Details not yet known."),
    Q("align3-other", "3rd Alignment Quest (Neutral / Evil)", 30, note="Details not yet known."),
    Q("red-dragon", "Adult Red Dragon Quest", 35, note="Details not yet known."),
    Q("white-dragon", "White Dragon Gear", 35, note="Details not yet known."),
    Q("align4-other", "4th Alignment Quest (Neutral / Evil)", 40, note="Details not yet known."),
    Q("acid-tempest", "Druid Acid Tempest", 40, classes=["Druid"], note="Details not yet known."),
    Q("azure-shamshir", "Missionary Azure Shamshir / Cobra Earrings", 40, classes=["Missionary"], note="Details not yet known."),
    Q("merciful-grace", "Priest Merciful Grace", 40, classes=["Priest"], note="Details not yet known."),
    Q("mystic-forms", "Mystic Forms Quest", 40, classes=["Mystic"], note="Details not yet known."),
    Q("black-dragon", "Black Dragon Gear", 40, note="Details not yet known."),
    Q("dragons45", "Green, Red and Blue Dragon Gear", 45, note="Details not yet known."),
    Q("magma-blast", "Mage Magma Blast", 45, classes=["Mage"], note="Details not yet known."),
    Q("align5-other", "5th Alignment Quest (Neutral / Evil)", 50, note="Details not yet known."),
    Q("zanthus", "Zanthus the Lich", 50, note="Details not yet known."),
    Q("drakas-blade", "Witchunter Draka's Blade", 50, classes=["Witchunter"], note="Details not yet known."),
    Q("darkbane", "Darkbane Quest", 50, classes=["Paladin", "Warrior", "Missionary"], note="Details not yet known."),
    Q("meditate", "Meditate Quest (ability)", 20, "Dhelvanen, White Corridor, under the Black House",
      ["Greet Dhelvanen", "Collect 50 black diamonds (run the nanati loop in the White Corridor)", "Return, ask about the reward, return again"], "5k exp and meditate", ["50 black diamonds"],
      note="Level 20 Druid, Mage, Priest; 23 Cleric, Gypsy, Missionary; 27 Bard, Paladin, Ranger."),
    Q("smash", "Smash Quest (ability)", 20, "Aldreth, Tree House, Darkwood Forest",
      ["Visit Aldreth", "Collect 50 orc-heads (Orc Training Ground loop, Goblin Caves)", "Give them to him for a quest token", "Return the token"], "Smash", ["50 orc-heads"],
      note="Level 20 Witchunter; 22 Ranger, Warrior; 25 Battlemage, Paladin; 27 Cleric, Warlock."),
    Q("perfect-stealth", "Perfect Stealth Quest (ability)", 1, note="Details not yet known."),
    Q("guildmaster", "Guildmaster Quest (repeatable)", 1, note="Details not yet known."),
    Q("summoning-bone", "Summoning Bone Quest (repeatable)", 1, note="Details not yet known."),
]

# ability quests have class-specific level gates (from the wiki)
ABILITY_LEVELS = {"meditate": {"Druid": 20, "Mage": 20, "Priest": 20, "Cleric": 23, "Gypsy": 23, "Missionary": 23, "Bard": 27, "Paladin": 27, "Ranger": 27},
                  "smash": {"Witchunter": 20, "Ranger": 22, "Warrior": 22, "Warlock": 27, "Cleric": 27, "Paladin": 25}}
STATES = ("todo", "doing", "done")


class Quests:
    def __init__(s, path=""):
        s.path = path; s.state = {}; s.custom = []; s.notes = {}; s.dirty = False
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            s.state = {k: v for k, v in d.get("state", {}).items() if v in STATES}; s.notes = dict(d.get("notes", {}))
            s.custom = [q for q in d.get("custom", []) if isinstance(q, dict) and q.get("name")]
        except Exception: pass

    def all(s):
        out = list(KNOWN)
        for i, q in enumerate(s.custom):
            out.append(Q(q.get("id") or "custom%d" % i, q["name"], int(q.get("level", 1) or 1), q.get("where", ""), q.get("steps", []), q.get("reward", ""), q.get("needs", []), q.get("classes"), q.get("proof", []), q.get("note", "")))
        return out

    def get(s, qid): return next((q for q in s.all() if q["id"] == qid), None)
    def status(s, qid): return s.state.get(qid, "todo")

    def set(s, qid, st):
        if st not in STATES: return
        if st == "todo": s.state.pop(qid, None)
        else: s.state[qid] = st
        s.dirty = True; s.save()

    def add_custom(s, name, level=1, where="", steps=(), reward="", note=""):
        s.custom.append(dict(name=name, level=int(level), where=where, steps=list(steps), reward=reward, note=note, id="custom%d" % (len(s.custom) + 1)))
        s.dirty = True; s.save()

    def eligible(s, q, level, cls):
        if q["classes"] and cls and cls not in q["classes"]: return False
        need = ABILITY_LEVELS.get(q["id"], {}).get(cls) if q["id"] in ABILITY_LEVELS else None
        return (level or 0) >= (need if need else q["level"])

    def detect(s, owned, level, cls):
        """owned = lower-case names of everything carried or worn. Marks a quest done when its proof item (or your class's level-10 item) is there. Returns the names newly marked."""
        got = []; owned = {o.lower() for o in owned}
        for q in s.all():
            if s.status(q["id"]) == "done": continue
            proof = list(q["proof"])
            if q["id"] == "crypt10" and cls in CLASS_ITEMS: proof = [CLASS_ITEMS[cls]]
            if any(p in owned for p in proof): s.set(q["id"], "done"); got.append(q["name"])
        return got

    def save(s):
        if not s.path: return
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"state": s.state, "notes": s.notes, "custom": s.custom}, fh, indent=1)
            os.replace(tmp, s.path); s.dirty = False
        except Exception: pass

    def describe(s, q):
        lines = [q["name"], "Level %s%s" % (q["level"], ("  |  " + "/".join(q["classes"])) if q["classes"] else ""), "Status: %s" % s.status(q["id"])]
        if q["where"]: lines.append("Where: " + q["where"])
        if q["needs"]: lines.append("Needs: " + ", ".join(q["needs"]))
        for i, st in enumerate(q["steps"], 1): lines.append("%d. %s" % (i, st))
        if q["reward"]: lines.append("Reward: " + q["reward"])
        if q["note"]: lines.append("Note: " + q["note"])
        return "\n".join(lines)
